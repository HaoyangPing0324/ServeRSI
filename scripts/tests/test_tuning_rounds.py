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


class RoundTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.conditions = dict(model="model", resource_budget="card", workload="fixed", measurement="C8")
        self.metric = "output_token_throughput_per_s"
        self.predictor = dict(model="test-model", protocol="v1", session_id="test-session")

    def cli(self, study, *args, error=None):
        proc = subprocess.run([sys.executable, SCRIPTS / "predict_serving.py", "--db", self.root / "results",
                               "--study", study, *args], capture_output=True, text=True)
        if error:
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn(error, proc.stderr)
        else:
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return json.loads(proc.stdout)

    def predict(self, iteration, candidates, *, error=None, task="task", altered=None, local_probes=None, probe_limits=None, joint=False, **extra):
        plan = self.root / "plan"
        manifest = self.root / "manifest"
        versions = {k: hashlib.sha256(k.encode()).hexdigest() for k in candidates}
        if altered:
            versions[altered] = "0" * 64
        plan.write_text(json.dumps(dict(task=task, iteration=iteration, hardware_id="card", framework="v1",
            topology="single", metric=self.metric, conditions=self.conditions, versions=versions,
            mechanisms={k: k for k in candidates}, **extra)))
        forecasts = {k: dict(version=versions[k], confidence="medium", rationale="Fixed test workload",
                             metrics={"output_token_throughput_per_s": score, "mean_ttft_ms": score,
                                      "mean_tpot_ms": score / 2, "p99_ttft_ms": score * 2})
                     for k, score in candidates.items()}
        for key, reason in (probe_limits or {}).items():
            forecasts[key]["probe_limit"] = reason
        for key, probes in (local_probes or {}).items():
            forecasts[key]["local_probes"] = probes
        for item in forecasts.values():
            tail = item["metrics"]["p99_ttft_ms"]
            item["ranges"] = {"p99_ttft_ms": [tail * .9, tail * 1.1]}
        if self.metric == "objective_index":
            for k, item in forecasts.items():
                item["metrics"][self.metric] = candidates[k] / 10
        manifest.write_text(json.dumps(dict(plan_sha256=hashlib.sha256(plan.read_bytes()).hexdigest(),
                                            predictor=self.predictor, candidates=forecasts)))
        return self.cli(f"{task}-{iteration}", "predict", "--tuning-round", "--forecast", manifest,
                        "--plan", plan, *(["--joint-design"] if joint else []), error=error)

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
        self.assertEqual(audited["dispatch"]["input_kind"], "posterior_draw")
        self.assertEqual(audited["measurements"]["b"]["forecast_scores"][self.metric]["raw_log_error"], 0)
        self.assertEqual(audited["policies"]["raw"]["feasible_order_pairs"], 15)
        self.assertEqual(audited["audit_card_hours"], 12)
        self.assertEqual(audited["policies"]["raw"]["absolute_gap_to_best_feasible"], 20)
        self.assertEqual(self.cli("hold-1", "audit-pool", bundle), audited)
        (self.root / "a.manifest").write_text("changed")
        self.cli("hold-1", "audit-pool", bundle, error="version differs")

    def test_joint_design_and_local_evidence_before_forecast(self):
        scores = dict(a=90, b=80, c=70, d=60, e=50, f=40)
        designs = {k: dict(parent="base", layout=f"layout-{k}", configuration="KV placement",
                           framework="route requests", operator="attention dispatch") for k in scores}
        path = self.root / "probe.json"
        version = hashlib.sha256(b"a").hexdigest()
        record = dict(version=version, kind="scheduler", conditions="mixed batch at C8",
                      unit="us", metric="queue_wait", baseline=5, candidate=0, correctness_passed=True)
        def probe():
            path.write_text(json.dumps(record))
            return {"file": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        self.predict(1, scores, joint=True, error="requires candidate designs")
        self.predict(1, scores, joint=True, designs=designs, error="specific probe_limit")
        options = {"designs": designs, "selection": {"policy": "random", "seed": 42}, "joint": True,
                   "probe_limits": {k: "Need multi-host routing observations" for k in "bcdef"}}
        self.predict(1, scores, error="digest mismatch",
                     local_probes={"a": [dict(probe(), sha256="0"*64)]}, **options)
        record["version"] = "0"*64
        self.predict(1, scores, error="matching version", local_probes={"a":[probe()]}, **options)
        record["version"] = version
        record["correctness_passed"] = False
        self.predict(1, scores, error="correctness", local_probes={"a":[probe()]}, **options)
        record["correctness_passed"] = True
        record["source"] = "simulation"
        self.predict(1, scores, error="timing_model", local_probes={"a":[probe()]}, **options)
        record["timing_model"] = "scheduler replay over baseline step durations"
        refs = {"a":[probe()]}
        report = self.predict(1, scores, local_probes=refs, **options)
        self.assertEqual(report["candidates"]["a"]["local_probes"][0]["record"], record)
        self.assertEqual(report["candidates"]["a"]["local_probes"][0]["source"], "simulation")
        self.assertEqual(report["candidates"]["b"]["design"], designs["b"])
        path.unlink()
        self.assertEqual(report, self.predict(1, scores, local_probes=refs, **options))
        key = report["benchmark"]
        bench = self.root / "bench"
        bench.write_text(json.dumps(dict(variant=key, conditions=self.conditions, profiler_enabled=False,
            runs=[dict(total=1, successful=1, metrics={self.metric:2*scores[key]})])))
        observed = self.cli("task-1", "observe", "--candidate", key, "--benchmark", bench)
        self.assertEqual(observed["dispatch"]["input_kind"], "random_key")
        self.assertEqual(observed["forecast_scores"][self.metric]["method"], "posterior_mean")
        from math import log
        self.assertAlmostEqual(observed["forecast_scores"][self.metric]["raw_log_error"], -log(2))
        metrics = self.cli("task-1", "scorecard")["metrics"][0]
        self.assertAlmostEqual(metrics["raw_mean_abs_log_error"], log(2))
        self.assertEqual(self.cli("task-1", "audit")["dispatch"], observed["dispatch"])
        detail = self.root / "decision.json"
        detail.write_text(json.dumps(dict(baseline="base", reason="improvement")))
        self.cli("task-1", "finish", "--candidate", key, "--verdict", "accepted",
                 "--evidence", bench, "--experience", detail)
        new = {k: 100 for k in [*report["carry"], "g", "h", "i", "j"]}
        new_designs = {k: dict(designs[k] if k in designs else designs["a"]) for k in new}
        new_options = dict(options, designs=new_designs, probe_limits=dict.fromkeys(new, "coupled multi-host path"))
        new_designs[report["carry"][0]]["layout"] = "changed layout with old version"
        self.predict(2, new, error="retain their frozen design", **new_options)
        new_designs[report["carry"][0]] = designs[report["carry"][0]]
        self.assertEqual(self.predict(2, new, **new_options)["iteration"], 2)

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

    def test_forecast_identity_and_immutable_replay(self):
        self.metric = "p99_ttft_ms"
        scores = dict(a=6,b=5,c=4,d=3,e=2,f=1)
        report = self.predict(1, scores, required_metrics=["mean_tpot_ms"])
        self.assertEqual(report["benchmark"], "f")
        self.assertEqual(report["source"], "predict_agent")
        self.assertEqual(report["predictor"], self.predictor)
        path = self.root / "manifest"
        data = json.loads(path.read_text())
        args = ("predict", "--plan", self.root / "plan", "--forecast", path)
        data["candidates"]["a"]["version"] = "1" * 64
        path.write_text(json.dumps(data))
        self.cli("task-1", *args, error="frozen study differs")
        self.cli("invalid-version", *args, error="version differs")
        data["plan_sha256"] = "2" * 64
        path.write_text(json.dumps(data))
        self.cli("invalid-plan", *args, error="different frozen plan")

    def test_objective_index_uses_declared_score_and_separate_history(self):
        self.metric = "objective_index"
        scores = dict(a=6,b=5,c=4,d=3,e=2,f=1)
        settings = dict(policy="posterior_mean", seed=3)
        self.predict(1, scores, error="objective_definition")
        self.conditions["objective_definition"] = "frozen-index-v1"
        first = self.predict(1, scores, selection=settings)
        self.assertEqual(first["benchmark"], "a")
        bench = self.root / "observed.json"
        bench.write_text(json.dumps(dict(variant="a", conditions=self.conditions, profiler_enabled=False,
            runs=[dict(total=4, successful=4, metrics={self.metric:.5,"p99_ttft_ms":14})])))
        paired = self.cli("task-1", "observe", "--candidate", "a", "--benchmark", bench)["forecast_scores"]
        self.assertEqual(paired["p99_ttft_ms"]["raw_absolute_error"], 2)
        self.assertFalse(paired["p99_ttft_ms"]["within_scenario_range"])
        self.conditions["objective_definition"] = "different-index"
        second = self.predict(1,scores,task="new-objective",selection=settings)
        self.assertEqual(second["selection"]["training_observations"], [])
        self.assertEqual(second["candidates"]["a"]["estimate"], .6)

    def test_latency_and_incomplete_forecasts(self):
        self.metric = "mean_ttft_ms"
        first = dict(a=6,b=5,c=4,d=3,e=2,f=1)
        self.predict(1, dict(first, f=0), error="positive finite")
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
