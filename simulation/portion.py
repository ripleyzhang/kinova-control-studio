"""Synthetic M5a portion planning for the fixed, reachable M4 blade plane."""
from dataclasses import replace

from .material import MaterialConfig

LOW_G, HIGH_G, TARGET_G = 64, 71, 67.5
# Frozen independently chosen sizes. Axes aligned to the validated cut fixture.
PIECES = {
    "Portion": ("development", (0.09, 0.05, 0.03)),
    "PortionHeldOut": ("held-out", (0.086, 0.052, 0.032)),
    "PortionSmall": ("infeasible", (0.04, 0.04, 0.03)),
}


def in_range(mass_g):
    return LOW_G <= mass_g <= HIGH_G


def plan_portion(name):
    split, size = PIECES[name]
    length, width, height = size
    config = MaterialConfig(size=size)
    grams_per_m = width * height * config.density * 1000
    total = length * grams_per_m
    # A 1 mm candidate grid and a 15 mm minimum support length on each side.
    candidates = [(i / 1000, i / 1000 * grams_per_m)
                  for i in range(15, int((length - 0.015) * 1000) + 1)]
    feasible = [(left, mass) for left, mass in candidates if in_range(mass)]
    plan = {"piece": name, "split": split, "sizeM": size, "densityKgM3": config.density,
            "rangeG": [LOW_G, HIGH_G], "totalG": total, "gridStepM": 0.001,
            "resolutionHalfStepG": grams_per_m * 0.0005,
            "worldPlaneXInTableM": 0.0, "designatedSide": "negative-x"}
    if not feasible:
        plan.update(status="infeasible", reason="No supported candidate yields a 64–71 g portion.")
        return plan, None
    left, mass = min(feasible, key=lambda candidate: abs(candidate[1] - TARGET_G))
    plan.update(status="planned", leftLengthM=left, predictedG=mass, remainingG=total-mass)
    return plan, replace(config, left_length=left)


def score_portion(plan, material, robot_status):
    if plan["status"] == "infeasible":
        return {"status": "infeasible", "actualG": None}
    masses = material["componentMassKg"] if material else []
    actual = masses[0] * 1000 if len(masses) == 2 else None
    if robot_status == "fault":
        status = "motion-fault"
    elif robot_status == "stopped":
        status = "stopped-incomplete" if actual is None else "stopped"
    elif robot_status != "complete":
        status = "pending"
    elif actual is None:
        status = "incomplete-severance"
    elif not material["separated"]:
        status = "not-separated"
    else:
        status = "success" if in_range(actual) else "out-of-range"
    return {"status": status, "actualG": actual,
            "predictionErrorG": actual - plan["predictedG"] if actual is not None else None}
