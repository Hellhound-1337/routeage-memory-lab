import json,os
from pathlib import Path
import unittest
import financial2_whole_frame as f

class Frame(unittest.TestCase):
    def test_frozen_frame_disjoint_ordinal_groups_and_prior_exclusions(self):
        p=f.protocol();n=4_000_000
        cover,blocks=f.selection(n,p)
        self.assertEqual(len(blocks),24)
        for h in cover['strata']:
            self.assertEqual(h['sampled_blocks'],3)
            self.assertGreater(h['population_blocks'],3)
        prev_end=0
        for row in blocks:
            a,b=row['held_first'],row['held_last']
            self.assertGreater(a,prev_end);prev_end=b
            self.assertEqual(row['held_first']-row['warm_first'],8192)
            self.assertFalse(any(x<=b and a<=y for x,y in p['prior_used_held_rows']))
        self.assertEqual(f.selection(n,p),(cover,blocks))

    def test_design_weighting_ratio_and_sparse_handling(self):
        plan=[dict(stratum=0,sampled_blocks=2,population_blocks=10),dict(stratum=1,sampled_blocks=2,population_blocks=90)]
        rows=[dict(stratum=0,known=10,route_only=5,baseline_only=0)]*2
        rows.extend([dict(stratum=1,known=20,route_only=0,baseline_only=3)]*2)
        a=f.inference(plan,rows,2048)
        self.assertAlmostEqual(a['weighted_pp'],100*(-2.2/19))
        self.assertEqual(a['linearized_se_pp'],0)
        self.assertEqual(a['conservative_simultaneous_95_pp'],[-100,100])
        self.assertIsNone(f.inference(plan,[{**r,'known':0,'route_only':0,'baseline_only':0} for r in rows],2048)['weighted_pp'])

    @unittest.skipUnless(os.environ.get('A11_FINANCIAL_FRAME_ACTUAL'),'approved exact real aggregate not included')
    def test_frozen_actual_design_and_no_unsupported_promotion(self):
        doc=json.loads(Path(os.environ['A11_FINANCIAL_FRAME_ACTUAL']).read_bytes())
        result=doc['result'];p=f.protocol()
        frame,selected=f.selection(result['coverage']['complete_rows'],p)
        self.assertEqual(result['frame'],frame)
        self.assertEqual(f.lab.sha(f.lab.bytes_json(result)),doc['structural_sha256'])
        self.assertEqual([x['grid_block'] for x in result['blocks']],[x['grid_block'] for x in selected])
        self.assertEqual(len(result['policies']),144)
        for target in result['matched_blocks']:
            self.assertEqual(target['known'],sum(target[k] for k in ('both_success','both_fail','route_only','baseline_only')))
        for row in result['design_summaries']:
            source=[x for x in result['matched_blocks'] if row['arm']==x['arm']]
            self.assertEqual({k:v for k,v in row.items() if k!='arm'},f.inference(frame['strata'],source,p['held_block_rows']))
