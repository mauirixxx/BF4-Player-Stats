#!/usr/bin/env python3
"""Explicit, rate-limited single-persona BA and BF4DB verification.

Requires BF4PS_BA_API_KEY and (for writes) BF4PS_DATABASE_URL. Never turns an API failure into a clean result.
Does not run on page views; use a controlled scheduled queue for backfills.
"""
import argparse
import logging
import os
import time
import threading
import uuid
from datetime import datetime, timezone, timedelta
from urllib.parse import quote
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import json
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

BASE = 'https://api.battlefield.agency/api/v1'
MIN_INTERVAL = 1.1  # At most 55 starts per rolling minute in this process.
_REQUEST_LOCK = threading.Lock()
_NEXT_REQUEST = 0.0
_BLOCKED_UNTIL = 0.0


class AgencyCooldown(OSError):
    """The API is temporarily unavailable; never convert this to clean."""


def api_blocked():
    return time.monotonic() < _BLOCKED_UNTIL


def _remaining(headers, name):
    try:
        return int(headers.get(name, ''))
    except (TypeError, ValueError):
        return None


def _update_limits(headers, status=200):
    global _BLOCKED_UNTIL
    minute = _remaining(headers, 'X-RateLimit-Remaining-Minute')
    day = _remaining(headers, 'X-RateLimit-Remaining-Day')
    delay = 0
    if minute is not None and minute <= 0:
        delay = 60
    if day is not None and day <= 0:
        now = datetime.now(timezone.utc)
        midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        delay = max(delay, (midnight - now).total_seconds() + 1)
    if status == 429:
        retry = _remaining(headers, 'Retry-After')
        delay = max(delay, 60 if retry is None else max(1, retry))
    if status in (401, 403):
        delay = max(delay, 1800)
    if delay:
        _BLOCKED_UNTIL = max(_BLOCKED_UNTIL, time.monotonic() + delay)
        logging.warning('Agency request pause HTTP=%s minute_remaining=%s day_remaining=%s seconds=%s',
                        status, minute, day, round(delay))


def get(path, data=None):
    """Authenticated v1 request; all outbound requests share one local gate."""
    global _NEXT_REQUEST
    key = os.environ.get('BF4PS_BA_API_KEY')
    if not key:
        raise RuntimeError('BF4PS_BA_API_KEY is not configured')
    with _REQUEST_LOCK:
        if api_blocked():
            raise AgencyCooldown('Agency temporarily paused')
        time.sleep(max(0, _NEXT_REQUEST - time.monotonic()))
        req = Request(BASE + path, data=None if data is None else json.dumps(data).encode(),
                      headers={'User-Agent': 'BF4PlayerStats/1.0', 'Accept': 'application/json'})
        # Do not forward credentials if the server redirects to another URL.
        req.add_unredirected_header('Authorization', 'Bearer ' + key)
        if data is not None:
            req.add_header('Content-Type', 'application/json')
        _NEXT_REQUEST = time.monotonic() + MIN_INTERVAL
        try:
            with urlopen(req, timeout=12) as response:
                _update_limits(response.headers, response.status)
                if response.status != 200:
                    raise ValueError('Unexpected API status')
                return json.load(response)
        except HTTPError as exc:
            _update_limits(exc.headers or {}, exc.code)
            logging.warning('Agency HTTP error status=%s', exc.code)
            exc.close()
            raise


def _matching_bf4_identity(identities, persona):
    return isinstance(identities, list) and any(
        isinstance(item, dict) and item.get('game') == 'bf4'
        and type(item.get('persona_id')) is int and item['persona_id'] == persona
        for item in identities)


def _reason(item):
    value = item.get('reason')
    return value if isinstance(value, str) else None


