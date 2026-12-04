import unittest
from bf4ps.compact_rank_codec import encode_block
from build_compact_rank import same_content

class ContentTests(unittest.TestCase):
    def setUp(self):
        self.rows = [(1,1,20,'2.5','10','old'),(2,2,10,'1.5',None,'old')]
        self.payload = encode_block(self.rows)

    def test_timestamp_only(self):
        self.assertTrue(same_content(self.payload, encode_block([r[:5]+('new',) for r in self.rows])))

    def test_each_visible_field(self):
        for i, value in enumerate((3,3,21,'2.6','11')):
            with self.subTest(field=i):
                row = list(self.rows[0])
                row[i] = value
                self.assertFalse(same_content(self.payload, encode_block([row,self.rows[1]])))

    def test_order(self):
        self.assertFalse(same_content(self.payload, encode_block(self.rows[::-1])))

    def test_population(self):
        self.assertFalse(same_content(self.payload, encode_block(self.rows[:1])))

    def test_invalid_payload(self):
        self.assertFalse(same_content(b'invalid', self.payload))

if __name__ == '__main__':
    unittest.main()
