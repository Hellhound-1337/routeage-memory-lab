"""Deterministic matched finite archive holdout, not a population study."""
import argparse
import bz2
from collections import Counter
from decimal import Decimal
from fractions import Fraction as F
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import re
from time import perf_counter_ns

import archive_windows
import financial_archive
import workload_lab as lab

PIN='ce89bf00a7b35189504b7e795ebb875969bdec3114f90362c7db05a03674d162'
HERE=Path(__file__).resolve().parent
SCHEMA='a11-archive-block-holdout-v1'
ACTIVE='routeage_2route'
COMPRESSED={'websearch1':(archive_windows.protocol,lab.MAX_SPC_BYTES,'compressed_sha256','fixed complete archive'),
            'financial2':(None,financial_archive.BYTES,None,'fixed 1 MiB range only')}
EXPANDED_CAP=15_000_000
ROW=re.compile(rb'[ \t]*([0-9]{1,18})[ \t]*,[ \t]*([0-9]{1,18})[ \t]*,[ \t]*([0-9]{1,18})[ \t]*,[ \t]*([RWrw])[ \t]*,[ \t]*([0-9]{1,12}\.[0-9]{1,12})[ \t]*\r?')

def protocol():
    with (HERE/'archive-block-holdout-protocol.json').open('rb') as f:raw=f.read(8193)
    if sha256(raw).hexdigest()!=PIN:raise ValueError('Holdout protocol bytes do not match the preregistration.')
    return json.loads(raw)

def load(source,path,ranges):
    docs,limit,field,scope=COMPRESSED[source]
    pin=docs()[field] if docs else financial_archive.PREFIX
    with path.open('rb') as f:raw=f.read(limit+1)
    if len(raw)>limit or (source=='financial2' and len(raw)!=limit) or lab.sha(raw)!=pin:
        raise ValueError('Wrong approved archive bytes; no substitute.')
    expanded=bz2.BZ2Decompressor().decompress(raw,max_length=EXPANDED_CAP)
    lines=expanded.split(b'\n')[:-1]
    if len(lines)<ranges[-1][1]:raise ValueError('Approved archive did not contain all fixed blocks.')
    prev=None
    for lo,hi in ranges:
        selected=lines[lo-1:hi];items=[]
        for line in selected:
            row=ROW.fullmatch(line)
            if not row:raise ValueError('Unexpected source metadata in a fixed block.')
            unit,addr,size,action,t=row.groups()
            stamp=Decimal(t.decode())
            if prev is not None and prev>stamp:raise ValueError('Source times out of order in fixed blocks.')
            prev=stamp
            items.append(('access' if action.upper()==b'R' else 'write',f'{int(unit)}:{int(addr)}'))
        events=lab.normalized(items)
        yield ({'source':source,'input_sha256':pin,'source_scope':scope,'rows_1_indexed':[lo,hi],
                'raw_selected_sha256':lab.sha(b'\n'.join(selected)+b'\n'),
                'ordinal_stream_sha256':lab.sha(lab.bytes_json(events)),'distinct_keys':len({k for _,k in events})},events)

def exact_pair(route,base):
    count=Counter()
    for (k1,x),(k2,y) in zip(route,base,strict=True):
        if k1!=k2:raise ValueError('Policies did not share the known-read denominator.')
        if k1:count[(x,y)]+=1
    return {'known':sum(count.values()),'both_success':count[(True,True)],
        'route_only':count[(True,False)],'baseline_only':count[(False,True)],'both_fail':count[(False,False)]}

def summarize(pairs):
    counts=[b for b in pairs if b['known']]
    n=len(counts)
    supports=[x['known'] for x in counts]
    diffs=[x['route_only']-x['baseline_only'] for x in counts]
    each=[F(100*d,k) for d,k in zip(diffs,supports)]
    def steps(seq):
        return [str(min(seq)),str(max(seq))] if seq else None
    loo=[]
    for i in range(n) if n>=3 else ():
        loo.append(F(100*(sum(diffs)-diffs[i]),sum(supports)-supports[i]))
    return dict(blocks_total=len(pairs),blocks_with_known_reads=n,known_reads=sum(supports),
         weighted_pp=str(F(100*sum(diffs),sum(supports))) if n else None,
         equal_block_pp=str(sum(each)/n) if n else None,
         finite_block_range_pp=steps(each),leave_one_supported_block_out_weighted_range_pp=steps(loo),
         interval_scope='Exact finite-sample sensitivity; no population confidence interval.')

