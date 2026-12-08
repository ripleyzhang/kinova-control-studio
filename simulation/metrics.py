"""Measurements from native simulator samples and recorded surface contact."""
from itertools import groupby
import math

from .spec import ACCEPTANCE, CONFIG, DT


def summary(episode):
    rows = episode["rows"]
    touches = [c for row in rows for c in row["contacts"] if "tool_tip" in c["pair"]]
    lines = []
    for phase, group in groupby(rows, key=lambda row: row["phase"]):
        run = list(group)
        if not phase.startswith("draw-"):
            continue
        first_step, last_step = run[0]["step"], run[-1]["step"]
        points = [sample["pointM"] for sample in episode["trace"]
                  if first_step <= sample["step"] <= last_step]
        if len(points) < 2:
            lines.append({"axis": phase[-1], "samples": len(points)})
            continue
        dx, dy = (points[-1][i] - points[0][i] for i in range(2))
        along, across = (dx, dy) if phase.endswith("H") else (dy, dx)
        lines.append({
            "axis": phase[-1], "samples": len(points), "lengthM": math.hypot(dx, dy),
            "directionErrorDeg": math.degrees(math.atan2(abs(across), abs(along))),
            "largestGapM": max(math.dist(a[:2], b[:2]) for a, b in zip(points, points[1:])),
            "meanYM": sum(p[1] for p in points) / len(points),
        })
    origin = episode["surrogate"]
    end = rows[-1] if rows else None
    target = CONFIG["recipes"][episode["scenario"]]["points"][-1].get("position")
    lift_phases = [list(group) for phase, group in groupby(rows, key=lambda row: row["phase"]) if phase == "lift"]
    return {
        "scenario": episode["scenario"], "status": episode["status"], "error": episode["error"],
        "durationS": end["timeS"] if end else 0, "controlPeriodS": DT,
        "maxToolNormalN": max((contact["normalN"] for contact in touches), default=0),
        "maxToolTangentN": max((contact["tangentN"] for contact in touches), default=0),
        "maxToolPenetrationM": max((contact["penetrationM"] for contact in touches), default=0),
        "toolContactOnsetS": next((row["timeS"] for row in rows if any(
            "tool_tip" in contact["pair"] and contact["normalN"] >= ACCEPTANCE["reaction_n"]
            for contact in row["contacts"])), None),
        "liftRelease": bool(lift_phases) and all(not any(
            "tool_tip" in contact["pair"] and contact["normalN"] >= ACCEPTANCE["reaction_n"]
            for row in lift[-25:] for contact in row["contacts"]) for lift in lift_phases),
        "maxJointTrackingErrorRad": max((max(abs(a-b) for a,b in zip(row["q"], row["targetQ"])) for row in rows), default=0),
        "endErrorM": math.dist(end["tcpM"], target) if end and target else None,
        "lines": lines,
        "parallelSpacingM": [abs(b["meanYM"] - a["meanYM"]) for a, b in zip(lines, lines[1:])
                            if "meanYM" in a and "meanYM" in b and a["axis"] == b["axis"] == "H"],
        "slipM": math.dist(end["surrogate"]["positionM"][:2], origin["initialCenterM"][:2]) if origin and end else None,
    }
