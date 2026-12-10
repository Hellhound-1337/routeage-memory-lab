"""Frozen synthetic task-memory transfer benchmark; never an agent or model run."""
import json
from pathlib import Path
import random
import statistics

import workload_lab as lab

HERE=Path(__file__).resolve().parent
PIN="3ec97ce9c5b1116c8c022103049ddd5502d1c0454447a41b9145bb8420219543"


def protocol():
    raw=(HERE/"transfer-protocol.json").read_bytes()
    if lab.sha(raw)!=PIN:raise ValueError("Frozen study protocol digest mismatch")
    return json.loads(raw)


def events(name,seed,p):
    change=p["phase_split_round"]
    agents,task_count=p["agents"],p["tasks"]
    half=task_count//2
    rng=random.Random(seed)
    last_task=0;last_scratch=1024;out=[]
    for turn in range(p["rounds"]):
        worker=rng.randrange(agents)
        base=half if turn>=change else 0
        task=base+rng.randrange(half); item=rng.randrange(12)
        previous=item if rng.random()<.25 else rng.randrange(12)
        scratch=1024+16*worker+rng.randrange(16)
        unknown=30000+turn
        if name=="handoff":
            current=16*task+item
            side=16*(base+rng.randrange(half))+previous
            out.extend([("write",current),("read",last_task),("read",side),("write",scratch),
                        ("read",scratch),("read",unknown)])
        elif name=="fanout":
            local=2048+256*worker+16*task
            sibling=2048+256*((worker+1)%agents)+16*task
            out.extend([("write",local+item),("read",sibling+item),("read",local+previous),("write",scratch),
                        ("read",last_scratch),("read",unknown)])
        else:raise ValueError("Unknown frozen task workflow")
        last_task=16*task+item
        last_scratch=scratch
    return tuple(out)


def cases(p):
    return [(x["name"],sd,events(x["name"],sd,p),{
        "kind":"frozen synthetic exact-key task-memory event stream", "protocol_sha256":PIN,
        "rounds":p["rounds"],"events":p["rounds"]*p["steps_per_round"],"agents":p["agents"],
        "warning":"Integer-token simulator only; no model, real task records or response quality."})
        for x in p["workloads"] for sd in x["seeds"]]


def diagnostics(results,p):
    caps=p["slot_capacity"]; candidates={}; rows=[]
    index={(r["workload"],r["seed"],r["arm"]):r for r in results["runs"]}
    comps={(c["workload"],c["against"]):c for c in results["comparisons"]}
    for w in p["workloads"]:
        regime=w["name"]; seeds=w["seeds"]; n=p["rounds"]*p["steps_per_round"]
        for arm in (p["primary_baseline"],*p["secondary_baselines"]):
            a=[];b=[];pairs=[]
            for s in seeds:
                route=index[regime,s,"routeage_2route"];reference=index[regime,s,arm]
                if route["event_stream_sha256"]!=reference["event_stream_sha256"] or route["packed_bytes"]!=6*caps+2 or reference["packed_bytes"]!=route["packed_bytes"] or route["known_reads"]!=reference["known_reads"]:
                    raise ValueError("Paired inputs, denominators or byte budgets unexpectedly differ")
                delta=100*(route["known_exact_rate"]-reference["known_exact_rate"])
                r_i=(route["read_slot_probes"]+route["write_slot_probes"])/n
                b_i=(reference["read_slot_probes"]+reference["write_slot_probes"])/n
                pairs.append(dict(seed=s,known_reads=route["known_reads"],net_correct=route["exact_known"]-reference["exact_known"],
                                  delta_pp=delta,route_inspections_per_event=r_i,baseline_inspections_per_event=b_i))
                a.append(r_i);b.append(b_i)
            mean_lo=comps[regime,arm]["bootstrap_95_pct_seed_interval_pp"][0]
            ds=[x["delta_pp"] for x in pairs]
            leave=[statistics.mean(ds[:i]+ds[i+1:]) for i in range(len(ds))]
            rows.append(dict(workload=regime,against=arm,paired_by_seed=pairs,
                            positive=sum(d>0 for d in ds),tie=sum(d==0 for d in ds),negative=sum(d<0 for d in ds),
                            leave_one_out_mean_range_pp=[min(leave),max(leave)],
                            routeage_median_inspections_per_event=statistics.median(a),
                            comparison_median_inspections_per_event=statistics.median(b)))
            if arm==p["primary_baseline"]:
                allw=[index[regime,s,"routeage_2route"] for s in seeds]
                peak=max(t["max_read_probes"] for t in allw)
                wrong=sum(t["wrong_known"]+t["false_unknown_answers"] for t in allw)
                checks={"lower_interval_floor":mean_lo>=p["gate"]["minimum_lower_bound_known_exact_delta_pp"],
                    "read_probe_ceiling":peak<=p["gate"]["max_routeage_read_probes"],
                    "wrong_or_unknown_ceiling":wrong<=p["gate"]["max_routeage_wrong_or_unknown_answers"],
                    "less_median_total_inspection":statistics.median(a)<statistics.median(b)}
                candidates[regime]=dict(checks=checks,passed=all(checks.values()),actual_read_probe_ceiling=peak,
                                        wrong_or_unknown=wrong,interval_lower_pp=mean_lo)
    return dict(overall_passed=all(x["passed"] for x in candidates.values()),by_workload=candidates,
                comparisons=rows,note="Leave-one-seed-out is sensitivity, not another interval. Paired synthetic seeds do not represent deployed agent-memory workloads.")


def run():
    p=protocol()
    report=lab.run(cases(p),[p["slot_capacity"]],timing=True)
    report["results"]["frozen_transfer"]=dict(protocol=p,protocol_sha256=PIN,diagnostics=diagnostics(report["results"],p))
    report["results_sha256"]=lab.sha(lab.bytes_json(report["results"]))
    return report
