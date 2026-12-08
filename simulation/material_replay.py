"""Run an M4 episode driven by the measured simulated FR5 TCP."""
import argparse
import json
from pathlib import Path

from .runtime import Physics


def run():
    robot = Physics("MSM")
    robot.command("play")
    samples = []
    while robot.status == "running":
        robot.advance()
        if robot.step_index % 10 == 0 or robot.status != "running":
            samples.append({"timeS": robot.current["timeS"], "tcpM": robot.current["tcpM"],
                            **robot.material.snapshot()})
    return {"coupling": "one-way-actual-mujoco-tcp", "robotStatus": robot.status,
            "robotFault": robot.error, "material": robot.material.snapshot(), "samples": samples}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,required=True)
    args = parser.parse_args()
    result = run()
    args.output.write_text(json.dumps(result,separators=(",",":"),allow_nan=False)+"\n")
    state = result["material"]
    print(result["robotStatus"],result["robotFault"],state["failedBonds"],state["separated"],state["componentMassKg"])
