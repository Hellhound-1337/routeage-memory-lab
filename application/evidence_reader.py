"""User-readable, same-fixture exact-key evidence chronology; no model."""
import json
from html import escape
from hashlib import sha256
import memory_replay as replay

def report():
    with replay.FIXTURE.open('rb') as f:raw=f.read(8193)
    if len(raw)>8192 or sha256(raw).hexdigest()!=replay.PIN:
        raise ValueError('Authored evidence fixture pin mismatch')
    data=json.loads(raw)
    return [replay.replay(data,arm) for arm in replay.ARMS]

def page():
    sections=[]
    for r in report():
        rows=[]
        for x in r['chronology']:
            if x['operation']!='read':continue
            fields=[str(x['step']),x['key'],x['status'],x['citation'] or 'Unavailable',x['quote'] or 'No admitted exact record']
            rows.append('<tr><th scope="row">'+escape(fields[0])+'</th>'+''.join('<td>'+escape(z)+'</td>' for z in fields[1:])+'</tr>')
        sections.append(f'''<section><h2>{escape(r["arm"])}</h2>
<p>{r["counts"]["hits"]}/{r["counts"]["reads"]} exact hits; {r["kernel_read_probes"]} read slot inspections. The fixed cache uses {r["logical_kernel_bytes"]} packed bytes.</p>
<div class="table" tabindex="0" role="region" aria-label="Scrollable exact read chronology"><table><caption>Read attempts in the same authored sequence</caption>
<thead><tr><th scope="col">Step</th><th scope="col">Exact key</th><th scope="col">Result</th><th scope="col">Citation</th><th scope="col">Fixture quote</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div></section>''')
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>A11 Exact-key evidence reader</title><link rel="stylesheet" href="/bench.css"></head>
<body><main><nav><a href="/">Return to benchmark workbench</a></nav><h1>Exact-key evidence reader</h1>
<p>Authored fictional scenario. Compare the same small evidence chronology under three cache policies. A miss abstains rather than searching for or inventing a quote. An explicit later write can restore a new quote and citation.</p>
<p>No model, free-form query, personal or agent records, cross-session storage or external action. This is not performance evidence. Quote storage and diagnostic scans sit outside the packed cache budget and probe totals.</p>{''.join(sections)}</main></body></html>'''.encode()
