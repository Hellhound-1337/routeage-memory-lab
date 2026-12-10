"""Independent simulation checks for exact read totals; not shared cache methods."""
from collections import OrderedDict, deque
import base64
import bz2
import itertools
import os
from pathlib import Path
import json
import unittest

import visual_lab as v
import workload_lab as w

PARAM=dict(mode="generated",capacities=[16,64],regimes=["uniform","phase"],seeds=[11003,11017,11027,11047],events=1600,keys=128)


def reference(events,slots,policy):
    truth={}
    q=deque(maxlen=slots)
    recent=OrderedDict()
    known=exact=0
    for stamp,(op,k) in enumerate(events,1):
        if op!="write":
            answer=(next((val for key,val in reversed(q) if k==key),None) if policy=="fifo" else recent.get(k))
            expected=truth.get(k)
            if expected is not None:
                known+=1
                exact+=answer==expected
            if policy=="scan_lru" and answer is not None:recent.move_to_end(k)
            if op!="access" or answer is not None:continue
        newest=truth.setdefault(k,stamp) if op=="access" else stamp
        truth[k]=newest
        if policy=="fifo":q.append((k,newest))
        else:
            recent[k]=newest
            recent.move_to_end(k)
            if len(recent)>slots:recent.popitem(last=False)
    return known,exact


class VisualLab(unittest.TestCase):
    def test_default_browser_grid_independently_recomputed(self):
        result=v.benchmark(PARAM)
        self.assertEqual(result["results_sha256"],"6bc400bad649fb96126d70ae946026921be5a826e556159a645e622e5584356c")
        self.assertEqual(result["results_sha256"],w.sha(w.bytes_json(result["results"])))
        self.assertEqual(len(result["results"]["runs"]),96)
        for r in result["results"]["runs"]:
            if r["arm"] not in ("fifo","scan_lru"):continue
            outcome=reference(w.generated(r["workload"],r["seed"],1600,128),r["slots"],r["arm"])
            self.assertEqual(outcome,(r["known_reads"],r["exact_known"]))
        self.assertEqual(len(result["timing_summary"]),24)

    def test_same_result_digest_ignores_random_runtime(self):
        result=v.benchmark(dict(PARAM,events=128,keys=16,capacities=[8]))
        other=v.benchmark(dict(PARAM,events=128,keys=16,capacities=[8]))
        self.assertEqual(result["results_sha256"],other["results_sha256"])

    def test_invalid_budgets_trace_and_input_privacy(self):
        for opts in (dict(seeds=[7,8,8]),dict(capacities=[True]),dict(events=8192,capacities=[256]),dict(events=float("nan"))):
            with self.assertRaises(ValueError):v.benchmark(dict(PARAM,**opts))
        text=b"operation,key\naccess,opaqueCanary\naccess,opaqueCanary\n"
        result=v.benchmark(dict(mode="csv",capacities=[16],file=base64.b64encode(text).decode()))
        self.assertNotIn("opaqueCanary",json.dumps(result))
        self.assertIsNone(result["results"]["comparisons"][0]["bootstrap_95_pct_seed_interval_pp"])
        with self.assertRaises(ValueError):v.benchmark(dict(mode="spc",capacities=[64]))

    @unittest.skipUnless(os.environ.get("A11_TEST_SPC"),"Requires optional licensed trace bytes outside Git")
    def test_source_row_oracle_second_cold_window(self):
        path=Path(os.environ["A11_TEST_SPC"])
        result=v.benchmark(dict(mode="spc",capacities=[64]),v.fixed_trace(path))
        self.assertEqual(result["results_sha256"],"f4748e20a32b2452f9ed1a0a6aeea21e5f96e5d999f5e47a23432b69c2f046cf")
        with bz2.open(path,"rt",encoding="ascii") as f:
            raw=[line.split(",") for line in itertools.islice(f,8192)]
        self.assertEqual(len(raw),8192)
        for i in range(2):
            prior_rows=raw[i*4096:(i+1)*4096]
            events=[("access" if op.strip().upper()=="R" else "write",(int(unit),int(addr)))
                    for unit,addr,_,op,*extra in prior_rows]
            run=[r for r in result["results"]["runs"] if r["workload"]==f"spc-window-{i+1}"]
            for r in run:
                if r["arm"] not in {"fifo","scan_lru"}:continue
                self.assertEqual(reference(events,64,r["arm"]),(r["known_reads"],r["exact_known"]))
            self.assertEqual(len({k for _,k in events}),4095+i)


class WorkCostDisplay(unittest.TestCase):
    def test_equal_hits_do_not_hide_write_work_on_tiny_rehearsal(self):
        import base64
        import visual_lab
        import workload_lab
        raw=b'operation,key\nwrite,k0\nwrite,k1\nwrite,k2\nwrite,k3\nwrite,k4\nwrite,k5\nread,k0\n'
        report=visual_lab.benchmark({'mode':'csv','capacities':[16],
                                     'file':base64.b64encode(raw).decode()})
        data=report['operational_work']
        rows={r['arm']:r for r in data['rows']}
        self.assertEqual((rows['fifo']['source_events'],rows['routeage_2route']['source_events']),(7,7))
        self.assertEqual((rows['fifo']['read_slot_probes'],rows['routeage_2route']['read_slot_probes']),(6,1))
        self.assertEqual((rows['fifo']['total_slot_probes'],rows['routeage_2route']['total_slot_probes']),(6,49))
        self.assertEqual(report['operational_work_sha256'],workload_lab.sha(workload_lab.bytes_json(data)))
        self.assertEqual(report['results_sha256'],workload_lab.sha(workload_lab.bytes_json(report['results'])))

    def test_miss_admission_is_work_not_a_second_source_event(self):
        import visual_lab
        import workload_lab
        report=workload_lab.run([('fictional',None,(('access',0),('access',0)),{})],[16])
        rows=visual_lab.operational_work(report['results']['runs'])
        route=next(x for x in rows if x['arm']=='routeage_2route')
        self.assertEqual(route['source_events'],2)
        self.assertEqual(route['read_slot_probes'],9)
        self.assertEqual(route['write_slot_probes'],8)
        self.assertEqual(route['total_slot_probes'],17)
