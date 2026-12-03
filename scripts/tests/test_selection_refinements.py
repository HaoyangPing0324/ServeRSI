"""Synthetic-only checks of shrinkage, portfolio selection and hardware sensitivity."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hardware_sensitivity import prepare, sensitivity
from measurement_planner import information
from predict_serving import connect
from serving_selection import reserve_pair, transfer_weights


class Refinements(unittest.TestCase):
    def test_shrink_from_frozen_predictions(self):
        scope = json.dumps(["card","backend","topo",{},"metric","revision"])
        with connect(":memory:") as db:
            self.assertEqual(transfer_weights(db,scope),{})
            for i in range(3):
                forecast = {"candidates":{"x":{"unshrunk_log_mean":.3,"log_residual_mean":0}}}
                db.execute("INSERT INTO studies VALUES(?,?,?)",(str(i),"{}",json.dumps(forecast)))
                db.execute("INSERT INTO observations VALUES(?,?,?,?,?,?)",(str(i),"x",scope,"fusion",-.2,"sha"))
            self.assertEqual(transfer_weights(db,scope)["fusion"],(0.,3))
            db.execute("UPDATE observations SET residual=.3")
            self.assertEqual(transfer_weights(db,scope)["fusion"],(1.,3))
            self.assertEqual(transfer_weights(db,scope.replace("card","different")),{})

    def test_redundant_reserves(self):
        for direction,means in [("higher",[2,1,.999,.98]),("lower",[.5,1,1.001,1.02])]:
            rows = {k:dict(eligible=True,posterior_mean=v) for k,v in zip("abcd",means)}
            cov = {a:{b:.1 if a==b or {a,b}=={"b","c"} else 0 for b in rows} for a in rows}
            self.assertEqual(reserve_pair(rows,list(rows),cov,direction),["b","d"])
            rows["d"]["eligible"] = False
            self.assertEqual(reserve_pair(rows,list(rows),cov,direction),["b","c"])

    def test_paired_provenance_and_shared_gain(self):
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)
            def write(name,data):
                p = d/name
                p.write_text(json.dumps(data))
                return {"path":str(p),"sha256":hashlib.sha256(p.read_bytes()).hexdigest()}
            write("base.yaml",{"hardware_id":"card","link":{"bw":10}})
            manifest = {"version":9,"cells":[{"id":k,"simulation":{"backend":"vllm",
                        "hardware-config":"base.yaml","max-requests":i}} for i,k in enumerate("AB",1)]}
            write("pool.json",manifest)
            spec = dict(repo=".",manifest="pool.json",output_dir="pair",field=["link","bw"],hardware="card",low=5,high=15)
            prepared = prepare(spec,d)
            metric = "output_token_throughput_per_s"
            task = {"metric":metric,"reference":10,"candidates":{}}
            for label in ("low","high"):
                manifest = json.loads(Path(prepared["manifest_"+label]).read_bytes())
                for cell in manifest["cells"]:
                    k = cell["id"]
                    path = Path(cell["simulation"]["hardware-config"])
                    entry = {"path":str(path),"sha256":hashlib.sha256(path.read_bytes()).hexdigest()}
                    inputs = {"hardware-config":[{"status":"file","provenance":entry}]}
                    value = 10 if k=="A" else (6 if label=="low" else 14)
                    artifact = write(label+k+".result",dict(execution_provenance=dict(
                        loaded_hardware_ids=["card"],performance_timing_status="projected_by_midlayer"),
                        main_chain_status={"status":"executed"},metrics={metric:value}))
                    name = label+k+".record"
                    write(name,dict(status="success",plan=dict(cell_id=k,execution_type="cpu_simulation",
                        requested=cell["simulation"]),code_identity={"rev":"rev"},explicit_inputs_at_start=inputs,
                        explicit_inputs_at_end=inputs,artifacts={"result":artifact}))
                    task["candidates"].setdefault(k,{})[label]=name
            params = dict(field=spec["field"],hardware="card",p_high=.5,tasks={"m1":task,"m2":task})
            output = sensitivity(params,d)
            self.assertAlmostEqual(information(output["tasks"]),.4)
            self.assertEqual(output["evidence"]["m1"]["A"]["log_elasticity"],0)
            (d/"highB.result").write_text("{}")
            with self.assertRaisesRegex(ValueError,"SHA-256"):
                sensitivity(params,d)
