from pathlib import Path
import json,subprocess,sys,unittest
import paired_memory as p


class Paired(unittest.TestCase):
    def test_ordinal_truth_and_unwritten_refusal(self):
        rows=[("read",7,None,0,"hot-read"),("write",7,1,0,"hot-write"),("read",7,None,0,"repeated-read"),
              ("write",7,4,0,"hot-write"),("read",7,None,1,"prior-pool-read"),("read",50000,None,1,"never-written-read")]
        expected=[None,None,1,None,4,None]
        self.assertEqual(p.truth(rows),expected)
        for arm in p.ARMS:
            r=p.run(rows,expected,16,arm)
            self.assertEqual((r["counts"]["writes"],r["counts"]["reads"],r["counts"]["exact_hits"],r["counts"]["unwritten_reads"],r["counts"]["false_accept"]),(2,4,2,2,0))
            self.assertEqual(r["packed_bytes"],98)

    def test_actual_cli_controls_and_paired_hash(self):
        base=[sys.executable,"-B",str(Path(__file__).with_name("paired_memory.py"))]
        args=["--rounds","16","--seed","2","--hot-keys","8","--overlap","0","--capacity","16","--capacity","32"]
        first=subprocess.check_output(base+args,timeout=5)
        self.assertEqual(first,subprocess.check_output(base+args,timeout=5))
        r=json.loads(first)
        self.assertEqual(r["paired_streams"][0]["operations"],128)
        self.assertNotIn("overlap-read",r["paired_streams"][0]["operation_types"])
        self.assertEqual(r["paired_streams"][0]["operation_types"]["never-written-read"],16)
        timing=json.loads(subprocess.check_output(base+args+["--timing-repeats","2"],timeout=5))
        self.assertEqual(len(timing.pop("timing")["runs"]),8)
        self.assertEqual(timing,r)
        bad=subprocess.run(base+args+["--overlap","8"],capture_output=True,timeout=5)
        self.assertEqual((bad.returncode,bad.stdout),(2,b""))
