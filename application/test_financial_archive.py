import bz2
from collections import OrderedDict, deque
from hashlib import sha256
import os
from pathlib import Path
import unittest
import financial_archive as f
import visual_lab as v

def oracle(rows,slots,arm):
    truth={};ring=deque(maxlen=slots);recent=OrderedDict();answer=known=0
    for i,(event,key) in enumerate(rows,1):
        if event=='write':
            truth[key]=i;version=i
        else:
            expected=truth.get(key)
            known+=expected is not None
            if arm=='fifo':
                observed=next((v for k,v in reversed(ring) if k==key),None)
            else:
                observed=recent.get(key)
                if key in recent:recent.move_to_end(key)
            if expected is not None and expected==observed:
                answer+=1;continue
            version=truth.setdefault(key,i)
        if arm=='fifo':ring.append((key,version))
        else:
            recent[key]=version;recent.move_to_end(key)
            if len(recent)>slots:recent.popitem(last=False)
    return known,answer

class FinancialArchive(unittest.TestCase):
    def test_protocol_bounded_and_requires_exact_byte_source(self):
        self.assertEqual(f.protocol()['windows'],[[1,2048],[8193,10240],[16385,18432]])
        p=Path(__file__).with_name('financial2-range-protocol.json')
        with self.assertRaises(ValueError):f.windows(p)
        with self.assertRaises(ValueError):v.benchmark(dict(mode='spc-financial2',capacities=[64]),financial=[object()])

    @unittest.skipUnless(os.environ.get('A11_TEST_FINANCIAL'),'the private pinned partial file is not included')
    def test_independent_projection_and_two_policy_oracles(self):
        p=Path(os.environ['A11_TEST_FINANCIAL'])
        raw=p.read_bytes()
        parsed=bz2.BZ2Decompressor().decompress(raw).split(b'\n')[:-1]
        doc=f.windows(p)
        work=v.benchmark({'mode':'spc-financial2','capacities':[16,64,128]},financial=doc)
        self.assertEqual(len(work['results']['runs']),54)
        actual={(r['workload'],r['slots'],r['arm']):(r['known_reads'],r['exact_known']) for r in work['results']['runs']}
        for item,(first,last) in zip(doc,((1,2048),(8193,10240),(16385,18432))):
            records=parsed[first-1:last]
            # Source-level tuple keys independent of implementation's ordinal mapping.
            inputs=[line.decode().split(',') for line in records]
            rows=[('access' if inp[3].strip().upper()=='R' else 'write',(int(inp[0]),int(inp[1]))) for inp in inputs]
            self.assertEqual(sha256(b'\n'.join(records)+b'\n').hexdigest(),item[-1]['window_raw_sha256'])
            for slots in (16,64,128):
                for arm in ('fifo','scan_lru'):
                    self.assertEqual(actual[(item[0],slots,arm)],oracle(rows,slots,arm))
        self.assertEqual([actual[(name,64,'routeage_2route')] for name,_,_,_ in doc],[(345,106),(693,269),(731,235)])
        self.assertTrue(all(a['bootstrap_95_pct_seed_interval_pp'] is None for a in work['results']['comparisons']))
