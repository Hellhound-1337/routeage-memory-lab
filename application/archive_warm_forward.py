"""Predeclared finite warm-forward archive trials using unchanged local kernels."""
import argparse
import bz2
from collections import Counter,defaultdict
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from time import perf_counter_ns
import io,json,random
import archive_block_holdout as hold
import archive_kernel_timing as kernel
import workload_lab as lab

HERE=Path(__file__).resolve().parent
PIN='382248fbfa3cfdb8a03431238d1cac3d93fbeda49e005e84b021afaf7761941f'
ACTIVE='routeage_2route'

def protocol():
    with (HERE/'websearch-warm-forward-protocol.json').open('rb') as f:raw=f.read(8193)
    if lab.sha(raw)!=PIN:raise ValueError('Warm-forward preregistration digest mismatch.')
    return json.loads(raw)

def spans(p):
    n=p['verified_total_source_rows']; w=p['warm_rows_immediately_preceding_each_held_start'];h=p['held_rows_per_group']
    out=[]
    for q in p['held_start_percentiles_by_ordinal']:
        start=n*q//100+1
        out.append((start-w,start,start+h-1))
    if w+h>=65535 or out[0][0]<1 or out[-1][-1]>n or any(a[-1]>=b[0] for a,b in zip(out,out[1:])):
        raise ValueError('Invalid bounded predeclared windows.')
    return out

def groups(path,p):
    source=kernel.certified_bytes('websearch1',path)
    if lab.sha(source)!=p['input_sha256']:raise ValueError('Wrong approved input.')
    windows=spans(p);g=0;total=0;seen={};events=[];warm_digest=sha256();held_digest=sha256()
    first_stamp=None;last_stamp=None
    with bz2.BZ2File(io.BytesIO(source)) as f:
        for n,line in enumerate(iter(lambda:f.readline(kernel.MAX_LINE+1),b''),1):
            total+=len(line)
            if n>kernel.MAX_ROWS or total>kernel.MAX_COVERAGE_BYTES or len(line)>kernel.MAX_LINE or not line.endswith(b'\n'):
                raise ValueError('Archive exceeds fixed source scope.')
            row=hold.ROW.fullmatch(line[:-1])
            if row is None:raise ValueError('Invalid SPC source row.')
            if g==len(windows):continue
            start,held,last=windows[g]
            if n<start:continue
            key=(int(row[1]),int(row[2]))
            when=row[5].decode('ascii')
            if last_stamp is not None and Decimal(when)<Decimal(last_stamp):
                raise ValueError('Selected window not monotonic.')
            if n==held:first_stamp=when
            last_stamp=when
            if n<held:warm_digest.update(line)
            else:held_digest.update(line)
            ordinal=seen.setdefault(key,len(seen))
            events.append(('access' if row[4].upper()==b'R' else 'write',ordinal))
            if n==last:
                if len(events)!=last-start+1:raise ValueError('Missing contiguous warm/held records.')
                yield ({'ordinal_start_percent':p['held_start_percentiles_by_ordinal'][g],
                        'warm_rows_1_indexed':[start,held-1],'held_rows_1_indexed':[held,last],
                        'held_first_relative_seconds':first_stamp,'held_last_relative_seconds':when,
                        'warm_raw_sha256':warm_digest.hexdigest(),'held_raw_sha256':held_digest.hexdigest(),
                        'ordinal_stream_sha256':lab.sha(lab.bytes_json(events))},events)
                g+=1;seen={};events=[];warm_digest=sha256();held_digest=sha256();last_stamp=None
    if n!=p['verified_total_source_rows'] or g!=len(windows):
        raise ValueError('Incomplete exact archive.')

