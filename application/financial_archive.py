"""Fixed alternate licensed partial archive; read-only, no acquisition code."""
import bz2
from hashlib import sha256
from decimal import Decimal
import json
from pathlib import Path
import re
import workload_lab as lab

NAME='financial2-range-protocol.json'
PIN='5a52fce694ef0e3dd183e587b00fe916a0c8da35107e8e2929c0fd8cadfc7e70'
PREFIX='fb4068a5feafc685c8e9605fd7095ae7f26aee452a273618cf1e2a884f1f59db'
BYTES=1048576
LIMIT=14_000_000

def protocol():
    p=Path(__file__).with_name(NAME)
    with p.open('rb') as f:raw=f.read(8193)
    if lab.sha(raw)!=PIN:raise ValueError('Financial2 protocol SHA-256 mismatch')
    return json.loads(raw)

def windows(path):
    p=protocol()
    with path.open('rb') as f: raw=f.read(BYTES+1)
    if len(raw)!=BYTES or lab.sha(raw)!=PREFIX:raise ValueError('Financial2 compressed range SHA-256 mismatch')
    data=bz2.BZ2Decompressor().decompress(raw,max_length=LIMIT+1)
    if len(data)>LIMIT:raise ValueError('Financial2 decoded prefix exceeds scope')
    records=data.split(b'\n')[:-1]
    if len(records)<p['windows'][-1][1]:raise ValueError('Not enough complete Financial2 records')
    results=[];prev=None
    for i,(start,end) in enumerate(p['windows'],1):
        chunk=records[start-1:end]; projection=[]; h=sha256()
        for line in chunk:
            fields=[x.strip() for x in line.decode('ascii').split(',')]
            if len(fields)!=5:raise ValueError('Financial2 accepts only standard fields')
            unit,lba,size,opcode,token=fields
            if (not all(re.fullmatch('[0-9]{1,18}',x) for x in (unit,lba,size))
                or opcode.upper() not in ('R','W') or not re.fullmatch(r'[0-9]{1,12}\.[0-9]{1,12}',token)):
                raise ValueError('Financial2 accepted only strictly numeric SPC data and read/write op')
            t=Decimal(token)
            if prev is not None and t<prev:raise ValueError('Financial2 selected timestamps decreased')
            prev=t
            projection.append(('access' if opcode.upper()=='R' else 'write',f'{int(unit)}:{int(lba)}'))
            h.update(line+b'\n')
        events=lab.normalized(projection)
        source=dict(kind='actual historical Financial2 SPC compressed-prefix sample',license='CC BY 4.0',
                   credit='Ken Bates (HP), Bruce McNutt (IBM), Storage Performance Council; UMass Trace Repository',
                   source_url=p['source_url'],compressed_range_bytes=BYTES,compressed_range_sha256=PREFIX,protocol_sha256=PIN,
                   window_raw_sha256=h.hexdigest(),rows_1_indexed=[start,end],events=len(events),
                   distinct_keys=len({k for _,k in events}),
                   scope='Preregistered cold-start slices from a capped prefix, never a full trace. Workload-local integer offsets remapped; no original addresses exported. No population interval.')
        results.append((f'spc-financial2-{i}',None,events,source))
    return results