def _check_ambiguous_ban(persona, player_uuid):
    """The profile's legacy NULL ban state is ambiguous in v1.
    Ask the explicit check endpoint only when the profile cannot resolve it.
    """
    response = get('/players/check', {'persona_ids': [persona]})
    results = response.get('results') if isinstance(response, dict) else None
    if not isinstance(results, list) or len(results) != 1 or not isinstance(results[0], dict):
        raise ValueError('Invalid Agency check result')
    item = results[0]
    player = item.get('player')
    if (type(item.get('persona_id')) is not int or item['persona_id'] != persona
            or type(item.get('banned')) is not bool or not isinstance(player, dict)
            or not isinstance(player.get('id'), str)
            or uuid.UUID(player['id']) != player_uuid
            or not _matching_bf4_identity(player.get('personas'), persona)):
        raise ValueError('Agency check identity mismatch')
    bans = item.get('bans')
    active = [b for b in bans if isinstance(b, dict) and b.get('state') == 'Active'] if isinstance(bans, list) else []
    return item['banned'], _reason(active[0]) if item['banned'] and active else None


def aliases_from_player(player, persona):
    """Only attribute player-level names to an unambiguous BF4 identity."""
    personae = player.get('personae')
    if (not isinstance(personae, list) or not personae
            or any(not isinstance(identity, dict)
                   or type(identity.get('persona_id')) is not int
                   or identity['persona_id'] != persona for identity in personae)
            or not any(identity.get('game') == 'bf4' for identity in personae)):
        logging.warning('alias identity rejected persona=%s', persona)
        return []
    names = player.get('names')
    if not isinstance(names, list):
        return []
    bounds = {}
    for item in names:
        if not isinstance(item, dict):
            continue
        name, raw = item.get('name'), item.get('first_seen')
        if not isinstance(name, str) or not name.strip() or '\x00' in name or not isinstance(raw, str):
            continue
        try:
            if 'T' not in raw:
                continue
            seen = datetime.fromisoformat(raw.replace('Z', '+00:00'))
            seen = seen.replace(tzinfo=timezone.utc) if seen.tzinfo is None else seen.astimezone(timezone.utc)
            if seen > datetime.now(timezone.utc):
                continue
            name.encode('utf-8')
        except (ValueError, OverflowError, UnicodeError):
            continue
        first, last = bounds.get(name, (seen, seen))
        bounds[name] = min(first, seen), max(last, seen)
    return [(name, *bounds[name]) for name in sorted(bounds)]


ALIAS_UPSERT = text("""
INSERT INTO public.soldier_names (soldier_id,name,first_seen_at,last_seen_at)
VALUES (:id,:name,:first,:last)
ON CONFLICT (soldier_id,name) DO UPDATE SET
    first_seen_at=LEAST(soldier_names.first_seen_at,EXCLUDED.first_seen_at),
    last_seen_at=GREATEST(soldier_names.last_seen_at,EXCLUDED.last_seen_at)
WHERE soldier_names.first_seen_at > EXCLUDED.first_seen_at
   OR soldier_names.last_seen_at < EXCLUDED.last_seen_at
""")


def fetch(persona):
    player = get('/players/by-persona-id/bf4/' + quote(str(persona), safe=''))
    if (not isinstance(player, dict) or not isinstance(player.get('id'), str)
            or not _matching_bf4_identity(player.get('personae'), persona)):
        raise ValueError('Agency player identity unavailable or mismatched')
    player_uuid = uuid.UUID(player['id'])
    bans = player.get('bans')
    ba = reason = None
    if isinstance(bans, list):
        active = [b for b in bans if isinstance(b, dict) and b.get('state') == 'Active']
        if active:
            ba, reason = True, _reason(active[0])
        elif all(isinstance(b, dict) and b.get('state') in
                 ('Lifted', 'Lifted temporarily', 'Lifted due to policy') for b in bans):
            ba = False
        elif any(isinstance(b, dict) and 'state' in b and b['state'] is None for b in bans):
            try:
                ba, reason = _check_ambiguous_ban(persona, player_uuid)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                logging.warning('Agency ambiguous ban check failed persona=%s type=%s',
                                persona, type(exc).__name__)
    # The v1 profile contains only BA's recently cached BF4DB answer.
    # NULL/malformed BF4DB data is unknown, not a clean result.
    item = player.get('bf4db')
    bf4db = item['banned'] if isinstance(item, dict) and type(item.get('banned')) is bool else None
    bf4db_reason = _reason(item) if bf4db is not None else None
    return player_uuid, ba, reason, bf4db, bf4db_reason, aliases_from_player(player, persona)