def replay(prepared,warm_len,slots,arm,stride):
    mem=kernel.kernel(slots,arm)
    counts=Counter();samples=defaultdict(list);exactness=[];snap=None
    elapsed_start=None
    for code,key,t,expected,admission in prepared:
        held=t>warm_len
        if t==warm_len+1:
            snap=(mem.probes['read'],mem.probes['write'],mem.record_writes)
            elapsed_start=perf_counter_ns()
        timed=held and t%stride==0
        if code==0:
            if timed:x=perf_counter_ns()
            mem.write(key,admission,t)
            if timed:samples['source_write'].append(perf_counter_ns()-x)
            if held:counts['source_write']+=1
            continue
        if timed:x=perf_counter_ns()
        value=mem.read(key,t)
        if timed:samples['read'].append(perf_counter_ns()-x)
        exact=expected is not None and value==expected
        if held:
            counts['read']+=1;counts['known']+=expected is not None;counts['exact']+=exact
            counts['wrong_nonempty']+=value is not None and not exact
            exactness.append((expected is not None,exact))
        if admission is not None and not exact:
            if timed:x=perf_counter_ns()
            mem.write(key,admission,t)
            if timed:samples['miss_admit_write'].append(perf_counter_ns()-x)
            if held:counts['miss_admit_write']+=1
    elapsed=perf_counter_ns()-elapsed_start
    c={k:counts[k] for k in ('read','known','exact','wrong_nonempty','source_write','miss_admit_write')}
    c.update(packed_bytes=len(mem.data),read_slot_probes=mem.probes['read']-snap[0],write_slot_probes=mem.probes['write']-snap[1],
             packed_record_writes=mem.record_writes-snap[2])
    timing={'held_elapsed_ns_instrumented_samples':elapsed,
        'held_events':len(prepared)-warm_len,
        'call_samples':{k:{'n':len(samples[k]),'p50_ns':kernel.percentile(samples[k],.5),'p95_ns':kernel.percentile(samples[k],.95)}
                        for k in ('read','source_write','miss_admit_write')}}
    return c,exactness,timing

def cold_support(events):
    prior=set();n=0
    for op,key in events:
        if op!='write' and key in prior:n+=1
        if op!='read':prior.add(key)
    return n

def analyze(path):
    p=protocol();warm=p['warm_rows_immediately_preceding_each_held_start'];slots=p['slots']
    work=[];timing=[];pairs=[];controls=[];rng=random.Random(p['arm_order_seed'])
    for i,(meta,events) in enumerate(groups(path,p)):
        prepared=kernel.plan(events)
        arms=list(lab.ARMS);rng.shuffle(arms);observed={}
        for a in arms:
            c,eq,t=replay(prepared,warm,slots,a,p['latency_stride'])
            if c['packed_bytes']!=6*slots+2:raise ValueError('Unexpected payload bytes.')
            work.append(dict(group=i,arm=a,**c))
            timing.append(dict(group=i,arm=a,**t));observed[a]=(eq,c)
        no_warm=cold_support(events[warm:])
        yes_warm=observed[ACTIVE][1]['known']
        if not 0<=no_warm<=yes_warm:raise ValueError('Inconsistent contiguous warm support.')
        controls.append(dict(group=i,cold_support_count_only=no_warm,warm_support_count=yes_warm,**meta))
        for a in lab.ARMS:
            if a!=ACTIVE:
                p2=hold.exact_pair(observed[ACTIVE][0],observed[a][0])
                if p2['known']!=yes_warm:raise ValueError('Mismatched held truth.')
                pairs.append(dict(group=i,arm=a,**p2))
    result=dict(protocol_sha256=PIN,source_sha256=p['input_sha256'],groups=controls,policy_results=sorted(work,key=lambda x:(x['group'],x['arm'])),
                matched_held_pairs=pairs,summaries=[dict(arm=a,**hold.summarize([x for x in pairs if x['arm']==a])) for a in lab.ARMS if a!=ACTIVE],
                slots=slots,population_interval=None,
                scope='Finite prespecified ordinal groups of a single source, forward within each contiguous warm+held slice. No globally continuous carry-in, actual cache deployment, population interval or change to separate +10pp FAIL or older sparse windows.')
    return {'result':result,'structural_sha256':lab.sha(lab.bytes_json(result)), 'timing':timing,
            'timing_scope':'Single instrumented timed held pass per group/arm and fixed stride native method calls. Warm-up, raw parsing and truth prep excluded. Timer overhead not subtracted; not deployment performance.'}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--websearch1',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args(argv)
    if a.output.exists() or a.output.is_symlink():p.error('Choose a new output path.')
    try:
        doc=analyze(a.websearch1)
        with a.output.open('xb') as f:f.write(lab.bytes_json(doc)+b'\n')
    except (ValueError,OSError,EOFError) as e:p.error(str(e))
