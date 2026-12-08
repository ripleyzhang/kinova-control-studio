import json
import unittest

import mujoco
import numpy as np
from fastapi.testclient import TestClient

from simulation.api import app
from simulation.impedance import REACTION_LIMIT, impedance_torque, shift_wrench, site_jacobian
from simulation.runtime import Physics
from simulation.spec import CONFIG


class ImpedanceTests(unittest.TestCase):
    def test_world_moment_translation_and_power(self):
        force = np.array([0, 3, 0])
        moment = np.array([0, 0, 1])
        a = np.array([2, 0, 0])
        b = np.zeros(3)
        wrench = shift_wrench(force, moment, a, b)
        np.testing.assert_allclose(wrench, [0, 3, 0, 0, 0, 7])
        omega = np.array([0, 0, 2])
        vel = np.array([0, -1, 0])
        self.assertAlmostEqual(wrench @ np.r_[vel, omega], force @ (vel+np.cross(omega,a-b)) + moment @ omega)

    def test_jacobian_matches_mujoco_wrench_at_tcp(self):
        p = Physics("MSM", "coupled-position")
        site = p.data.site_xpos[p.tcp_id].copy()
        force = np.array([2., -3., 4.])
        torque = np.array([0.4, -0.2, 0.1])
        qfrc = np.zeros(p.model.nv)
        mujoco.mj_applyFT(p.model,p.data,force,torque,site,p.model.site_bodyid[p.tcp_id],qfrc)
        jac = site_jacobian(p.model,p.data,p.tcp_id)
        np.testing.assert_allclose(jac.T @ np.r_[force,torque], qfrc, atol=1e-12)
        opposite_motion = -qfrc
        power = np.r_[force,torque] @ (jac @ opposite_motion)
        self.assertLess(power, 0)
        self.assertAlmostEqual(power, qfrc @ opposite_motion)
        self.assertIsNone(p.surrogate_id)

    def test_apply_once_saturation_and_reset(self):
        p = Physics("MSM", "coupled-position")
        p.pending_wrench = np.array([100.,0,0,0,0,100.])
        p.pending_point = p.data.site_xpos[p.tcp_id] - CONFIG["tableOrigin"]
        jac = site_jacobian(p.model,p.data,p.tcp_id)
        p.command("step")
        load = np.asarray(p.current["appliedMaterialWrench"])
        np.testing.assert_allclose(load, [REACTION_LIMIT[0],0,0,0,0,REACTION_LIMIT[-1]])
        np.testing.assert_allclose(p.data.qfrc_applied,jac.T @ load)
        p.command("step")
        np.testing.assert_allclose(p.data.qfrc_applied,0)
        p.command("reset")
        np.testing.assert_allclose(p.pending_wrench,0)
        np.testing.assert_allclose(p.data.qfrc_applied,0)

    def test_singular_zero_pose_is_finite_and_motor_limited(self):
        p = Physics("free", "impedance")
        p.data.qpos[p.pos_ids] = 0
        mujoco.mj_forward(p.model,p.data)
        jac = site_jacobian(p.model,p.data,p.tcp_id)
        self.assertLess(np.linalg.svd(jac, compute_uv=False)[-1],1e-4)
        torque, error = impedance_torque(p.model,p.data,p.desired,p.tcp_id,p.pos_ids,p.vel_ids,
                                        np.array(CONFIG["home"]),np.zeros(6))
        self.assertTrue(np.isfinite(torque).all())
        self.assertGreater(error,0)
        # Finite output is also bounded by effort limits at the runtime entry point.
        p.command("step")
        self.assertTrue(np.all(np.abs(p.data.ctrl[p.motors]) <= p.effort))

    def test_controller_transport_and_validation(self):
        with TestClient(app).websocket_connect("/ws",headers={"origin":"http://localhost:3012"}) as ws:
            first = ws.receive_json()
            command = {"sessionId":first["sessionId"],"commandSeq":1,"action":"reset",
                       "scenario":"MSM","controller":"coupled-impedance"}
            ws.send_text(json.dumps(command))
            self.assertEqual(ws.receive_json()["coupling"],"two-way-staggered")
            ws.send_json({**command,"commandSeq":2,"scenario":"Rigid"})
            self.assertEqual(ws.receive_json()["type"],"error")
