"""Algebraic checks only: no service, simulator, or hardware."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from measurement_planner import information
from predict_serving import connect
from serving_selection import benchmark_signals, posterior


class UncertaintyTests(unittest.TestCase):
    def test_repeat_noise_reduces_evidence_weight(self):
        scope = json.dumps(["card","backend","one",{"workload":"w"},"metric","revision"])
        with connect(":memory:") as db:
            db.execute("INSERT INTO observations VALUES(?,?,?,?,?,?)", ("study","a",scope,"fusion",.5,"sha"))
            def update():
                rows = {"a":{"raw":10,"mechanism":"fusion"}}
                history, _ = posterior(db,scope,rows,"seed")
                self.assertEqual(history,[["study","a"]])
                return rows["a"]
            legacy = update()
            db.execute("INSERT INTO observation_noise VALUES(?,?,?,?)", ("study","a",2,1.0))
            self.assertEqual(update(),legacy)
            db.execute("UPDATE observation_noise SET repeats=5")
            noisy = update()
            self.assertLess(noisy["log_residual_mean"],legacy["log_residual_mean"])
            self.assertGreater(noisy["log_residual_sd"],legacy["log_residual_sd"])

    def test_shared_error_has_no_decision_value(self):
        rows = {k:dict(eligible=True,posterior_mean=m) for k,m in [("a",1),("b",1.01)]}
        shared = {k:dict(a=.1,b=.1) for k in rows}
        distinct = {"a":{"a":.1,"b":0},"b":{"a":0,"b":.1}}
        for direction in ("higher","lower"):
            task = benchmark_signals(rows,shared,direction,1)["a"]
            self.assertAlmostEqual(information({"task":task}),0)
            task = benchmark_signals(rows,distinct,direction,1)["a"]
            self.assertGreater(information({"task":task}),.05)
            self.assertAlmostEqual(information({"task":task,"other":task}),2*information({"task":task}))

    def test_scope_with_no_eligible_candidate(self):
        rows = {"a":dict(eligible=False,posterior_mean=1)}
        self.assertEqual(benchmark_signals(rows,{"a":{"a":.1}},"higher",1),{})
