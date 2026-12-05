"""Budget accounting, reuse, and policy behavior on small exact examples."""
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from measurement_planner import information, plan, profile, settle
from predict_serving import connect, transfer_trust
from serving_selection import select


class MeasurementTests(unittest.TestCase):
    def test_joint_decision_and_settlement(self):
        states = [{"p":.5,"signal":"fast","utility":{"a":1,"b":0}},
                  {"p":.5,"signal":"slow","utility":{"a":0,"b":1}}]
        task = {"scenarios": states}
        self.assertEqual(information({"a":task,"b":task}), 1)
        self.assertEqual(information({"a":{"scenarios":[dict(s,signal="same") for s in states]}}), 0)
        probe = dict(kind="probe",resources=["card0"],seconds=90,cards=1,tasks={"a":task,"b":task})
        direct = dict(probe,kind="benchmark",seconds=60,tasks={"a":task})
        bundle = dict(project="project",epoch="first",budget_card_hours=.04,actions={"probe":probe,"direct":direct})
        with sqlite3.connect(":memory:") as db, tempfile.TemporaryDirectory() as d:
            with db:
                self.assertEqual(plan(db,bundle)["id"],"probe")
            with db:
                self.assertEqual(plan(db,bundle)["id"],"probe")
            with db:
                self.assertIsNone(plan(db,dict(bundle,epoch="next"))["id"])
            path = Path(d)/"result"
            path.write_text("observed")
            done = dict(project="project",epoch="first",actual_card_hours=.02,evidence=str(path))
            with db:
                settle(db,done)
            with db:
                self.assertEqual(plan(db,dict(bundle,epoch="next"))["id"],"direct")

    def test_probe_cache_and_scope(self):
        identity = dict(hardware="card",runtime="v1",topology="one",revision="sim")
        run = [sys.executable,"-c",'print(\'{"hardware":"card","value":3,"unit":"us"}\')']
        spec = dict(identity=identity,fields={"launch":dict(consumer="launch",argv=run,timeout_s=5,unit="us"),
                                              "unsupported":{}})
        with sqlite3.connect(":memory:") as db:
            self.assertEqual(profile(db,spec,None)["fields"]["launch"]["status"],"missing_measurement")
            measured = profile(db,spec,"launch")
            self.assertEqual(measured,profile(db,spec,None))
            self.assertEqual(measured["fields"]["unsupported"]["status"],"missing_model_path")
            identity["runtime"] = "v2"
            self.assertEqual(profile(db,spec,None)["fields"]["launch"]["status"],"missing_measurement")

    def test_boundary_exploration(self):
        scope = json.dumps(["card","backend","one",{"workload":"w"},"metric","rev"])
        rows = {k: dict(mechanism=k,raw=1,estimate=1,guard_predictions={"mean_ttft_ms":v})
                for k,v in [("inside",9),("close",11),("far",15)]}
        spec = dict(policy="raw",seed=1,max_mean_latency_ms={"mean_ttft_ms":10},
                    latency_margin=.2,explore_rounds=[2])
        with connect(":memory:") as db:
            for iteration, winner in [(1,"inside"),(2,"close")]:
                ranking,_ = select(db,scope,rows,dict(iteration=iteration,selection=spec),"test","higher")
                self.assertEqual(ranking[0],winner)

    def test_pair_needs_two_observations(self):
        scope = json.dumps(["card","backend","one",{}, "mean_ttft_ms","rev"])
        with connect(":memory:") as db:
            for i,k in enumerate(["a","b"],1):
                report = dict(scope=scope,benchmark=k,metric="mean_ttft_ms",versions={"a":"v1","b":"v2"},
                              candidates={k:dict(raw=i,mechanism="cache")})
                if i==1:
                    report["transfer_predictions"]={"prior":dict(better="a",worse="b",without_memory="b")}
                db.execute("INSERT INTO studies VALUES(?,?,?)",(k,"{}",json.dumps(report)))
                db.execute("INSERT INTO tuning_rounds VALUES(?,?,?,?)",("task",i,k,'{"verdict":"accepted"}'))
                db.execute("INSERT INTO observations VALUES(?,?,?,?,?,?)",(k,k,scope,"cache",0,k))
                trust = transfer_trust(db,SimpleNamespace())[0]
                decision = trust["decisions"][0]
                self.assertEqual(decision["without_memory"], "b")
                self.assertTrue(decision["differs_from_counterfactual"])
                self.assertEqual(decision["pair_correct"], None if i == 1 else True)
                self.assertEqual(trust["resolved"],i-1)
                self.assertEqual(trust["weight"], .5 if i==1 else 2/3)
