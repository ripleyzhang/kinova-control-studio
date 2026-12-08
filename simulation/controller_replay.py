"""Matched controller runs using the shared browser runtime."""
import argparse
import json
from pathlib import Path

import numpy as np

from .runtime import Physics
from .spec import DT

# Synthetic validation bounds fixed before running comparisons.
TRACKING_BOUND_M = 0.020
PENETRATION_BOUND_M = 0.006
WORK_BOUND_J = 2.0


def run(scenario, controller, substeps=4):
    physics = Physics(scenario, controller, material_substeps=substeps)
    physics.command("play")
    while physics.status == "running":
        physics.advance()
    result = physics.export()
    rows = result["rows"]
    metrics = [row.get("materialMetrics", {}) for row in rows]
    summary = {
        "status": result["status"], "error": result["error"],
        "peakTrackingMm": max(row["tcpTrackingErrorM"] for row in rows)*1000,
        "peakNativeForceN": max((c["normalN"] for row in rows for c in row["contacts"]
                                 if "tool_tip" in c["pair"]), default=0),
        "peakAppliedForceN": max(float(np.linalg.norm(row["appliedMaterialWrench"][:3])) for row in rows),
        "materialWorkJ": sum(row["materialPowerW"] for row in rows)*DT,
        "absoluteMaterialWorkJ": sum(abs(row["materialPowerW"]) for row in rows)*DT,
        "peakMaterialPenetrationMm": max(m.get("bladePenetrationM",0) for m in metrics)*1000,
        "failedBonds": max(m.get("failedBonds",0) for m in metrics),
        "separated": bool(result["material"] and result["material"]["separated"]),
        "maxTorqueNm": np.max(np.abs([row["torqueNm"] for row in rows]),axis=0).tolist(),
    }
    summary["bounded"] = (result["status"] == "complete" and
                          summary["peakTrackingMm"] <= TRACKING_BOUND_M*1000 and
                          summary["peakMaterialPenetrationMm"] <= PENETRATION_BOUND_M*1000 and
                          summary["absoluteMaterialWorkJ"] <= WORK_BOUND_J and
                          bool(np.all(np.asarray(summary["maxTorqueNm"]) <= physics.effort)))
    return result, summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("scenarios", nargs="*", default=["free", "Rigid", "MSM"])
    parser.add_argument("--substeps", type=int, choices=(4, 8), default=4)
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for scenario in args.scenarios:
        controllers = ("position","impedance") if scenario != "MSM" else ("position","coupled-position","coupled-impedance")
        for controller in controllers:
            reference_rows = None
            for repeat in range(args.repeat):
                result, summary = run(scenario,controller,args.substeps)
                if reference_rows is not None:
                    assert result["rows"] == reference_rows, (scenario, controller)
                reference_rows = result["rows"]
                if repeat == 0:
                    path = args.output / f"{scenario}-{controller}.json"
                    path.write_text(json.dumps(result,separators=(",",":"),allow_nan=False))
                    print(json.dumps({"scenario":scenario,"controller":controller,**summary}),flush=True)


if __name__ == "__main__":
    main()
