"""Metrics from synchronized simulation samples; all distances in SI before presentation."""
import numpy as np

from .experiment_spec import PARAMETERS
from .spec import DT


def deformation_mm(reference, current):
    a = reference - reference.mean(axis=0)
    b = current - current.mean(axis=0)
    u, _, vt = np.linalg.svd(a.T @ b)
    rotation = u @ vt
    if np.linalg.det(rotation) < 0:
        u[:, -1] *= -1
        rotation = u @ vt
    return float(np.sqrt(np.mean(np.sum((a @ rotation - b)**2, axis=1))) * 1000)


def sample_metrics(physics, row):
    in_window = row["phase"] in PARAMETERS["contactWindow"]
    deformation = None
    component = None
    center = None
    if physics.material is not None:
        material = physics.material
        # Use the interval-averaged tool wrench for two-way runs, the last material
        # substep for the one-way diagnostic. Both are about the current TCP.
        if physics.controller.startswith("coupled-"):
            force, moment = np.split(physics.pending_wrench, 2)
        else:
            force, moment = material.force, material.moment
        component = row.get("materialMetrics")
        if physics.step_index % 10 == 0:
            deformation = deformation_mm(physics.material_initial, material.x)
        index = slice(None,material.mid) if component and component["failedBonds"] == len(material.damage) else slice(None)
        center = np.average(material.x[index],axis=0,weights=material.mass[index])
        initial = np.average(physics.material_initial[index],axis=0,weights=material.mass[index])
    else:
        force, moment = np.zeros(3), np.zeros(3)
        for contact in row["contacts"]:
            if "bladeForceN" in contact:
                contact_force = np.asarray(contact["bladeForceN"])
                force += contact_force
                moment += np.cross(np.asarray(contact["pointM"])-row["tcpM"],contact_force)
        if row["surrogate"]:
            center = np.asarray(row["surrogate"]["positionM"])
            initial = np.asarray(physics.recipe["rigidCenter"])
    reaction = np.r_[force,moment]
    return {
        "contactWindow": in_window, "bladeReaction": reaction.tolist(),
        "forceN": float(np.linalg.norm(force)),
        "slipMm": float(np.linalg.norm((center-initial)[:2])*1000) if center is not None else None,
        "deformationMm": deformation, "componentMassG": (
            component["componentMassKg"][0]*1000 if component and len(component["componentMassKg"]) == 2 else None),
        "resistingPowerW": float(-reaction @ row["tcpTwist"]) if in_window else 0.0,
    }


def summarize(physics):
    rows = physics.rows
    samples = [row["experimentSample"] for row in rows]
    window = [s for s in samples if s["contactWindow"]]
    errors = [row["tcpTrackingErrorM"] for row in rows]
    deformation = [s["deformationMm"] for s in samples if s["deformationMm"] is not None]
    result = physics.portion_result()
    mass = result["outcome"]["actualG"] if result else None
    material = physics.material.snapshot() if physics.material else None
    return {
        "trackingSamples": len(errors), "plannedSamples": int(np.ceil(physics.finish_time / DT)),
        "tcpRmseMm": float(np.sqrt(np.mean(np.square(errors)))*1000) if errors else None,
        "peakTrackingMm": max(errors)*1000 if errors else None,
        "contactWindowSamples": len(window), "samplePeriodS": DT,
        "peakForceN": max((s["forceN"] for s in window),default=None),
        "finalSlipMm": samples[-1]["slipMm"] if samples else None,
        "peakDeformationMm": max(deformation,default=None),
        "netResistingWorkJ": sum(s["resistingPowerW"] for s in window)*DT if window else None,
        "positiveInputWorkJ": sum(max(s["resistingPowerW"],0) for s in window)*DT if window else None,
        "absoluteWorkJ": sum(abs(s["resistingPowerW"]) for s in window)*DT if window else None,
        "failedBonds": material["failedBonds"] if material else None,
        "severed": len(material["componentMassKg"]) == 2 if material else None,
        "separated": material["separated"] if material else None,
        "portionMassG": mass, "measuredMassG": None,
        "midpointErrorG": abs(mass-67.5) if mass is not None else None,
        "outsideRangeG": max(64-mass,mass-71,0) if mass is not None else None,
        "portionOutcome": result["outcome"]["status"] if result else None,
        "motionStatus": physics.status, "fault": physics.error, "simulationTimeS": physics.step_index*DT,
        "peakPenetrationMm": max((max(
            [row.get("materialMetrics",{}).get("bladePenetrationM",0)] +
            [c["penetrationM"] for c in row["contacts"] if "bladeForceN" in c]) for row in rows),default=0)*1000,
    }
