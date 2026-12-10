from collections import OrderedDict,deque
from hashlib import sha256
import bz2,json,os
from pathlib import Path
import unittest
import archive_warm_forward as wf
import archive_kernel_timing as kernel
import workload_lab as lab

def original_key_oracle(rows,warm,cap,fifo):
    truth={};ring=deque(maxlen=cap);lru=OrderedDict();known=correct=0
    for i,(key,write) in enumerate(rows,1):
        if write:
            keep=truth[key]=i
        else:
            v=truth.get(key)
            prior=next((n for k,n in reversed(ring) if k==key),None) if fifo else lru.get(key)
            if not fifo and key in lru:lru.move_to_end(key)
            if i>warm:known+=v is not None;correct+=v is not None and v==prior
            if v is not None and v==prior:continue
            keep=truth.setdefault(key,i)
        if fifo:ring.append((key,keep))
        else:
            lru[key]=keep;lru.move_to_end(key)
            if len(lru)>cap:lru.popitem(last=False)
    return known,correct

class WarmForward(unittest.TestCase):
    def test_warm_state_carries_exactly_and_no_future_truth(self):
        events=(('access',7),('write',9),('access',7),('access',11),('access',9),('access',11))
        prepared=kernel.plan(events)
        for arm in lab.ARMS:
            c,eq,t=wf.replay(prepared,warm_len=2,slots=64,arm=arm,stride=1)
            self.assertEqual((c['known'],c['exact']),(3,3))
            self.assertEqual(c['miss_admit_write'],1)
            self.assertEqual(eq,[(True,True),(False,False),(True,True),(True,True)])
            self.assertEqual(t['held_events'],4)
        self.assertEqual(wf.cold_support(events[2:]),1)

    def test_scope_and_wrong_archive_pin(self):
        windows=wf.spans(wf.protocol())
        self.assertEqual(len(windows),8)
        self.assertEqual(windows[0],(202898,211090,213137))
        self.assertTrue(all(leader[2]<follower[0] for leader,follower in zip(windows,windows[1:])))
        with self.assertRaises(ValueError):next(wf.groups(Path(__file__),wf.protocol()))

    @unittest.skipUnless(os.environ.get('A11_TEST_SPC') and os.environ.get('A11_WARM_ACTUAL'),'exact approved source and own existing aggregate required')
    def test_actual_exact_independent_warm_original_key_oracle(self):
        archive=Path(os.environ['A11_TEST_SPC'])
        payload=json.loads(Path(os.environ['A11_WARM_ACTUAL']).read_bytes())['result']
        p=wf.protocol();spans=wf.spans(p)
        picked=[[] for _ in spans]; idx=0
        with bz2.open(archive,'rb') as inp:
            for n,line in enumerate(inp,1):
                if idx>=len(spans):break
                low,start,end=spans[idx]
                if low<=n<=end:picked[idx].append(line)
                if n==end:idx+=1
        actual={(z['group'],z['arm']):(z['known'],z['exact']) for z in payload['policy_results']}
        for i,data in enumerate(picked):
            warm,held=data[:8192],data[8192:]
            self.assertEqual(len(held),2048)
            row=payload['groups'][i]
            self.assertEqual(sha256(b''.join(warm)).hexdigest(),row['warm_raw_sha256'])
            self.assertEqual(sha256(b''.join(held)).hexdigest(),row['held_raw_sha256'])
            records=[x.decode('ascii').split(',') for x in data]
            tokens=[((int(x[0]),int(x[1])),x[3].strip().upper()=='W') for x in records]
            for a in ('fifo','scan_lru'):
                self.assertEqual(original_key_oracle(tokens,8192,64,a=='fifo'),actual[i,a])
        self.assertIsNone(payload['population_interval'])
