"""Frozen synthetic M6 comparison design."""
from dataclasses import asdict

from .material import MaterialConfig

VERSION = "m6-box-cut-v1"
REPEATS = 3
CONFIG = MaterialConfig(size=(0.09, 0.05, 0.03))
ORIGIN = (0, 0, 0.020)
DESIGN = {
    "A1": ("rigid", "position"),
    "A2": ("rigid", "impedance"),
    "B1": ("MSM", "coupled-position"),
    "B2": ("MSM", "coupled-impedance"),
    "B1O": ("MSM", "position"),
}
# Compare A1/B1 with feedback active in both. B1O is the one-way ablation.
UNAVAILABLE = {"C1": "MPM adapter unavailable", "C2": "MPM adapter unavailable"}
BOUNDS = {"peakTrackingMm": 20, "penetrationMm": 6, "absoluteWorkJ": 2}
PARAMETERS = {
    "version": VERSION, "repeats": REPEATS, "seed": None, "split": "development",
    "originM": ORIGIN, "boxEnvelopeM": (CONFIG.size[0] + CONFIG.cohesive_rest, *CONFIG.size[1:]),
    "nominalMassKg": 0.135, "material": asdict(CONFIG), "calibration": "synthetic: uncalibrated",
    "trajectory": "material-recipe.json", "comparisonBounds": BOUNDS,
    "bladePaperAllowanceM": 0.0008, "paperLiftM": 0.003,
    "contactWindow": ["deformable-cut", "cut-hold", "lift"],
}
