import bz2
from collections import OrderedDict,deque
from fractions import Fraction
from hashlib import sha256
from itertools import islice
import os
from pathlib import Path
import unittest
import archive_block_holdout as h

RANGES=[[10241,11264],[20481,21504],[40961,41984],[81921,82944],[102401,103424],[122881,123904]]

def independent(rows,capacity,use_fifo):
    true={};replayed=deque(maxlen=capacity);recent=OrderedDict();hits=known=0
    for t,(addr,write) in enumerate(rows,1):
        if write:
            v=true[addr]=t
        else:
            v=true.get(addr);known+=v is not None
            x=next((x for (k,x) in reversed(replayed) if k==addr),None) if use_fifo else recent.get(addr)
            if not use_fifo and addr in recent:recent.move_to_end(addr)
            if v is not None and x==v:
                hits+=1;continue
            v=true.setdefault(addr,t)
        if use_fifo:replayed.append((addr,v))
        else:
            recent[addr]=v;recent.move_to_end(addr)
            if len(recent)>capacity:recent.popitem(last=False)
    return known,hits

class Holdout(unittest.TestCase):
    def test_protocol_and_pair_algebra(self):
        self.assertEqual(h.protocol()['ranges_for_each_source'],RANGES)
        self.assertEqual(h.exact_pair([(False,False),(True,True),(True,False),(True,True),(True,False)],
                                     [(False,False),(True,True),(True,True),(True,False),(True,False)]),
                         dict(known=4,both_success=1,route_only=1,baseline_only=1,both_fail=1))
        with self.assertRaises(ValueError):h.exact_pair([(False,False)],[(True,False)])
        with self.assertRaises(ValueError):next(h.load('financial2',Path(__file__),RANGES))

    def test_exact_finite_weighted_and_leave_one_out(self):
        small=h.summarize([dict(known=4,route_only=2,baseline_only=0),
            dict(known=100,route_only=0,baseline_only=0),
            dict(known=1,route_only=0,baseline_only=1),
            dict(known=0,route_only=0,baseline_only=0)])
        self.assertEqual(small['weighted_pp'],'20/21')
        self.assertEqual(small['equal_block_pp'],'-50/3')
        self.assertEqual(small['finite_block_range_pp'],['-100','50'])
        self.assertEqual(small['leave_one_supported_block_out_weighted_range_pp'],['-100/101','20'])
        self.assertIsNone(h.summarize([dict(known=0)])['weighted_pp'])

    @unittest.skipUnless(os.environ.get('A11_TEST_SPC') and os.environ.get('A11_TEST_FINANCIAL'),'real private pinned storage sources not packaged')
    def test_true_input_and_independent_oracles(self):
        first,second=map(Path,(os.environ['A11_TEST_SPC'],os.environ['A11_TEST_FINANCIAL']))
        doc=h.analyze(first,second)
        result=doc['result']
        with bz2.open(first,'rb') as stream:web=list(islice(stream,RANGES[-1][1]))
        finance=[l+b'\n' for l in bz2.BZ2Decompressor().decompress(second.read_bytes()).split(b'\n')[:-1]]
        self.assertEqual(len(result['blocks']),12)
        self.assertEqual(len(result['per_block_matched']),180)
        self.assertEqual(len(doc['observed_timing']),216)
        self.assertIsNone(result['population_interval'])
        truth={}
        for i,block in enumerate(result['blocks']):
            data=web if i<6 else finance
            lo,hi=RANGES[i%6]; off=data[lo-1:hi]
            raw=[l.decode().split(',') for l in off]
            rows=[((int(r[0]),int(r[1])),r[3].strip().upper()=='W') for r in raw]
            self.assertEqual(sha256(b''.join(off)).hexdigest(),block['raw_selected_sha256'])
            for cap in (16,64,128):
                for arm in ('fifo','scan_lru'):
                    truth[i,cap,arm]=independent(rows,cap,arm=='fifo')
        count=0
        for cell in result['per_block_matched']:
            target=(cell['block'],cell['slots'],cell['arm'])
            if target in truth:
                self.assertEqual(truth[target],(cell['known'],cell['both_success']+cell['baseline_only']))
                count+=1
        self.assertEqual(count,72)
        for subset in result['summaries']:
            if subset['known_reads']==0:
                self.assertIsNone(subset['weighted_pp']);self.assertIsNone(subset['finite_block_range_pp'])
            else:
                rows=[cell for cell in result['per_block_matched'] if
                      (cell['source'],cell['slots'],cell['arm'])==(subset['source'],subset['slots'],subset['arm'])]
                self.assertEqual(Fraction(subset['weighted_pp']),100*Fraction(sum(row['route_only']-row['baseline_only'] for row in rows),sum(row['known'] for row in rows)))
