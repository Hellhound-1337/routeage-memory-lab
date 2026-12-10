"""Tiny mixed trace with a pencil-and-paper write-path accounting oracle."""
import base64
import unittest

import visual_lab
import workload_lab


class WriteDenominator(unittest.TestCase):
    def report(self, trace):
        raw = ('operation,key\n' + trace).encode()
        result = visual_lab.benchmark(dict(mode='csv', capacities=[16],
                                          file=base64.b64encode(raw).decode()))
        audit = result['operational_work']
        self.assertEqual(result['operational_work_sha256'], workload_lab.sha(workload_lab.bytes_json(audit)))
        return {r['arm']: r for r in audit['rows']}

    def test_only_source_writes_and_a_true_admission_count(self):
        # A write, a cold access B, a read hit A, an access hit B, a write C,
        # then an unknown plain read D. The 3 insertions cost 8 two-route
        # probes each, and zero FIFO probes; neither hit causes a write-path call.
        rows = self.report('write,a\naccess,b\nread,a\naccess,b\nwrite,c\nread,d\n')
        for arm, probes in [('fifo', 0), ('routeage_2route', 24)]:
            r = rows[arm]
            self.assertEqual((r['source_events'], r['source_writes'], r['miss_admissions'],
                              r['write_path_calls'], r['write_slot_probes']), (6, 2, 1, 3, probes))

    def test_read_only_unknowns_have_zero_denominator(self):
        rows = self.report('read,a\nread,b\n')
        for r in rows.values():
            self.assertEqual((r['source_events'], r['write_path_calls'], r['write_slot_probes']), (2, 0, 0))
