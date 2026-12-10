import bz2
import csv
from hashlib import sha256
from itertools import islice
import os
from pathlib import Path
import unittest
import archive_windows as a
import evidence_reader as e
import visual_lab as v

class LaterArchive(unittest.TestCase):
    def test_exact_preregistration_and_require_source(self):
        self.assertEqual(a.protocol()['windows'],[[32769,34816],[65537,67584],[131073,133120]])
        with self.assertRaises(ValueError):v.benchmark({'mode':'spc-later','capacities':[64]},later=[object()])
        with self.assertRaises(ValueError):v.benchmark({'mode':'spc-later','capacities':[16,64,128]})

    def test_authored_evidence_is_same_three_arms(self):
        r=e.report()
        self.assertEqual([x['counts']['hits'] for x in r],[3,4,4])
        html=e.page().decode()
        self.assertIn('No admitted exact record',html)
        self.assertIn('/bench.css',html)
        self.assertNotIn('<script',html)

    @unittest.skipUnless(os.environ.get('A11_TEST_SPC'),'approved archive is not packaged')
    def test_actual_separate_projection_oracle_and_sparse_facts(self):
        path=Path(os.environ['A11_TEST_SPC'])
        items=a.windows(path)
        spans=[(32769,34816),(65537,67584),(131073,133120)]
        for (start,end),item in zip(spans,items):
            with bz2.open(path,'rb') as f: sample=list(islice(f,start-1,end))
            parsed=list(csv.reader(x.decode('ascii') for x in sample))
            self.assertEqual(len({(int(x[0]),int(x[1])) for x in parsed}),2048)
            self.assertEqual(item[-1]['window_raw_sha256'],sha256(b''.join(sample)).hexdigest())
            self.assertEqual(tuple(x[0] for x in item[2]),tuple('access' if x[3]=='R' else 'write' for x in parsed))
        doc=v.benchmark({'mode':'spc-later','capacities':[16,64,128]},later=items)
        self.assertEqual(len(doc['results']['runs']),54)
        self.assertTrue(all(x['known_reads']==0 and x['known_exact_rate'] is None for x in doc['results']['runs']))
        self.assertTrue(all(x['pairs']==0 and x['mean_known_delta_pp'] is None and x['bootstrap_95_pct_seed_interval_pp'] is None for x in doc['results']['comparisons']))
