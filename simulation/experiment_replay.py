"""Run versioned M6 conditions and export raw data, manifest and SVG plots."""
import argparse
import gzip
import math
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import platform
from time import perf_counter

import mujoco
import numpy as np

from .experiment_spec import BOUNDS, DESIGN, PARAMETERS, REPEATS, UNAVAILABLE
from .impedance import STIFFNESS, DAMPING, REACTION_LIMIT, WRENCH_LIMIT
from .material import MaterialConfig
from .runtime import Physics
from .spec import CONFIG, DT, HERE, KD, KP, URDF


def save(path, data):
    path.write_text(json.dumps(data,separators=(",",":"),allow_nan=False)+"\n")


def frozen_config():
    inputs = [URDF, *(HERE/name for name in (
        "material-recipe.json","recipes.json","experiment_spec.py","experiment_metrics.py",
        "runtime.py","model.py","material.py","impedance.py","portion.py","spec.py"))]
    return {"parameters":PARAMETERS, "design":DESIGN, "unavailable":UNAVAILABLE,
            "controller": {"kp":KP,"kd":KD,"cartesianStiffness":STIFFNESS.tolist(),
                           "cartesianDamping":DAMPING.tolist(),"wrenchLimit":WRENCH_LIMIT.tolist(),
                           "reactionLimit":REACTION_LIMIT.tolist()},
            "calibrationSplit":"M4 synthetic reference","heldOutSplit":"M5a PortionHeldOut, not reused in M6",
            "initialQ":CONFIG["home"],"dt":DT,"materialSubsteps":4,
            "materialDefault":asdict(MaterialConfig()),"mujoco":mujoco.__version__,"numpy":np.__version__,
            "host":platform.platform(),"inputSha256":{p.name:sha256(p.read_bytes()).hexdigest() for p in inputs}}


def run_episode(condition):
    physics = Physics(condition)
    physics.command("play")
    start = perf_counter()
    while physics.status == "running":
        physics.advance()
    elapsed = perf_counter() - start
    episode = physics.export()
    metrics = episode["experiment"]["metrics"]
    metrics.update(wallS=elapsed, realtimeFactor=metrics["simulationTimeS"]/max(elapsed, 1e-9))
    bounded = (physics.status=="complete" and metrics["peakTrackingMm"] <= BOUNDS["peakTrackingMm"] and
               metrics["peakPenetrationMm"] <= BOUNDS["penetrationMm"] and
               (metrics["absoluteWorkJ"] or 0) <= BOUNDS["absoluteWorkJ"])
    metric_status = "passed" if bounded else "failed"
    return episode, {"condition":condition,"bounds":metric_status,**metrics}


def write_plot(episodes,path):
    colors = ("#007faa","#a84022","#08795f","#703fa1","#566578")
    width, height = 810, 520
    x0, x1 = 80, 776
    duration = max((rows[-1]["timeS"] for _,rows in episodes if rows),default=1)
    specs = [
        ("TCP Z (mm)", lambda row: row["tcpM"][2]*1000),
        ("Blade reaction (N)", lambda row: row["experimentSample"]["forceN"]),
        ("Deformation (mm; rigid N/A)", lambda row: row["experimentSample"]["deformationMm"]),
    ]
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
           '<rect width="100%" height="100%" fill="#fff"/>',
           '<g font-family="system-ui,sans-serif" font-size="13" fill="#152635">']
    for i,(name,_) in enumerate(episodes):
        out.append(f'<text x="{80+i*114}" y="23" fill="{colors[i]}">{name}</text>')
    for index,(label,read) in enumerate(specs):
        top, bottom = 49 + index*152, 166 + index*152
        curves = [(i,[(row["timeS"],read(row)) for row in rows]) for i,(_,rows) in enumerate(episodes)]
        values = [value for _,curve in curves for _,value in curve if value is not None]
        low, high = min(values,default=0),max(values,default=0)
        if high <= low:
            high = low+1
        out += [f'<text x="{x0}" y="{top-7}">{label}</text>',
                f'<path d="M{x0} {top}V{bottom}H{x1}" fill="none" stroke="#aab7c2"/>',
                f'<text x="8" y="{top+5}">{high:.2f}</text><text x="8" y="{bottom}">{low:.2f}</text>']
        for color,curve in curves:
            valid = [(t,v) for t,v in curve if v is not None]
            # Preserve the actual sampled peaks. Plot contains no interpolated input data.
            points = " ".join(f"{x0+t/duration*(x1-x0):.2f},{bottom-(v-low)/(high-low)*(bottom-top):.2f}" for t,v in valid)
            if points:
                out.append(f'<polyline points="{points}" stroke="{colors[color]}" fill="none" stroke-width="1.5"/>')
        out.append(f'<text x="{x0}" y="{bottom+17}">0 s</text><text x="{x1-45}" y="{bottom+17}">{duration:.2f} s</text>')
    path.write_text("\n".join(out+["</g></svg>"]))


