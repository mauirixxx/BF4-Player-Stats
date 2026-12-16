"""Check the catalog existence probe against a disposable local PostgreSQL."""
import ast
import os
import unittest
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

URL = os.getenv("BF4PS_RANK_TEST_DATABASE_URL")
SOURCE = Path(__file__).resolve().parents[1] / "api" / "leaderboard_api.py"


@unittest.skipUnless(URL, "requires disposable scratch database")
class WeaponCatalogPositive(unittest.TestCase):
    def test_existence_probe_matches_distinct_positive_ids(self):
        url = make_url(URL)
        self.assertEqual((url.host, url.port, url.database),
                         ("127.0.0.1", 55439, "bf4ps_ranking_scratch"))
        tree = ast.parse(SOURCE.read_text())
        query = next(node.value for node in ast.walk(tree)
                     if isinstance(node, ast.Constant)
                     and isinstance(node.value, str)
                     and "FROM unnest(CAST(:ids AS bigint[])) AS candidate(id)" in node.value)
        engine = create_engine(URL)
        try:
            with engine.begin() as conn:
                conn.execute(text("CREATE TEMP TABLE soldier_weapon_stats "
                                  "(weapon_id bigint NOT NULL, kills bigint NOT NULL)"))
                conn.execute(text("INSERT INTO soldier_weapon_stats VALUES "
                                  "(1,0),(1,3),(1,7),(2,0),(2,0),(4,1)"))
                params = {"ids": [1, 2, 3]}
                expected = set(conn.execute(text(
                    "SELECT DISTINCT weapon_id FROM soldier_weapon_stats "
                    "WHERE weapon_id = ANY(:ids) AND kills > 0 LIMIT 100"
                ), params).scalars())
                observed = set(conn.execute(text(query), params).scalars())
                self.assertEqual(observed, {1})
                self.assertEqual(observed, expected)
        finally:
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
