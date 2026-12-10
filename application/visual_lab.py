"""Local visual RouteAge benchmark, with bounded generated or opaque-file cases."""
import argparse
import base64
import binascii
import csv
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import socket
import statistics

import workload_lab as lab
import transfer_study
import archive_windows
import evidence_reader
import financial_archive

HERE = Path(__file__).resolve().parent
ASSETS = {"/":("workbench.html","text/html"),"/bench.js":("bench.js","text/javascript"),"/bench.css":("bench.css","text/css")}
CSP = "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
TRACE_SHA="af0fdbd26834387c8b8ad3d5052c8a1310136a1fd3514f00f663726bd679b15a"
MAX_BODY=1_410_000
SOURCE_URL="https://traces.cs.umass.edu/docs/traces/storage/"


def distinct(v, allowed, label, cap):
    if not isinstance(v,list) or not 1<=len(v)<=cap or any(not isinstance(x,(str if isinstance(allowed[0],str) else int)) or isinstance(x,bool) or x not in allowed for x in v) or len(set(v))!=len(v):
        raise ValueError("Invalid "+label)
    return v


def integer(n,lo,hi):
    return isinstance(n,int) and not isinstance(n,bool) and lo<=n<=hi


def fixed_trace(path):
    """Two nonoverlapping fixed cold-start windows from one existing licensed source."""
    with path.open("rb") as f:raw=f.read(lab.MAX_SPC_BYTES+1)
    if len(raw)>lab.MAX_SPC_BYTES or lab.sha(raw)!=TRACE_SHA:raise ValueError("Research trace SHA-256 mismatch")
    seq,first8192=lab.spc_prefix(raw,8192)
    seq_first,first4096=lab.spc_prefix(raw,4096)
    result=[]
    for i,(offset,block) in enumerate(((0,seq_first),(4096,seq[4096:])),1):
        # Reassign ordinal hash IDs within each window after cold reset.
        selected=lab.normalized((op,str(k)) for op,k in block)
        result.append((f"spc-window-{i}",None,selected,dict(kind="actual historical SPC start-address projection",license="CC BY 4.0",
            credit="Ken Bates (HP), Bruce McNutt (IBM), Storage Performance Council; UMass Trace Repository",source_url=SOURCE_URL,
            compressed_sha256=TRACE_SHA,prefix_8192_sha256=first8192,prefix_4096_sha256=first4096,
            rows_1_indexed=[offset+1,offset+len(selected)],events=len(selected),distinct_keys=len({k for _,k in selected}),
            scope="Cold independent windows from one trace; sizes and times excluded; not full I/O replay or population evidence.")))
    return result


def benchmark(p,trace=None,later=None,financial=None):
    if not isinstance(p,dict):raise ValueError("Expected a JSON settings object")
    if p.get("mode")=="transfer":
        if set(p)!={"mode"}:raise ValueError("The frozen transfer study does not accept modified parameters")
        report=transfer_study.run()
        return with_visual_summaries(report)
    budgets=distinct(p.get("capacities"),lab.BUDGETS,"packed capacities",3)
    mode=p.get("mode")
    if mode=="generated":
        regimes=distinct(p.get("regimes"),lab.REGIMES,"workloads",3)
        seeds=p.get("seeds")
        if not isinstance(seeds,list) or not 3<=len(seeds)<=6 or any(not integer(x,0,2**31-1) for x in seeds) or len(set(seeds))!=len(seeds):
            raise ValueError("Choose 3–6 distinct nonnegative integer seeds")
        n,k=p.get("events"),p.get("keys")
        if not integer(n,128,lab.MAX_EVENTS) or not integer(k,16,512):raise ValueError("Use 128–8192 events and 16–512 keys")
        if n*len(regimes)*len(seeds)*sum(budgets)>2_000_000:raise ValueError("Reduce events, seeds or slot counts (local work limit)")
        cases=[(r,s,lab.generated(r,s,n,k),dict(kind="fictional seeded workload",events=n,keys=k)) for r in regimes for s in seeds]
    elif mode=="csv":
        raw=base64.b64decode(p.get("file",""),validate=True)
        events=lab.csv_trace(raw)
        cases=[("operator-csv",None,events,dict(kind="operator-supplied opaque local trace; provenance unverified",
                                                 input_sha256=lab.sha(raw),events=len(events)))]
    elif mode=="spc" and trace:
        cases=trace
    elif mode=="spc-later" and later:
        if budgets!=archive_windows.protocol()["benchmark_slots"]:raise ValueError("Later archived protocol has fixed packed budgets")
        cases=later
    elif mode=="spc-financial2" and financial:
        if budgets!=financial_archive.protocol()["slots"]:raise ValueError("Financial2 archive protocol has fixed packed budgets")
        cases=financial
    else:raise ValueError("This source is unavailable")
    if sum(len(x[2]) for x in cases)*sum(budgets)>2_000_000:raise ValueError("Reduce slots or source length (local work limit)")
    report=lab.run(cases,budgets,True)
    return with_visual_summaries(report)


