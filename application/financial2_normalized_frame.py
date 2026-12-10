"""Score only the separately authorized exact virtual conforming archive prefix."""
import argparse,json
from pathlib import Path
import financial2_whole_frame as original
import workload_lab as lab

HERE=Path(__file__).resolve().parent
PIN='bb58726bd4e10dbbadc8bce9de1d2edcd02b8b84fd7bef80d1805c4b9d61e34f'

def authorization():
    with (HERE/'FINANCIAL2-AUTHORIZED-NORMALIZED-FRAME.json').open('rb') as f:raw=f.read(16385)
    if lab.sha(raw)!=PIN:raise ValueError('Exact independently documented normalized frame was not admitted.')
    frame=json.loads(raw)
    n=frame['normalized_prefix_source_last_ordinal']; omission=frame['omitted_physical_terminal_shape']
    if not (frame['source_compressed_sha256']==original.SOURCE and frame['whole_frame_protocol_sha256']==original.PIN
        and frame['normalized_prefix_source_first_ordinal']==1 and n==3699194 and n+1==frame['source_physical_lines']
        and omission=={'physical_ordinal':n+1,'shape_only':'two fields, newline terminated','line_bytes':4}
        and frame['source_decompressed_bytes']-frame['normalized_prefix_decompressed_bytes']==4
        and frame['source_reads']+frame['source_writes']==n and frame['omitted_physical_lines']==1
        and frame['follow_on_decompressed_bytes']==0 and frame['bzip2_eof_no_trailing_bytes'] is True
        and frame['original_census_refusal_preserved'] is True and frame['format_validation_before_sampling'] is True):
        raise ValueError('Normalized-only narrow admission coverage is not valid.')
    return frame

def analyze(path):
    admitted=authorization();p=original.protocol()
    raw=original.actual_bytes(path,p)
    # The independently consumed exact compressed stream is already bound by
    # SHA-256. Never parse/use its omitted terminal row as an I/O command.
    cover={'complete_rows':admitted['normalized_prefix_source_last_ordinal'],
           'expanded_bytes':admitted['normalized_prefix_decompressed_bytes'],
           'source_reads':admitted['source_reads'],'source_writes':admitted['source_writes'],
           'first_relative_seconds':admitted['first_relative_seconds'],
           'last_relative_seconds':admitted['last_relative_seconds']}
    return original.score_frame(raw,p,cover,
        authorized_virtual_frame={'descriptor_sha256':PIN,'whole_original_sha256':admitted['source_compressed_sha256'],
          'conforming_prefix_decompressed_sha256':admitted['normalized_prefix_sha256'],
          'approved_rows_1_indexed':[1,cover['complete_rows']],'omitted_single_physical_terminal_ordinal':admitted['source_physical_lines'],
          'interpretation':'Exact separately authorized virtual input frame only; original whole-file five-field census still rejects this fixed source.'})

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--financial2',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args(argv)
    if a.output.exists() or a.output.is_symlink():p.error('Choose a new output path.')
    try:
        report=analyze(a.financial2)
        with a.output.open('xb') as f:f.write(lab.bytes_json(report)+b'\n')
    except (OSError,EOFError,ValueError) as e:p.error(str(e))
