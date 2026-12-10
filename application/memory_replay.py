"""A11 offline exact-key memory replay with authored fictional evidence."""
from collections import Counter
from hashlib import sha256
import argparse,json
from pathlib import Path
import a11

FIXTURE=Path(__file__).resolve().parent/"fixtures"/"fictional-memory.json"
PIN="c2ca6176c62f7a72ce1377a73646084b3120bef23b1f594de8260580df5c831b"
ARMS=("routeage_2route","fifo","scan_lru")
S=16

def replay(data,arm):
    mem=a11.Memory(S,arm)
    records=data["records"]; keys=data["keys"]; history=[]; known=set(); stats=Counter()
    for t,(op,which) in enumerate(data["events"],1):
        row={"step":t,"operation":op}
        if op=="write":
            tag,_,_=records[which]
            # Diagnostic snapshot only on writes. These inspections are not counted as kernel probes.
            before=[mem.get_slot(i)[:2] for i in range(S)]
            mem.write(keys[tag],which,t)
            after=[mem.get_slot(i)[:2] for i in range(S)]
            row.update(key=tag,citation=records[which][1],
                displaced_slots=[{"slot":i,"prior_citation":records[old[1]][1],"new_citation":records[new[1]][1]}
                    for i,(old,new) in enumerate(zip(before,after)) if old[0]!=a11.EMPTY and old!=new],
                evicted_keys=[k for k in keys if keys[k] in {x[0] for x in before}-{x[0] for x in after}])
            known.add(tag)
        else:
            last=mem.probes["read"]
            v=mem.read(keys[which],t)
            row.update(key=which,probes=mem.probes["read"]-last,status="abstain",citation=None,quote=None,prior_write=which in known)
            if v is not None:
                if not (0<=v<len(records) and records[v][0]==which):
                    raise ValueError("Stored reference failed exact-key check")
                _,cid,quote=records[v]
                row.update(status="hit",citation=cid,quote=quote)
            stats["reads"]+=1
            stats["hits"]+=v is not None
            stats["abstained_known"]+=v is None and which in known
            stats["abstained_unwritten"]+=v is None and which not in known
        history.append(row)
    return {"arm":arm,"logical_kernel_bytes":len(mem.data),"counts":dict(stats),
            "kernel_read_probes":mem.probes["read"],"kernel_write_probes":mem.probes["write"],"chronology":history}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--arm",choices=(*ARMS,"all"),default="all")
    args=p.parse_args()
    with FIXTURE.open("rb") as f: raw=f.read(8193)
    if len(raw)>8192 or sha256(raw).hexdigest()!=PIN:p.exit(2,"Fictional fixture pin mismatch.\n")
    data=json.loads(raw)
    obj={"scope":"Authored fictional evidence, exact keys only; no model, answer generation or accuracy generalization.",
         "fixture_sha256":PIN,"capacity_slots":S,"case":data["case"],
         "limits":"The packed cache stores lookup references only. Authored quote storage and diagnostic scans are outside its payload/probe counts.",
         "runs":[replay(data,a) for a in ARMS if args.arm in (a,"all")]}
    print(json.dumps(obj,indent=2,allow_nan=False))

if __name__=="__main__":main()
