"""Convert the pinned FR5 URDF chain into headless MuJoCo MJCF."""
import math
import xml.etree.ElementTree as ET

from .spec import CONFIG, DT, FRICTION, GRAVITY, MATERIAL_CENTER, MATERIAL_MASS, MATERIAL_SIZE, URDF

ARM_RADII = (0.055, 0.050, 0.044, 0.039, 0.035, 0.032)


def values(*items):
    return " ".join(f"{item:.12g}" for item in items)


def urdf_rpy_to_quaternion(rpy):
    # URDF fixed-axis roll/pitch/yaw means Rz(yaw) @ Ry(pitch) @ Rx(roll).
    cr, cp, cy = (math.cos(angle / 2) for angle in rpy)
    sr, sp, sy = (math.sin(angle / 2) for angle in rpy)
    return values(cr*cp*cy + sr*sp*sy, sr*cp*cy - cr*sp*sy,
                  cr*sp*cy + sr*cp*sy, cr*cp*sy - sr*sp*cy)


def origin(element):
    node = element.find("origin")
    if node is None:
        return "0 0 0", "1 0 0 0"
    return node.get("xyz", "0 0 0"), urdf_rpy_to_quaternion(list(map(float, node.get("rpy", "0 0 0").split())))


def make_mjcf(scenario, recipe=None):
    recipe = CONFIG["recipes"][scenario] if recipe is None else recipe
    urdf = ET.parse(URDF).getroot()
    links = {link.get("name"): link for link in urdf.findall("link")}
    joints = urdf.findall("joint[@type='revolute']")
    if len(joints) != 6:
        raise ValueError("Expected the pinned six-joint FR5 chain")

    root = ET.Element("mujoco", model="fr5_v6_m3")
    ET.SubElement(root, "compiler", angle="radian", autolimits="true", inertiafromgeom="auto")
    ET.SubElement(root, "option", timestep=str(DT), gravity=values(*GRAVITY),
                  integrator="implicitfast", cone="elliptic", iterations="60")
    defaults = ET.SubElement(root, "default")
    ET.SubElement(defaults, "geom", condim="3", friction=values(recipe.get("friction", FRICTION), 0.005, 0.0001),
                  solref="0.012 1", solimp="0.9 0.95 0.001")
    world = ET.SubElement(root, "worldbody")
    table = CONFIG["tableOrigin"]
    for obstacle in CONFIG["obstacles"]:
        name = obstacle["id"]
        if name == "fixture" and not recipe["fixture"]:
            continue
        if name == "paper" and recipe["rigid"] and not recipe.get("experiment"):
            continue
        center = [v + axis for v, axis in zip(obstacle["center"], table)]
        if name == "paper":
            center[2] += recipe.get("paperLiftM", 0)
            for i, offset in enumerate(recipe["paperOffset"]):
                center[i] += offset
        ET.SubElement(world, "geom", name=name, type="box", pos=values(*center),
                      size=values(*(v / 2 for v in obstacle["size"])), contype="2", conaffinity="5")
    ET.SubElement(world, "geom", name="floor", type="plane", pos="0 0 -0.09",
                  size="2 2 0.02", contype="2", conaffinity="5")
    if recipe["rigid"]:
        surrogate = ET.SubElement(world, "body", name="rigid_surrogate",
                                  pos=values(*(a+b for a,b in zip(recipe.get("rigidCenter", MATERIAL_CENTER), table))))
        ET.SubElement(surrogate, "freejoint", name="surrogate_free")
        ET.SubElement(surrogate, "geom", name="surrogate", type="box",
                      size=values(*(v / 2 for v in recipe.get("rigidSize", MATERIAL_SIZE))), mass=str(recipe.get("rigidMass", MATERIAL_MASS)),
                      contype="4", conaffinity="3")

    body = ET.SubElement(world, "body", name="base_link")
    ET.SubElement(body, "geom", name="arm_base", type="cylinder", pos="0 0 0.04", size="0.065 0.04",
                  contype="1", conaffinity="7")
    contact = ET.SubElement(root, "contact")
    actuator = ET.SubElement(root, "actuator")
    names = ["base_link"]
    mount_joint = urdf.find("joint[@name='tool']")
    mount_pos, mount_quat = origin(mount_joint)
    for i, joint in enumerate(joints):
        name = joint.get("name")
        if joint.find("parent").get("link") != names[-1]:
            raise ValueError("FR5 joints are not in chain order")
        child = joint.find("child").get("link")
        pos, quat = origin(joint)
        body = ET.SubElement(body, "body", name=child, pos=pos, quat=quat)
        names.append(child)
        inertial = links[child].find("inertial")
        inertia_pos, inertia_quat = origin(inertial)
        if inertia_quat != "1 0 0 0":
            raise ValueError("Body-relative inertia rotation has not been converted")
        tensor = inertial.find("inertia").attrib
        ET.SubElement(body, "inertial", pos=inertia_pos, mass=inertial.find("mass").get("value"),
                      fullinertia=" ".join(tensor[key] for key in ("ixx", "iyy", "izz", "ixy", "ixz", "iyz")))
        limit = joint.find("limit")
        ET.SubElement(body, "joint", name=name, type="hinge", axis=joint.find("axis").get("xyz"),
                      range=f"{limit.get('lower')} {limit.get('upper')}", damping="0.8", armature="0.06")
        end = origin(joints[i + 1])[0] if i + 1 < len(joints) else mount_pos
        if math.hypot(*map(float, end.split())) < 0.01:
            raise ValueError(f"Arm capsule has coincident endpoints: {child}")
        ET.SubElement(body, "geom", name=f"arm_{name}", type="capsule", size=str(ARM_RADII[i]),
                      fromto=f"0 0 0 {end}", contype="1", conaffinity="7")
        effort = float(limit.get("effort"))
        ET.SubElement(actuator, "motor", joint=name, name=f"torque_{name}", gear="1",
                      ctrlrange=values(-effort, effort), forcerange=values(-effort, effort))

    tool = CONFIG["tools"][recipe["tool"]]
    tool_body = ET.SubElement(body, "body", name="m3_tool", pos=mount_pos, quat=mount_quat)
    ET.SubElement(tool_body, "inertial", pos=values(0,0,tool["length"] / 2),
                  mass="0.045", diaginertia="0.000025 0.000025 0.000004")
    shaft_clearance = 0.040 if recipe["rigid"] else 0.023
    ET.SubElement(tool_body, "geom", name="tool_shaft", type="capsule", size=str(tool["radius"]),
                  fromto=values(0,0,0.008,0,0,tool["length"] - shaft_clearance), contype="1", conaffinity="7")
    if recipe.get("experiment"):
        # Same capped wedge dimensions as the MSM analytic blade.
        length = tool["length"]
        depth = 0.003 / 0.55
        vertices = [(x, y, length-z) for y in (-0.032, 0.032)
                    for x, z in ((0,0),(-0.003,depth),(0.003,depth),(-0.003,0.035),(0.003,0.035))]
        asset = ET.SubElement(root, "asset")
        ET.SubElement(asset, "mesh", name="m6_wedge", vertex=values(*(v for point in vertices for v in point)))
        tool_body.find("geom[@name='tool_shaft']").set("contype", "8")
        tool_body.find("geom[@name='tool_shaft']").set("conaffinity", "3")
        ET.SubElement(tool_body, "geom", name="tool_tip", type="mesh", mesh="m6_wedge",
                      contype="1", conaffinity="7")
    else:
        radius = 0.004 if recipe["tool"] == "marker" else 0.008
        ET.SubElement(tool_body, "geom", name="tool_tip", type="sphere", size=str(radius),
                      pos=values(0,0,tool["length"] - radius), contype="1", conaffinity="7")
    ET.SubElement(tool_body, "site", name="tcp", pos=values(0,0,tool["length"]), size="0.003")
    names.append("m3_tool")
    for i, name in enumerate(names):
        for nearby in names[i+1:i+3]:
            ET.SubElement(contact, "exclude", body1=name, body2=nearby)
    ET.indent(root)
    return ET.tostring(root, encoding="unicode") + "\n"
