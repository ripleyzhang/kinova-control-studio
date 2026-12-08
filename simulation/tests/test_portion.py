import unittest

from simulation.material import MSM
from simulation.portion import in_range, plan_portion, score_portion
from simulation.runtime import Physics


class PortionTests(unittest.TestCase):
    def test_inclusive_interval(self):
        self.assertTrue(in_range(64))
        self.assertTrue(in_range(71))
        self.assertFalse(in_range(63.999))
        self.assertFalse(in_range(71.001))

    def test_analytic_prediction_and_mass(self):
        for name in ("Portion", "PortionHeldOut"):
            plan, config = plan_portion(name)
            self.assertAlmostEqual(config.left_length * config.size[1] * config.size[2] * config.density * 1000,
                                   plan["predictedG"])
            m = MSM(config)
            self.assertAlmostEqual(m.mass[:m.mid].sum()*1000, plan["predictedG"])
            self.assertAlmostEqual(m.mass.sum()*1000, plan["totalG"])

    def test_infeasible_piece_cannot_move(self):
        r = Physics("PortionSmall")
        self.assertEqual(r.snapshot()["portion"]["outcome"]["status"], "infeasible")
        with self.assertRaises(ValueError):
            r.command("play")
        self.assertEqual(r.data.time, 0)

    def test_websocket_reset_and_infeasible_rejection(self):
        from fastapi.testclient import TestClient
        from simulation.api import app

        with TestClient(app).websocket_connect("/ws",headers={"origin":"http://localhost:3012"}) as ws:
            session = ws.receive_json()["sessionId"]
            ws.send_json({"sessionId":session,"commandSeq":1,"action":"reset","scenario":"Portion"})
            self.assertAlmostEqual(ws.receive_json()["portion"]["plan"]["predictedG"],67.5)
            ws.send_json({"sessionId":session,"commandSeq":2,"action":"reset","scenario":"PortionSmall"})
            self.assertEqual(ws.receive_json()["portion"]["outcome"]["status"],"infeasible")
            ws.send_json({"sessionId":session,"commandSeq":3,"action":"play"})
            self.assertEqual(ws.receive_json()["type"],"error")

    def test_outcomes_distinguish_partial_touching_and_invalid_motion(self):
        plan, _ = plan_portion("Portion")
        for masses, separated, motion, expected in [
            ([0.135],False,"complete","incomplete-severance"),
            ([0.0675,0.0675],False,"complete","not-separated"),
            ([0.063,0.072],True,"complete","out-of-range"),
            ([0.0675,0.0675],True,"fault","motion-fault"),
            ([0.0675,0.0675],True,"complete","success"),
        ]:
            self.assertEqual(score_portion(plan,{"componentMassKg":masses,"separated":separated},motion)["status"],expected)
