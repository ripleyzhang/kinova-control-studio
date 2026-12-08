"""Run exactly the same fixed-step simulator used by the browser."""
import argparse
import json
from pathlib import Path

from .metrics import summary
from .model import make_mjcf
from .runtime import Physics
from .spec import ACCEPTANCE, CONFIG


def run_case(scenario):
    physics = Physics(scenario)
    physics.command("play")
    while physics.status == "running":
        physics.advance()
    return physics.export()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("scenario", choices=[*CONFIG["recipes"], "all"])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    cases = CONFIG["recipes"] if args.scenario == "all" else [args.scenario]
    results = []
    for case in cases:
        episode = run_case(case)
        measures = summary(episode)
        (args.output / f"{case}.mjcf.xml").write_text(make_mjcf(case))
        (args.output / f"{case}.json").write_text(json.dumps(episode, separators=(",", ":"), allow_nan=False) + "\n")
        results.append(measures)
        print(json.dumps(measures, allow_nan=False))
    (args.output / "metrics.json").write_text(json.dumps(
        {"thresholds": dict(ACCEPTANCE), "episodes": results}, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
