"""Exploratory deterministic paired-block reweighting; not a population CI."""
import argparse
from collections import Counter
from fractions import Fraction
import json
from itertools import product
from math import factorial, prod
from pathlib import Path
import archive_block_holdout as h
import workload_lab as lab

MAX_DOC=1_000_000
CUTS=(Fraction(1,40),Fraction(39,40))

def compositions(total,n):
    if not n>0:raise ValueError('Composition requires positive block count.')
    if n==1:
        yield (total,)
        return
    for k in range(total+1):
        for tail in compositions(total-k,n-1):yield (k,*tail)

def interval(pairs):
    if not 1<=len(pairs)<=6 or any(type(k) is not int or type(d) is not int or not 0<=k<=1024 or abs(d)>k for k,d in pairs):
        raise ValueError('Expected known/paired outcomes from fixed bounded blocks.')
    n=len(pairs); scores=Counter(); undefined=0
    for ws in compositions(n,n):
        mult=factorial(n)//prod(factorial(w) for w in ws)
        den=sum(w*k for w,(k,d) in zip(ws,pairs,strict=True))
        if den==0:
            undefined+=mult;continue
        num=sum(w*d for w,(k,d) in zip(ws,pairs,strict=True))
        scores[Fraction(100*num,den)]+=mult
    valid=n**n-undefined
    assert sum(scores.values())==valid
    bounds=[]
    for q in CUTS if valid else ():
        mass=0
        for effect,weight in sorted(scores.items()):
            mass+=weight
            if mass>=valid*q:
                bounds.append(str(effect));break
    return {'blocks_in_design':n,'ordered_draws':n**n,'defined_draws':valid,'undefined_zero_denominator_draws':undefined,
            'exploratory_p02_5_p97_5_weighted_pp':bounds or None}

def derive(source):
    doc=source.get('result')
    if (not isinstance(doc,dict) or doc.get('schema')!=h.SCHEMA or doc.get('protocol_sha256')!=h.PIN
        or lab.sha(lab.bytes_json(doc))!=source.get('structural_sha256') or doc.get('population_interval') is not None):
        raise ValueError('Require a complete hash-matched predeclared holdout result.')
    rows=doc.get('per_block_matched')
    blocks=doc.get('blocks')
    p=h.protocol()
    combinations=list(product(h.COMPRESSED,p['slots'],[*p['baselines'],*p['ablations']]))
    expected=len(combinations)*6
    if not isinstance(rows,list) or len(rows)!=expected or not isinstance(blocks,list) or len(blocks)!=12:
        raise ValueError('Incomplete archive holdout aggregate.')
    observed={}
    for pair in rows:
        if not isinstance(pair,dict):raise ValueError('Invalid aggregate cell.')
        b=pair['block']; combo=tuple(pair[key] for key in ('source','slots','arm'))
        if (type(b) is not int or not 0<=b<12 or combo not in combinations or combo[0]!=blocks[b]['source']
            or tuple(blocks[b]['rows_1_indexed'])!=tuple(p['ranges_for_each_source'][b%6]) or (combo,b) in observed):
            raise ValueError('Missing, extra or repeated matched block.')
        fields=[pair[k] for k in ('known','route_only','baseline_only','both_success','both_fail')]
        if any(type(k) is not int or not 0<=k<=1024 for k in fields) or fields[0]!=sum(fields[1:]):
            raise ValueError('Invalid paired outcomes/count support.')
        observed[combo,b]=(fields[0],fields[1]-fields[2])
    summaries=[]
    for combo in combinations:
        src,slots,arm=combo
        offset=0 if src=='websearch1' else 6
        result=interval([observed[combo,b] for b in range(offset,offset+6)])
        summaries.append(dict(source=src,slots=slots,arm=arm,**result))
    measures={'schema':'a11-block-reweight-exploratory-v1','parent_structural_sha256':source['structural_sha256'],
        'results':summaries,'population_confidence_interval':None,
        'scope':'Post-protocol exploration. Exact finite empirical whole-block reweighting; draws contain six equally weighted block picks with replacement separately per source. Undefined zero-denominator draws are counted, not imputed. Percentiles are conditional on a valid denominator. Not a population CI, representative sample, or substitute for preregistered leave-one-block-out. No inputs or outcomes were redrawn or excluded.'}
    return {'exploratory':measures,'exploratory_sha256':lab.sha(lab.bytes_json(measures))}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',required=True,type=Path)
    p.add_argument('--output',required=True,type=Path)
    args=p.parse_args(argv)
    try:
        if args.output.exists() or args.output.is_symlink():raise ValueError('Choose a new output path.')
        with args.input.open('rb') as f:raw=f.read(MAX_DOC+1)
        if len(raw)>MAX_DOC:raise ValueError('Aggregate exceeds bounded size.')
        source=json.loads(raw)
        if not isinstance(source,dict):raise ValueError('Require the matched result document.')
        payload=derive(source)
        with args.output.open('xb') as f:f.write(lab.bytes_json(payload)+b'\n')
    except (OSError,ValueError,TypeError,KeyError,IndexError,RecursionError) as e:p.error(str(e))
