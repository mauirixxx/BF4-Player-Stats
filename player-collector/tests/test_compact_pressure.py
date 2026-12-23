import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from bf4ps import compact_pressure as p

class CompactPressureTests(unittest.TestCase):
    def check(self, **changes):
        kwargs = dict(dead=0, size_bytes=915*p.GIB, limit_bytes=932*p.GIB,
                      active=0, recent=0, track_counts='on')
        kwargs.update(changes)
        return p.evaluate(**kwargs)

    def test_normal_and_limits(self):
        self.assertTrue(self.check().allow)
        self.assertTrue(self.check(active=1, recent=119).allow)
        self.assertFalse(self.check(active=2).allow)
        self.assertFalse(self.check(recent=120).allow)
        self.assertEqual(self.check().max_parallel, 2)

    def test_throttle_and_pause(self):
        self.assertEqual(self.check(dead=p.SOFT_DEAD).state, 'throttled')
        self.assertFalse(self.check(dead=p.SOFT_DEAD, active=1).allow)
        self.assertFalse(self.check(dead=p.SOFT_DEAD, recent=30).allow)
        self.assertEqual(self.check(dead=p.HARD_DEAD).state, 'paused')
        self.assertFalse(self.check(dead=p.HARD_DEAD).allow)
        self.assertEqual(self.check(size_bytes=932*p.GIB).reason, 'physical_toast_ceiling')

    def test_fail_closed(self):
        self.assertFalse(self.check(dead=None).allow)
        self.assertFalse(self.check(track_counts='off').allow)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'limit.txt'
            with patch.object(p, 'LIMIT_FILE', path):
                self.assertFalse(p.check_pressure(None).allow)
                path.write_text('invalid')
                self.assertFalse(p.check_pressure(None).allow)

if __name__ == '__main__':
    unittest.main()
