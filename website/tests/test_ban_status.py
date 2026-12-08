import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'api'))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import refresh_ban_status as refresh

UUID='a95fea46-b958-4146-b63e-c73fe3db319d'

class BanStatusTests(unittest.TestCase):
    def test_independent_bans(self):
        with patch.object(refresh,'get',side_effect=[{'id':UUID,'bans':[{'state':None,'reason':'Cheating'}]},{UUID:{'banned':False}}]):
            result=refresh.fetch(941293200)
        self.assertTrue(result[1]);self.assertFalse(result[3])
    def test_bf4db_error_preserves_unknown(self):
        with patch.object(refresh,'get',side_effect=[{'id':UUID,'bans':[]},TimeoutError()]):
            result=refresh.fetch(941293200)
        self.assertFalse(result[1]);self.assertIsNone(result[3])
    def test_unknown_ba_state_never_clean(self):
        with patch.object(refresh,'get',side_effect=[{'id':UUID,'bans':[{'state':'Unrecognized'}]},{UUID:{'banned':True}}]):
            result=refresh.fetch(941293200)
        self.assertIsNone(result[1]);self.assertTrue(result[3])
    def test_missing_identity_is_error(self):
        with patch.object(refresh,'get',return_value={}):
            with self.assertRaises(ValueError):refresh.fetch(941293200)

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
        with patch.object(refresh, 'get', side_effect=[player, {UUID: {'banned': False}}]) as get:
            result = refresh.fetch(123)
        self.assertEqual(get.call_count, 2)
        self.assertEqual(result[5][0][0], 'Alias')

if __name__=='__main__':unittest.main()
