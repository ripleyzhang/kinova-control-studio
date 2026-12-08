"""Reproduce accepted and rejected synthetic M5a outcomes."""
import argparse
import json
from pathlib import Path

from .portion import PIECES, plan_portion, score_portion
from .runtime import Physics


def run(name, partial=False):
    physics = Physics(name)
    if physics.material:
        physics.command("play")
        while physics.status == "running":
            physics.advance()
            if partial and 0 < physics.current.get("materialMetrics", {}).get("failedBonds", 0) < len(physics.material.damage):
                physics.command("stop")
    result = physics.export()
    if name == "MSM":
        # Score the existing M4 reference without relabeling its equal-cut mass as the target.
        plan, _ = plan_portion("Portion")
        plan.update(piece="M4 midpoint reference", totalG=120, predictedG=60, remainingG=60, sizeM=(0.08, 0.05, 0.03), leftLengthM=0.04)
        result["portion"] = {"plan": plan, "outcome": score_portion(plan, result["material"], result["status"])}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for label, name, partial in [
        *((name, name, False) for name in PIECES),
        ("PortionRepeat", "Portion", False), ("PortionPartial", "Portion", True),
        ("OutOfRange", "MSM", False),
    ]:
        result = run(name, partial)
        (args.output / f"{label}.json").write_text(json.dumps(result, separators=(",", ":"), allow_nan=False)+"\n")
        print(label, result["status"], result["portion"]["outcome"], flush=True)
