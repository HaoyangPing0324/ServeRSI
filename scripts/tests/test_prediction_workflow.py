import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from optimization_claim import record
from predict_serving import audit, connect, freeze, observe


class WorkflowTests(unittest.TestCase):
    def test_two_tasks_resume_and_share_inconclusive_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "claims.db"
            with sqlite3.connect(path) as db:
                self.assertTrue(record(db, "fusion", "shape-a", "task-A")["may_start"])
                self.assertFalse(record(db, "fusion", "shape-a", "task-B")["may_start"])
                record(db, "fusion", "shape-a", "task-A", "inconclusive", "study-A/report.md")
            with sqlite3.connect(path) as recovered:
                self.assertEqual(record(recovered, "fusion", "shape-a", "task-B")["verdict"], "inconclusive")
                self.assertTrue(record(recovered, "fusion", "shape-b", "task-B")["may_start"])

    def test_frozen_predictions_feedback_and_scope(self):
        conditions = dict(model="checkpoint", resource_budget="TP1", workload="C8", measurement="v1")
        plan = dict(hardware_id="target", framework="engine@1", topology="single",
                    conditions=conditions, metric="output_token_throughput_per_s",
                    mechanisms={"A":"fusion","B":"queue"})
        with tempfile.TemporaryDirectory() as directory, connect(":memory:") as db:
            root = Path(directory)
            cells = []
            for candidate,raw in (("A",100),("B",110)):
                path = root / candidate
                path.write_text(json.dumps({"execution_provenance":{
                    "performance_timing_status":"projected_by_midlayer","loaded_hardware_ids":["target"]},
                    "main_chain_status":{"status":"executed"}, "metrics":{plan["metric"]:raw}}))
                cells.append(dict(cell_id=candidate,status="success",output=str(path)))
            summary = dict(version=9,mode="cpu_run",cells=cells)
            for i in range(4):
                report = freeze(db,str(i),plan,summary,dict(revision="v1"))
                if i == 3:
                    self.assertFalse(report["candidates"]["A"]["shortlist"])
                    self.assertTrue(report["candidates"]["B"]["shortlist"])
                for candidate,actual in (("A",80),("B",120)):
                    bench = root / "bench.json"
                    bench.write_text(json.dumps(dict(variant=candidate,profiler_enabled=False,
                        conditions=conditions,runs=[dict(total=10,successful=10,metrics={plan["metric"]:actual})])))
                    args = SimpleNamespace(study=str(i),candidate=candidate,benchmark=bench)
                    db.commit()
                    observe(db,args)
                    db.commit()
                    observe(db,args)
                    db.commit()
            outcome = audit(db, SimpleNamespace(study="3"))
            self.assertEqual(outcome["best_observed"], ["B"])
            self.assertEqual(outcome["concordant_pairs"], 1)
            self.assertTrue(outcome["best_observed_shortlisted"])
            plan["framework"] = "engine@2"
            self.assertEqual(freeze(db,"new",plan,summary,dict(revision="v1"))["candidates"]["A"]["history"],0)
            plan["hardware_id"] = "other"
            self.assertEqual(freeze(db,"other",plan,summary,dict(revision="v1"))["candidates"]["B"]["status"],"hardware_mismatch")
