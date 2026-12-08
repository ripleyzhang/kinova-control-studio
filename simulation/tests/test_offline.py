import json
import math
import unittest
import xml.etree.ElementTree as ET

from simulation.model import make_mjcf
from simulation.protocol import parse_command
from simulation.spec import CONFIG, DT, URDF


class OfflineTests(unittest.TestCase):
    def test_conversion_preserves_frames_joint_axes_ranges_effort_and_inertia(self):
        source = ET.parse(URDF)
        root = ET.fromstring(make_mjcf("HV"))
        self.assertEqual(float(root.find("option").get("timestep")), DT)
        for j in source.findall(".//joint[@type='revolute']"):
            name = j.get("name")
            body = root.find(f".//body[@name='{j.find('child').get('link')}']")
            self.assertEqual(body.get("pos"), j.find("origin").get("xyz"))
            self.assertAlmostEqual(math.hypot(*map(float, body.get("quat").split())), 1)
            hinge = body.find(f"joint[@name='{name}']")
            limit = j.find("limit")
            self.assertEqual(hinge.get("axis"), j.find("axis").get("xyz"))
            self.assertEqual(hinge.get("range"), f"{limit.get('lower')} {limit.get('upper')}")
            motor = root.find(f"actuator/motor[@joint='{name}']")
            self.assertEqual(list(map(float, motor.get("ctrlrange").split())),
                             [-float(limit.get("effort")), float(limit.get("effort"))])
            inertia = source.find(f".//link[@name='{body.get('name')}']/inertial")
            self.assertEqual(body.find("inertial").get("mass"), inertia.find("mass").get("value"))
            tensor = inertia.find("inertia")
            self.assertEqual(body.find("inertial").get("fullinertia").split(),
                             [tensor.get(k) for k in ("ixx","iyy","izz","ixy","ixz","iyz")])

    def test_contact_configuration_and_sheet_relocation(self):
        hv = ET.fromstring(make_mjcf("HV"))
        relocated = ET.fromstring(make_mjcf("Relocated"))
        origin = list(map(float, hv.find(".//geom[@name='paper']").get("pos").split()))
        shifted = list(map(float, relocated.find(".//geom[@name='paper']").get("pos").split()))
        for i, expected in enumerate([0.015, 0.02, 0]):
            self.assertAlmostEqual(shifted[i] - origin[i], expected)
        rigid = ET.fromstring(make_mjcf("Rigid"))
        self.assertIsNotNone(rigid.find(".//freejoint[@name='surrogate_free']"))
        self.assertIsNone(rigid.find(".//geom[@name='paper']"))
        self.assertIsNotNone(ET.fromstring(make_mjcf("Forbidden")).find(".//geom[@name='fixture']"))

    def test_frozen_commands_use_home_and_preserve_limits(self):
        for name, recipe in CONFIG["recipes"].items():
            points = recipe["points"]
            self.assertEqual(points[0]["q"], CONFIG["home"], name)
            self.assertEqual(points[0]["t"], 0)
            self.assertLess(points[-1]["t"], 39.5)
            for current, previous in zip(points[1:], points):
                interval = current["t"] - previous["t"]
                self.assertGreater(interval, 0)
                change = max(abs(a-b) for a, b in zip(current["q"], previous["q"]))
                self.assertLessEqual(1.5 * change / interval, 0.600000001)
                self.assertLessEqual(6 * change / interval**2, 3.000000001)

    def test_wire_envelope_and_stale_commands(self):
        base = dict(sessionId="local", commandSeq=2, action="reset", scenario="HV")
        self.assertEqual(parse_command(json.dumps(base), "local", 1, {"HV"}), (2, "reset", "HV", None))
        for fields in [
            {"sessionId": "stale"}, {"commandSeq": 1}, {"commandSeq": True}, {"action": ["reset"]},
            {"scenario": {}}, {"scenario": None}, {"scenario": "missing"}, {"action": "play"}, {"extra": None},
        ]:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                parse_command(json.dumps({**base, **fields}), "local", 1, {"HV"})
        for value in ["[1]", "{", "x" * 2049]:
            with self.subTest(value=value[:12]), self.assertRaises(ValueError):
                parse_command(value, "local", 1, {"HV"})


if __name__ == "__main__":
    unittest.main()
