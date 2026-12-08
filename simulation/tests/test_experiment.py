import unittest

from fastapi.testclient import TestClient
import numpy as np

from simulation.api import app
from simulation.experiment_metrics import deformation_mm
from simulation.experiment_spec import DESIGN
from simulation.runtime import Physics


class ExperimentTests(unittest.TestCase):
    def test_rigid_transform_has_no_reported_deformation(self):
        nodes = np.array([[0,0,0],[1,0,0],[0,1,0],[0,0,1]],dtype=float)
        rotation = np.array([[0,-1,0],[1,0,0],[0,0,1]])
        self.assertAlmostEqual(deformation_mm(nodes,nodes@rotation+3),0,places=10)
        changed = nodes.copy()
        changed[1] *= 1.1
        self.assertGreater(deformation_mm(nodes,changed),1)

    def test_matrix_shared_command_and_exclusive_material(self):
        episodes = [Physics(condition) for condition in DESIGN]
        first = episodes[0]
        for runtime in episodes:
            self.assertEqual(runtime.points,first.points)
            np.testing.assert_array_equal(runtime.data.qpos[runtime.pos_ids],first.data.qpos[first.pos_ids])
            runtime.command("step")
            self.assertEqual(runtime.current["referenceTcpM"],first.current["referenceTcpM"])
            self.assertEqual(runtime.current["experimentSample"]["forceN"],0)
            self.assertNotEqual(runtime.material is None,runtime.surrogate_id is None)
        self.assertAlmostEqual(first.recipe["rigidMass"],float(episodes[2].material.mass.sum()))
        self.assertIsNone(first.export()["experiment"]["metrics"]["portionMassG"])
        self.assertIsNone(first.export()["experiment"]["metrics"]["peakDeformationMm"])

    def test_websocket_step_matches_headless_and_reset_clears_state(self):
        with TestClient(app).websocket_connect("/ws",headers={"origin":"http://localhost:3012"}) as ws:
            session = ws.receive_json()["sessionId"]
            def send(seq, action, **fields):
                ws.send_json({"sessionId":session,"commandSeq":seq,"action":action,**fields})
                return ws.receive_json()
            initial = send(1,"reset",scenario="B2",controller="coupled-impedance")
            self.assertEqual(initial["experiment"]["condition"],"B2")
            self.assertEqual(send(2,"reset",scenario="B2",controller="position")["type"],"error")
            headless = Physics("B2")
            headless.command("step")
            current = send(3,"step")
            for key in ("tcpM","referenceTcpM","experimentSample"):
                self.assertEqual(current[key],headless.current[key])
            self.assertEqual(send(4,"export")["data"]["rows"],headless.rows)
            reset = send(5,"reset",scenario="A1",controller="position")
            self.assertEqual(reset["step"],0)
            self.assertIsNone(reset["material"])
            self.assertNotEqual(reset["runId"],initial["runId"])
