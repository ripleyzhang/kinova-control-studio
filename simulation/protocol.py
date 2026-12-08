"""Small strict command envelope shared by the simulator and tests."""
import json

from .spec import CONTROLLERS

ACTIONS = {"reset", "play", "pause", "step", "stop", "export"}


def parse_command(text, session, last_sequence, scenarios):
    if len(text) > 2048:
        raise ValueError("Command exceeds 2048 characters")
    try:
        command = json.loads(text)
    except json.JSONDecodeError:
        raise ValueError("Invalid command JSON") from None
    if not isinstance(command, dict) or set(command) - {"sessionId", "commandSeq", "action", "scenario", "controller"}:
        raise ValueError("Unknown command field or invalid envelope")
    if command.get("sessionId") != session:
        raise ValueError("Command session does not match")
    seq = command.get("commandSeq")
    if type(seq) is not int or not last_sequence < seq <= 2**31 - 1:
        raise ValueError("Stale or invalid command sequence")
    action = command.get("action")
    if not isinstance(action, str) or action not in ACTIONS:
        raise ValueError("Unknown command action")
    scenario = command.get("scenario")
    if "scenario" in command and (action != "reset" or not isinstance(scenario, str) or scenario not in scenarios):
        raise ValueError("Scenario must be a known reset option")
    controller = command.get("controller")
    if "controller" in command and (action != "reset" or not isinstance(controller, str) or controller not in CONTROLLERS):
        raise ValueError("Controller must be a supported reset option")
    return seq, action, scenario, controller
