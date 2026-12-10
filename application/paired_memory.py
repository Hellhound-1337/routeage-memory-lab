"""Deterministic paired fictional key streams over the existing packed cache kernels."""
import argparse
from collections import Counter
from fractions import Fraction
import hashlib
import json
import random
from statistics import median
import time

from a11 import Memory

ARMS=("routeage_2route","routeage_no_read_refresh","fifo","scan_lru")
CAPS=(16,32,64,128)
SCOPE="Exact fictional key-value retention, not learned AI or text memory. No prediction, training, I/O or corpus."


def canonical(obj):
    return json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False).encode()


def stream(seed,rounds,hot,overlap):
    rng=random.Random(seed)
    shared=list(range(overlap))
    pools=[shared+list(range(100,100+hot-overlap)),shared+list(range(300,300+hot-overlap))]
    rows=[]
    for index in range(rounds):
        phase=int(index>=rounds//2)
        pool=pools[phase]
        a,b=rng.sample(pool,2)
        rows.append(("write",a,len(rows)+1,phase,"hot-write"))
        rows.append(("read",a,None,phase,"new-read"))
        rows.append(("read",a,None,phase,"repeated-read"))
        rows.append(("write",b,len(rows)+1,phase,"hot-write"))
        rows.append(("read",rng.choice(pool),None,phase,"hot-read"))
        rows.append(("read",rng.choice(shared or pool),None,phase,"overlap-read" if shared else "hot-read"))
        rows.append(("read",rng.choice(pools[0] if phase else pool),None,phase,"prior-pool-read" if phase else "hot-read"))
        rows.append(("read",60000+index,None,phase,"never-written-read"))
    return rows


def truth(rows):
    values={}
    answers=[]
    for op,k,v,_,_ in rows:
        if op=="write":values[k]=v
        answers.append(values.get(k) if op=="read" else None)
    return answers


def run(rows,answers,slots,arm):
    m=Memory(slots,arm)
    counts=Counter()
    after=Counter()
    probe_hist=Counter()
    for at,((op,k,v,phase,tag),expected) in enumerate(zip(rows,answers,strict=True),1):
        if op=="write":
            m.write(k,v,at)
            counts["writes"]+=1
            continue
        last=m.probes["read"]
        actual=m.read(k,at)
        probes=m.probes["read"]-last
        probe_hist[probes]+=1
        counts["reads"]+=1
        if expected is None:
            counts["unwritten_reads"]+=1
            counts["false_accept"]+=actual is not None
        else:
            counts["known_reads"]+=1
            counts["exact_hits"]+=actual==expected
            counts["known_miss"]+=actual is None
            counts["wrong_value"]+=actual is not None and actual!=expected
        if phase and tag in ("overlap-read","prior-pool-read") and expected is not None:
            after[tag+"_known"]+=1
            after[tag+"_exact"]+=actual==expected
    if counts["reads"]!=counts["known_reads"]+counts["unwritten_reads"] or counts["known_reads"]!=counts["exact_hits"]+counts["known_miss"]+counts["wrong_value"]:
        raise ValueError("independent oracle denominators do not reconcile")
    return {"arm":arm,"counts":dict(counts),"after_shift":dict(after),"read_probes":m.probes["read"],
            "write_search_probes":m.probes["write"],"max_read_probes":max(probe_hist),
            "mean_read_probes_exact":str(Fraction(m.probes["read"],counts["reads"])),
            "known_hit_fraction_exact":str(Fraction(counts["exact_hits"],counts["known_reads"])),
            "packed_bytes":len(m.data)}


def experiment(seeds,rounds,hot,overlap,capacity,repeats):
    packed=[]
    timings=[]
    for seed in seeds:
        rows=stream(seed,rounds,hot,overlap)
        answers=truth(rows)
        counts=Counter(row[4] for row in rows)
        family={"seed":seed,"stream_sha256":hashlib.sha256(canonical(rows)).hexdigest(),
                "operations":len(rows),"operation_types":dict(counts),"capacities":[]}
        for slots in capacity:
            arms=[]
            for arm in ARMS:
                ms=[]
                record=None
                for i in range(max(1,repeats)):
                    before=time.perf_counter_ns()
                    result=run(rows,answers,slots,arm)
                    elapsed=(time.perf_counter_ns()-before)/1e6
                    if record is not None and record!=result:
                        raise ValueError("deterministic results did not repeat")
                    record=result
                    if repeats:ms.append(round(elapsed,3))
                arms.append(record)
                if repeats:timings.append({"seed":seed,"slots":slots,"arm":arm,"wall_ms":ms,"median_ms":median(ms)})
            signatures={(a["counts"]["known_reads"],a["counts"]["unwritten_reads"],a["counts"]["reads"]) for a in arms}
            if len(signatures)!=1 or any(a["packed_bytes"]!=slots*6+2 for a in arms):
                raise ValueError("paired memory or denominator mismatch")
            base=Fraction(arms[0]["known_hit_fraction_exact"])
            paired={a["arm"]:str(100*(base-Fraction(a["known_hit_fraction_exact"]))) for a in arms[1:]}
            family["capacities"].append({"slots":slots,"arms":arms,"paired_routeage_minus_other_hit_pp_exact":paired})
        packed.append(family)
    payload={"schema":"a11-paired-fictional-memory-v1","scope":SCOPE,
             "settings":{"seeds":seeds,"rounds":rounds,"hot_keys":hot,"overlap_keys":overlap,"capacities":capacity},
             "ablated_control":"routeage_no_read_refresh keeps both routes and two-route write/eviction age, but disables touch-on-hit.",
             "limits":"Baseline read probes include slot checks; FIFO zero write-search probes excludes the actual write, just as other arms exclude writes themselves. Packed cache bytes omit interpreter, generated workload, truth oracle and report. Counts are not hardware actions, neither a model benchmark nor a new holdout.",
             "paired_streams":packed}
    answer={**payload,"deterministic_payload_sha256":hashlib.sha256(canonical(payload)).hexdigest()}
    if repeats:
        answer["timing"]={"scope":"In-process per-arm Python execution with identical already prepared events and truth; includes counters, excludes generator/JSON. No speedup, hardware memory or production claim.","repeats":repeats,"runs":timings}
    return answer


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed",type=int,action="append")
    p.add_argument("--rounds",type=int,default=96)
    p.add_argument("--hot-keys",type=int,default=48)
    p.add_argument("--overlap",type=int,default=16)
    p.add_argument("--capacity",type=int,choices=CAPS,action="append")
    p.add_argument("--timing-repeats",type=int,choices=(0,1,2,3,4,5),default=0)
    a=p.parse_args()
    seeds=a.seed or [514,903,1701]
    capacity=a.capacity or [16,32,64]
    if not 1<=len(seeds)<=4 or len(set(seeds))!=len(seeds) or not all(0<=x<=2**31-1 for x in seeds):
        p.error("Choose one to four distinct bounded nonnegative seed integers.")
    if not 16<=a.rounds<=200 or not 4<=a.hot_keys<=96 or not 0<=a.overlap<a.hot_keys:
        p.error("Choose 16–200 rounds, 4–96 hot keys, and overlap from zero to fewer than hot keys.")
    if len(set(capacity))!=len(capacity):
        p.error("Choose distinct capacities.")
    print(json.dumps(experiment(seeds,a.rounds,a.hot_keys,a.overlap,capacity,a.timing_repeats),indent=2,allow_nan=False))


if __name__=="__main__":
    main()
