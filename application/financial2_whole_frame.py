"""One-source design-based finite-case study of fixed 64-cell policies."""
import argparse,bz2,io,json,math,statistics
from collections import Counter
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import archive_block_holdout as hold
import archive_kernel_timing as kernels
import archive_warm_forward as warm
import workload_lab as lab

HERE=Path(__file__).resolve().parent
PIN='9892ed3026ae55e91dcbded1441ea96c5ac3a7a8d91037045aea4758ed7e165f'
SOURCE='6b68d0fe7664419738c13d2282f65a7676af3b8305dc67461deebc7d192e17b4'
ACTIVE='routeage_2route'

def protocol():
    with (HERE/'financial2-whole-frame-protocol.json').open('rb') as f:raw=f.read(16385)
    if lab.sha(raw)!=PIN:raise ValueError('Preregistered protocol digest mismatch.')
    return json.loads(raw)

def records(data,bounds):
    total=0
    with bz2.BZ2File(io.BytesIO(data)) as f:
        for n,line in enumerate(iter(lambda:f.readline(bounds['max_line_bytes']+1),b''),1):
            total+=len(line)
            if (n>bounds['max_complete_rows'] or total>bounds['max_expanded_bytes']
                or len(line)>bounds['max_line_bytes'] or not line.endswith(b'\n')):
                raise ValueError('Archive exceeds exact line/expanded/read bounds or incomplete final row.')
            yield n,line
    if total==0:raise ValueError('Empty archive.')

def actual_bytes(path,p):
    n=p['official_compressed_bytes']
    with path.open('rb') as f:data=f.read(n+1)
    if len(data)!=n or lab.sha(data)!=SOURCE or lab.sha(data[:1048576])!=p['pinned_first_1048576_sha256']:
        raise ValueError('Input does not match the admitted exact whole source.')
    return data

def census(data,p):
    total=Counter();first=last=None;prev=None
    for n,line in records(data,p['input_bounds']):
        z=hold.ROW.fullmatch(line[:-1])
        if z is None:raise ValueError('Nonstandard metadata outside the approved five fields.')
        stamp=Decimal(z[5].decode())
        if prev is not None and stamp<prev:raise ValueError('Full source timestamps are not chronological.')
        prev=stamp;last=z[5].decode()
        if first is None:first=last
        total['read' if z[4].upper()==b'R' else 'write']+=1
        total['expanded_bytes']+=len(line)
    return {'complete_rows':n,'expanded_bytes':total['expanded_bytes'],'source_reads':total['read'],
            'source_writes':total['write'],'first_relative_seconds':first,'last_relative_seconds':last}

