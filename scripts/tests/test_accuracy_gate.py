"""Exercise the accuracy gate with isolated EvalScope CLI report fixtures."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

GATE = Path(__file__).resolve().parents[1] / "templates/shared/client/accuracy_gate.py"


class AccuracyGateTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.baseline = Path(folder.name) / "baseline.json"

    def run_gate(self, payload, *extra, status=0):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tool = root / "evalscope"
            tool.write_text("#!" + sys.executable + """
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
assert args[:3] == ['eval','--model','kimi']
assert args[args.index('--eval-type')+1] == 'openai_api'
assert '--ignore-errors' not in args
path = Path(args[args.index('--work-dir')+1])/'test-run'/'reports'/'kimi'/'vstar_bench.json'
path.parent.mkdir(parents=True)
path.write_text(os.environ['REPORT'])
sys.exit(int(os.environ['STATUS']))
""")
            tool.chmod(0o755)
            cmd = [sys.executable,str(GATE),"--model","kimi","--dataset","vstar_bench","--api-url",
                   "http://example.invalid/v1","--expected","191","--baseline-file",str(self.baseline),"--output",str(root),*extra]
            result = subprocess.run(cmd, env=dict(os.environ,PATH=tmp+os.pathsep+os.environ["PATH"],
                                    REPORT=json.dumps(payload),STATUS=str(status)), capture_output=True)
            decision = json.loads(next(root.glob("accuracy-*/decision.json")).read_text())
            self.assertEqual(result.returncode == 0, decision["passed"])
            return decision

    def test_frozen_baseline_and_regression(self):
        metric = dict(name="mean_acc",num=191,score=.68)
        payload = dict(dataset_name="vstar_bench", model_name="kimi", metrics=[metric])
        self.assertFalse(self.run_gate(payload)["passed"])
        self.assertFalse(self.run_gate(payload,"--mode","baseline",status=1)["passed"])
        self.assertTrue(self.run_gate(payload,"--mode","baseline")["passed"])
        metric["score"] = .66
        self.assertTrue(self.run_gate(payload)["passed"])
        metric["score"] = .65
        self.assertFalse(self.run_gate(payload)["passed"])
        self.assertFalse(self.run_gate(payload,"--mode","baseline")["passed"])
        metric.update(score=.70,num=190)
        self.assertFalse(self.run_gate(payload)["passed"])

    def test_v2_uses_primary_metric_and_checks_completion(self):
        identity = dict(name="accuracy",aggregation="mean",dimensions={})
        payload = dict(schema_version=2,primary_metric_identity=identity,dataset_name="vstar_bench",
                       model_name="kimi",metrics=[dict(identity=identity,num=191,score=.9)])
        self.assertTrue(self.run_gate(payload,"--mode","baseline")["passed"])
        payload["execution_summary"] = dict(requested=191,succeeded=190,errored=1,incomplete=True)
        self.assertFalse(self.run_gate(payload)["passed"])