def verify_bundle(directory):
    manifest = json.loads((directory/"manifest.json").read_text())
    curves = []
    reference_targets = None
    for record in manifest["episodes"]:
        path = directory/record["raw"]
        raw = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
        episode = json.loads(raw)
        rows = episode["rows"]
        assert sha256(json.dumps(rows,separators=(",",":")).encode()).hexdigest() == record["traceSha256"]
        errors = [row["tcpTrackingErrorM"] for row in rows]
        assert math.isclose(math.sqrt(sum(e*e for e in errors)/len(errors))*1000,record["tcpRmseMm"],abs_tol=1e-10)
        window = [r["experimentSample"] for r in rows if r["experimentSample"]["contactWindow"]]
        assert max((s["forceN"] for s in window),default=None) == record["peakForceN"]
        targets = [(r["targetTimeS"],r["targetQ"]) for r in rows]
        if reference_targets is None:
            reference_targets = targets
        overlap = min(len(reference_targets),len(targets))
        assert reference_targets[:overlap] == targets[:overlap], record["condition"]
        if record["trial"] == 1:
            curves.append((record["condition"],rows))
    write_plot(curves,directory/"comparison-verified.svg")
    assert (directory/"comparison.svg").read_bytes() == (directory/"comparison-verified.svg").read_bytes()
    print(f"PASS: {len(manifest['episodes'])} raw traces, TCP RMSE, force peaks, matched commands and regenerated plot")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--condition",choices=DESIGN)
    parser.add_argument("--verify-bundle", action="store_true")
    args = parser.parse_args()
    if args.verify_bundle:
        verify_bundle(args.output)
        return
    args.output.mkdir(parents=True,exist_ok=True)
    frozen = frozen_config()
    save(args.output/"frozen.json",frozen)
    summaries, curves = [], []
    for condition in ([args.condition] if args.condition else DESIGN):
        reference = None
        for trial in range(1,REPEATS+1):
            episode, metrics = run_episode(condition)
            stem = f"{condition}-{trial}"
            raw_name = stem+".json.gz"
            payload = json.dumps(episode,separators=(",",":"),allow_nan=False).encode()
            (args.output/raw_name).write_bytes(gzip.compress(payload, compresslevel=3,mtime=0))
            signature = sha256(json.dumps(episode["rows"],separators=(",",":")).encode()).hexdigest()
            if reference is None:
                reference = signature
                curves.append((condition,episode["rows"]))
            record = {"trial":trial,"raw":raw_name,"traceSha256":signature,
                      "matchesFirst":signature==reference,**metrics}
            summaries.append(record)
            print(json.dumps(record),flush=True)
    scored = [r for r in summaries if r["portionMassG"] is not None and r["separated"]]
    save(args.output/"manifest.json",{
        "frozen":"frozen.json","episodes":summaries,"unavailable":UNAVAILABLE,
        "portionStarted":sum(r["condition"].startswith("B") for r in summaries),
        "portionScored":len(scored),"portionHits":sum(r["portionOutcome"]=="success" and r["bounds"]=="passed" for r in summaries),
    })
    write_plot(curves,args.output/"comparison.svg")


if __name__ == "__main__":
    main()
