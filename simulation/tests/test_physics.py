"""Numerical M3 gate using actual MuJoCo steps and headless WebSocket tests."""
from concurrent.futures import ThreadPoolExecutor
import unittest

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
import mujoco
import numpy as np

from simulation.api import app
from simulation.headless import run_case
from simulation.metrics import summary
from simulation.runtime import Physics
from simulation.spec import ACCEPTANCE, CONFIG, DT

ORIGIN = {"origin": "http://localhost:3012"}


class PhysicsTests(unittest.TestCase):
    def test_compiles_every_mode_actuators_and_reset_are_finite(self):
        for name in CONFIG["recipes"]:
            with self.subTest(name=name):
                physics = Physics(name)
                self.assertEqual(physics.model.nu, 6)
                self.assertEqual(physics.model.opt.timestep, DT)
                self.assertEqual(physics.snapshot()["q"], CONFIG["home"])
                for link in [*(f"j{i+1}_Link" for i in range(6)), "m3_tool"]:
                    body = physics.model.body(link).id
                    self.assertGreater(physics.model.body_mass[body], 0)
                    self.assertTrue(np.all(physics.model.body_inertia[body] > 0))
                self.assertTrue(np.all(np.isfinite(physics.data.qpos)))
                self.assertGreater(abs(physics.data.qfrc_bias[physics.vel_ids]).max(), 0.1)

    def test_uncontrolled_gravity_moves_the_arm(self):
        physics = Physics("free")
        start = np.array(physics.snapshot()["q"])
        for _ in range(100):
            mujoco.mj_step(physics.model, physics.data)
        self.assertGreater(np.linalg.norm(physics.data.qpos[physics.pos_ids] - start), 0.01)

    def test_free_tracking_and_actuation_limits(self):
        physics = Physics("free")
        physics.command("play")
        for _ in range(50):
            physics.advance()
        self.assertGreater(np.linalg.norm(np.array(physics.current["q"]) - CONFIG["home"]), 0)
        self.assertNotEqual(physics.current["q"], physics.current["targetQ"])
        while physics.status == "running":
            physics.advance()
        report = summary(physics.export())
        self.assertEqual(report["status"], "complete", report)
        self.assertLessEqual(report["endErrorM"], ACCEPTANCE["free_end_m"])
        self.assertEqual(report["maxToolNormalN"], 0)
        self.assertTrue(all(np.all(np.abs(row["torqueNm"]) <= physics.effort) for row in physics.rows))

    def test_stop_pause_step_and_reset_sequence(self):
        physics = Physics("HV")
        first = physics.snapshot()
        physics.command("step")
        self.assertEqual(physics.snapshot()["timeS"], DT)
        physics.command("play")
        physics.advance()
        physics.command("pause")
        self.assertEqual(physics.status, "paused")
        physics.command("stop")
        time = physics.snapshot()["timeS"]
        physics.advance()
        self.assertEqual(physics.snapshot()["timeS"], time)
        with self.assertRaises(ValueError):
            physics.command("play")
        physics.command("reset")
        self.assertNotEqual(first["runId"], physics.run_id)
        self.assertEqual(physics.snapshot()["q"], first["q"])
        self.assertEqual(physics.snapshot()["timeS"], 0)
        self.assertEqual(physics.rows, [])

    def test_native_marker_line_direction_length_continuity_and_lift(self):
        for name, axes in [("H", ["H"]), ("V", ["V"]), ("HV", ["H", "V"]), ("Parallel", ["H"] * 3)]:
            with self.subTest(name=name):
                report = summary(run_case(name))
                self.assertEqual(report["status"], "complete", report)
                self.assertIsNotNone(report["toolContactOnsetS"], report)
                self.assertGreaterEqual(report["maxToolNormalN"], ACCEPTANCE["reaction_n"])
                self.assertLessEqual(report["maxToolPenetrationM"], ACCEPTANCE["max_penetration_m"])
                self.assertTrue(report["liftRelease"], report)
                self.assertEqual([line["axis"] for line in report["lines"]], axes)
                for line in report["lines"]:
                    self.assertIn("lengthM", line, report)
                    self.assertAlmostEqual(line["lengthM"], ACCEPTANCE["line_target_m"], delta=ACCEPTANCE["line_length_error_m"])
                    self.assertLessEqual(line["directionErrorDeg"], ACCEPTANCE["line_direction_deg"])
                    self.assertLessEqual(line["largestGapM"], ACCEPTANCE["line_gap_m"])
                if name == "Parallel":
                    self.assertEqual(len(report["parallelSpacingM"]), 2)
                    for gap in report["parallelSpacingM"]:
                        self.assertAlmostEqual(gap, ACCEPTANCE["parallel_target_m"],
                                               delta=ACCEPTANCE["parallel_spacing_error_m"])

    def test_sheet_relocation_moves_trace_in_table_frame(self):
        original, moved = (run_case(name) for name in ("H", "Relocated"))
        self.assertEqual(moved["status"], "complete", summary(moved))
        hits = [[p["pointM"] for p in run["trace"] if p["phase"] == "draw-H"] for run in (original, moved)]
        self.assertTrue(all(hits))
        change = np.mean(hits[1], axis=0) - np.mean(hits[0], axis=0)
        self.assertLessEqual(np.linalg.norm(change[:2] - [0.015, 0.02]), ACCEPTANCE["relocation_error_m"])

    def test_native_rigid_slip_and_tangential_response(self):
        episode = run_case("Rigid")
        report = summary(episode)
        self.assertEqual(report["status"], "complete", report)
        self.assertGreaterEqual(report["slipM"], ACCEPTANCE["rigid_slip_m"])
        self.assertGreater(report["maxToolNormalN"], ACCEPTANCE["reaction_n"])
        self.assertGreater(max(c["tangentN"] for row in episode["rows"] for c in row["contacts"]), 0)
        self.assertIsNone(episode["surrogate"]["cut"])
        self.assertIsNone(episode["surrogate"]["severance"])

    def test_forbidden_collision_stops_trajectory(self):
        report = summary(run_case("Forbidden"))
        self.assertEqual(report["status"], "fault", report)
        self.assertIn("Forbidden contact", report["error"])
        self.assertIn("fixture", report["error"])

    def test_reset_run_is_deterministic(self):
        a, b = (run_case("H") for _ in range(2))
        self.assertEqual(a["rows"], b["rows"])
        self.assertEqual(a["trace"], b["trace"])


