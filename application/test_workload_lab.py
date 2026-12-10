from collections import OrderedDict, deque
import bz2
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import workload_lab as w

ROOT=Path(__file__).resolve().parent


class WorkloadTests(unittest.TestCase):
    def test_equal_packed_bytes_probe_bounds_and_chronology(self):
        stream=w.generated('phase',514,440,64)
        for cap in (8,16,64):
            outputs={arm:w.score(stream,cap,arm) for arm in w.ARMS}
            self.assertEqual({row['packed_bytes'] for row in outputs.values()},{6*cap+2})
            self.assertEqual(len({row['known_reads'] for row in outputs.values()}),1)
            self.assertTrue(all(not row['wrong_known'] and not row['false_unknown_answers'] for row in outputs.values()))
            self.assertLessEqual(outputs['routeage_2route']['max_read_probes'],8)
            self.assertLessEqual(outputs['routeage_2route']['max_write_probes'],8)
            self.assertEqual(outputs['fifo']['write_slot_probes'],0)

    def test_independently_reproduces_fifo_and_lru(self):
        stream=w.generated('zipf',111,340,32)
        for policy in ('fifo','scan_lru'):
            truth={}; queue=deque(maxlen=8); items=OrderedDict()
            hits=known=0
            for t,(op,k) in enumerate(stream,1):
                if op=='write':
                    truth[k]=t
                    if policy=='fifo':
                        queue.append((k,t))
                    else:
                        items[k]=t; items.move_to_end(k)
                        if len(items)>8:items.popitem(last=False)
                elif k in truth:
                    known+=1
                    if policy=='fifo':
                        got=next((v for key,v in reversed(queue) if key==k),None)
                    else:
                        got=items.get(k)
                        if got is not None:items.move_to_end(k)
                    hits+=got==truth[k]
            result=w.score(stream,8,policy)
            self.assertEqual((result['exact_known'],result['known_reads']),(hits,known))

    def test_access_replay_counts_compulsory_misses(self):
        trace=w.csv_trace(b'operation,key\naccess,a\naccess,b\naccess,a\nwrite,a\naccess,a\nread,c\n')
        for arm in w.ARMS:
            a=w.score(trace,8,arm)
            self.assertEqual((a['requests'],a['known_reads'],a['exact_known'],a['miss_admissions']),(5,2,2,2))
            self.assertEqual(a['source_writes'],1)

    def test_spc_parses_start_address_and_preserves_chronology(self):
        payload=b'1,200,512,R,1.000000\n0,200,4096,R,1.100000\n1,200,1024,W,1.200000\n'
        result,digest=w.spc_prefix(bz2.compress(payload),3)
        self.assertEqual(result,(('access',0),('access',1),('write',0)))
        self.assertEqual(digest,w.sha(payload))
        with self.assertRaises(ValueError):
            w.spc_prefix(bz2.compress(payload.replace(b'1.200000',b'0.000001')),3)

    def test_seed_and_timing_do_not_change_structural_hash(self):
        cs=[('uniform',s,w.generated('uniform',s,160,16),{'kind':'fixture'}) for s in (1,3,4)]
        a=w.run(cs,[8],False); b=w.run(cs,[8],True)
        self.assertEqual(a['results_sha256'],b['results_sha256'])
        self.assertEqual(len(b['observed_timing']),18)
        self.assertTrue(all(c['pairs']==3 and len(c['bootstrap_95_pct_seed_interval_pp'])==2 for c in a['results']['comparisons']))
        self.assertIn('+4.99 percentage points versus +10',w.render(a))

    def test_trace_privacy_validation_and_no_label_export(self):
        raw=b'operation,key\nwrite,uniqueprivatecanary\nread,uniqueprivatecanary\n'
        vals=w.csv_trace(raw)
        result=w.run([('operator-csv',None,vals,{'input_sha256':w.sha(raw)})],[8])
        self.assertNotIn('uniqueprivatecanary',json.dumps(result))
        self.assertIsNone(result['results']['comparisons'][0]['bootstrap_95_pct_seed_interval_pp'])
        with self.assertRaises(ValueError):
            w.csv_trace(raw.replace(b'uniqueprivatecanary',b'https://test.invalid'))

    def test_primary_entry_and_refuse_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/'r.json'
            command=[sys.executable,'-B','a11.py','workload','--regime','uniform','--seed','6','--events','128','--capacity','8','--output',str(f)]
            subprocess.run(command,cwd=ROOT,check=True)
            expected=f.read_bytes()
            self.assertEqual(len(json.loads(expected)['results']['runs']),6)
            self.assertEqual(subprocess.run(command,cwd=ROOT,capture_output=True).returncode,2)
            self.assertEqual(f.read_bytes(),expected)
