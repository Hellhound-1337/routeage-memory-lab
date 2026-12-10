"""Portable SHA-256 verification for the private standalone candidate."""
from pathlib import Path
from hashlib import sha256
import json,re

root=Path(__file__).resolve().parent
data=json.loads((root/'MANIFEST.json').read_bytes())
expected=data['sha256']
for name,digest in expected.items():
    if not re.fullmatch(r'[A-Za-z0-9_./-]+',name) or any(x in ('','.','..') for x in name.split('/')):
        raise SystemExit('Invalid manifest path.')
    file=root/name
    if file.is_symlink() or not file.is_file():
        raise SystemExit('Missing or linked file: '+name)
    if sha256(file.read_bytes()).hexdigest()!=digest:raise SystemExit('Mismatch: '+name)
print(f"Verified {len(expected)} exact private files for {data['commit']}.")