class TransportTests(unittest.TestCase):
    def test_health_websocket_owner_stale_disconnect_and_step_match(self):
        with TestClient(app) as client:
            self.assertEqual(client.get("/health").json()["timestepS"], DT)
            with self.assertRaises(WebSocketDisconnect):
                with client.websocket_connect("/ws", headers={"origin": "http://example.test"}):
                    pass
            with client.websocket_connect("/ws", headers=ORIGIN) as ws:
                initial = ws.receive_json()
                self.assertEqual(initial["type"], "state")
                with ThreadPoolExecutor(1) as pool:
                    def second():
                        with self.assertRaises(WebSocketDisconnect):
                            with TestClient(app).websocket_connect("/ws", headers=ORIGIN):
                                pass
                    pool.submit(second).result(timeout=5)
                ws.send_text("{")
                self.assertEqual(ws.receive_json()["type"], "error")
                envelope = {"sessionId": initial["sessionId"], "commandSeq": 1, "action": "step"}
                ws.send_json(envelope)
                after = ws.receive_json()
                headless = Physics("HV")
                headless.command("step")
                self.assertEqual(after["q"], headless.snapshot()["q"])
                self.assertEqual(after["timeS"], DT)
                self.assertGreater(after["snapshotSeq"], initial["snapshotSeq"])
                ws.send_json(envelope)
                self.assertIn("Stale", ws.receive_json()["message"])
                ws.send_json({**envelope, "commandSeq": 2, "action": "export"})
                exported = ws.receive_json()
                self.assertEqual(exported["type"], "export")
                self.assertEqual(len(exported["data"]["rows"]), 1)
            with client.websocket_connect("/ws", headers=ORIGIN) as reconnect:
                state = reconnect.receive_json()
                self.assertNotEqual(state["sessionId"], initial["sessionId"])
                self.assertEqual(state["timeS"], 0)


if __name__ == "__main__":
    unittest.main()
