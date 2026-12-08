"""M3 fixed local simulation configuration and acceptance tolerances."""
from pathlib import Path
import json
from types import MappingProxyType

HERE = Path(__file__).resolve().parent
URDF = HERE.parent / "apps/web/public/robots/fr5-v6/robot.urdf"
CONFIG = json.loads((HERE / "recipes.json").read_text())
DT = 0.002
CONTROLLERS = ("position", "impedance", "coupled-position", "coupled-impedance")
SNAPSHOT_PERIOD = 0.02
GRAVITY = (0, 0, -9.81)
FRICTION = 0.45
MATERIAL_MASS = 0.12
MATERIAL_SIZE = (0.064, 0.048, 0.034)
MATERIAL_CENTER = (0.015, 0.045, 0.016 + MATERIAL_SIZE[2] / 2 + 0.004)
KP = (440, 560, 460, 190, 130, 85)
KD = (42, 55, 46, 20, 15, 10)
ACCEPTANCE = MappingProxyType({
    "free_end_m": 0.008,
    "reaction_n": 0.1,
    "max_penetration_m": 0.006,
    "line_target_m": 0.08,
    "line_length_error_m": 0.008,
    "line_direction_deg": 10.0,
    "line_gap_m": 0.012,
    "parallel_target_m": 0.02,
    "parallel_spacing_error_m": 0.006,
    "relocation_error_m": 0.008,
    "rigid_slip_m": 0.012,
})
