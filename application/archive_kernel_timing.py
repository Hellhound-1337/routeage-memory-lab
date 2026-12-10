"""Bounded local metrics for existing packed kernels, not storage replay."""
import argparse,bz2,io,json,math,platform,random,statistics,sys
from collections import defaultdict
from pathlib import Path
from time import get_clock_info,perf_counter_ns
import archive_block_holdout as hold
import financial_archive as financial
import workload_lab as lab

PIN='58de085ae66421ab04e5314ab648dafbee33ead9a571565ba6e8642477ff6c9b'
HERE=Path(__file__).resolve().parent
MAX_ROWS=2_000_000
MAX_COVERAGE_BYTES=128_000_000
MAX_LINE=256
CAT=('read','source_write','admission_write')

def preregistered():
    with (HERE/'archive-kernel-protocol.json').open('rb') as f:b=f.read(8193)
    if lab.sha(b)!=PIN:raise ValueError('Timing protocol mismatch.')
    return json.loads(b)

def certified_bytes(source,path):
    docs,limit,field,scope=hold.COMPRESSED[source]
    pin=docs()[field] if docs else financial.PREFIX
    with path.open('rb') as f:raw=f.read(limit+1)
    if len(raw)>limit or lab.sha(raw)!=pin:raise ValueError('Approved archive digest mismatch.')
    return raw

def coverage(source,path):
    data=certified_bytes(source,path)
    if source=='financial2':
        decoder=bz2.BZ2Decompressor()
        raw=decoder.decompress(data,max_length=financial.LIMIT+1)
        if len(raw)>financial.LIMIT:raise ValueError('Prefix decode exceeded safety cap.')
        # Last partial line is not counted. Prefix cannot establish full row count.
        stream=io.BytesIO(raw[:raw.rindex(b'\n')+1])
        actual_whole=False
    else:
        stream=bz2.BZ2File(io.BytesIO(data))
        actual_whole=True
    ranges=hold.protocol()['ranges_for_each_source']
    within=[{'first_t':None,'last_t':None,'reads':0,'writes':0,'rows_1_indexed':span} for span in ranges]
    counter=[0,0,0];begin=last=None; in_block=0
    with stream:
        for n,line in enumerate(iter(lambda:stream.readline(MAX_LINE+1),b''),1):
            counter[2]+=len(line)
            if n>MAX_ROWS or counter[2]>MAX_COVERAGE_BYTES or len(line)>MAX_LINE or not line.endswith(b'\n'):
                raise ValueError('Source coverage scan exceeded bounds or found an incomplete archive record.')
            one=hold.ROW.fullmatch(line[:-1])
            if one is None:raise ValueError('Approved source coverage contains unexpected record fields.')
            is_read=one[4].upper()==b'R'; when=one[5].decode('ascii')
            counter[0 if is_read else 1]+=1
            if begin is None:begin=when
            last=when
            if in_block<len(ranges):
                lo,hi=ranges[in_block]
                if lo<=n<=hi:
                    w=within[in_block];w['reads' if is_read else 'writes']+=1
                    if n==lo:w['first_t']=when
                    if n==hi:w['last_t']=when;in_block+=1
    total=counter[0]+counter[1]
    if in_block!=len(ranges):raise ValueError('Archive coverage did not include every held block.')
    events=sum(x['reads']+x['writes'] for x in within)
    return dict(input_bytes=len(data),input_sha256=lab.sha(data),official_full_compressed_bytes=len(data) if actual_whole else 19_901_819,
          scanned_record_set='verified whole source' if actual_whole else 'complete lines decoded from approved 1 MiB compressed prefix',
          scanned_complete_rows=total,known_full_archive_total_rows=total if actual_whole else None,
          scanned_source_reads=counter[0],scanned_source_writes=counter[1],first_relative_seconds=begin,last_relative_seconds=last,
          held_rows=events,held_fraction_of_scanned_rows=events/total,
          held_fraction_of_full_archive_rows=events/total if actual_whole else None,held_relative_ranges=within)

def plan(events):
    truth={};blocks=[]
    for i,(op,key) in enumerate(events,1):
        if op=='write':
            truth[key]=i;blocks.append((0,key,i,None,i))
        else:
            value=truth.get(key)
            update=truth.setdefault(key,i) if op=='access' else None
            blocks.append((1,key,i,value,update))
    return blocks

def kernel(slots,arm):
    return lab.LFU(slots) if arm=='scan_lfu' else lab.Counted(slots,arm)

def run(seq,slots,arm,*,sample_stride=None,sample_phase=0):
    mem=kernel(slots,arm)
    r,w=mem.read,mem.write
    durations=defaultdict(list);clock=perf_counter_ns
    known=hits=wrong=unknown=source_writes=admit=reads=0
    t0=clock()
    for mode,key,t,expected,written in seq:
        take=sample_stride is not None and (t+sample_phase)%sample_stride==0
        if mode==0:
            if take:dt=clock()
            w(key,written,t)
            if take:durations['source_write'].append(clock()-dt)
            source_writes+=1
            continue
        if take:dt=clock()
        v=r(key,t)
        if take:durations['read'].append(clock()-dt)
        reads+=1
        exact=expected is not None and v==expected
        if expected is not None:
            known+=1;hits+=exact;wrong+=v is not None and not exact
        else:unknown+=v is not None
        if written is not None and not exact:
            if take:dt=clock()
            w(key,written,t)
            if take:durations['admission_write'].append(clock()-dt)
            admit+=1
    elapsed=clock()-t0
    if elapsed<=0:raise ValueError('Unmeasurable kernel pass.')
    accounting={k:sys.getsizeof(v) for k,v in [('instance',mem),('instance_dict',mem.__dict__),
                ('packed_bytearray_with_object_overhead',mem.data),('probe_counter_shell',mem.probes)]}
    metrics=dict(known=known,exact=hits,wrong_known=wrong,wrong_unknown=unknown,reads=reads,source_writes=source_writes,
          admission_writes=admit,packed_bytes=len(mem.data),read_slot_probes=mem.probes['read'],
          write_slot_probes=mem.probes['write'],packed_record_writes=mem.record_writes,
          python_shallow_retained_components_bytes=accounting)
    return metrics,elapsed,durations

