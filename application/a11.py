"""A11 RouteAge: finite-memory synthetic key-value retrieval, not a language model."""
import argparse
from collections import Counter
import json,math,random,struct,sys
from pathlib import Path

EMPTY=65535
SLOT=struct.Struct("<HHH") # exact key, value, last touch
SEEDS=(1009,1013,1019,1021,1031,1033)
ARMS=('fifo','scan_lru','routeage_1route','routeage_no_read_refresh','routeage_2route')
BUDGETS=(16,64,256)
STEPS=2200

def mix(v):
    """MurmurHash3 fmix32, Austin Appleby (public domain; see README)."""
    v ^= v>>16;v=(v*0x85ebca6b)&0xffffffff
    v ^= v>>13;v=(v*0xc2b2ae35)&0xffffffff
    return v^(v>>16)

class Memory:
    def __init__(self,slots,arm):
        assert slots>=8 and slots&(slots-1)==0 and arm in ARMS
        self.slots=slots;self.arm=arm
        self.data=bytearray(SLOT.pack(EMPTY,0,0)*slots+struct.pack("<H",0))
        self.probes=Counter()
    def routes(self,k):
        if self.arm in ('fifo','scan_lru'):return range(self.slots)
        n=self.slots//4; first=mix(k)&(n-1)
        if self.arm=='routeage_1route':return tuple(range(first*4,first*4+4))
        second=(first+1+mix(k^0x9e3779b9)%(n-1))&(n-1)
        return tuple(range(first*4,first*4+4))+tuple(range(second*4,second*4+4))
    def get_slot(self,i):
        return SLOT.unpack_from(self.data,i*SLOT.size)
    def put_slot(self,i,k,value,stamp):
        SLOT.pack_into(self.data,i*SLOT.size,k,value,stamp)
    def write(self,k,value,ts):
        if not 0<=k<EMPTY or not 0<=value<=65535 or not 0<ts<=65535:raise ValueError('outside packed bounds')
        if self.arm=='fifo':
            idx=struct.unpack_from("<H",self.data,self.slots*SLOT.size)[0]
            self.put_slot(idx,k,value,ts)
            struct.pack_into("<H",self.data,self.slots*SLOT.size,(idx+1)%self.slots)
            return
        empty=None;oldest=None
        for idx in self.routes(k):
            self.probes["write"]+=1
            a,_,stamp=self.get_slot(idx)
            if a==k:
                self.put_slot(idx,k,value,ts);return
            if a==EMPTY and empty is None:empty=idx
            if oldest is None or (stamp,idx)<oldest:oldest=(stamp,idx)
        self.put_slot(empty if empty is not None else oldest[1],k,value,ts)
    def read(self,k,ts):
        if not 0<=k<EMPTY or not 0<ts<=65535:raise ValueError('outside packed bounds')
        # FIFO finds newest matching observation by scanning circularly backward.
        if self.arm=='fifo':
            nxt=struct.unpack_from("<H",self.data,self.slots*SLOT.size)[0]
            inds=((nxt-1-i)%self.slots for i in range(self.slots))
        else:inds=self.routes(k)
        for idx in inds:
            self.probes["read"]+=1
            a,v,_=self.get_slot(idx)
            if a==k:
                if self.arm not in ('fifo','routeage_no_read_refresh'):
                    self.put_slot(idx,k,v,ts)
                return v
        return None

def stream(seed,regime):
    rng=random.Random(seed); seen=set(); current=range(32)
    keys_all=range(1024)
    for ts in range(1,STEPS+1):
        if regime=='shift' and ts>STEPS//2:current=range(512,544)
        if ts<=128 or rng.random()<.57:
            key=rng.choice(current) if regime!='uniform' and rng.random()<.78 else rng.choice(keys_all)
            value=rng.randrange(65536);seen.add(key)
            yield ('write',ts,key,value)
        else:
            if rng.random()<.15:key=rng.randrange(2000,4000)
            elif regime!='uniform' and rng.random()<.77:key=rng.choice(current)
            else:key=rng.choice(sorted(seen))
            yield ('read',ts,key,None)

