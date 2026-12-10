from pathlib import Path
import unittest
import archive_kernel_timing as k
import workload_lab as lab

class KernelTiming(unittest.TestCase):
    def test_plan_and_sampled_operations_match_canonical_scores(self):
        events=(('access',1),('access',1),('write',1),('read',1),('read',7),('access',7),('access',9))
        prepared=k.plan(events)
        for arm in lab.ARMS:
            ordinary=lab.score(events,16,arm)
            a,t,_=k.run(prepared,16,arm)
            b,_,hits=k.run(prepared,16,arm,sample_stride=1)
            self.assertGreater(t,0)
            self.assertEqual(k.narrow(a),k.narrow(b))
            for x,y in [('known','known_reads'),('exact','exact_known'),('reads','requests'),
                        ('wrong_known','wrong_known'),('wrong_unknown','false_unknown_answers'),
                        ('source_writes','source_writes'),('admission_writes','miss_admissions'),
                        ('read_slot_probes','read_slot_probes'),('write_slot_probes','write_slot_probes'),
                        ('packed_record_writes','packed_record_writes'),('packed_bytes','packed_bytes')]:
                self.assertEqual(a[x],ordinary[y])
            self.assertEqual([len(hits[c]) for c in k.CAT],[a['reads'],a['source_writes'],a['admission_writes']])

    def test_protocol_cold_and_unavailable_percentiles(self):
        p=k.preregistered()
        self.assertEqual(p['throughput_repeats_per_cell'],3)
        self.assertEqual(p['sampled_latency_repeats_per_cell'],3)
        self.assertIsNone(k.percentile([],0.95))
        self.assertEqual(k.percentile(list(range(1,101)),0.95),95)
        with self.assertRaises(ValueError):k.coverage('websearch1',Path(__file__))