def save(engine,persona,result):
    player_uuid,ba,reason,bf4db,bf4db_reason,aliases=result
    with engine.begin() as conn:
        soldier=conn.execute(text("SELECT soldier_id FROM public.soldiers WHERE persona_id=:persona AND platform='pc' AND NOT EXISTS (SELECT 1 FROM public.player_exclusions e WHERE e.persona_id=:persona AND e.platform='pc' AND e.active)"),{'persona':persona}).scalar_one_or_none()
        if soldier is None:
            return False
        conn.execute(text('''
            INSERT INTO public.soldier_ban_status
            (soldier_id,agency_player_uuid,ba_banned,ba_reason,ba_checked_at,bf4db_banned,bf4db_reason,bf4db_checked_at)
            VALUES (:id,:uuid,CAST(:ba AS boolean),:reason,
                    CASE WHEN CAST(:ba AS boolean) IS NULL THEN NULL ELSE now() END,
                    CAST(:bf4db AS boolean),:bf4db_reason,
                    CASE WHEN CAST(:bf4db AS boolean) IS NULL THEN NULL ELSE now() END)
            ON CONFLICT (soldier_id) DO UPDATE SET
                agency_player_uuid=EXCLUDED.agency_player_uuid,
                ba_banned=COALESCE(EXCLUDED.ba_banned,public.soldier_ban_status.ba_banned),
                ba_reason=CASE WHEN EXCLUDED.ba_banned IS NULL THEN public.soldier_ban_status.ba_reason ELSE EXCLUDED.ba_reason END,
                ba_checked_at=COALESCE(EXCLUDED.ba_checked_at,public.soldier_ban_status.ba_checked_at),
                bf4db_banned=COALESCE(EXCLUDED.bf4db_banned,public.soldier_ban_status.bf4db_banned),
                bf4db_reason=CASE WHEN EXCLUDED.bf4db_banned IS NULL THEN public.soldier_ban_status.bf4db_reason ELSE EXCLUDED.bf4db_reason END,
                bf4db_checked_at=COALESCE(EXCLUDED.bf4db_checked_at,public.soldier_ban_status.bf4db_checked_at),
                updated_at=now()
        '''),{'id':soldier,'uuid':player_uuid,'ba':ba,'reason':reason,'bf4db':bf4db,'bf4db_reason':bf4db_reason})
        if aliases:
            try:
                with conn.begin_nested():
                    changed = conn.execute(ALIAS_UPSERT, [
                        {'id': soldier, 'name': name, 'first': first, 'last': last}
                        for name, first, last in aliases
                    ]).rowcount
                logging.info('alias enrichment soldier=%s accepted=%s changed=%s', soldier, len(aliases), changed)
            except SQLAlchemyError as exc:
                logging.warning('alias enrichment failed soldier=%s type=%s', soldier, type(exc).__name__)
        return True

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--persona-id',type=int,required=True)
    p.add_argument('--dry-run',action='store_true')
    args=p.parse_args()
    if not 0 < args.persona_id <= 9223372036854775807:
        p.error('Invalid persona ID')
    result=fetch(args.persona_id)
    print('persona',args.persona_id,'agency_uuid',result[0],'BA',result[1],'BF4DB',result[3])
    if not args.dry_run:
        engine=create_engine(os.environ['BF4PS_DATABASE_URL'])
        print('saved',save(engine,args.persona_id,result))

if __name__=='__main__': main()
