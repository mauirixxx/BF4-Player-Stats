from datetime import datetime, timezone
from types import SimpleNamespace
import unittest
from bf4ps.battlelog_profile import parse_profile_html
from bf4ps.profile_persistence import persist_profile_success

class AccountIDTests(unittest.TestCase):
    def test_collection(self):
        for raw, expected in [
            ("2955059549758475334", 2955059549758475334),
            ("9223372036854775807", 9223372036854775807),
            ("9223372036854775808", None),
            ("18446744073709551615", None),
            ("invalid", None), ("0", None), ("", None),
        ]:
            with self.subTest(raw=raw):
                html = f'<section id="user" data-user-id="{raw}"><div class="presentation"></div></section>'
                if raw in ("9223372036854775808", "18446744073709551615"):
                    with self.assertLogs("bf4ps.battlelog_profile", level="WARNING") as logs:
                        obs = parse_profile_html("example", html, expected_persona_id=123, expected_platform="pc")
                    self.assertIn("BATTLELOG_ACCOUNT_ID_OVERFLOW account_id=" + raw, logs.output[0])
                else:
                    obs = parse_profile_html("example", html)
                self.assertEqual(obs.battlelog_user_id, expected)
                self.assertEqual(obs.access_state, "public_no_country")
                calls = []
                class Connection:
                    def execute(self, statement, params):
                        calls.append((str(statement), params))
                        return SimpleNamespace(one_or_none=lambda: (1,), scalar_one=lambda: 42, rowcount=1)
                job = SimpleNamespace(resource="profile", job_id=1, soldier_id=2,
                                      collector_uuid="collector", lease_token="lease",
                                      lane="background", attempt_count=1)
                result = persist_profile_success(Connection(), job=job, observation=obs,
                    observed_at=datetime.now(timezone.utc), persona_id=123, platform="pc",
                    collector_name="test", hostname="test", egress_key="test", duration_ms=1)
                self.assertEqual(result, 42)
                self.assertEqual(calls[1][1]["account_id"], expected)
                self.assertIn("COALESCE(EXCLUDED.battlelog_user_id, battlelog_profiles.battlelog_user_id)", calls[1][0])
                self.assertIn("DELETE FROM collection_jobs", calls[-1][0])

    def test_ambiguous(self):
        obs = parse_profile_html("example", '<section id="user" data-user-id="1"></section>'
            '<section id="user" data-user-id="2"><div class="presentation"></div></section>')
        self.assertIsNone(obs.battlelog_user_id)

if __name__ == "__main__":
    unittest.main()

