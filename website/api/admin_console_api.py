"""Private BF4PS moderation HTTP API. Not mounted in Apache by default.

Requires BF4PS_ADMIN_PASSWORD_PBKDF2 (salt$hex digest), BF4PS_ADMIN_SESSION_SECRET,
BF4PS_ADMIN_ORIGIN, BF4PS_ADMIN_USER and a dedicated BF4PS_DATABASE_URL.
Never bind to a public interface; TLS is terminated at a restricted reverse proxy.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import subprocess
import time
from collections import deque
from threading import Lock
from pathlib import Path
from base64 import urlsafe_b64encode, urlsafe_b64decode
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, TimeoutError as PoolTimeout
from admin_moderation_service import get_exclusion, set_exclusion, validate_identity
from artwork_store import ArtworkStore, allowed_keys, MAX_INPUT_BYTES

SESSION_SECONDS = 3600
MAX_BODY = 4096
engine = None
artwork_store = None
_login_failures = deque()
_login_lock = Lock()


def login_allowed(now=None):
    """Conservative process-wide lockout: 10 failed attempts per 15 minutes."""
    now = time.monotonic() if now is None else now
    with _login_lock:
        while _login_failures and now - _login_failures[0] >= 900:
            _login_failures.popleft()
        return len(_login_failures) < 10


def record_login_failure(now=None):
    now = time.monotonic() if now is None else now
    with _login_lock:
        _login_failures.append(now)



def config():
    keys = ('BF4PS_ADMIN_PASSWORD_FILE', 'BF4PS_ADMIN_SESSION_SECRET',
            'BF4PS_ADMIN_ORIGIN', 'BF4PS_ADMIN_USER', 'BF4PS_DATABASE_URL')
    values = {key: os.environ.get(key, '') for key in keys}
    if any(not value for value in values.values()):
        raise RuntimeError('Admin API disabled: missing required configuration')
    if len(values['BF4PS_ADMIN_SESSION_SECRET']) < 48:
        raise RuntimeError('Admin API session secret too short')
    if not values['BF4PS_ADMIN_ORIGIN'].startswith('https://'):
        raise RuntimeError('Admin API requires HTTPS origin')
    if not Path(values['BF4PS_ADMIN_PASSWORD_FILE']).is_absolute():
        raise RuntimeError('Admin password file must use an absolute path')
    return values


def password_hash(cfg):
    path = Path(cfg['BF4PS_ADMIN_PASSWORD_FILE'])
    if path.stat().st_mode & 0o077:
        raise RuntimeError('Admin password file must be private')
    return path.read_text().strip()


def hash_password(password):
    if not isinstance(password, str) or not 16 <= len(password) <= 128:
        raise ValueError('New password must be 16–128 characters')
    salt = secrets.token_hex(24)
    return salt + '$' + hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 600000).hex()


def change_password(cfg, current, replacement):
    old_hash = password_hash(cfg)
    if not isinstance(current, str) or not check_password(current, old_hash):
        raise ValueError('Incorrect current password')
    if check_password(replacement, old_hash):
        raise ValueError('Choose a different password')
    new_hash = hash_password(replacement)
    path = Path(cfg['BF4PS_ADMIN_PASSWORD_FILE'])
    temp = path.with_name(path.name + '.' + secrets.token_hex(8) + '.tmp')
    try:
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as f:
            f.write(new_hash + '\n')
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def effective_session_secret(cfg):
    return hmac.new(cfg['BF4PS_ADMIN_SESSION_SECRET'].encode(), password_hash(cfg).encode(), hashlib.sha256).hexdigest()


def b64(value):
    return urlsafe_b64encode(value).decode().rstrip('=')


def unb64(value):
    return urlsafe_b64decode(value + '=' * (-len(value) % 4))


def sign_session(user, secret, now=None):
    now = int(time.time() if now is None else now)
    payload = b64(json.dumps({'u': user, 't': now, 'n': secrets.token_hex(16)},
                             separators=(',', ':')).encode())
    sig = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return payload + '.' + sig


def read_session(token, user, secret, now=None):
    try:
        payload, sig = token.split('.', 1)
        expected = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        data = json.loads(unb64(payload))
        now = int(time.time() if now is None else now)
        if data['u'] != user or not isinstance(data['t'], int):
            return None
        if data['t'] > now or now - data['t'] >= SESSION_SECONDS:
            return None
        if not isinstance(data['n'], str) or len(data['n']) != 32:
            return None
        return data
    except (ValueError, TypeError, KeyError, UnicodeError):
        return None


def csrf_for(session, secret):
    return hmac.new(secret.encode(), ('csrf:' + session['n']).encode(), hashlib.sha256).hexdigest()


def check_password(password, stored):
    try:
        salt, expected = stored.split('$', 1)
        if len(salt) < 16 or len(expected) != 64:
            return False
        actual = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 600000)
        return hmac.compare_digest(actual.hex(), expected)
    except (ValueError, AttributeError, UnicodeError):
        return False


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, payload, cookie=None):
        body = json.dumps(payload, default=str).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Cache-Control', 'no-store, private')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'none'")
        self.send_header('Content-Length', str(len(body)))
        if cookie:
            self.send_header('Set-Cookie', cookie)
        self.end_headers()
        self.wfile.write(body)

    def session(self):
        jar = cookies.SimpleCookie()
        try:
            jar.load(self.headers.get('Cookie', ''))
            token = jar['bf4ps_admin'].value
        except (KeyError, cookies.CookieError):
            return None
        cfg = config()
        return read_session(token, cfg['BF4PS_ADMIN_USER'], effective_session_secret(cfg))

    def require_session(self, csrf=False):
        session = self.session()
        if not session:
            self.reply(401, {'error': 'Administrator login required'})
            return None
        if csrf:
            cfg = config()
            expected = csrf_for(session, effective_session_secret(cfg))
            if not hmac.compare_digest(self.headers.get('X-CSRF-Token', ''), expected):
                self.reply(403, {'error': 'CSRF verification failed'})
                return None
        return session

    def parse_body(self):
        try:
            size = int(self.headers.get('Content-Length', '-1'))
            if not 0 <= size <= MAX_BODY or self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                raise ValueError()
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError()
            return body
        except (ValueError, UnicodeError):
            self.reply(400, {'error': 'Invalid JSON request'})
            return None

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path not in ('/session', '/search', '/exclusions', '/audit', '/artwork/catalog', '/artwork/history', '/overview', '/database-info', '/queue/players', '/queue/platoons', '/ranking-status', '/general-ranking-status', '/error-logs', '/operations-status'):
            return self.reply(404, {'error': 'Not found'})
        session = self.require_session()
        if session is None:
            return
        cfg = config()
        if parsed.path == '/session':
            return self.reply(200, {'user': session['u'], 'csrf': csrf_for(session, effective_session_secret(cfg))})
        args = parse_qs(parsed.query)
        if parsed.path in ('/queue/players', '/queue/platoons'):
            with engine.connect() as conn:
                if parsed.path == '/queue/players':
                    records = conn.execute(text("""
                        SELECT j.job_id,j.resource,j.priority_class,j.priority_value,
                               j.status,j.eligible_at,j.started_at,s.soldier_id,s.current_name,s.platform
                        FROM collection_jobs j JOIN soldiers s ON s.soldier_id=j.soldier_id
                        WHERE (j.status='running' OR (j.status='pending' AND j.eligible_at<=now()))
                          AND NOT EXISTS (
                              SELECT 1 FROM player_exclusions e
                              WHERE e.platform=s.platform AND e.persona_id=s.persona_id AND e.active
                          )
                        ORDER BY CASE WHEN j.status='running' THEN 0 ELSE 1 END,
                          CASE WHEN j.status='running' THEN j.started_at END DESC NULLS LAST,
                          CASE j.priority_class
                            WHEN 'interactive' THEN 4 WHEN 'active' THEN 3
                            WHEN 'recent' THEN 2 WHEN 'bootstrap' THEN 1 ELSE 0
                          END DESC,
                          j.priority_value DESC,j.eligible_at ASC,j.created_at ASC,j.job_id ASC
                        LIMIT 10
                    """)).mappings().all()
                else:
                    records = conn.execute(text("""
                        SELECT q.platoon_id,COALESCE(p.name,'New platoon') AS name,
                               p.tag,q.status,q.due AS next_refresh_at,p.last_success_at
                        FROM (
                            SELECT r.platoon_id,r.status,r.next_attempt_at AS due,
                              CASE WHEN r.status='running' THEN -1 ELSE 0 END AS priority
                            FROM platoon_requests r
                            WHERE r.status='running' OR
                              (r.status IN ('pending','failed') AND r.next_attempt_at<=now() AND r.attempts<8)
                            UNION ALL
                            SELECT p.platoon_id,'pending' AS status,
                              COALESCE(p.next_refresh_at,p.last_success_at+interval '1 day',now()) AS due,1 AS priority
                            FROM platoons p
                            WHERE COALESCE(p.next_refresh_at,p.last_success_at+interval '1 day',now())<=now()
                              AND NOT EXISTS(SELECT 1 FROM platoon_requests r WHERE r.platoon_id=p.platoon_id
                                AND r.status IN ('pending','failed','running'))
                        ) q LEFT JOIN platoons p ON p.platoon_id=q.platoon_id
                        ORDER BY q.priority,q.due,q.platoon_id LIMIT 10
                    """)).mappings().all()
            return self.reply(200, {'rows':[dict(r) for r in records], 'kind':parsed.path.rsplit('/',1)[-1], 'observed_at':time.time()})
        if parsed.path == '/error-logs':
            try:
                with engine.connect() as conn:
                    conn.execute(text("SET TRANSACTION READ ONLY"))
                    conn.execute(text("SET LOCAL statement_timeout='4000ms'"))
                    rows = conn.execute(text("SELECT * FROM public.bf4ps_admin_recent_errors()")).mappings().all()
                return self.reply(200, {'rows':[dict(r) for r in rows],
                    'coverage':'Player and platoon collector failures, newest first. Platoon operational logging starts with this deployment.',
                    'observed_at':time.time()})
            except Exception:
                import logging
                logging.exception('Error logs query failed')
                return self.reply(503, {'error':'Error logs temporarily unavailable'})
        if parsed.path == '/general-ranking-status':
            try:
                with engine.connect() as conn:
                    conn.execute(text('SET TRANSACTION READ ONLY'))
                    conn.execute(text("SET LOCAL statement_timeout='4000ms'"))
                    scopes=conn.execute(text("""
                        SELECT p.metric,p.platform,p.generation_id,p.published_at,
                               g.population,g.created_at,g.completed_at
                        FROM general_rank_published p
                        JOIN general_rank_generations g ON g.generation_id=p.generation_id
                        ORDER BY p.metric,p.platform
                    """)).mappings().all()
                    recent=conn.execute(text("""
                        SELECT g.generation_id,g.metric,g.platform,g.population,
                               g.created_at,g.completed_at
                        FROM general_rank_generations g
                        WHERE g.completed_at IS NOT NULL
                        ORDER BY g.completed_at DESC LIMIT 12
                    """)).mappings().all()
                    building=conn.execute(text("""
                        SELECT g.generation_id,g.metric,g.platform,g.created_at
                        FROM general_rank_generations g
                        WHERE g.completed_at IS NULL
                        ORDER BY g.created_at DESC LIMIT 4
                    """)).mappings().all()
                host=None
                try:
                    from urllib.request import urlopen
                    with urlopen('http://192.168.10.66:8769/status',timeout=1.5) as response:
                        host=json.load(response)
                    if abs(time.time()-host.get('observed_at',0))>15:
                        host=None
                except (OSError,ValueError,TimeoutError):
                    pass
                return self.reply(200,{
                    'host':host,
                    'total_scopes':56,'published_count':len(scopes),
                    'published_rows':sum(int(r['population']) for r in scopes),
                    'fresh_24h':sum(1 for r in scopes if r['published_at'].timestamp()>time.time()-86400),
                    'scopes':[dict(r) for r in scopes],
                    'recent':[dict(r) for r in recent],
                    'building':[dict(r) for r in building],
                    'observed_at':time.time(),
                    'refresh_schedule':'00:15 and 12:15 UTC, up to 10m jitter'
                })
            except Exception:
                import logging
                logging.exception('General ranking monitor failed')
                return self.reply(503,{'error':'General ranking monitor temporarily unavailable'})
        if parsed.path == '/ranking-status':
            try:
                with engine.connect() as conn:
                    conn.execute(text('SET TRANSACTION READ ONLY'))
                    conn.execute(text("SET LOCAL statement_timeout='10000ms'"))
                    summary = conn.execute(text("""
                        SELECT count(*) AS total,
                          count(*) FILTER (WHERE last_success_at IS NOT NULL) AS completed,
                          count(*) FILTER (WHERE lease_expires_at>clock_timestamp()) AS running,
                          count(*) FILTER (WHERE last_error IS NOT NULL) AS errors,
                          count(*) FILTER (WHERE next_due_at<=clock_timestamp() AND
                            (lease_expires_at IS NULL OR lease_expires_at<=clock_timestamp())) AS due,
                          count(*) FILTER (WHERE last_success_at>clock_timestamp()-interval '1 minute') AS last_minute,
                          count(*) FILTER (WHERE last_success_at>clock_timestamp()-interval '1 hour') AS last_hour
                        FROM equipment_rank_jobs
                    """)).mappings().one()
                    active = conn.execute(text("""
                        SELECT j.kind,j.item_id,j.platform,j.metric,j.claim_epoch,
                          j.lease_expires_at,w.hostname,w.site,w.heartbeat_at
                        FROM equipment_rank_jobs j LEFT JOIN equipment_rank_workers w ON w.worker_id=j.claimed_by
                        WHERE j.lease_expires_at>clock_timestamp() ORDER BY j.lease_expires_at LIMIT 8
                    """)).mappings().all()
                    workers = conn.execute(text("""
                        SELECT hostname,site,started_at,heartbeat_at,
                          heartbeat_at>clock_timestamp()-interval '30 seconds' AS healthy
                        FROM equipment_rank_workers
                        WHERE started_at>clock_timestamp()-interval '1 day'
                        ORDER BY heartbeat_at DESC LIMIT 16
                    """)).mappings().all()
                    recent = conn.execute(text("""
                        SELECT kind,item_id,platform,metric,last_success_at,last_error
                        FROM equipment_rank_jobs WHERE last_success_at IS NOT NULL
                        ORDER BY last_success_at DESC LIMIT 12
                    """)).mappings().all()
                    # Compact publication is independent of the legacy ranking job queue.
                    compact = conn.execute(text("""
                        SELECT count(*) AS published_scopes,
                          count(*) FILTER (WHERE g.snapshot_format=2) AS format2_scopes,
                          count(*) FILTER (WHERE g.status='published'
                            AND g.completed_at >= clock_timestamp()-interval '24 hours') AS recent_scopes,
                          coalesce(sum(g.row_count),0) AS published_rows,
                          max(g.completed_at) AS newest_completed_at
                        FROM equipment_rank_compact_published p
                        JOIN equipment_rank_generations g ON g.generation_id=p.generation_id
                    """)).mappings().one()
                    compact_recent = conn.execute(text("""
                        SELECT p.kind,p.item_id,p.platform,p.metric,p.generation_id,
                          p.published_at,g.completed_at,g.row_count,g.snapshot_format,g.status
                        FROM equipment_rank_compact_published p
                        JOIN equipment_rank_generations g ON g.generation_id=p.generation_id
                        ORDER BY p.published_at DESC LIMIT 12
                    """)).mappings().all()
                    capacity = conn.execute(text('SELECT max_active_builds,lease_seconds FROM equipment_rank_capacity WHERE id=1')).mappings().one()
                    replication = conn.execute(text('SELECT * FROM public.bf4ps_admin_replication_status()')).mappings().one()
                return self.reply(200,{'summary':dict(summary),'active':[dict(x) for x in active],
                  'workers':[dict(x) for x in workers],'recent':[dict(x) for x in recent],
                  'capacity':dict(capacity),'observed_at':time.time(),
                  'compact':dict(compact),'compact_recent':[dict(x) for x in compact_recent],
                  'replication':dict(replication)})
            except Exception:
                import logging
                logging.exception('Ranking monitor failed')
                return self.reply(503,{'error':'Ranking monitor temporarily unavailable'})
        if parsed.path == '/database-info':
            try:
                with engine.connect() as conn:
                    conn.execute(text('SET TRANSACTION READ ONLY'))
                    conn.execute(text("SET LOCAL statement_timeout = '3000ms'"))
                    data = conn.execute(text("""
                        SELECT current_database() AS database_name,
                               pg_database_size(current_database()) AS size_bytes,
                               (SELECT version_num FROM public.alembic_version LIMIT 1) AS alembic_version,
                               d.xact_commit + d.xact_rollback AS transactions,
                               d.numbackends AS connections,
                               d.stats_reset AS stats_reset,
                               extract(epoch from clock_timestamp()) AS sampled_at
                        FROM pg_stat_database d WHERE d.datname = current_database()
                    """)).mappings().one()
                with engine.connect() as conn:
                    storage = conn.execute(text('SELECT public.bf4ps_admin_storage_health()')).scalar_one()
                # Read-only, bounded monitoring; optional metrics must not break existing health.
                ranking_storage = {}
                try:
                    with engine.connect() as conn:
                        conn.execute(text('SET TRANSACTION READ ONLY'))
                        conn.execute(text("SET LOCAL statement_timeout='2500ms'"))
                        table = conn.execute(text("""
                            SELECT pg_total_relation_size('public.equipment_rank_compact_blocks') AS blocks_bytes,
                                   pg_total_relation_size('public.equipment_rank_compact_lookup') AS lookup_bytes,
                                   s.n_live_tup AS estimated_live_rows,
                                   s.n_dead_tup AS estimated_dead_rows,
                                   s.last_autovacuum
                            FROM pg_stat_user_tables s
                            WHERE s.relid='public.equipment_rank_compact_blocks'::regclass
                        """)).mappings().one()
                        toast = conn.execute(text("""
                            SELECT pg_total_relation_size(c.reltoastrelid) AS total_bytes,
                                   pg_relation_size(c.reltoastrelid) AS heap_bytes,
                                   st.n_live_tup AS estimated_live_rows,
                                   st.n_dead_tup AS estimated_dead_rows,
                                   st.last_autovacuum
                            FROM pg_class c
                            LEFT JOIN pg_stat_all_tables st ON st.relid=c.reltoastrelid
                            WHERE c.oid='public.equipment_rank_compact_blocks'::regclass
                              AND c.reltoastrelid<>0
                        """)).mappings().first()
                        ranking_storage = dict(table)
                        ranking_storage['last_autovacuum'] = str(table['last_autovacuum']) if table['last_autovacuum'] else None
                        ranking_storage['toast'] = dict(toast) if toast else None
                        if toast:
                            ranking_storage['toast']['last_autovacuum'] = str(toast['last_autovacuum']) if toast['last_autovacuum'] else None
                        # Scope count is bounded by the compact publication PK, not the large block table.
                        ranking_storage['published_scopes'] = conn.execute(text(
                            'SELECT count(*) FROM equipment_rank_compact_published')).scalar_one()
                except Exception:
                    import logging
                    logging.exception('Optional compact ranking storage metrics unavailable')
                # The unprivileged role cannot identify other sessions' vacuum relations.
                # A missing/revoked monitor is UNKNOWN, never evidence that vacuum is idle.
                ranking_storage['vacuum_monitor_available'] = False
                try:
                    with engine.connect() as conn:
                        conn.execute(text('SET TRANSACTION READ ONLY'))
                        conn.execute(text("SET LOCAL statement_timeout='2500ms'"))
                        monitor = conn.execute(text(
                            'SELECT public.bf4ps_admin_compact_vacuum()')).scalar_one()
                    if isinstance(monitor, dict) and monitor.get('available') is True:
                        ranking_storage['vacuum_monitor_available'] = True
                        ranking_storage['vacuum'] = monitor.get('vacuum')
                        ranking_storage['toast_vacuum'] = monitor.get('toast_vacuum')
                except Exception:
                    import logging
                    logging.exception('Compact vacuum progress unavailable')
                return self.reply(200, {**dict(data), 'storage':storage, 'ranking_storage':ranking_storage,
                    'sampled_at': float(data['sampled_at']), 'stats_reset': str(data['stats_reset']) if data['stats_reset'] else None})
            except Exception as exc:
                import logging
                logging.exception('Database health metrics failed')
                return self.reply(503, {'error': 'Database metrics temporarily unavailable'})
        if parsed.path == '/operations-status':
            services = [
                ('bf4ps-discovery.service','BF4SW name importer','Identity discovery'),
                ('bf4ps-bf4br-sync.timer','BF4BR name importer','One-way name and persona sync'),
                ('bf4ps-bf4br-sync.service','BF4BR sync run','Scheduled sync execution'),
                ('bf4ps-queue-feeder.timer','Collection queue feeder','Backlog replenishment'),
                ('bf4ps-homepage-summary.timer','Homepage exporter','Full homepage counters'),
                ('bf4ps-homepage-live-counts.timer','Live counters','Fast soldier counters'),
                ('bf4ps-leaderboard-api.service','Leaderboard API','Website search and rankings'),
                ('bf4ps-admin-api.service','Moderation API','Private admin console'),
                ('bf4ps-platoon-submit.service','Platoon admission','Platoon submission API'),
                ('bf4ps-manual-api.service','Manual stats API','Manual collection requests')]
            items=[]
            for unit,name,role in services:
                try:
                    r=subprocess.run(['systemctl','show',unit,'-p','ActiveState,SubState,UnitFileState,Result'],capture_output=True,text=True,timeout=2)
                    props=dict(x.split('=',1) for x in r.stdout.splitlines() if '=' in x)
                    state=props.get('ActiveState','unknown');sub=props.get('SubState','unknown')
                    enabled=props.get('UnitFileState','unknown')
                    healthy=state in ('active','activating') or (unit=='bf4ps-bf4br-sync.service' and state=='inactive' and props.get('Result')=='success')
                    if unit.endswith('.timer') and enabled not in ('enabled','enabled-runtime'):healthy=False
                    items.append(dict(name=name,host='tcou',role=role,status='healthy' if healthy else 'stopped',detail=state+' / '+sub+' · '+enabled))
                except (OSError,subprocess.TimeoutExpired):
                    items.append(dict(name=name,host='tcou',role=role,status='unknown',detail='Status check unavailable'))
            from fleet_status import fleet_rows
            nodes, counts = fleet_rows()
            return self.reply(200,dict(observed_at=time.time(),services=items,nodes=nodes,counts=counts))
        if parsed.path == '/overview':
            try:
                summary_path = Path('/var/www/bf4playerstats.com/homepage-summary.json')
                summary = json.loads(summary_path.read_text())
                # Collection Overview must remain snapshot-only. The previous
                # live roster DISTINCT joins exceeded the database statement
                # timeout under normal production load and broke the page.
                return self.reply(200, {'players': summary, 'platoons': {
                    'count': summary['summary'].get('platoons', 0),
                    'visible_roster_accounts': None,
                    'unique_supported_soldiers': None,
                    'unique_tracked_soldiers': None,
                    'updated': time.time(),
                    'roster_metrics_available': False}})
            except (OSError, ValueError, TypeError, KeyError) as exc:
                return self.reply(503, {'error': 'Collection overview temporarily unavailable'})
        if parsed.path == '/artwork/catalog':
            return self.reply(200, {'keys': sorted(artwork_store.catalog), 'overrides': artwork_store.manifest()})
        if parsed.path == '/artwork/history':
            try:
                rows = artwork_store.history(args.get('kind', [''])[0], args.get('raw_key', [''])[0], args.get('role', [''])[0])
                return self.reply(200, {'rows': rows})
            except ValueError as exc:
                return self.reply(400, {'error': str(exc)})
        if parsed.path == '/search':
            term = args.get('q', [''])[0].strip()
            if not 2 <= len(term) <= 80:
                return self.reply(400, {'error': 'Search requires 2–80 characters'})
            if term.isascii() and term.isdecimal():
                persona = int(term)
                if not 0 < persona <= 9223372036854775807:
                    return self.reply(400, {'error': 'Invalid persona ID'})
                predicate = 's.persona_id = :value'
                params = {'value': persona}
            else:
                predicate = 'lower(s.current_name) LIKE lower(:value)'
                params = {'value': '%' + term.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'}
            try:
                with engine.connect() as conn:
                    conn.execute(text("SET LOCAL statement_timeout='5000ms'"))
                    rows = conn.execute(text("""
                        SELECT s.soldier_id,s.platform,s.persona_id,s.current_name,
                               COALESCE(e.active,false) AS excluded,e.reason_code
                        FROM public.soldiers s
                        LEFT JOIN public.player_exclusions e
                          ON e.platform=s.platform AND e.persona_id=s.persona_id
                        WHERE """ + predicate + """
                        ORDER BY s.soldier_id DESC LIMIT 30
                    """), params).mappings().all()
            except (PoolTimeout, DBAPIError):
                import logging
                logging.exception('Moderation search database failure')
                return self.reply(503, {'error': 'Search temporarily unavailable; please retry'})
            return self.reply(200, {'rows': [dict(row) for row in rows]})
        with engine.connect() as conn:
            if parsed.path == '/exclusions':
                rows = conn.execute(text("""
                    SELECT platform,persona_id,reason_code,created_by,created_at,updated_at
                    FROM public.player_exclusions WHERE active
                    ORDER BY updated_at DESC LIMIT 100
                """)).mappings().all()
            else:
                rows = conn.execute(text("""
                    SELECT a.audit_id,a.platform,a.persona_id,s.current_name AS player_name,
                           a.action,a.actor,a.reason_code,a.occurred_at
                    FROM public.player_exclusion_audit a
                    LEFT JOIN public.soldiers s
                      ON s.persona_id=a.persona_id AND s.platform=a.platform
                    ORDER BY a.audit_id DESC LIMIT 100
                """)).mappings().all()
        self.reply(200, {'rows': [dict(row) for row in rows]})

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in ('/login', '/logout', '/exclude', '/restore', '/change-password', '/artwork/publish', '/artwork/restore'):
            return self.reply(404, {'error': 'Not found'})
        cfg = config()
        if self.headers.get('Origin') not in ('https://bf4playerstats.com', 'https://www.bf4playerstats.com'):
            return self.reply(403, {'error': 'Origin verification failed'})
        if path != '/login' and self.require_session(csrf=True) is None:
            return
        if path == '/artwork/publish':
            return self.artwork_publish(cfg)
        body = self.parse_body()
        if body is None:
            return
        if path == '/artwork/restore':
            try:
                result = artwork_store.restore(body.get('kind'), body.get('raw_key'), body.get('role'), cfg['BF4PS_ADMIN_USER'])
                return self.reply(200, result)
            except ValueError as exc:
                return self.reply(400, {'error': str(exc)})
        if path == '/login':
            if not login_allowed():
                return self.reply(429, {'error': 'Too many failed login attempts; try again later'})
            if body.get('username') != cfg['BF4PS_ADMIN_USER']:
                record_login_failure()
                return self.reply(401, {'error': 'Invalid credentials'})
            password = body.get('password', '')
            if not isinstance(password, str) or len(password) > 512 or not check_password(password, password_hash(cfg)):
                record_login_failure()
                time.sleep(0.3)
                return self.reply(401, {'error': 'Invalid credentials'})
            token = sign_session(cfg['BF4PS_ADMIN_USER'], effective_session_secret(cfg))
            cookie = 'bf4ps_admin=' + token + '; Path=/bf4ps-admin-api/; Max-Age=3600; Secure; HttpOnly; SameSite=Strict'
            return self.reply(200, {'ok': True}, cookie)
        if path == '/change-password':
            try:
                change_password(cfg, body.get('current_password'), body.get('new_password'))
            except (ValueError, TypeError) as exc:
                return self.reply(400, {'error': str(exc)})
            return self.reply(200, {'ok': True, 'login_required': True},
                              'bf4ps_admin=; Path=/bf4ps-admin-api/; Max-Age=0; Secure; HttpOnly; SameSite=Strict')
        if path == '/logout':
            return self.reply(200, {'ok': True},
                              'bf4ps_admin=; Path=/bf4ps-admin-api/; Max-Age=0; Secure; HttpOnly; SameSite=Strict')
        try:
            platform = body['platform']
            persona_id = body['persona_id']
            validate_identity(platform, persona_id)
            reason = body['reason_code']
            note = body.get('private_note')
            with engine.begin() as conn:
                result = set_exclusion(conn, platform=platform, persona_id=persona_id,
                                       active=(path == '/exclude'), actor=cfg['BF4PS_ADMIN_USER'],
                                       reason_code=reason, private_note=note)
            return self.reply(200, result)
        except (ValueError, KeyError):
            return self.reply(400, {'error': 'Invalid moderation request'})

    def artwork_publish(self, cfg):
        """Binary image upload. Identity is supplied via query parameters."""
        parsed = urlparse(self.path)
        args = parse_qs(parsed.query)
        try:
            length = int(self.headers.get('Content-Length', '-1'))
            if self.headers.get('Content-Type', '').split(';')[0] not in ('image/png', 'image/jpeg', 'image/webp'):
                raise ValueError('Unsupported image content type')
            if not 0 < length <= MAX_INPUT_BYTES:
                raise ValueError('Image upload exceeds size limit')
            kind = args.get('kind', [''])[0]
            raw_key = args.get('raw_key', [''])[0]
            role = args.get('role', [''])[0]
            from artwork_store import verify_catalog
            verify_catalog(kind, raw_key, role, artwork_store.catalog)
            image = self.rfile.read(length)
            if len(image) != length:
                raise ValueError('Incomplete image upload')
            result = artwork_store.publish(kind, raw_key, role, image, cfg['BF4PS_ADMIN_USER'])
            return self.reply(200, result)
        except (ValueError, TypeError) as exc:
            return self.reply(400, {'error': str(exc)})

    def log_message(self, fmt, *args):
        # Do not log request bodies or cookie values.
        super().log_message(fmt, *args)


def main():
    global engine, artwork_store
    cfg = config()
    catalog_path = os.environ.get('BF4PS_ARTWORK_CATALOG', '')
    private_path = os.environ.get('BF4PS_ARTWORK_PRIVATE', '')
    public_path = os.environ.get('BF4PS_ARTWORK_PUBLIC', '')
    if not all((catalog_path, private_path, public_path)):
        raise RuntimeError('Artwork directories must be configured before starting admin API')
    artwork_store = ArtworkStore(private_path, public_path, allowed_keys(catalog_path, str(Path(catalog_path).with_name('equipment-names.js'))), catalog_path)
    engine = create_engine(cfg['BF4PS_DATABASE_URL'], pool_pre_ping=True, pool_size=4, max_overflow=2, pool_timeout=5)
    # A loopback-only service; public access requires separately reviewed proxy authentication.
    server = ThreadingHTTPServer(('127.0.0.1', 8767), Handler)
    server.serve_forever()


if __name__ == '__main__':
    main()
