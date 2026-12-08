"""Authoritative FR5 MuJoCo simulation with a shared browser/headless stepper."""
from bisect import bisect_right
import json
from uuid import uuid4

import mujoco
import numpy as np

from .impedance import REACTION_LIMIT, impedance_torque, shift_wrench, site_jacobian
from .model import make_mjcf
from .material import MSM
from .experiment_spec import CONFIG as EXP_MATERIAL, DESIGN, ORIGIN as EXP_ORIGIN, PARAMETERS as EXP_PARAMETERS
from .portion import PIECES, plan_portion, score_portion
from .spec import ACCEPTANCE, CONFIG, DT, HERE, KD, KP, MATERIAL_CENTER, MATERIAL_SIZE

MARKER_CONTACTS = {frozenset(("tool_tip", surface)) for surface in ("paper", "board")}
SUPPORT_CONTACTS = {frozenset(("surrogate", surface)) for surface in ("board", "table", "floor")}
PUSH_CONTACT = frozenset(("tool_tip", "surrogate"))
PHYSICS_LIMIT_S = 40
TRACE_STRIDE = 5


class Physics:
    def __init__(self, scenario="HV", controller=None, *, material_substeps=4):
        if material_substeps not in (4, 8):
            raise ValueError("Material substeps must be 4 or 8")
        self.material_substeps = material_substeps
        self.reset(scenario, controller)

    def reset(self, scenario, controller=None):
        if scenario in DESIGN:
            controller = DESIGN[scenario][1] if controller is None else controller
            allowed = (DESIGN[scenario][1],)
        else:
            controller = controller or "position"
            allowed = ("position",)
        if scenario in ("free", "Rigid"):
            allowed += ("impedance",)
        elif scenario == "MSM":
            allowed += ("coupled-position", "coupled-impedance")
        if controller not in allowed:
            raise ValueError("Controller is unavailable for this scenario")
        recipe = (json.loads((HERE / "material-recipe.json").read_text()) if scenario == "MSM" or scenario in PIECES or scenario in DESIGN
                  else CONFIG["recipes"][scenario])
        if scenario in DESIGN:
            recipe.update(experiment=True, rigid=DESIGN[scenario][0] == "rigid",
                          rigidSize=EXP_PARAMETERS["boxEnvelopeM"],
                          rigidCenter=(0, 0, EXP_ORIGIN[2]+EXP_MATERIAL.size[2]/2),
                          rigidMass=EXP_PARAMETERS["nominalMassKg"], friction=EXP_MATERIAL.friction, paperLiftM=EXP_PARAMETERS["paperLiftM"])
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
        self.controller = controller
        self.desired = mujoco.MjData(model)
        self.pending_wrench = np.zeros(6)
        self.pending_point = np.zeros(3)
        self.scenario, self.recipe = scenario, recipe
        self.pos_ids, self.vel_ids, self.motors = pos_ids, vel_ids, motors
        self.ranges = model.jnt_range[joint_ids]
        self.effort = model.actuator_ctrlrange[motors, 1]
        self.tcp_id = model.site("tcp").id
        self.surrogate_id = model.body("rigid_surrogate").id if recipe["rigid"] else None
        self.points = recipe["points"]
        self.times = [point["t"] for point in self.points]
        self.rows, self.trace = [], []
        self.portion, material_config = plan_portion(scenario) if scenario in PIECES else (None, None)
        self.material = (MSM(material_config, origin=(0, 0, 0.020)) if material_config else
                         MSM(origin=(0, 0, 0.020)) if scenario == "MSM" else None)
        if scenario in DESIGN and not recipe["rigid"]:
            self.material = MSM(EXP_MATERIAL, origin=EXP_ORIGIN)
            self.portion, _ = plan_portion("Portion")
            self.material_initial = self.material.x.copy()
        self.status, self.error = "ready", None
        self.step_index = 0
        self.run_id = uuid4().hex
        self.finish_time = self.times[-1] + 0.5
        data.qpos[pos_ids] = CONFIG["home"]
        mujoco.mj_forward(model, data)
        self.current = self._sample(np.array(CONFIG["home"]), np.zeros(6), "home", (), None)

    def command(self, action, scenario=None, controller=None):
        if action == "reset":
            next_scenario = scenario if scenario is not None else self.scenario
            self.reset(next_scenario, controller if controller is not None else
                       self.controller if next_scenario == self.scenario else None)
        elif action in ("play", "step") and self.portion and self.portion["status"] == "infeasible":
            raise ValueError(self.portion["reason"])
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
            if self.scenario in DESIGN:
                # The paper is the support surface. A blade may lightly touch it at the
                # commanded endpoint; deeper penetration still triggers the interlock.
                allowed = allowed or pair == frozenset(("paper","surrogate")) or (
                    pair == frozenset(("paper","tool_tip")) and contact.dist >= -EXP_PARAMETERS["bladePaperAllowanceM"])
            tangent = float(np.hypot(force[1], force[2]))
            # Contact-frame force is on geom2; record the force on the blade.
            on_blade = None
            if self.scenario in DESIGN and pair == PUSH_CONTACT:
                on_blade = contact.frame.reshape(3,3).T @ force[:3]
                if labels[0] == "tool_tip":
                    on_blade = -on_blade
            records.append({
                "pair": labels, "allowed": allowed, "normalN": float(force[0]),
                "tangentN": tangent, "penetrationM": max(0.0, -float(contact.dist)),
                **({"bladeForceN": on_blade.tolist()} if on_blade is not None else {}),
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
        if self.controller.endswith("impedance"):
            command, track_error = impedance_torque(
                self.model, self.data, self.desired, self.tcp_id, self.pos_ids, self.vel_ids, target, velocity)
        else:
            self.desired.qpos[self.pos_ids] = target
            mujoco.mj_kinematics(self.model, self.desired)
            track_error = float(np.linalg.norm(self.desired.site_xpos[self.tcp_id] - self.data.site_xpos[self.tcp_id]))
            command = (np.array(KP) * (target - self.data.qpos[self.pos_ids]) +
                       np.array(KD) * (velocity - self.data.qvel[self.vel_ids]))
        torque = command + self.data.qfrc_bias[self.vel_ids]
        self.data.ctrl[self.motors] = np.clip(torque, -self.effort, self.effort)
        self.data.qfrc_applied[:] = 0
        applied = np.zeros(6)
        power = 0.0
        if self.scenario in DESIGN:
            reference = (self.desired.site_xpos[self.tcp_id] - CONFIG["tableOrigin"]).tolist()

        if self.controller.startswith("coupled-"):
            tcp = self.data.site_xpos[self.tcp_id] - CONFIG["tableOrigin"]
            applied = shift_wrench(self.pending_wrench[:3], self.pending_wrench[3:], self.pending_point, tcp)
            applied = np.clip(applied, -REACTION_LIMIT, REACTION_LIMIT)
            jac = site_jacobian(self.model, self.data, self.tcp_id)
            self.data.qfrc_applied[:] = jac.T @ applied
            power = float(np.dot(applied, jac @ self.data.qvel))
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
        if self.scenario in DESIGN:
            self.current.update(referenceTcpM=reference,
                                tcpTwist=(site_jacobian(self.model,self.data,self.tcp_id) @ self.data.qvel).tolist())
        self.current.update(appliedMaterialWrench=applied.tolist(), materialPowerW=power, tcpTrackingErrorM=track_error)
        if self.material is not None:
            current = np.asarray(self.current["tcpM"])
            # The fixture command uses a downward, aligned blade during the cut.
            active = phase in ("deformable-cut", "cut-hold", "lift")
            accumulated = np.zeros(6)
            count = self.material_substeps
            for sub in range(count):
                a = previous + (current-previous)*sub/count
                b = previous + (current-previous)*(sub+1)/count
                try:
                    self.material.step(a if active else None,b if active else None,DT/count,capture=False)
                    if self.controller.startswith("coupled-"):
                        accumulated += shift_wrench(self.material.force, self.material.moment, b, current)
                except (ValueError, FloatingPointError) as error:
                    self.status, self.error = "fault", str(error)
                    return
            self.pending_wrench = accumulated / count
            self.pending_point = current
            material = self.material.snapshot()
            if material["invertedTetrahedra"] or material["bladePenetrationM"] > 0.006:
                self.status, self.error = "fault", "Material cell inversion or excessive blade penetration"
                return
            self.current["materialMetrics"] = {key: material[key] for key in (
                "reactionN", "reactionNm", "failedBonds", "componentMassKg",
                "separated", "bladePenetrationM", "minInterfaceGapM")}
        if self.scenario in DESIGN:
            from .experiment_metrics import sample_metrics
            self.current["experimentSample"] = sample_metrics(self, self.current)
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

    def portion_result(self):
        if self.portion is None:
            return None
        return {"plan": self.portion, "outcome": score_portion(
            self.portion, self.material.snapshot() if self.material else None, self.status)}

    def snapshot(self, trace_cursor=0):
        return {
            "controller": self.controller, "coupling": self.coupling(),
            "runId": self.run_id, "scenario": self.scenario, "status": self.status, "error": self.error,
            "tool": self.recipe["tool"], "fixture": self.recipe["fixture"],
            "paperOffsetM": self.recipe["paperOffset"], "paperLiftM": self.recipe.get("paperLiftM",0), "surrogateSizeM": self.recipe.get("rigidSize", MATERIAL_SIZE),
            "traceAppend": self.trace[trace_cursor:],
            "experiment": self.experiment_metadata(),
            "portion": self.portion_result(),
            "material": self.material.snapshot() if self.material else None, **self.current,
        }

    def experiment_metadata(self, include_metrics=False):
        if self.scenario not in DESIGN:
            return None
        from .experiment_metrics import summarize
        return {"condition": self.scenario, "material": DESIGN[self.scenario][0],
                "parameters": EXP_PARAMETERS,
                "metrics": summarize(self) if include_metrics or self.status in ("complete","fault","stopped") else None}

    def coupling(self):
        if self.material is None:
            return None
        return "two-way-staggered" if self.controller.startswith("coupled-") else "one-way-actual-mujoco-tcp"

    def export(self):
        return {
            "version": 1, "runId": self.run_id, "scenario": self.scenario, "status": self.status, "error": self.error,
            "units": "m, s, rad, N, Nm", "frame": "table", "timestepS": DT,
            "mujocoVersion": mujoco.__version__, "materialSubsteps": self.material_substeps if self.material else None,
            "surrogate": {
                "sizeM": self.recipe.get("rigidSize", MATERIAL_SIZE),
                "initialCenterM": self.recipe.get("rigidCenter", MATERIAL_CENTER),
                "cut": None, "severance": None, "postCutMass": None,
            } if self.recipe["rigid"] else None,
            "rows": self.rows, "trace": self.trace,
            "experiment": self.experiment_metadata(include_metrics=True),
            "portion": self.portion_result(),
            "material": self.material.snapshot() if self.material else None,
            "controller": self.controller, "coupling": self.coupling(),
        }
