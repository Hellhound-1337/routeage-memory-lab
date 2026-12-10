import json,os
from pathlib import Path
import unittest
import financial2_normalized_frame as a
import financial2_whole_frame as original

class NormalizedFrame(unittest.TestCase):
    def test_exact_single_omission_and_no_arbitrary_input(self):
        d=a.authorization()
        self.assertEqual(d['omitted_physical_lines'],1)
        self.assertEqual(d['source_physical_lines'],3699195)
        self.assertEqual(d['follow_on_decompressed_bytes'],0)
        with self.assertRaises(ValueError):a.analyze(Path(__file__))

    def test_original_whole_census_still_refuses_nonconforming_tail(self):
        import bz2
        # Structural only, not the value of the real rejected line.
        sample=b'0,1,4096,R,0.0\n1,2\n'
        with self.assertRaisesRegex(ValueError,'Nonstandard metadata'):
            original.census(bz2.compress(sample),original.protocol())

    @unittest.skipUnless(os.environ.get('A11_FINANCIAL_FRAME_ACTUAL'),'actual authorized virtual frame result not packaged')
    def test_actual_all_samples_fixed_and_no_hidden_drop(self):
        data=json.loads(Path(os.environ['A11_FINANCIAL_FRAME_ACTUAL']).read_bytes())
        out=data['result']
        self.assertEqual(a.PIN,out['authorized_virtual_frame']['descriptor_sha256'])
        self.assertEqual(a.original.PIN,out['protocol_sha256'])
        self.assertEqual(out['authorized_virtual_frame']['omitted_single_physical_terminal_ordinal'],3699195)
        self.assertEqual(len(out['blocks']),24)
        self.assertEqual(len(out['policies']),144)
        frame,selection=original.selection(3699194,original.protocol())
        self.assertEqual(out['frame'],frame)
        self.assertEqual([x['grid_block'] for x in out['blocks']],[x['grid_block'] for x in selection])
        self.assertEqual(original.lab.sha(original.lab.bytes_json(out)),data['structural_sha256'])
