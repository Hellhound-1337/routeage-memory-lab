"""Bounded deterministic cold-start projection of preregistered official input."""
import bz2
from decimal import Decimal
import hashlib
import io
import json
from pathlib import Path
import re
import workload_lab as lab

PIN='0be0fd9d429ef09f9ff87919db9764d452e16636e1c1cb31c2e17dac45872162'
SOURCE='https://traces.cs.umass.edu/docs/traces/storage/'
MAX_LINE=256
ROW_LIMIT=140_000
UNCOMPRESSED_LIMIT=15_000_000

def protocol():
    file=Path(__file__).with_name('later-spc-protocol.json')
    with file.open('rb') as f:raw=f.read(8193)
    if lab.sha(raw)!=PIN:raise ValueError('Later-window protocol SHA-256 mismatch')
    return json.loads(raw)

def windows(path):
    p=protocol()
    spans=[tuple(x) for x in p['windows']]
    selected=[[] for _ in spans]; digest=[hashlib.sha256() for _ in spans]
    with path.open('rb') as f:raw=f.read(lab.MAX_SPC_BYTES+1)
    if len(raw)>lab.MAX_SPC_BYTES or lab.sha(raw)!=p['compressed_sha256']:
        raise ValueError('Real archive SHA-256 mismatch')
    with bz2.BZ2File(io.BytesIO(raw),'rb') as reader:
        total=0;prev=None
        for n in range(1,spans[-1][1]+1):
            if n>ROW_LIMIT:raise ValueError('Too many archival rows')
            line=reader.readline(MAX_LINE+1)
            total+=len(line)
            if not line.endswith(b'\n') or len(line)>MAX_LINE or total>UNCOMPRESSED_LIMIT:
                raise ValueError('Archive exceeds logical bounds or has too few complete rows')
            for i,(lo,hi) in enumerate(spans):
                if n<lo or n>hi:continue
                fields=line.decode('ascii').strip().split(',')
                if len(fields)!=5:raise ValueError('Expected the documented five retained SPC fields')
                unit,addr,size,op,stamp=(v.strip() for v in fields)
                if (not all(re.fullmatch('[0-9]{1,18}',x) for x in (unit,addr,size))
                    or op not in ('R','W') or not re.fullmatch(r'[0-9]{1,12}\.[0-9]{1,12}',stamp)):
                    raise ValueError('Invalid held-out SPC record')
                t=Decimal(stamp)
                if prev is not None and t<prev:raise ValueError('Selected archival timestamps are out of order')
                prev=t
                selected[i].append(('access' if op=='R' else 'write',f'{int(unit)}:{int(addr)}'))
                digest[i].update(line)
    output=[]
    for i,((lo,hi),block,source_sum) in enumerate(zip(spans,selected,digest),1):
        rows=lab.normalized(block)
        assert len(rows)==hi-lo+1
        source=dict(kind='actual historical SPC start-address projection',license='CC BY 4.0',
              credit='Ken Bates (HP), Bruce McNutt (IBM), Storage Performance Council; UMass Trace Repository',
              source_url=SOURCE,compressed_sha256=p['compressed_sha256'],protocol_sha256=PIN,window_raw_sha256=source_sum.hexdigest(),
              rows_1_indexed=[lo,hi],events=len(rows),distinct_keys=len({k for _,k in rows}),
              scope='Later preregistered cold-start slices of one trace; sizes and times excluded. Not independent traces, comprehensive I/O audit or population evidence.')
        output.append((f'spc-later-{i}',None,rows,source))
    return output