def evaluate(events,slots,arm):
    m=Memory(slots,arm);truth={}; counts=Counter()
    for op,t,key,value in events:
        if op=='write':
            m.write(key,value,t);truth[key]=value;counts['writes']+=1;continue
        counts['reads']+=1
        expected=truth.get(key);actual=m.read(key,t)
        if expected is None:
            counts['unknown_reads']+=1
            counts['false_unknown_answers']+=actual is not None
        else:
            counts['known_reads']+=1
            counts['exact_hits']+=actual==expected
            counts['wrong_known_answers']+=actual is not None and actual!=expected
            counts['known_abstentions']+=actual is None
            if t>STEPS//2:
                counts['after_midpoint_known']+=1
                counts['after_midpoint_exact']+=actual==expected
    for key in ('read','write'):counts[key+'_probes']=m.probes[key]
    counts['packed_state_bytes']=len(m.data)
    return dict(counts)

def experiment():
    seeds={}
    for regime in ('reuse','shift','uniform'):
        for seed in SEEDS:seeds[regime,seed]=list(stream(seed,regime))
    runs=[]
    for (regime,seed),events in seeds.items():
        for slots in BUDGETS:
            for arm in ARMS:
                runs.append(dict(regime=regime,seed=seed,slots=slots,arm=arm,**evaluate(events,slots,arm)))
    summary=[]
    for regime in ('reuse','shift','uniform'):
        for slots in BUDGETS:
            for arm in ARMS:
                group=[r for r in runs if (r['regime'],r['slots'],r['arm'])==(regime,slots,arm)]
                c=Counter()
                for r in group:c.update({k:v for k,v in r.items() if isinstance(v,int) and k not in ('slots','seed','packed_state_bytes')})
                summary.append(dict(regime=regime,slots=slots,arm=arm,packed_state_bytes=slots*6+2,
                    **dict(c),known_hit_rate=c['exact_hits']/c['known_reads'],
                    post_midpoint_hit_rate=c['after_midpoint_exact']/c['after_midpoint_known'],
                    mean_read_probes=c['read_probes']/c['reads'],mean_write_probes=c['write_probes']/c['writes']))
    by={(x['regime'],x['slots'],x['arm']):x for x in summary}
    delta=by['shift',64,'routeage_2route']['known_hit_rate']-by['shift',64,'fifo']['known_hit_rate']
    lru_delta=by['shift',64,'routeage_2route']['known_hit_rate']-by['shift',64,'scan_lru']['known_hit_rate']
    return dict(scope="Original educational finite-state cache variant experiment on synthetic versioned key/value streams. Not a model or benchmark on text.",
                hypothesis={"statement":"At 64 slots on shifting-hot-set streams, 2-route RouteAge exceeds FIFO by at least 10 percentage points on known reads, using at most 8 slot probes per read or write.",
                            "hit_gain_vs_fifo":delta,"known_hit_delta_vs_scan_lru":lru_delta,
                            "passes_hit_hypothesis":delta>=.10},
                learned_parameter_count=0,source_steps_per_seed=STEPS,
                packed_state_formula="6*S + 2 bytes. Python object overhead, loop state and generator are excluded.",
                row_probe_model="One inspected packed slot read is one probe. Hit refresh/record writes and hash/metadata reads are additional operations, not counted as probes.",
                summary=summary,runs=runs)

def main():
    if sys.argv[1:2]==['visual']:
        from visual_lab import main as visual_main
        return visual_main(sys.argv[2:])
    if sys.argv[1:2]==['financial2-normalized-frame']:
        from financial2_normalized_frame import main as authorized_frame_main
        return authorized_frame_main(sys.argv[2:])
    if sys.argv[1:2]==['financial2-frame']:
        from financial2_whole_frame import main as frame_main
        return frame_main(sys.argv[2:])
    if sys.argv[1:2]==['warm-forward']:
        from archive_warm_forward import main as warm_main
        return warm_main(sys.argv[2:])
    if sys.argv[1:2]==['kernel-timing']:
        from archive_kernel_timing import main as timing_main
        return timing_main(sys.argv[2:])
    if sys.argv[1:2]==['holdout-reweight']:
        from archive_reweight import main as reweight_main
        return reweight_main(sys.argv[2:])
    if sys.argv[1:2]==['holdout']:
        from archive_block_holdout import main as holdout_main
        return holdout_main(sys.argv[2:])
    if sys.argv[1:2]==['workload']:
        from workload_lab import main as workload_main
        return workload_main(sys.argv[2:])
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    data=experiment()
    with a.output.open('x',encoding='utf-8') as f:json.dump(data,f,indent=2,allow_nan=False);f.write('\n')
if __name__=='__main__':main()