def selection(n,p):
    w=p['contiguous_warm_rows'];k=p['held_block_rows'];s=p['ordinal_strata'];m=p['blocks_per_stratum']
    all_blocks=(n-w)//k
    eligible=[];excluded=[]
    for i in range(all_blocks):
        start=w+1+i*k;end=start+k-1
        if any(a<=end and start<=b for a,b in p['prior_used_held_rows']):excluded.append(i)
        else:eligible.append(i)
    if len(eligible)<s*m:raise ValueError('Insufficient independent frame blocks.')
    frame=[];selected=[]
    for h in range(s):
        blocks=eligible[h*len(eligible)//s:(h+1)*len(eligible)//s]
        rank=lambda i:sha256(f"{p['random_seed_from_os_before_acquisition']}:{h}:{i}".encode()).digest()
        picked=sorted(sorted(blocks,key=rank)[:m])
        if len(picked)!=m:raise ValueError('Not enough fixed frame blocks.')
        frame.append({'stratum':h,'population_blocks':len(blocks),'sampled_blocks':m,
                      'first_held_ordinal':w+1+blocks[0]*k,'last_held_ordinal':w+(blocks[-1]+1)*k,
                      'selected_grid_blocks':picked})
        selected.extend(dict(grid_block=i,stratum=h,warm_first=i*k+1,held_first=w+i*k+1,held_last=w+(i+1)*k) for i in picked)
    return {'total_grid_blocks':all_blocks,'eligible_blocks':len(eligible),'excluded_prior_grid_blocks':excluded,
       'prefix_rows_without_warm_history':w,'excluded_tail_rows':n-w-all_blocks*k,
       'held_frame_rows':len(eligible)*k,'eligible_grid_sha256':lab.sha(lab.bytes_json(eligible)),
       'strata':frame},selected

def sampled_blocks(data,p,selected):
    active=[]; index=0
    for n,line in records(data,p['input_bounds']):
        if index<len(selected) and n==selected[index]['warm_first']:
            block=selected[index];active.append((block,[],{},sha256(),sha256(),{}));index+=1
        if active:
            hit=hold.ROW.fullmatch(line[:-1])
            if hit is None:raise ValueError('Unexpected selected line in validated source.')
            key=int(hit[1]),int(hit[2]); op='access' if hit[4].upper()==b'R' else 'write'
            for item in tuple(active):
                block,events,ordinals,w,h,period=item
                if n<block['held_first']:w.update(line)
                else:
                    h.update(line)
                    if n==block['held_first']:period['start']=hit[5].decode()
                events.append((op,ordinals.setdefault(key,len(ordinals))))
                if n==block['held_last']:
                    active.remove(item)
                    period['end']=hit[5].decode()
                    yield {**block,'warm_raw_sha256':w.hexdigest(),'held_raw_sha256':h.hexdigest(),
                           'ordinal_stream_sha256':lab.sha(lab.bytes_json(events)),'held_relative_seconds':period},events
        if index==len(selected) and not active:return
    raise ValueError('Incomplete predeclared sample.')

def inference(strata,pairs,block_rows):
    N=sum(x['population_blocks'] for x in strata)
    aggregates=[]
    for h in strata:
        rows=[x for x in pairs if x['stratum']==h['stratum']]
        m=h['sampled_blocks'];ns=h['population_blocks']
        if len(rows)!=m or m<2:raise ValueError('Incomplete stratified outcomes.')
        d=[x['known'] for x in rows];y=[x['route_only']-x['baseline_only'] for x in rows]
        if any(not 0<=k<=block_rows or abs(a)>k for a,k in zip(y,d)):raise ValueError('Invalid paired outcomes.')
        aggregates.append((ns,m,ns/N,y,d))
    den=sum(W*statistics.mean(d) for ns,m,W,y,d in aggregates)
    num=sum(W*statistics.mean(y) for ns,m,W,y,d in aggregates)
    if not den:return {'weighted_pp':None,'linearized_se_pp':None,'approx_linearized_95_pp':None,
                       'conservative_simultaneous_95_pp':None,'estimated_known_per_frame_block':0}
    ratio=num/den
    variance=sum(W*W*(1-m/ns)*statistics.variance([a-ratio*k for a,k in zip(y,d)])/m for ns,m,W,y,d in aggregates)
    se=100*math.sqrt(variance)/den
    clip=lambda z:max(-100,min(100,z))
    var_proxy=sum(W*W/m for ns,m,W,y,d in aggregates)
    radius=block_rows*math.sqrt(var_proxy*math.log(2/(.05/10))/2)
    lo_d=max(0,den-radius);hi_d=min(block_rows,den+radius)
    l=num-2*radius;u=num+2*radius
    opts=[100*x/y for x in (l,u) for y in (lo_d,hi_d) if y>0]
    safe=[-100,100] if lo_d<=0 else [clip(min(opts)),clip(max(opts))]
    return {'weighted_pp':100*ratio,'linearized_se_pp':se,'approx_linearized_95_pp':[clip(100*ratio-1.96*se),clip(100*ratio+1.96*se)],
            'conservative_simultaneous_95_pp':safe,'estimated_known_per_frame_block':den,
            'conservative_support_mean_bound':[lo_d,hi_d]}

def analyze(path):
    p=protocol();data=actual_bytes(path,p);cover=census(data,p)
    return score_frame(data,p,cover)

def score_frame(data,p,cover,authorized_virtual_frame=None):
    frame,picked=selection(cover['complete_rows'],p)
    block_reports=[];policies=[];pairs=[]
    for meta,events in sampled_blocks(data,p,picked):
        prepared=kernels.plan(events)
        m=p['contiguous_warm_rows'];slot=p['capacity_slots']
        if len(events)!=m+p['held_block_rows']:raise ValueError('Incomplete warm and held sequence.')
        values={}
        for a in lab.ARMS:
            score,matched,_=warm.replay(prepared,m,slot,a,1<<20)
            if score['packed_bytes']!=6*slot+2:raise ValueError('Unequal policy budgets.')
            policies.append({'grid_block':meta['grid_block'],'stratum':meta['stratum'],'arm':a,**score})
            values[a]=(score,matched)
        cold=warm.cold_support(events[m:]);known=values[ACTIVE][0]['known']
        if not 0<=cold<=known:raise ValueError('Invalid forward support.')
        block_reports.append({**meta,'held_known':known,'cold_support_only':cold})
        for a in lab.ARMS:
            if a==ACTIVE:continue
            pairs.append({'grid_block':meta['grid_block'],'stratum':meta['stratum'],'arm':a,
                          **hold.exact_pair(values[ACTIVE][1],values[a][1])})
    if len(block_reports)!=24:raise ValueError('Missing frozen sample blocks.')
    summaries=[{'arm':a,**inference(frame['strata'],[r for r in pairs if r['arm']==a],p['held_block_rows'])}
               for a in lab.ARMS if a!=ACTIVE]
    result={'schema':p['schema'],'protocol_sha256':PIN,'admitted_source_sha256':SOURCE,'coverage':cover,'frame':frame,
            'blocks':block_reports,'policies':policies,'matched_blocks':pairs,'design_summaries':summaries,'slots':p['capacity_slots'],
            'method_warning':'Approximate linearized intervals use within-stratum SRSWOR variances; conservative Hoeffding intervals treat the pre-randomized hash design as independent uniform without-replacement strata, covering numerator and denominator for five contrasts. Both are conditional on this one finite eligible archive frame only; never population, production, or deployment intervals.',
            'locked_result':'Separate original +10-point FAIL and all earlier sparse/cold results are unchanged.'}
    if authorized_virtual_frame is not None:result['authorized_virtual_frame']=authorized_virtual_frame
    return {'result':result,'structural_sha256':lab.sha(lab.bytes_json(result))}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--financial2',required=True,type=Path);p.add_argument('--output',required=True,type=Path)
    a=p.parse_args(argv)
    if a.output.exists() or a.output.is_symlink():p.error('Choose a new output path.')
    try:
        result=analyze(a.financial2)
        with a.output.open('xb') as f:f.write(lab.bytes_json(result)+b'\n')
    except (OSError,ValueError,EOFError) as e:p.error(str(e))
