"""Authoritative FR5 MuJoCo simulation with a shared browser/headless stepper."""
from bisect import bisect_right
import json
from uuid import uuid4

import mujoco
import numpy as np

from .model import make_mjcf
from .material import MSM
from .spec import ACCEPTANCE, CONFIG, DT, HERE, KD, KP, MATERIAL_CENTER, MATERIAL_SIZE

MARKER_CONTACTS = {frozenset(("tool_tip", surface)) for surface in ("paper", "board")}
SUPPORT_CONTACTS = {frozenset(("surrogate", surface)) for surface in ("board", "table", "floor")}
PUSH_CONTACT = frozenset(("tool_tip", "surrogate"))
PHYSICS_LIMIT_S = 40
TRACE_STRIDE = 5


class Physics:
    def __init__(self, scenario="HV"):
        self.reset(scenario)

    def reset(self, scenario):
        recipe = (json.loads((HERE / "material-recipe.json").read_text()) if scenario == "MSM"
                  else CONFIG["recipes"][scenario])
        model = mujoco.MjModel.from_xml_string(make_mjcf(scenario, recipe))
        data = mujoco.MjData(model)
        joint_ids = [model.joint(f"j{i+1}").id for i in range(6)]
        pos_ids = model.jnt_qposadr[joint_ids]
        vel_ids = model.jnt_dofadr[joint_ids]
        motors = [model.actuator(f"torque_j{i+1}").id for i in range(6)]
        if not np.array_equal(model.actuator_trnid[motors, 0], joint_ids):
            raise ValueError("FR5 actuator mapping does not match the joint chain")
        if not np.all(np.isfinite(model.body_inertia)) or np.any(model.body_inertia[1:] < 0):
            raise ValueError("Invalid compiled body inertia")

        self.model, self.data = model, data
        self.scenario, self.recipe = scenario, recipe
        self.pos_ids, self.vel_ids, self.motors = pos_ids, vel_ids, motors
        self.ranges = model.jnt_range[joint_ids]
        self.effort = model.actuator_ctrlrange[motors, 1]
        self.tcp_id = model.site("tcp").id
        self.surrogate_id = model.body("rigid_surrogate").id if recipe["rigid"] else None
        self.points = recipe["points"]
        self.times = [point["t"] for point in self.points]
        self.rows, self.trace = [], []
        self.material = MSM(origin=(0, 0, 0.020)) if scenario == "MSM" else None
        self.status, self.error = "ready", None
        self.step_index = 0
        self.run_id = uuid4().hex
        self.finish_time = self.times[-1] + 0.5
        data.qpos[pos_ids] = CONFIG["home"]
        mujoco.mj_forward(model, data)
        self.current = self._sample(np.array(CONFIG["home"]), np.zeros(6), "home", (), None)

    def command(self, action, scenario=None):
        if action == "reset":
            self.reset(scenario if scenario is not None else self.scenario)
        elif action == "play" and self.status in ("ready", "paused"):
            self.status = "running"
        elif action == "pause" and self.status == "running":
            self.status = "paused"
        elif action == "step" and self.status in ("ready", "paused"):
            self.status = "paused"
            self.advance()
        elif action == "stop" and self.status in ("running", "ready", "paused"):
            self.status = "stopped"
        else:
            raise ValueError(f"Cannot {action} while {self.status}; reset before a new run")

    def _target(self, time):
        index = bisect_right(self.times, time)
        if index == len(self.points):
            return np.array(self.points[-1]["q"]), np.zeros(6), "settle", self.points[-1].get("position")
        previous, following = self.points[index-1:index+1]
        duration = following["t"] - previous["t"]
        u = (time - previous["t"]) / duration
        a = np.array(previous["q"])
        delta = np.array(following["q"]) - a
        return a + u*u*(3-2*u)*delta, 6*u*(1-u)/duration*delta, following["phase"], following.get("position")

    def _contacts(self):
        records = []
        for i in range(self.data.ncon):
            contact = self.data.contact[i]
            labels = tuple(mujoco.mj_id2name(self.model, mujoco.mjtObj.mjOBJ_GEOM, identifier)
                           for identifier in (contact.geom1, contact.geom2))
            force = np.zeros(6)
            mujoco.mj_contactForce(self.model, self.data, i, force)
            pair = frozenset(labels)
            allowed = ((self.recipe["tool"] == "marker" and pair in MARKER_CONTACTS) or
                       (self.recipe["rigid"] and (pair in SUPPORT_CONTACTS or pair == PUSH_CONTACT)))
            tangent = float(np.hypot(force[1], force[2]))
            records.append({
                "pair": labels, "allowed": allowed, "normalN": float(force[0]),
                "tangentN": tangent, "penetrationM": max(0.0, -float(contact.dist)),
                "pointM": (contact.pos - CONFIG["tableOrigin"]).tolist(),
            })
        return records

    def _sample(self, target, velocity, phase, contacts, target_tcp):
        tcp = (self.data.site_xpos[self.tcp_id] - CONFIG["tableOrigin"]).tolist()
        quat = np.zeros(4)
        mujoco.mju_mat2Quat(quat, self.data.site_xmat[self.tcp_id])
        rigid = None
        if self.surrogate_id is not None:
            rigid = {"positionM": (self.data.xpos[self.surrogate_id] - CONFIG["tableOrigin"]).tolist(),
                     "orientation": self.data.xquat[self.surrogate_id][[1, 2, 3, 0]].tolist()}
        return {
            "step": self.step_index, "timeS": self.step_index * DT,
            "targetTimeS": max(0, self.step_index - 1) * DT, "phase": phase,
            "q": self.data.qpos[self.pos_ids].tolist(), "qd": self.data.qvel[self.vel_ids].tolist(),
            "targetQ": target.tolist(), "targetQd": velocity.tolist(), "targetWaypointM": target_tcp,
            "torqueNm": self.data.ctrl[self.motors].tolist(), "tcpM": tcp,
            "tcpOrientation": quat[[1, 2, 3, 0]].tolist(), "contacts": list(contacts), "surrogate": rigid,
        }

    def advance(self):
        if self.status not in ("running", "paused"):
            return
        target, velocity, phase, target_tcp = self._target(self.step_index * DT)
        torque = (np.array(KP) * (target - self.data.qpos[self.pos_ids]) +
                  np.array(KD) * (velocity - self.data.qvel[self.vel_ids]) +
                  self.data.qfrc_bias[self.vel_ids])
        self.data.ctrl[self.motors] = np.clip(torque, -self.effort, self.effort)
        mujoco.mj_step(self.model, self.data)
        self.step_index += 1
        mujoco.mj_forward(self.model, self.data)
        if (not np.all(np.isfinite(self.data.qpos)) or not np.all(np.isfinite(self.data.qvel)) or
                any(self.data.warning[i].number for i in range(len(self.data.warning)))):
            self.status, self.error = "fault", "MuJoCo reported a solver warning or nonfinite state"
            return
        contacts = self._contacts()
        previous = np.asarray(self.current["tcpM"])
        self.current = self._sample(target, velocity, phase, contacts, target_tcp)
        if self.material is not None:
            current = np.asarray(self.current["tcpM"])
            # The fixture command uses a downward, aligned blade during the cut.
            active = phase in ("deformable-cut", "cut-hold", "lift")
            for sub in range(4):
                a = previous + (current-previous)*sub/4
                b = previous + (current-previous)*(sub+1)/4
                try:
                    self.material.step(a if active else None,b if active else None,DT/4,capture=False)
                except (ValueError, FloatingPointError) as error:
                    self.status, self.error = "fault", str(error)
                    return
            material = self.material.snapshot()
            if material["invertedTetrahedra"] or material["bladePenetrationM"] > 0.006:
                self.status, self.error = "fault", "Material cell inversion or excessive blade penetration"
                return
            self.current["materialMetrics"] = {key: material[key] for key in (
                "reactionN", "reactionNm", "failedBonds", "componentMassKg",
                "separated", "bladePenetrationM", "minInterfaceGapM")}
        prohibited = next((record for record in contacts if not record["allowed"] and
                          (record["normalN"] > 0.1 or record["penetrationM"] > 0.0002)), None)
        if prohibited:
            self.status, self.error = "fault", "Forbidden contact: " + " / ".join(prohibited["pair"])
        elif np.any(self.data.qpos[self.pos_ids] < self.ranges[:, 0] - 0.01) or np.any(
                self.data.qpos[self.pos_ids] > self.ranges[:, 1] + 0.01):
            self.status, self.error = "fault", "An actual joint crossed the allowed range"
        elif self.step_index * DT >= PHYSICS_LIMIT_S:
            self.status, self.error = "fault", "Episode exceeded the fixed simulation time limit"
        elif self.step_index * DT >= self.finish_time:
            self.status = "complete"
        self.rows.append(self.current)
        marker = [record for record in contacts if record["allowed"] and
                  frozenset(record["pair"]) in MARKER_CONTACTS and record["normalN"] >= ACCEPTANCE["reaction_n"]]
        if marker and (self.step_index % TRACE_STRIDE == 0 or not self.trace or
                       self.step_index - self.trace[-1]["step"] > TRACE_STRIDE):
            record = max(marker, key=lambda item: item["normalN"])
            self.trace.append({"step": self.step_index, "phase": phase, "pointM": record["pointM"],
                               "normalN": record["normalN"]})

    def snapshot(self, trace_cursor=0):
        return {
            "runId": self.run_id, "scenario": self.scenario, "status": self.status, "error": self.error,
            "tool": self.recipe["tool"], "fixture": self.recipe["fixture"],
            "paperOffsetM": self.recipe["paperOffset"], "surrogateSizeM": MATERIAL_SIZE,
            "traceAppend": self.trace[trace_cursor:],
            "material": self.material.snapshot() if self.material else None, **self.current,
        }

    def export(self):
        return {
            "version": 1, "runId": self.run_id, "scenario": self.scenario, "status": self.status, "error": self.error,
            "units": "m, s, rad, N, Nm", "frame": "table", "timestepS": DT,
            "mujocoVersion": mujoco.__version__, "surrogate": {
                "sizeM": MATERIAL_SIZE, "initialCenterM": MATERIAL_CENTER,
                "cut": None, "severance": None, "postCutMass": None,
            } if self.recipe["rigid"] else None,
            "rows": self.rows, "trace": self.trace,
            "material": self.material.snapshot() if self.material else None,
            "coupling": "one-way-actual-mujoco-tcp" if self.material else None,
        }
