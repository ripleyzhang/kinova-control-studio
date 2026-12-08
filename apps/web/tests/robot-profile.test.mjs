import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { test } from "node:test";
import { Box3, Matrix4 } from "three";
import URDFLoader from "urdf-loader";

const { KINOVA_PROFILE, FR5_PROFILE } = (await import(resolve(process.env.ROBOT_TEST_BUILD, "lib/robot-config.js")));
const { parseVisualMesh } = (await import(resolve(process.env.ROBOT_TEST_BUILD, "lib/parse-visual-mesh.js")));
const { initializeRobot } = (await import(resolve(process.env.ROBOT_TEST_BUILD, "lib/initialize-robot.js")));
const { createRobotStore } = (await import(resolve(process.env.ROBOT_TEST_BUILD, "stores/robotStore.js")));
const profiles = [FR5_PROFILE, KINOVA_PROFILE];
const results = [];

// Expose parsed XML elements to the production URDF loader in Node. The browser uses DOMParser.
class TestElement {
  constructor([name, attributes, children, text]) {
    this.nodeName = name;
    this.attributes = attributes;
    this.children = children.map((child) => new TestElement(child));
    this.nodeType = 1;
    this.textContent = text;
    this.childNodes = text ? [{ nodeType: 3, textContent: text }, ...this.children] : this.children;
  }

  getAttribute(name) {
    return this.attributes[name] ?? null;
  }

  hasAttribute(name) {
    return Object.hasOwn(this.attributes, name);
  }

  getElementsByTagName(name) {
    return this.children.flatMap((child) => [
      ...(child.nodeName === name ? [child] : []),
      ...child.getElementsByTagName(name),
    ]);
  }

  querySelector(selector) {
    const [, link] = /^child\[link="([^"]+)"\]$/.exec(selector);
    return this.children.flatMap((joint) => joint.children).find(
      (child) => child.nodeName === "child" && child.getAttribute("link") === link,
    ) ?? null;
  }
}

globalThis.Element = TestElement;
globalThis.Document = class {};
globalThis.Node = { TEXT_NODE: 3 };
globalThis.DOMParser = class {
  parseFromString(xml) {
    const parsed = spawnSync("python3", ["../../scripts/reference_robot_fk.py", "--xml-tree"], {
      input: xml, encoding: "utf8", maxBuffer: 16 * 1024 * 1024,
    });
    assert.equal(parsed.status, 0, parsed.stderr);
    return new TestElement(["#document", {}, [JSON.parse(parsed.stdout)], ""]);
  }
};

const specifications = [
  [0, 0, 0, 0, 0, 0],
  [0.21, -0.32, 0.38, 0.46, -0.52, 0.19],
  [-0.45, 0.61, -0.2, 0.35, 0.26, -0.34],
  [0.78, -0.65, 0.54, -0.43, 0.32, -0.21],
];

for (const profile of profiles) {
  const [first, second] = profile.joints;
  test(`${profile.id}: invalid input, both limits, Home, Reset, isolated workspaces`, () => {
    const store = createRobotStore(profile);
    const other = createRobotStore(profile);
    const { setPosition, selectJoint, restoreInitialPose } = store.getState();
    const home = store.getState().positions;
    for (const joint of profile.joints) {
      assert.equal(setPosition(joint.name, joint.min - 2), joint.min);
      assert.equal(setPosition(joint.name, joint.max + 2), joint.max);
      assert.equal(setPosition(joint.name, NaN), undefined);
      assert.equal(setPosition(joint.name, Infinity), undefined);
      assert.equal(store.getState().positions[joint.name], joint.max);
    }
    assert.equal(setPosition("unknown", 0), undefined);
    selectJoint(second.name);
    selectJoint("unknown");
    restoreInitialPose();
    assert.equal(store.getState().selectedJoint, second.name);
    assert.deepEqual(store.getState().positions, home);
    setPosition(first.name, first.max);
    restoreInitialPose(true);
    assert.equal(store.getState().selectedJoint, first.name);
    assert.deepEqual(store.getState().positions, home);
    assert.deepEqual(other.getState().positions, home);
  });

  test(`${profile.id}: dimensions, six individual axes and independent URDF FK`, () => {
    const vectors = [profile.joints.map((joint) => joint.home), ...specifications];
    for (const [index, joint] of profile.joints.entries()) {
      const single = Array(6).fill(0);
      single[index] = Math.min(0.4, joint.max);
      vectors.push(single);
    }
    const states = vectors.map((vector) => ({
      positions: { ...profile.staticJoints, ...Object.fromEntries(profile.joints.map(({ name }, i) => [name, vector[i]])) },
    }));
    const reference = spawnSync("python3", ["../../scripts/reference_robot_fk.py", `public${profile.urdfUrl}`], {
      input: JSON.stringify(states), encoding: "utf8", maxBuffer: 8 * 1024 * 1024,
    });
    assert.equal(reference.status, 0, reference.stderr);
    const { xml, poses } = JSON.parse(reference.stdout);
    const loader = new URDFLoader();
    let meshes = 0;
    loader.loadMeshCb = (url, _manager, material, attach) => {
      const bytes = readFileSync(`public${url}`);
      const data = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength);
      attach(parseVisualMesh(url, data, material));
      meshes++;
    };
    const robot = loader.parse(new TestElement(xml));
    assert.throws(() => initializeRobot(robot, { ...profile, flangeLink: "unknown" }), /base or flange/);
    assert.throws(() => initializeRobot(robot, {
      ...profile,
      joints: [{ ...first, max: first.max + 1 }, ...profile.joints.slice(1)],
    }), /configured joint/);
    initializeRobot(robot, profile);
    for (const { name, home } of profile.joints) {
      assert.ok(Math.abs(robot.joints[name].axis.length() - 1) < 1e-12);
      assert.equal(robot.joints[name].jointValue[0], home);
    }
    assert.ok(meshes >= 7);
    assert.ok(robot.links[profile.baseLink]);
    assert.ok(robot.links[profile.flangeLink]);

    let height;
    const reports = states.map(({ positions }, index) => {
      robot.setJointValues(positions);
      robot.updateMatrixWorld(true);
      if (index === 0) {
        const bounds = new Box3().setFromObject(robot, true);
        height = bounds.max.z - bounds.min.z;
        assert.ok(height >= 0.2 && height <= 2, `unexpected home height ${height} m`);
      }
      const errors = Object.entries(poses[index]).map(([link, referenceMatrix]) => {
        const actual = robot.links[link].matrixWorld.elements;
        const expected = new Matrix4().set(...referenceMatrix.flat()).elements;
        const positionMm = 1000 * Math.hypot(...[12, 13, 14].map((i) => actual[i] - expected[i]));
        const trace = [0, 1, 2, 4, 5, 6, 8, 9, 10].reduce((sum, i) => sum + actual[i] * expected[i], 0);
        const angleDeg = 180 / Math.PI * Math.acos(Math.min(1, Math.max(-1, (trace - 1) / 2)));
        assert.ok(positionMm <= 1 && angleDeg <= 0.5, `${link}: ${positionMm} mm, ${angleDeg} degrees`);
        return { link, positionMm, angleDeg };
      });
      return { positions, errors };
    });
    results.push({ profile: profile.id, meshes, heightM: height, poses: reports });
  });
}

test.after(() => {
  if (process.env.ROBOT_TEST_METRICS) writeFileSync(process.env.ROBOT_TEST_METRICS, JSON.stringify(results, null, 2) + "\n");
});
