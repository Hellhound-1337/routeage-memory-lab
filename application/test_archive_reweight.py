from fractions import Fraction as F
from itertools import product
import unittest
import archive_reweight as r

class Reweight(unittest.TestCase):
    def test_small_ordered_brute_oracle_and_zero_draws(self):
        pairs=[(8,2),(0,0),(3,-2)]
        draws=[]
        undefined=0
        for a in product(range(len(pairs)),repeat=len(pairs)):
            den=sum(pairs[i][0] for i in a)
            if den:draws.append(F(100*sum(pairs[i][1] for i in a),den))
            else:undefined+=1
        draws.sort()
        oracle=[str(next(v for i,v in enumerate(draws,1) if i>=q*len(draws))) for q in (F(1,40),F(39,40))]
        result=r.interval(pairs)
        self.assertEqual(result['exploratory_p02_5_p97_5_weighted_pp'],oracle)
        self.assertEqual(result['defined_draws'],len(draws))
        self.assertEqual(result['undefined_zero_denominator_draws'],undefined)

    def test_six_sparse_retained_no_artificial_effect(self):
        result=r.interval([(0,0)]*6)
        self.assertEqual(result['blocks_in_design'],6)
        self.assertEqual(result['defined_draws'],0)
        self.assertEqual(result['undefined_zero_denominator_draws'],46656)
        self.assertIsNone(result['exploratory_p02_5_p97_5_weighted_pp'])
        with self.assertRaises(ValueError):r.derive({'result':{'schema':'a11-archive-block-holdout-v1'}})
