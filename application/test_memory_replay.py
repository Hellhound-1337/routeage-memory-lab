import json,subprocess,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parent
class MemoryDemo(unittest.TestCase):
 def run_cli(self,*args):
    return subprocess.check_output([sys.executable,"-B","memory_replay.py",*args],cwd=ROOT,timeout=10)
 def test_actual_chronology_and_abstentions(self):
    a=self.run_cli();self.assertEqual(a,self.run_cli())
    d=json.loads(a);self.assertEqual(d["capacity_slots"],16)
    for r in d["runs"]:
      k=r["arm"]; by={q["step"]:q for q in r["chronology"]}
      self.assertEqual(sorted(by),list(range(1,16)))
      self.assertEqual(r["logical_kernel_bytes"],98)
      self.assertEqual(by[9]["citation"],"fictional-log/arrival#L1")
      self.assertEqual(by[15]["citation"],"fictional-log/arrival-correction#L10")
      self.assertEqual(by[15]["quote"],"The fair opening moved to 09:30.")
      self.assertEqual(by[13]["status"],"abstain")
      self.assertIsNone(by[13]["citation"])
      self.assertIsNone(by[13]["quote"])
      if k=="routeage_2route":
        self.assertEqual(by[10]["evicted_keys"],["workshop-table"])
        self.assertEqual((by[11]["status"],by[11]["citation"],by[11]["quote"]),("abstain",None,None))
        self.assertTrue(by[11]["prior_write"])
      else:
        self.assertEqual(by[11]["citation"],"fictional-log/layout#L2")
      self.assertEqual(json.loads(self.run_cli("--arm",k))["runs"],[r])
