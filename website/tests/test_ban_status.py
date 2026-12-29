import sys
import os
import json
from urllib.error import HTTPError
from datetime import datetime, timezone
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'api'))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import refresh_ban_status as refresh
import ban_on_demand as on_demand

UUID='a95fea46-b958-4146-b63e-c73fe3db319d'

def profile(persona=941293200, **fields):
    return {'id': UUID, 'personae': [{'game': 'bf4', 'persona_id': persona}],
            'names': [], 'bans': [], 'bf4db': None, **fields}


def check(persona=941293200, banned=True, **fields):
    return {'results': [{'persona_id': persona, 'banned': banned,
                         'player': {'id': UUID, 'personas': [{'game': 'bf4', 'persona_id': persona}]},
                         'bans': [{'state': 'Active', 'reason': 'Cheating'}] if banned else [],
                         **fields}]}


class BanStatusTests(unittest.TestCase):
    def test_independent_bans(self):
        with patch.object(refresh, 'get', return_value=profile(
                bans=[{'state': 'Active', 'reason': 'Cheating'}],
                bf4db={'banned': False})) as get:
            result = refresh.fetch(941293200)
        self.assertTrue(result[1]); self.assertFalse(result[3])
        get.assert_called_once_with('/players/by-persona-id/bf4/941293200')

    def test_bf4db_null_preserves_unknown(self):
        with patch.object(refresh, 'get', return_value=profile()):
            result = refresh.fetch(941293200)
        self.assertFalse(result[1]); self.assertIsNone(result[3])

    def test_unknown_ba_state_never_clean(self):
        with patch.object(refresh, 'get', return_value=profile(
                bans=[{'state': 'Unrecognized'}], bf4db={'banned': True})):
            result = refresh.fetch(941293200)
        self.assertIsNone(result[1]); self.assertTrue(result[3])

    def test_missing_identity_is_error(self):
        for player in ({}, profile(persona=42)):
            with patch.object(refresh, 'get', return_value=player):
                with self.assertRaises(ValueError):
                    refresh.fetch(941293200)

    def test_ambiguous_profile_uses_explicit_check(self):
        with patch.object(refresh, 'get', side_effect=[
                profile(bans=[{'state': None, 'reason': 'Cheating'}]), check()]) as get:
            result = refresh.fetch(941293200)
        self.assertTrue(result[1]); self.assertEqual(result[2], 'Cheating')
        self.assertEqual(get.call_args.args, ('/players/check', {'persona_ids': [941293200]}))

    def test_ambiguous_check_error_or_wrong_identity_preserves_unknown(self):
        for answer in (TimeoutError(), check(persona=42), check(player=None)):
            with patch.object(refresh, 'get', side_effect=[
                    profile(bans=[{'state': None}]), answer]):
                self.assertIsNone(refresh.fetch(941293200)[1])

    def test_ambiguous_check_confirms_not_banned(self):
        with patch.object(refresh, 'get', side_effect=[
                profile(bans=[{'state': None}]), check(banned=False)]):
            self.assertFalse(refresh.fetch(941293200)[1])

    def test_lifted_bans_are_not_active(self):
        with patch.object(refresh, 'get', return_value=profile(
                bans=[{'state': 'Lifted temporarily'}, {'state': 'Lifted'}])):
            self.assertFalse(refresh.fetch(941293200)[1])

    def test_malformed_bans_and_bf4db_are_unknown(self):
        with patch.object(refresh, 'get', return_value=profile(
                bans=[None], bf4db={'banned': 'false'})):
            result = refresh.fetch(941293200)
        self.assertIsNone(result[1]); self.assertIsNone(result[3])

    def test_http_failure_propagates(self):
        err = HTTPError('https://example.invalid', 404, '', {}, None)
        self.addCleanup(err.close)
        with patch.object(refresh, 'get', side_effect=err):
            with self.assertRaises(HTTPError):
                refresh.fetch(941293200)


