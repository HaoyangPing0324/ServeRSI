"""Synthetic-only checks of shrinkage and portfolio selection."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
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
