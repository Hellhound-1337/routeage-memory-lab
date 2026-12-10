import unittest
import statistics

import transfer_study as study
import visual_lab as visual
import workload_lab as lab
from test_visual_lab import reference


class TransferStudy(unittest.TestCase):
    def test_fixed_study_paired_independent_oracles_and_positive_negative(self):
        p=study.protocol()
        c=study.cases(p)
        self.assertEqual(len({seed for _,seed,_,_ in c}),16)
        self.assertEqual(len({lab.sha(lab.bytes_json(events)) for _,_,events,_ in c}),16)
        for _,_,events,_ in c:
            self.assertEqual(len(events),192*6)
            self.assertEqual(len({k for op,k in events if op=="read" and k>=30000}),192)
            self.assertFalse(any(op=="write" and k>=30000 for op,k in events))
        report=visual.benchmark({"mode":"transfer"})
        self.assertEqual(report["results_sha256"],"9cafbbee23bd1f1dbf8ff7177ddd9ab83aa51855060adfa1df9be7ef308a8231")
        d=report["results"]["frozen_transfer"]["diagnostics"]
        self.assertTrue(d["overall_passed"])
        self.assertEqual(len(report["results"]["runs"]),96)
        self.assertTrue(all(r["packed_bytes"]==386 for r in report["results"]["runs"]))
        self.assertIn("FAIL",report["results"]["locked_gate"])
        by={(name,seed):rows for name,seed,rows,_ in c}
        for r in report["results"]["runs"]:
            if r["arm"] not in ("fifo","scan_lru"):continue
            expected=reference(by[r["workload"],r["seed"]],64,r["arm"])
            self.assertEqual(expected,(r["known_reads"],r["exact_known"]))
        for pair in d["comparisons"]:
            xs=[v["delta_pp"] for v in pair["paired_by_seed"]]
            self.assertEqual(len(xs),8)
            lower,upper=pair["leave_one_out_mean_range_pp"]
            self.assertAlmostEqual(lower,(sum(xs)-max(xs))/7)
            self.assertAlmostEqual(upper,(sum(xs)-min(xs))/7)
            if pair["against"]=="scan_lru":self.assertLess(statistics.mean(xs),0)

    def test_frozen_protocol_refuses_custom_settings(self):
        with self.assertRaises(ValueError):visual.benchmark({"mode":"transfer","capacities":[64]})
