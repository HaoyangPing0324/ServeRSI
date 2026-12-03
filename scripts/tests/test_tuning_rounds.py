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
from predict_serving import check_manifest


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
for cell in json.loads(a.manifest.read_text())["cells"]:
    key, score = cell["id"], cell["simulation"]["max-batched-tokens"]
    path = a.run_dir / (key + '.json')
    path.write_text(json.dumps({'execution_provenance': {'loaded_hardware_ids': ['card'],
        'performance_timing_status': 'projected_by_midlayer'},'main_chain_status':{'status':'executed'},
        'metrics':{'output_token_throughput_per_s':score,'requests':{'r':{'ttft_s':score / 1000,'tpot_s':score / 2000}}}}))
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

    def predict(self, iteration, candidates, *, error=None, task="task", altered=None, **extra):
        self.attempt += 1
        plan = self.root / "plan"
        manifest = self.root / "manifest"
        versions = {k: hashlib.sha256(k.encode()).hexdigest() for k in candidates}
        if altered:
            versions[altered] = "0" * 64
        plan.write_text(json.dumps(dict(task=task, iteration=iteration, hardware_id="card", framework="v1",
            topology="single", metric=self.metric, conditions=self.conditions, versions=versions,
            mechanisms={k: k for k in candidates}, **extra)))
        manifest.write_text(json.dumps({"version": 9, "cells": [
            {"id": k, "simulation": {"max-batched-tokens": score, "max-requests": i + 1}}
            for i, (k, score) in enumerate(candidates.items())]}))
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

    def test_failure_then_measured_round_with_retries(self):
        from tests.test_accuracy_gate import AccuracyGateTests
        from tests.test_benchmark_modes import BenchmarkModeTests, PROJECTS

        gate = AccuracyGateTests()
        shell = BenchmarkModeTests()
        for fixture in (gate, shell):
            fixture.setUp()
            self.addCleanup(fixture.doCleanups)
        metric = dict(name="mean_acc", num=191, score=.8)
        payload = dict(dataset_name="vstar_bench", model_name="kimi", metrics=[metric])
        self.conditions["model"] = "kimi"
        self.assertTrue(gate.run_gate(payload, "--mode", "baseline")["passed"])

        def planner(command, data):
            path = self.root / "planner.json"
            path.write_text(json.dumps(data))
            return json.loads(subprocess.check_output([sys.executable, SCRIPTS / "measurement_planner.py",
                "--db", self.root / "results", command, path]))

        states = [dict(p=.5, signal=k, utility={k:1, other:0}) for k, other in [("a","b"),("b","a")]]
        action = dict(kind="benchmark", cards=1, seconds=60, resources=["card"], tasks={"task":{"scenarios":states}})
        for i, candidates in enumerate([dict(a=90,b=80,c=70,d=60,e=50,f=40),
                                        dict(b=80,c=70,g=95,h=65,i=55,j=45)], 1):
            study = f"task-{i}"
            frozen = self.predict(i, candidates)
            k = frozen["benchmark"]
            reservation = dict(project="fixture", epoch=study, budget_card_hours=1, actions={k:action})
            self.assertEqual(planner("reserve", reservation)["id"], k)
            metric["score"] = .7 if i == 1 else .79
            decision = gate.run_gate(payload)
            self.assertEqual(decision["passed"], i == 2)
            calls = shell.run_body(PROJECTS[0], "tuning", gate_status=int(not decision["passed"]))
            evidence = self.root / f"evidence-{i}"
            if not decision["passed"]:
                self.assertEqual(calls, [])
                verdict = "validation_failed"
                evidence.write_text(json.dumps(decision))
            else:
                self.assertTrue(calls)
                verdict = "accepted"
                evidence.write_text(json.dumps(dict(variant=k, conditions=self.conditions, profiler_enabled=False,
                    runs=[dict(total=5, successful=5, metrics={self.metric:100,"mean_ttft_ms":85,"mean_tpot_ms":48})])))
                observe = ["observe", "--candidate", k, "--benchmark", evidence]
                scores = self.cli(study, *observe)["forecast_scores"]
                self.assertEqual(scores, self.cli(study, *observe)["forecast_scores"])
                self.assertEqual(scores["mean_ttft_ms"]["raw_absolute_error"], 10)
                self.assertEqual(scores["mean_tpot_ms"]["corrected_absolute_error"], .5)
            self.cli(study, "finish", "--candidate", k, "--verdict", verdict, "--evidence", evidence)
            cost = dict(project="fixture", epoch=study, actual_card_hours=.01*i, evidence=str(evidence))
            self.assertEqual(planner("settle", cost), planner("settle", cost))
            metrics = self.cli(study, "scorecard")["metrics"]
            self.assertEqual([m["count"] for m in metrics], [] if i == 1 else [1,1,1])
        with sqlite3.connect(self.root / "results") as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM observations").fetchone()[0], 1)
            self.assertAlmostEqual(db.execute("SELECT SUM(actual) FROM measurements").fetchone()[0], .03)

    def test_policy_feedback_and_held_out_audit(self):
        scores = dict(a=90, b=80, c=70, d=60, e=50, f=40)
        settings = dict(policy="thompson", seed=8, max_mean_latency_ms={"mean_ttft_ms": 75})
        first = self.predict(1, scores, selection=settings)
        key = first["benchmark"]
        self.assertIn(key, "cdef")
        self.assertEqual(first["selection"]["rankings"]["raw"][0], "c")
        self.assertEqual(first, self.predict(1, scores, selection=settings))
        def bench(k, value):
            path = self.root / (k + ".json")
            path.write_text(json.dumps(dict(variant=k, conditions=self.conditions, profiler_enabled=False,
                runs=[dict(total=5, successful=5, metrics={self.metric:value, "mean_ttft_ms":50})])))
            return path

        result = bench(key, 2 * scores[key])
        self.cli("task-1", "observe", "--candidate", key, "--benchmark", result)
        detail = self.root / "detail.json"
        detail.write_text(json.dumps(dict(baseline="base-v1", reason="improvement")))
        finish = ["finish", "--candidate", key, "--verdict", "accepted", "--evidence", result]
        self.cli("task-1", *finish, error="structured")
        self.cli("task-1", *finish, "--experience", detail)
        entries = self.cli("task-1", "experience", "--mechanism", key)
        self.assertAlmostEqual(entries[0]["actual"], 2 * scores[key])
        self.assertEqual(entries[0]["experience"]["baseline"], "base-v1")

        paired = self.predict(1, scores, task="same-model", selection=settings)
        ttft = paired["candidates"][key]["scored_forecasts"]["mean_ttft_ms"]
        self.assertEqual(ttft["raw"], scores[key])
        self.assertAlmostEqual(ttft["corrected"], 50)
        self.assertEqual(first["candidates"][key]["scored_forecasts"]["mean_ttft_ms"]["corrected"], scores[key])
        self.assertEqual({m["method"] for m in self.cli("task-1", "scorecard")["metrics"]},
                         {"posterior_mean", "scope_median"})
        self.conditions["model"] = "unseen"
        settings["audit_pool"] = True
        audit = self.predict(1, scores, task="hold", selection=settings, experience_sources=["task-1"])
        self.assertEqual(audit["selection"]["training_observations"], [["task-1", key]])
        self.assertGreater(audit["candidates"][key]["log_residual_mean"], audit["candidates"]["a"]["log_residual_mean"])
        self.assertLess(audit["candidates"][key]["log_residual_sd"], first["candidates"][key]["log_residual_sd"])
        self.cli("hold-1", "observe", "--candidate", audit["benchmark"], "--benchmark", result, error="held-out")
        bundle = self.root / "audit.json"
        entries = {}
        for k, value in scores.items():
            manifest = self.root / (k + ".manifest")
            manifest.write_text(k)
            entries[k] = dict(status="measured", card_hours=2, evidence=bench(k, value).name,
                              manifest=manifest.name)
        bundle.write_text(json.dumps(dict(study="hold-1", candidates=entries)))
        audited = self.cli("hold-1", "audit-pool", bundle)
        self.assertEqual(audited["audit_card_hours"], 12)
        self.assertEqual(audited["policies"]["raw"]["absolute_gap_to_best_feasible"], 20)
        self.assertEqual(self.cli("hold-1", "audit-pool", bundle), audited)
        (self.root / "a.manifest").write_text("changed")
        self.cli("hold-1", "audit-pool", bundle, error="version differs")

    def test_policy_cost_and_guardrails(self):
        scores = dict(a=100, b=80, c=70, d=60, e=50, f=40)
        costs = dict.fromkeys(scores, 1)
        costs["a"] = 8
        options = dict(policy="raw", seed=7, incumbent=60, card_hours=costs)
        self.assertEqual(self.predict(1, scores, selection=options)["benchmark"], "b")
        options["max_mean_latency_ms"] = {"mean_ttft_ms": 1}
        self.predict(1, scores, task="blocked", selection=options, error="no candidate")
        self.metric = "mean_ttft_ms"
        self.assertEqual(self.predict(1, scores, task="latency",
            selection=dict(policy="posterior_mean", seed=2))["benchmark"], "f")

    def test_measured_tail_blocks_acceptance(self):
        scores = dict(a=90, b=80, c=70, d=60, e=50, f=40)
        self.predict(1, scores, selection=dict(policy="raw", seed=1,
                     max_measured_latency_ms={"p95_ttft_ms": 100}))
        bench = self.root / "bench.json"
        bench.write_text(json.dumps(dict(variant="a",conditions=self.conditions, profiler_enabled=False,
            runs=[dict(total=5,successful=5,metrics={self.metric:90, "p95_ttft_ms":110})])))
        self.cli("task-1","observe","--candidate","a","--benchmark",bench)
        self.cli("task-1","finish","--candidate","a","--verdict","accepted","--evidence",bench,
                 error="measured latency limits")

    def test_upstream_manifest_boundary(self):
        plan = {"iteration": 1, "mechanisms": {"a": "fusion", "b": "queue"}}
        with self.assertRaisesRegex(ValueError, "suite index"):
            check_manifest({"schema_version": 4, "cells": []}, plan)
        cells = [{"id": k, "simulation": {"backend": "vllm"}} for k in plan["mechanisms"]]
        cells[1]["simulation"]["interactive-report"] = None
        with self.assertRaisesRegex(ValueError, "identical simulator"):
            check_manifest({"version": 9, "cells": cells}, plan)
        cells[1]["simulation"]["backend"] = "conformance"
        with self.assertRaisesRegex(ValueError, "synthetic"):
            check_manifest({"version": 9, "cells": cells}, plan)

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