def percentile(values,qt):
    x=sorted(values)
    return x[max(0,math.ceil(len(x)*qt)-1)] if x else None

def narrow(stats):
    return {k:stats[k] for k in ('known','exact','wrong_known','wrong_unknown','reads','source_writes',
                                'admission_writes','packed_bytes','read_slot_probes','write_slot_probes','packed_record_writes')}

def run_benchmark(w,f):
    p=preregistered()
    source_inputs={'websearch1':w,'financial2':f}
    cover={s:coverage(s,path) for s,path in source_inputs.items()}
    seqs=[(m,plan(events)) for s,path in source_inputs.items() for m,events in hold.load(s,path,hold.protocol()['ranges_for_each_source'])]
    cells=[(idx,slots,a) for idx in range(len(seqs)) for slots in hold.protocol()['slots'] for a in lab.ARMS]
    rng=random.Random(p['arm_order_seed'])
    stats={};through=defaultdict(list);latency=defaultdict(list)
    floor=[]
    for _ in range(8192):
        x=perf_counter_ns();floor.append(perf_counter_ns()-x)
    for round_no in range(p['warmups_per_cell']+p['throughput_repeats_per_cell']+p['sampled_latency_repeats_per_cell']):
        ordered=list(cells);rng.shuffle(ordered)
        for cell in ordered:
            idx,s,a=cell
            warm=round_no<p['warmups_per_cell']
            sampled=round_no>=p['warmups_per_cell']+p['throughput_repeats_per_cell']
            m,elapsed,durations=run(seqs[idx][1],s,a,sample_stride=p['latency_stride'] if sampled else None,sample_phase=round_no%p['latency_stride'])
            if cell in stats and narrow(stats[cell])!=narrow(m):raise ValueError('Timing changed exact deterministic metrics or accounting.')
            stats[cell]=m
            if warm:continue
            if sampled:
                for category,hits in durations.items():
                    latency[(seqs[idx][0]['source'],s,a,category)].extend(hits)
            else:through[cell].append(elapsed)
    counts=[]
    for cell in cells:
        idx,s,a=cell;m=stats[cell]
        if len(through[cell])!=p['throughput_repeats_per_cell']:raise ValueError('Incomplete throughput trial.')
        counts.append(dict(block=idx,slots=s,arm=a,**m))
    summaries=[]
    for source in source_inputs:
        for s in hold.protocol()['slots']:
            for a in lab.ARMS:
                these=[(idx,s,a) for idx,(meta,event) in enumerate(seqs) if meta['source']==source]
                rates=[1_000_000_000*len(seqs[idx][1])/ns for idx,_,_ in these for ns in through[(idx,s,a)]]
                calls=[1_000_000_000*sum(stats[cell][k] for k in ('reads','source_writes','admission_writes'))/ns
                        for cell in these for ns in through[cell]]
                per_type={}
                for category in CAT:
                    samples=latency[(source,s,a,category)]
                    per_type[category]={'samples':len(samples),'p50_ns':percentile(samples,.5),'p95_ns':percentile(samples,.95)}
                probe={k:sum(stats[cell][k] for cell in these) for k in ('known','exact','reads','source_writes','admission_writes',
                                'read_slot_probes','write_slot_probes','packed_record_writes')}
                mem=stats[these[0]]
                summaries.append(dict(source=source,slots=s,arm=a,throughput_trials=len(rates),events_per_second=dict(p50=statistics.median(rates),min=min(rates),max=max(rates)),
                    method_calls_per_second_p50=statistics.median(calls),sampled_single_operation=per_type,work=probe,
                    packed_bytes=mem['packed_bytes'],python_shallow_retained_components_bytes=mem['python_shallow_retained_components_bytes']))
    outcome={'protocol_sha256':PIN,'accuracy_holdout_structural_sha256':p['parent_holdout_structural_sha256'],
             'coverage':cover,'cells':counts,'repeated_kernel_measurements':summaries,
             'clock_pair_floor_ns':{'p50':percentile(floor,.5),'p95':percentile(floor,.95),'samples':len(floor),
                                    'subtracted':False,'clock_resolution_seconds':get_clock_info('perf_counter').resolution},
             'runtime':dict(system=platform.system(),machine=platform.machine(),python=platform.python_version()),
             'scope':'Precomputed truth outside per-pass timer. Throughput includes instrumented Python replay loop; sampled calls include timer/wrapper costs. No server, I/O timing, controlled resource exclusivity or population claim.'}
    return outcome

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--websearch1',type=Path,required=True);p.add_argument('--financial2-prefix',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args(argv)
    if a.output.exists() or a.output.is_symlink():p.error('Choose a new output path.')
    try:
        report=run_benchmark(a.websearch1,a.financial2_prefix)
        with a.output.open('xb') as f:f.write(lab.bytes_json(report)+b'\n')
    except (ValueError,OSError,EOFError) as e:p.error(str(e))