def analyze(first,second):
    p=protocol(); observed=[]; rows=[]; timings=[]
    for src,path in [('websearch1',first),('financial2',second)]:
        for meta,events in load(src,path,p['ranges_for_each_source']):
            num=len(observed); observed.append({**meta,'events':len(events)})
            for slots in p['slots']:
                by={};metrics={}
                for arm in lab.ARMS:
                    exact=[]; t=perf_counter_ns()
                    score=lab.score(events,slots,arm,exactness=exact)
                    timings.append(dict(block=num,slots=slots,arm=arm,elapsed_ns=perf_counter_ns()-t,
                                         events=len(events),kind='single instrumented whole pass'))
                    if score['packed_bytes']!=6*slots+2:raise ValueError('Packed budgets were not equal.')
                    by[arm]=exact;metrics[arm]=score
                for arm in [*p['baselines'],*p['ablations']]:
                    pair=exact_pair(by[ACTIVE],by[arm])
                    if pair['known']!=metrics[arm]['known_reads'] or pair['route_only']+pair['both_success']!=metrics[ACTIVE]['exact_known'] or pair['baseline_only']+pair['both_success']!=metrics[arm]['exact_known']:
                        raise ValueError('Paired counts and scored evidence differ.')
                    rows.append(dict(block=num,source=src,slots=slots,arm=arm,**pair,
                       route_read_probes=metrics[ACTIVE]['read_slot_probes'],route_write_probes=metrics[ACTIVE]['write_slot_probes'],
                       baseline_read_probes=metrics[arm]['read_slot_probes'],baseline_write_probes=metrics[arm]['write_slot_probes'],
                       route_wrong_known=metrics[ACTIVE]['wrong_known'],baseline_wrong_known=metrics[arm]['wrong_known']))
    grouped=[]
    for src in COMPRESSED:
        for slots in p['slots']:
            for arm in [*p['baselines'],*p['ablations']]:
                subset=[x for x in rows if (x['source'],x['slots'],x['arm'])==(src,slots,arm)]
                if len(subset)!=6:raise ValueError('Missing the declared archive blocks.')
                grouped.append(dict(source=src,slots=slots,arm=arm,**summarize(subset)))
    content=dict(schema=SCHEMA,protocol_sha256=PIN,blocks=observed,per_block_matched=rows,summaries=grouped,
        locked_failure='Separate +10 percentage-point claim remains failed; nothing here changes that frozen result.',
        population_interval=None,record_scope='Finite archived read-only cold blocks; no outside request, model, deployment or representative sampling.')
    return {'result':content,'structural_sha256':lab.sha(lab.bytes_json(content)),'observed_timing':timings,
            'timing_scope':'Uncontrolled single instrumented per-block passes. Not confidence intervals, speedups or service latency.'}

def html(doc):
    e=lambda x:escape(str(x)) if x is not None else 'Unavailable'
    z=doc['result']
    rows=''.join('<tr>'+''.join(f'<td>{e(s[k])}</td>' for k in
        ('source','slots','arm','blocks_with_known_reads','known_reads','weighted_pp','equal_block_pp',
        'finite_block_range_pp','leave_one_supported_block_out_weighted_range_pp'))+'</tr>' for s in z['summaries'])
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\';style-src \'unsafe-inline\'">'
        '<title>A11 finite archive holdout</title><style>body{font:1rem system-ui;padding:1rem}th,td{padding:.4rem;text-align:left}div{overflow:auto}</style>'
        f"<main><h1>Paired finite archive holdout</h1><p>{e(z['locked_failure'])}</p><p>{e(z['record_scope'])}</p>"
        '<p>Point effects are exact fractions in percentage points. Unavailable is not zero. Omission and range fields describe finite archive sensitivity, not population intervals. The paired JSON preserves every sparse block.</p>'
        '<div tabindex="0" aria-label="Scrollable exact holdout summary"><table><caption>Same-source paired comparisons</caption><thead><tr>'+
        ''.join(f'<th scope="col">{x}</th>' for x in ('Source','Slots','Baseline / ablation','Supported blocks','Known reads','Read-weighted pp','Equal-block pp','Block effect range','Leave-one-out weighted range'))+
        f"</tr></thead><tbody>{rows}</tbody></table></div><p>Structural SHA-256: <code>{e(doc['structural_sha256'])}</code></p></main></html>")

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--websearch1',type=Path,required=True)
    p.add_argument('--financial2-prefix',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--html',type=Path)
    a=p.parse_args(argv)
    if (a.output.exists() or a.output.is_symlink() or a.html and
        (a.html.exists() or a.html.is_symlink() or a.html.resolve()==a.output.resolve())):p.error('Choose distinct new output paths.')
    try:
        record=analyze(a.websearch1,a.financial2_prefix)
        with a.output.open('xb') as f:f.write(lab.bytes_json(record)+b'\n')
        if a.html:
            with a.html.open('x',encoding='utf8') as f:f.write(html(record)+'\n')
    except (ValueError,OSError,EOFError) as e:p.error(str(e))