class PersistenceTests(unittest.TestCase):
    def test_nullable_ban_status_has_explicit_postgres_types(self):
        engine = MagicMock()
        conn = engine.begin.return_value.__enter__.return_value
        conn.execute.return_value.scalar_one_or_none.return_value = 123
        for ba, bf4db in ((False, None), (None, True), (None, None)):
            conn.execute.reset_mock()
            self.assertTrue(refresh.save(engine, 941293200, (UUID, ba, None, bf4db, None, [])))
            statement, params = conn.execute.call_args.args
            # PostgreSQL cannot infer a NULL parameter's type in CASE WHEN.
            self.assertIn('CASE WHEN CAST(:ba AS boolean) IS NULL', str(statement))
            self.assertIn('CASE WHEN CAST(:bf4db AS boolean) IS NULL', str(statement))
            self.assertIs(params['ba'], ba)
            self.assertIs(params['bf4db'], bf4db)


class AgencyClientTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {'BF4PS_BA_API_KEY': 'test-only'})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.gate = patch.multiple(refresh, _NEXT_REQUEST=0.0, _BLOCKED_UNTIL=0.0)
        self.gate.start()
        self.addCleanup(self.gate.stop)

    def response(self, headers=None):
        response = MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.headers = headers or {}
        response.read.return_value = json.dumps({'ok': True})
        return response

    def test_authenticated_get_and_post(self):
        with patch.object(refresh, 'urlopen', side_effect=[self.response(), self.response()]) as opened, \
                patch.object(refresh.time, 'sleep'):
            refresh.get('/players/by-persona-id/bf4/123')
            refresh.get('/players/check', {'persona_ids': [123]})
        get_req, post_req = [c.args[0] for c in opened.call_args_list]
        self.assertEqual(get_req.full_url, 'https://api.battlefield.agency/api/v1/players/by-persona-id/bf4/123')
        self.assertEqual(get_req.get_header('Authorization'), 'Bearer test-only')
        self.assertEqual(get_req.get_header('User-agent'), 'BF4PlayerStats/1.0')
        self.assertEqual(post_req.get_method(), 'POST')
        self.assertEqual(json.loads(post_req.data), {'persona_ids': [123]})

    def test_no_key_no_request(self):
        with patch.dict(os.environ, {'BF4PS_BA_API_KEY': ''}), patch.object(refresh, 'urlopen') as opened:
            with self.assertRaises(RuntimeError):
                refresh.get('/players/check')
        opened.assert_not_called()

    def test_429_pauses_all_requests_for_retry_after(self):
        err = HTTPError('https://example.invalid', 429, '', {'Retry-After': '123'}, None)
        with patch.object(refresh, 'urlopen', side_effect=err) as opened:
            with self.assertRaises(HTTPError):
                refresh.get('/players/check')
            self.assertGreaterEqual(refresh._BLOCKED_UNTIL - refresh.time.monotonic(), 122)
            with self.assertRaises(refresh.AgencyCooldown):
                refresh.get('/players/check')
        opened.assert_called_once()

    def test_daily_limit_pauses_after_last_success(self):
        with patch.object(refresh, 'urlopen', return_value=self.response({'X-RateLimit-Remaining-Day': '0'})) as opened:
            self.assertEqual(refresh.get('/players/check'), {'ok': True})
            self.assertTrue(refresh.api_blocked())
            with self.assertRaises(refresh.AgencyCooldown):
                refresh.get('/players/check')
        opened.assert_called_once()

    def test_minute_limit_pauses_after_last_success(self):
        with patch.object(refresh, 'urlopen', return_value=self.response({'X-RateLimit-Remaining-Minute': '0'})):
            refresh.get('/players/check')
            self.assertGreaterEqual(refresh._BLOCKED_UNTIL - refresh.time.monotonic(), 59)

    def test_invalid_key_globally_pauses(self):
        err = HTTPError('https://example.invalid', 401, '', {}, None)
        with patch.object(refresh, 'urlopen', side_effect=err) as opened:
            with self.assertRaises(HTTPError):
                refresh.get('/players/check')
            self.assertTrue(refresh.api_blocked())
            with self.assertRaises(refresh.AgencyCooldown):
                refresh.get('/players/check')
        opened.assert_called_once()


