"""Operator-selected equal-state RouteAge workloads. No training or networking."""
import argparse
import bz2
from collections import Counter
import csv
from decimal import Decimal
import hashlib
from html import escape
import io
import json
from pathlib import Path
import random
import re
import statistics
import time

import a11

BUDGETS=(8,16,32,64,128,256)
ARMS=(*a11.ARMS,'scan_lfu')
REGIMES=('uniform','zipf','phase')
MAX_EVENTS=8192
MAX_LOCAL_BYTES=1_048_576
MAX_SPC_BYTES=8_500_000
MAX_SPC_PREFIX_BYTES=1_000_000
SCHEMA='a11-workload-lab-v1'


def bytes_json(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


class Counted(a11.Memory):
    def __init__(self,slots,arm):
        super().__init__(slots,arm)
        self.record_writes=0

    def put_slot(self,*fields):
        self.record_writes+=1
        return super().put_slot(*fields)


class LFU(Counted):
    """Packed saturation counter in the same 16-bit age cell; stable slot-index ties."""
    def __init__(self,slots):
        super().__init__(slots,'scan_lru')

    def read(self,k,ts):
        for i in range(self.slots):
            self.probes['read']+=1
            key,val,hits=self.get_slot(i)
            if key==k:
                self.put_slot(i,key,val,min(65535,hits+1))
                return val
        return None

    def write(self,k,value,ts):
        vacant=None; victim=(65536,0)
        for i in range(self.slots):
            self.probes['write']+=1
            key,_,hits=self.get_slot(i)
            if key==k:
                self.put_slot(i,key,value,hits)
                return
            if key==a11.EMPTY:
                if vacant is None: vacant=i
            elif (hits,i)<victim: victim=(hits,i)
        self.put_slot(vacant if vacant is not None else victim[1],k,value,1)


def generated(regime,seed,length,key_count):
    rng=random.Random(seed); keys=list(range(key_count))
    zipf=[1/(1+n)**1.15 for n in keys]
    # Predeclared disjoint rank rotation: phase 2's hottest rank starts halfway around the key universe.
    rotated=keys[key_count//2:]+keys[:key_count//2]
    events=[]
    for t in range(1,length+1):
        op='write' if t<=key_count//4 or rng.random()<.34 else 'read'
        if op=='read' and rng.random()<.08:
            key=key_count+rng.randrange(32)
        elif regime=='uniform':
            key=rng.randrange(key_count)
        else:
            ranked=rotated if regime=='phase' and t>length//2 else keys
            key=rng.choices(ranked,weights=zipf,k=1)[0]
        events.append((op,key))
    return tuple(events)


def csv_trace(raw):
    if not 0 < len(raw) <= MAX_LOCAL_BYTES:
        raise ValueError('Use a nonempty local trace up to 1 MiB.')
    rd=csv.reader(io.StringIO(raw.decode('utf-8-sig'),newline=''),strict=True)
    if next(rd,None)!=['operation','key']:
        raise ValueError('Header must be operation,key.')
    return normalized(rd)


def normalized(rows):
    # Stable chronological first-occurrence ordinals preserve equality but not raw labels or original hash placement.
    events=[]; keymap={}
    for row in rows:
        if len(row)!=2 or len(events)>=MAX_EVENTS:
            raise ValueError('Trace rows are limited to 2 columns and 8,192 events.')
        op,key=row
        if op not in ('read','write','access') or not re.fullmatch(r'[A-Za-z0-9:_-]{1,80}', key):
            raise ValueError('Use read, write, or access and a non-sensitive opaque key token, never a URL or personal label.')
        loc=keymap.setdefault(key,len(keymap))
        events.append((op,loc))
    if not 2 <= len(events) <= MAX_EVENTS or all(op=='write' for op,_ in events):
        raise ValueError('Expected at least two events and one read/access.')
    return tuple(events)


def spc_prefix(raw,limit):
    if not 0<len(raw)<=MAX_SPC_BYTES or not raw.startswith(b'BZh'):
        raise ValueError('Expected a bounded SPC bzip2 data file.')
    z=bz2.BZ2Decompressor()
    part=z.decompress(raw,MAX_SPC_PREFIX_BYTES)
    chunks=part.split(b'\n')
    if not z.eof or chunks[-1]==b'': chunks.pop()
    if len(chunks)<limit:
        raise ValueError('Trace lacks enough complete SPC records inside the prefix cap.')
    prefix=b'\n'.join(chunks[:limit])+b'\n'
    rows=[]; last=None
    for b in chunks[:limit]:
        fields=b.decode('ascii').split(',')
        if len(fields)<5: raise ValueError('SPC record must have five fields.')
        unit,lba,size,op,stamp=[v.strip() for v in fields[:5]]
        if (not all(re.fullmatch(r'[0-9]{1,18}',v) for v in (unit,lba,size)) or
            op.upper() not in ('R','W') or not re.fullmatch(r'[0-9]{1,12}\.[0-9]{1,12}', stamp)):
            raise ValueError('Invalid SPC metadata field; no partial result.')
        when=Decimal(stamp)
        if last is not None and when<last:raise ValueError('SPC timestamp decreases.')
        last=when
        # Start address projection only. Byte sizes and optional columns are discarded.
        rows.append(('access' if op.upper()=='R' else 'write',f'{int(unit)}:{int(lba)}'))
    return normalized(rows),sha(prefix)


def score(events,slots,arm,exactness=None):
    mem=LFU(slots) if arm=='scan_lfu' else Counted(slots,arm)
    truth={}; out=Counter(); peak=Counter()
    for t,(op,key) in enumerate(events,1):
        if op=='write':
            truth[key]=t
            before=mem.probes['write'];mem.write(key,t,t)
            out['source_writes']+=1
            peak['write']=max(peak['write'],mem.probes['write']-before)
            continue
        out['requests']+=1
        expected=truth.get(key)
        before=mem.probes['read']; observed=mem.read(key,t)
        peak['read']=max(peak['read'],mem.probes['read']-before)
        exact=expected is not None and observed==expected
        if exactness is not None:exactness.append((expected is not None,exact))
        if expected is not None:
            out['known_reads']+=1;out['exact_known']+=exact
            out['wrong_known']+=observed is not None and not exact
            if t>len(events)//2:
                out['post_midpoint_known']+=1;out['post_midpoint_exact']+=exact
        else:
            out['first_or_unknown_reads']+=1
            out['false_unknown_answers']+=observed is not None
        if op=='access' and not exact:
            # External sequence fixed. Miss-only admission is policy-dependent internal work.
            version=truth.setdefault(key,t)
            before=mem.probes['write'];mem.write(key,version,t)
            out['miss_admissions']+=1
            peak['write']=max(peak['write'],mem.probes['write']-before)
    ratio=lambda x,y: out[x]/out[y] if out[y] else None
    fields=('requests','known_reads','exact_known','wrong_known','first_or_unknown_reads','false_unknown_answers',
            'post_midpoint_known','post_midpoint_exact','source_writes','miss_admissions')
    return {**{k:out[k] for k in fields},
            'known_exact_rate':ratio('exact_known','known_reads'),
            'all_request_exact_rate':ratio('exact_known','requests'),
            'packed_bytes':len(mem.data),'read_slot_probes':mem.probes['read'],'write_slot_probes':mem.probes['write'],
            'packed_record_writes':mem.record_writes,'max_read_probes':peak['read'],'max_write_probes':peak['write']}


def interval(deltas):
    if len(deltas)<3:
        return None
    rng=random.Random(263411)
    m=len(deltas)
    sims=sorted(statistics.mean(rng.choice(deltas) for _ in range(m)) for _ in range(500))
    return [sims[12],sims[487]]


def run(cases,capacities,timing=False):
    runs=[]; latency=[]
    for regime,seed,events,source in cases:
        digest=sha(bytes_json(events))
        for slots in capacities:
            for arm in ARMS:
                start=time.perf_counter_ns() if timing else None
                metrics=score(events,slots,arm)
                if timing:
                    latency.append({'workload':regime,'seed':seed,'slots':slots,'arm':arm,
                                    'elapsed_ns':time.perf_counter_ns()-start})
                runs.append({'workload':regime,'seed':seed,'event_stream_sha256':digest,'source':source,'slots':slots,'arm':arm,**metrics})
    comparisons=[]
    for group in sorted({regime for regime,_,_,_ in cases}):
        for slots in capacities:
            paired={(r['seed'],r['arm']):r for r in runs if r['workload']==group and r['slots']==slots}
            seeds=sorted({seed for seed,_ in paired},key=lambda x: (x is not None,x))
            for comparator in ('fifo','scan_lru','scan_lfu'):
                differences=[]
                for seed in seeds:
                    a=paired[seed,'routeage_2route']['known_exact_rate']; b=paired[seed,comparator]['known_exact_rate']
                    if a is not None and b is not None: differences.append(100*(a-b))
                comparisons.append({'workload':group,'slots':slots,'against':comparator,'pairs':len(differences),
                    'mean_known_delta_pp':statistics.mean(differences) if differences else None,
                    'range_pp':[min(differences),max(differences)] if differences else None,
                    'bootstrap_95_pct_seed_interval_pp':interval(differences)})
    body={'schema':SCHEMA,'scope':'Exact integer cache policies, zero trained parameters. Not model inference or a production timing study.',
          'equal_state':'6 * slots + 2 packed bytes, excludes interpreter/container/diagnostic metadata. Counts are not wall time.',
          'uncertainty':'Fixed-seed paired descriptive bootstrap for >=3 synthetic seeds; not a guarantee or population interval. Single imported trace has no interval.',
          'locked_gate':'Separate 216-run study remains FAIL: +4.99 percentage points versus +10 predeclared; new exploratory runs do not repair it.',
          'runs':runs,'comparisons':comparisons}
    return {'results':body,'results_sha256':sha(bytes_json(body)),'observed_timing':latency}


def render(record):
    r=record['results']; e=lambda v:escape(str(v),quote=True)
    pct=lambda x:'Unavailable' if x is None else f'{x:.2f}'
    rows=''.join('<tr>'+''.join(f'<td>{e(v)}</td>' for v in (
        a['workload'],a['slots'],a['against'],a['pairs'],pct(a['mean_known_delta_pp']),
        (' / '.join(map(pct,a['bootstrap_95_pct_seed_interval_pp'])) if a['bootstrap_95_pct_seed_interval_pp'] else 'Unavailable')
        ))+'</tr>' for a in r['comparisons'])
    metric=''.join('<tr>'+''.join(f'<td>{e(v)}</td>' for v in (
        a['workload'],a['seed'],a['slots'],a['arm'],a['requests'],a['known_reads'],
        pct(None if a['known_exact_rate'] is None else 100*a['known_exact_rate']),
        a['read_slot_probes'],a['write_slot_probes'],a['packed_record_writes'],a['packed_bytes']))+'</tr>' for a in r['runs'])
    return f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>RouteAge workload laboratory</title><style>
body{{font:16px/1.55 system-ui;background:#eef3f8;color:#17283a;margin:auto;max-width:77rem;padding:1rem}}
section,header{{background:white;border:1px solid #d3dfeb;border-radius:12px;padding:1rem;margin-bottom:1rem}}
table{{border-collapse:collapse;width:100%}}th,td{{border-bottom:1px solid #dee7f1;text-align:left;padding:.5rem}}
.x{{overflow-x:auto}}:focus-visible{{outline:3px solid #974120}}code{{overflow-wrap:anywhere}}</style>
<main><header><h1>RouteAge workload laboratory</h1><p>{e(r['scope'])}</p><strong>{e(r['locked_gate'])}</strong></header>
<section><h2>Paired comparisons</h2><p>{e(r['uncertainty'])}</p><div class="x" tabindex="0" aria-label="Comparison table">
<table><caption>Two-route RouteAge minus equal-budget baselines, percentage points</caption>
<thead><tr><th scope="col">Workload</th><th scope="col">Slots</th><th scope="col">Baseline</th><th scope="col">Pairs</th><th scope="col">Mean delta</th><th scope="col">95% paired seed bootstrap</th></tr></thead><tbody>{rows}</tbody></table></div></section>
<section><h2>Measured work counters</h2><p>{e(r['equal_state'])}</p><div class="x" tabindex="0" aria-label="Run metrics">
<table><caption>Cold-start run metrics on exact matched inputs</caption><thead><tr>{''.join(f'<th scope="col">{x}</th>' for x in ['Workload','Seed','Slots','Policy','Requests','Known reads','Known exact %','Read probes','Write probes','Record writes','Packed bytes'])}</tr></thead><tbody>{metric}</tbody></table></div>
<p>Structural digest: <code>{e(record['results_sha256'])}</code></p></section></main></html>'''


def main(argv):
    p=argparse.ArgumentParser(prog='a11.py workload',description=__doc__)
    p.add_argument('--regime',choices=REGIMES,action='append')
    p.add_argument('--seed',type=int,action='append')
    p.add_argument('--events',type=int)
    p.add_argument('--keys',type=int)
    p.add_argument('--capacity',type=int,choices=BUDGETS,action='append')
    p.add_argument('--input',type=Path,help='approved local trace, or official SPC bzip2 when selected')
    p.add_argument('--spc-prefix',type=int,help='use SPC format and exactly this initial number of recorded rows')
    p.add_argument('--timing',action='store_true')
    p.add_argument('--format',choices=('json','html'),default='json')
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args(argv)
    try:
        cap=a.capacity or [16,64]
        if len(set(cap))!=len(cap) or len(cap)>3: raise ValueError('Choose up to three distinct capacities.')
        if a.output.exists() or a.output.is_symlink(): raise ValueError('Choose a new output path.')
        if a.input:
            if any(v is not None for v in (a.regime,a.seed,a.events,a.keys)):
                raise ValueError('Generated settings do not apply to an imported trace.')
            if a.input.is_symlink() or not a.input.is_file(): raise ValueError('Choose a local regular trace file.')
            bound=MAX_LOCAL_BYTES if a.spc_prefix is None else MAX_SPC_BYTES
            with a.input.open('rb') as f: raw=f.read(bound+1)
            if a.spc_prefix is None:
                case=('operator-csv',None,csv_trace(raw),{'kind':'local authorized trace; provenance unverified','input_sha256':sha(raw),'bytes':len(raw)})
            else:
                if not 64<=a.spc_prefix<=MAX_EVENTS: raise ValueError('SPC prefix must be 64–8,192.')
                events,head=spc_prefix(raw,a.spc_prefix)
                case=('spc-first-address',None,events,{'kind':'SPC start-address research projection; not block/byte replay',
                    'compressed_input_sha256':sha(raw),'bytes':len(raw),'decompressed_prefix_sha256':head,'records':a.spc_prefix})
            cases=[case]
        else:
            if a.spc_prefix is not None: raise ValueError('SPC prefix requires --input.')
            regimes=a.regime or list(REGIMES); seeds=a.seed or [514,903,1701,1907]
            count=1600 if a.events is None else a.events; keys=128 if a.keys is None else a.keys
            if len(set(regimes))!=len(regimes) or not 1<=len(set(seeds))==len(seeds)<=8 or any(not 0<=s<=2**31-1 for s in seeds):
                raise ValueError('Use distinct regimes and 1–8 distinct nonnegative seeds.')
            if not 128<=count<=MAX_EVENTS or not 16<=keys<=512: raise ValueError('Generated workload needs 128–8,192 events and 16–512 keys.')
            if count*len(regimes)*len(seeds)*sum(cap)>22_000_000:
                raise ValueError('Narrow the selected workload/capacity grid to stay under the local work budget.')
            cases=[(regime,seed,generated(regime,seed,count,keys),{'kind':'fictional seeded workload','events':count,'keys':keys})
                   for regime in regimes for seed in seeds]
        report=run(cases,cap,a.timing)
        payload=render(report) if a.format=='html' else json.dumps(report,indent=2,allow_nan=False)+'\n'
        with a.output.open('x',encoding='utf-8') as f:f.write(payload)
    except (OSError,EOFError,ValueError,csv.Error,UnicodeError) as error:
        p.exit(2,f'Workload refused: {error}\n')
