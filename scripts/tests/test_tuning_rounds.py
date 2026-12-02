"""Exercise the CLI across independent processes, retries, and multiple optimization rounds."""
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from optimization_claim import assign_direction


SCRIPTS = Path(__file__).resolve().parents[1]
RUNNER = """import argparse,json
from pathlib import Path
from hashlib import sha256
p = argparse.ArgumentParser()
p.add_argument('--cpu-run', action='store_true')
p.add_argument('--run-dir', type=Path)
p.add_argument('--manifest', type=Path)
a = p.parse_args()
assert a.cpu_run
cells = []
for key, score in json.loads(a.manifest.read_text()).items():
    path = a.run_dir / (key + '.json')
    path.write_text(json.dumps({'execution_provenance': {'loaded_hardware_ids': ['card'],
        'performance_timing_status': 'projected_by_midlayer'},'main_chain_status':{'status':'executed'},
        'metrics':{'output_token_throughput_per_s':score,'requests':{'r':{'ttft_s':score / 1000}}}}))
    cells.append({'cell_id':key,'status':'success' if score else 'unsupported','output':str(path)})
(a.run_dir / 'run_summary.json').write_text(json.dumps({'version':9,'mode':'cpu_run','cells':cells,
    'manifest_sha256':sha256(a.manifest.read_bytes()).hexdigest()}))
"""


class RoundTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "sim"
        runner = self.repo / "scripts/experiments/run_serving_experiments.py"
        runner.parent.mkdir(parents=True)
        runner.write_text(RUNNER)
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        subprocess.run(["git", "-C", self.repo, "add", "."], check=True)
        subprocess.run(["git", "-C", self.repo, "-c", "user.name=test", "-c", "user.email=test@example.org",
                        "commit", "-qm", "fixture"], check=True)
        self.conditions = dict(model="model", resource_budget="card", workload="fixed", measurement="C8")
        self.metric = "output_token_throughput_per_s"
        self.attempt = 0

    def cli(self, study, *args, error=None):
        proc = subprocess.run([sys.executable, SCRIPTS / "predict_serving.py", "--db", self.root / "results",
                               "--study", study, *args], capture_output=True, text=True)
        if error:
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn(error, proc.stderr)
        else:
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return json.loads(proc.stdout)

    def predict(self, iteration, candidates, *, error=None, task="task", altered=None):
        self.attempt += 1
        plan = self.root / "plan"
        manifest = self.root / "manifest"
        versions = {k: hashlib.sha256(k.encode()).hexdigest() for k in candidates}
        if altered:
            versions[altered] = "0" * 64
        plan.write_text(json.dumps(dict(task=task, iteration=iteration, hardware_id="card", framework="v1",
            topology="single", metric=self.metric, conditions=self.conditions, versions=versions,
            mechanisms={k: k for k in candidates})))
        manifest.write_text(json.dumps(candidates))
        return self.cli(f"{task}-{iteration}", "predict", "--tuning-round", "--repo", self.repo,
                        "--manifest", manifest, "--plan", plan, "--run-dir",
                        self.repo / "experiment_logs" / str(self.attempt), error=error)

    def test_rounds_replay_and_advance_only_after_validation(self):
        first = dict(a=90, b=80, c=80, d=40, e=30, f=20)
        second = dict(b=80, c=80, g=85, h=70, i=60, j=50)
        report = self.predict(1, first)
        self.assertEqual(report["top3"], ["a","b","c"])
        self.assertEqual(report["benchmark"], "a")
        self.assertEqual(report, self.predict(1, first))
        self.predict(2, second, error="finish the previous")
        evidence = self.root / "report"
        evidence.write_text("Hardware comparison and correctness passed.")
        finish = ["finish", "--candidate", "a", "--verdict", "accepted", "--evidence", evidence]
        self.cli("task-1", *finish, error="observation first")
        bench = self.root / "bench"
        for candidate in ("b", "a"):
            bench.write_text(json.dumps(dict(variant=candidate, conditions=self.conditions,
                profiler_enabled=False, runs=[dict(total=5, successful=5, metrics={self.metric:75})])))
            self.cli("task-1", "observe", "--candidate", candidate, "--benchmark", bench,
                     error="only the frozen" if candidate == "b" else None)
        self.assertEqual(self.cli("task-1", *finish), self.cli("task-1", *finish))
        self.predict(2, dict(b=80, c=80, d=40, h=70, i=60, j=50), error="previously unseen")
        self.predict(2, second, altered="b", error="retain their frozen")
        self.assertEqual(self.predict(2, second)["carry"], ["b","c"])
        self.cli("task-2", "finish", "--candidate", "g", "--verdict", "validation_failed", "--evidence", evidence)
        self.assertEqual(self.predict(3, dict(b=80,c=80,k=110,l=95,m=94,n=85))["top3"], ["k","l","m"])

    def test_latency_and_incomplete_forecasts(self):
        self.metric = "mean_ttft_ms"
        first = dict(a=6,b=5,c=4,d=3,e=2,f=1)
        self.predict(1, dict(first, f=0), error="missing forecasts")
        self.predict(1, dict(a=6,b=5,c=4,d=3,e=2), error="six distinct candidates")
        self.assertEqual(self.predict(1, first)["top3"], ["f","e","d"])

    def test_exclusive_direction_across_tasks_and_recovery(self):
        path = self.root / "claims"
        with sqlite3.connect(path) as db:
            assign_direction(db, "fusion", "A")
        with sqlite3.connect(path) as db:
            self.assertEqual(assign_direction(db, "fusion", "A")["owner"], "A")
            with self.assertRaises(ValueError):
                assign_direction(db, "fusion", "B")
            assign_direction(db, "scheduling", "B")
            assign_direction(db, "fusion", "wrong-owner", release=True)
            self.assertEqual(assign_direction(db, "fusion", "A")["owner"], "A")
            assign_direction(db, "fusion", "A", release=True)
            self.assertEqual(assign_direction(db, "fusion", "C")["owner"], "C")