def with_visual_summaries(report):
    report["timing_summary"]=timing_summary(report["observed_timing"])
    scoped=dict(
        metric="packed slot inspections only; excludes fixed arithmetic, memory allocations and record writes",
        denominator="source requests + source writes; a miss admission adds write probes, not a source event",
        write_denominator="source writes + miss admissions; read-refresh record writes are not write-path calls",
        rows=operational_work(report["results"]["runs"]),
    )
    report["operational_work"]=scoped
    report["operational_work_sha256"]=lab.sha(lab.bytes_json(scoped))
    return report


def operational_work(runs):
    by={}
    for r in runs:
        key=(r["workload"],r["slots"],r["arm"])
        counts=by.setdefault(key,[0,0,0,0,0])
        counts[0]+=r["requests"]+r["source_writes"]
        counts[1]+=r["read_slot_probes"]
        counts[2]+=r["write_slot_probes"]
        counts[3]+=r["source_writes"]
        counts[4]+=r["miss_admissions"]
    return [dict(workload=k[0],slots=k[1],arm=k[2],source_events=v[0],
                 read_slot_probes=v[1],write_slot_probes=v[2],total_slot_probes=v[1]+v[2],
                 source_writes=v[3],miss_admissions=v[4],write_path_calls=v[3]+v[4])
            for k,v in sorted(by.items())]


def timing_summary(timings):
    by={}
    for row in timings:
        key=(row["workload"],row["slots"],row["arm"])
        by.setdefault(key,[]).append(row["elapsed_ns"] / 1e6)
    return [dict(workload=k[0],slots=k[1],arm=k[2],passes=len(v),median_ms=statistics.median(v),min_ms=min(v),max_ms=max(v))
            for k,v in sorted(by.items())]


class Session(HTTPServer):
    def __init__(self,port,trace,later=None,financial=None):
        self.trace=trace
        self.later=later
        self.financial=financial
        super().__init__(("127.0.0.1",port),Handler)

    def get_request(self):
        conn,addr=super().get_request();conn.settimeout(4)
        return conn,addr


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass

    @property
    def host(self):return "127.0.0.1:"+str(self.server.server_port)

    def reply(self,body,status=200,mime="application/json"):
        raw=body if isinstance(body,bytes) else json.dumps(body,allow_nan=False).encode()
        self.send_response(status)
        for k,v in (("Content-Length",str(len(raw))),("Content-Type",mime+"; charset=utf-8"),("Content-Security-Policy",CSP),
                    ("Cache-Control","no-store"),("X-Content-Type-Options","nosniff"),("Referrer-Policy","no-referrer")):
            self.send_header(k,v)
        self.end_headers();self.wfile.write(raw)

    def do_GET(self):
        if self.headers.get_all("Host")!=[self.host]:return self.reply(dict(error="Use the exact local URL"),403)
        if self.path=="/state":return self.reply(dict(spc=bool(self.server.trace),spc_later=bool(self.server.later),spc_financial2=bool(self.server.financial)))
        if self.path=="/evidence":
            try:return self.reply(evidence_reader.page(),mime="text/html")
            except (OSError,ValueError):return self.reply(dict(error="Local authored fixture unavailable"),503)
        if self.path not in ASSETS:return self.reply(dict(error="Not found"),404)
        name,mime=ASSETS[self.path];return self.reply((HERE/name).read_bytes(),mime=mime)

    def do_POST(self):
        if self.headers.get_all("Host")!=[self.host] or self.headers.get_all("Origin")!=["http://"+self.host]:
            return self.reply(dict(error="Unexpected localhost origin"),403)
        if self.path!="/run":return self.reply(dict(error="Not found"),404)
        try:
            size=self.headers.get_all("Content-Length")
            if (not size or len(size)!=1 or not size[0].isascii() or not size[0].isdigit() or len(size[0])>7
                or not 1<=int(size[0])<=MAX_BODY or self.headers.get("Transfer-Encoding") or
                self.headers.get("Content-Type")!="application/json"):raise ValueError("Expected bounded local JSON")
            n=int(size[0]);raw=self.rfile.read(n)
            if len(raw)!=n:raise ValueError("Incomplete request")
            report=benchmark(json.loads(raw),self.server.trace,self.server.later,self.server.financial)
        except (ValueError,TypeError,OverflowError,csv.Error,binascii.Error,socket.timeout,RecursionError) as exc:
            return self.reply(dict(error=str(exc)[:220]),400)
        self.reply(report)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port",type=int,default=0)
    p.add_argument("--trace-file",type=Path,help="Optional locally held verified UMass WebSearch1 SPC file")
    p.add_argument("--financial2-prefix",type=Path,help="Optional exact independently verified 1 MiB Financial2 compressed range")
    a=p.parse_args(argv)
    if not 0<=a.port<=65535:p.error("Port must be 0–65535")
    try:
        cases=fixed_trace(a.trace_file) if a.trace_file else None
        later=archive_windows.windows(a.trace_file) if a.trace_file else None
        financial=financial_archive.windows(a.financial2_prefix) if a.financial2_prefix else None
        with Session(a.port,cases,later,financial) as s:
            print("http://127.0.0.1:"+str(s.server_port)+"/",flush=True)
            try:s.serve_forever()
            except KeyboardInterrupt:pass
    except (ValueError,EOFError,OSError) as e:p.error(str(e))


if __name__=="__main__":main()