class OnDemandTests(unittest.TestCase):
    def test_fresh_ba_does_not_retry_missing_bf4db(self):
        engine = MagicMock()
        conn = engine.connect.return_value.__enter__.return_value
        conn.execute.return_value.mappings.return_value.first.return_value = {
            'persona_id': 123, 'ba_checked_at': datetime.now(timezone.utc), 'bf4db_checked_at': None}
        with patch.object(on_demand, 'ENGINE', engine), patch.object(on_demand, 'WORK') as queue:
            self.assertEqual(on_demand.enqueue(1), 'fresh')
            queue.put_nowait.assert_not_called()

    def test_global_cooldown_prevents_enqueue(self):
        engine = MagicMock()
        conn = engine.connect.return_value.__enter__.return_value
        conn.execute.return_value.mappings.return_value.first.return_value = {
            'persona_id': 123, 'ba_checked_at': None, 'bf4db_checked_at': None}
        with patch.object(on_demand, 'ENGINE', engine), patch.object(on_demand, 'api_blocked', return_value=True), \
                patch.object(on_demand, 'WORK') as queue:
            self.assertEqual(on_demand.enqueue(1), 'cooldown')
            queue.put_nowait.assert_not_called()


class AliasTests(unittest.TestCase):
    def test_duplicate_bounds_and_case(self):
        player = {'personae': [{'game': 'bf4', 'persona_id': 123}], 'names': [
            {'name': 'Alias', 'first_seen': '2025-01-02T00:00:00.123456'},
            {'name': 'Alias', 'first_seen': '2025-01-01T01:00:00+01:00'},
            {'name': 'alias', 'first_seen': '2025-01-03T00:00:00Z'},
            {'name': 'bad', 'first_seen': 'invalid'},
        ]}
        rows = refresh.aliases_from_player(player, 123)
        self.assertEqual([r[0] for r in rows], ['Alias', 'alias'])
        self.assertEqual(rows[0][1].isoformat(), '2025-01-01T00:00:00+00:00')
        self.assertEqual(rows[0][2].isoformat(), '2025-01-02T00:00:00.123456+00:00')

    def test_ambiguous_or_wrong_identity(self):
        identity = {'game': 'bf4', 'persona_id': 123}
        names = [{'name': 'Alias', 'first_seen': '2025-01-01T00:00:00Z'}]
        for identities in ([identity, {'game': 'bf3', 'persona_id': 456}], [{'game': 'bf4', 'persona_id': 456}], [{'game': 'bf3', 'persona_id': 123}], [], [identity, None]):
            with self.assertLogs(level='WARNING'):
                self.assertEqual(refresh.aliases_from_player({'personae': identities, 'names': names}, 123), [])

    def test_same_persona_across_games(self):
        player = {'personae': [{'game': game, 'persona_id': 123} for game in ('bf4', 'bf3', 'bfh')],
                  'names': [{'name': 'Alias', 'first_seen': '2025-01-01T00:00:00Z'}]}
        self.assertEqual([r[0] for r in refresh.aliases_from_player(player, 123)], ['Alias'])

    def test_fetch_reuses_player_response(self):
        player = {'id': UUID, 'bans': [], 'personae': [{'game': 'bf4', 'persona_id': 123}],
                  'names': [{'name': 'Alias', 'first_seen': '2025-01-01T00:00:00Z'}]}
        with patch.object(refresh, 'get', return_value=player) as get:
            result = refresh.fetch(123)
        self.assertEqual(get.call_count, 1)
        self.assertEqual(result[5][0][0], 'Alias')

if __name__=='__main__':unittest.main()
