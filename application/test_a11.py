import unittest
import a11
class TestMemory(unittest.TestCase):
    def test_bounds_and_equal_state(self):
        for n in a11.BUDGETS:
            for arm in a11.ARMS:
                m=a11.Memory(n,arm)
                self.assertEqual(len(m.data),6*n+2)
    def test_known_overwrite_and_unknown(self):
        for arm in a11.ARMS:
            m=a11.Memory(16,arm)
            self.assertIsNone(m.read(1,1));m.write(1,65535,2)
            self.assertEqual(m.read(1,3),65535)
            m.write(1,42,4)
            self.assertEqual(m.read(1,5),42);self.assertIsNone(m.read(60,6))
    def test_route_cap_and_no_overlap(self):
        for n in a11.BUDGETS:
            m=a11.Memory(n,'routeage_2route')
            for k in range(1024):
                ids=m.routes(k)
                self.assertEqual(len(ids),8);self.assertEqual(len(set(ids)),8)
                self.assertTrue(all(0<=x<n for x in ids))
                old=m.probes['write'];m.write(k,k,k+1);self.assertLessEqual(m.probes['write']-old,8)
                old=m.probes['read'];self.assertEqual(m.read(k,k+1),k);self.assertLessEqual(m.probes['read']-old,8)
    def test_fifo_and_keyed_eviction_differ(self):
        f=a11.Memory(8,'fifo');l=a11.Memory(8,'scan_lru')
        for k in range(8):
            f.write(k,k,k+1);l.write(k,k,k+1)
        self.assertEqual(f.read(0,9),0);self.assertEqual(l.read(0,9),0)
        f.write(8,8,10);l.write(8,8,10)
        self.assertIsNone(f.read(0,11));self.assertEqual(l.read(0,11),0)
    def test_no_fabricated_or_stale_on_sample(self):
        s=list(a11.stream(1717,'shift'))
        for arm in a11.ARMS:
            d=a11.evaluate(s,16,arm)
            self.assertEqual(d['wrong_known_answers'],0)
            self.assertEqual(d['false_unknown_answers'],0)
            self.assertEqual(d['known_reads'],d['exact_hits']+d['known_abstentions'])
    def test_packed_input_guard(self):
        m=a11.Memory(16,'routeage_2route')
        for invalid in ((65535,0,1),(0,65536,1),(0,0,65536),(0,0,0)):
            with self.assertRaises(ValueError):m.write(*invalid)
if __name__=='__main__':unittest.main()
