import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { test } from "node:test";
import { Euler, Quaternion, Vector3 } from "three";

const load = async (module) => (await import(resolve(process.env.WORKCELL_TEST_BUILD, module))).default;
const { FR5_PROFILE } = await load("lib/robot-config.js");
const { createRobotStore } = await load("stores/robotStore.js");
const { collisionAt } = await load("lib/workcell/collision.js");
const { BOARD_TOP, IK_LIMITS, TABLE_ORIGIN, OUTPUT_PERIOD, SPEED_LIMIT, ACCELERATION_LIMIT } = await load("lib/workcell/config.js");
const { fromRpy, tablePose, forward, solveIk, validJoints } = await load("lib/workcell/kinematics.js");
const { advanceReplay, startReplay, stopReplay } = await load("lib/workcell/replay.js");
const { compilePlan, exportPlan, HOME, importPlan, matchesStart, presetPlan, samplePlan } = await load("lib/workcell/trajectory.js");

const cell = { tool: "marker", fixture: false };
const downward = (position) => fromRpy(position, [Math.PI, 0, 0]);
const distance = (a, b) => new Vector3(...a).distanceTo(new Vector3(...b));
const metrics = [];
const evidence = process.env.WORKCELL_TEST_EVIDENCE;
if (evidence) mkdirSync(evidence, { recursive: true });

test("table, world, mount and flange agree with independent pinned URDF FK", () => {
  const q = [0.2, -1.5, -1.2, 0.15, 1.4, 0.4];
  const states = [HOME, q].map((values) => ({ positions: Object.fromEntries(values.map((v, i) => [`j${i + 1}`, v])) }));
  const reference = spawnSync("python3", ["../../scripts/reference_robot_fk.py", "public/robots/fr5-v6/robot.urdf"], {
    encoding: "utf8", input: JSON.stringify(states),
  });
  assert.equal(reference.status, 0, reference.stderr);
  for (const [i, angles] of [HOME, q].entries()) {
    const ref = JSON.parse(reference.stdout).poses[i];
    const result = forward(angles, "marker");
    const tcp = tablePose(angles, "marker");
    for (const [name, model] of [["j6_Link", result.flange], ["tool_Link", result.mount]]) {
      for (let axis = 0; axis < 3; axis++) {
        for (let col = 0; col < 4; col++) assert.ok(Math.abs(ref[name][axis][col] - model.elements[col * 4 + axis]) < 1e-10);
      }
    }
    assert.ok(distance(tcp.position.map((value, axis) => value + TABLE_ORIGIN[axis]), result.tip.toArray()) < 1e-10);
    assert.ok(Math.abs(result.tip.distanceTo(new Vector3().setFromMatrixPosition(result.mount)) - 0.08) < 1e-10);
  }
});

test("reachable pose round trip, quaternion sign and deterministic seed continuity", () => {
  const q = [0.08, -1.5, -1.35, 0.13, 1.48, 0.44];
  const goal = tablePose(q, "marker");
  const solved = solveIk(goal, HOME, "marker");
  assert.equal(solved.ok, true, solved.reason);
  const actual = tablePose(solved.q, "marker");
  assert.ok(distance(actual.position, goal.position) <= IK_LIMITS.position);
  assert.ok(new Quaternion(...actual.orientation).angleTo(new Quaternion(...goal.orientation)) <= IK_LIMITS.angle);
  assert.deepEqual(solveIk(goal, HOME, "marker"), solved);
  assert.equal(solveIk({ ...goal, orientation: goal.orientation.map((x) => -x) }, HOME, "marker").ok, true);
});

test("reject unreachable, nonfinite, malformed orientation, singular and limit-bound targets", () => {
  assert.match(solveIk(downward([4, 0, 0]), HOME, "marker").reason, /reach/);
  assert.match(solveIk(downward([NaN, 0, 0]), HOME, "marker").reason, /Invalid/);
  assert.match(solveIk({ position: [0, 0, 0], orientation: [0, 0, 0, 0] }, HOME, "marker").reason, /Invalid/);
  const zero = [0, 0, 0, 0, 0, 0];
  assert.match(solveIk(tablePose(zero, "marker"), zero, "marker").reason, /singular/);
  assert.throws(() => compilePlan(HOME, [{ t: 1, q: [4, 0, 0, 0, 0, 0] }], cell), /limits/);
  assert.throws(() => compilePlan(HOME, [{ t: 1, q: HOME }, { t: 1, q: HOME }], cell), /times/);
  assert.throws(() => presetPlan("Parallel", cell, 0.001), /5–60/);
});

test("H, V and HV do not depend on the parallel spacing field", () => {
  for (const kind of ["H", "V", "HV"]) {
    const expected = presetPlan(kind, cell, 0.02);
    assert.deepEqual(presetPlan(kind, cell), expected);
    assert.deepEqual(presetPlan(kind, cell, 20), expected);
    assert.deepEqual(presetPlan(kind, cell, NaN), expected);
  }
});

test("Parallel accepts the default 20 mm and validates the spacing in meters", () => {
  const defaultSpacingMm = 20;
  assert.deepEqual(presetPlan("Parallel", cell), presetPlan("Parallel", cell, defaultSpacingMm / 1000));
  for (const invalid of [0.004, 0.061, NaN]) {
    assert.throws(() => presetPlan("Parallel", cell, invalid), /5–60 mm/);
  }
});

test("collision guards reject board penetration and optional fixture", () => {
  const solve = (position) => {
    const result = solveIk(downward(position), HOME, "marker");
    assert.equal(result.ok, true, result.reason);
    return result.q;
  };
  assert.equal(collisionAt(solve([0, 0, BOARD_TOP + 0.0015]), cell), null);
  const board = solve([0, 0, 0.006]);
  assert.match(collisionAt(board, cell), /tool tip \/ board/);
  assert.throws(() => compilePlan(HOME, [{ t: 1, q: board }], cell), /Collision/);
  const fixture = solve([0.163, 0.09, 0.032]);
  assert.equal(collisionAt(fixture, cell), null);
  assert.match(collisionAt(fixture, { ...cell, fixture: true }), /fixture/);
});

test("reject a reproducible self collision", () => {
  const sample = [0, -4, -2.78, -4, -2.8, 0];
  assert.match(collisionAt(sample, cell) ?? "", /Self collision/);
});

test("trajectory imports joint and Cartesian timestamps, round trips, and rejects incompatible files", () => {
  const original = presetPlan("HV", cell, 0.02);
  const json = exportPlan(original);
  const restored = importPlan(json, cell, HOME);
  for (const [i, point] of original.points.entries()) {
    assert.deepEqual(restored.points[i].q, point.q);
    assert.ok(Math.abs(restored.points[i].t - point.t) < 1e-10);
  }
  const bad = JSON.parse(json);
  assert.throws(() => importPlan(json, { ...cell, tool: "knife" }, HOME), /do not match/);
  assert.throws(() => importPlan(json, cell, [0, 0, 0, 0, 0, 0]), /current six/);
  assert.throws(() => importPlan(JSON.stringify({ ...bad, lengthUnit: "mm" }), cell, HOME), /do not match/);
  assert.throws(() => importPlan(JSON.stringify({ ...bad, waypoints: [{ t: 0, q: HOME }, { t: 1, q: [1, 2] }] }), cell, HOME), /waypoint/);
  const nearHome = tablePose(HOME, "marker");
  nearHome.position[1] += 0.018;
  const mixed = importPlan(JSON.stringify({ ...bad, waypoints: [{ t: 0, q: HOME }, { t: 1, pose: nearHome }] }), cell, HOME);
  assert.ok(distance(tablePose(mixed.points.at(-1).q, "marker").position, nearHome.position) <= IK_LIMITS.position);
});

for (const kind of ["H", "V", "HV", "Parallel"]) {
  test(`${kind}: deterministic replay, approved limits, axes, spacing and lift`, () => {
    const plan = presetPlan(kind, cell, 0.02);
    assert.deepEqual(presetPlan(kind, cell, 0.02), plan);
    const endpoint = plan.points.at(-1);
    const expected = { H: [0.02,-0.06], V: [-0.06,0.02], HV: [0.02,0.02], Parallel: [0.02,-0.02] }[kind];
    const waypoint = plan.path.at(-1);
    assert.ok(distance(waypoint, [...expected, 0.0725]) <= IK_LIMITS.position);
    assert.deepEqual(samplePlan(plan, 0), HOME);
    assert.deepEqual(samplePlan(plan, endpoint.t), endpoint.q);

    let peakSpeed = 0, peakAcceleration = 0;
    for (let i = 1; i < plan.points.length; i++) {
      const b = plan.points[i], a = plan.points[i - 1], duration = b.t - a.t;
      const increment = Math.max(...b.q.map((value, j) => Math.abs(value - a.q[j])));
      peakSpeed = Math.max(peakSpeed, 1.5 * increment / duration);
      peakAcceleration = Math.max(peakAcceleration, 6 * increment / duration ** 2);
    }
    assert.ok(peakSpeed <= SPEED_LIMIT + 1e-10 && peakAcceleration <= ACCELERATION_LIMIT + 1e-10);
    const work = plan.path.filter((p) => Math.abs(p[2] - 0.0175) <= IK_LIMITS.position);
    if (kind === "H") assert.ok(work.every((p) => Math.abs(p[1] + 0.06) <= IK_LIMITS.position));
    if (kind === "V") assert.ok(work.every((p) => Math.abs(p[0] + 0.06) <= IK_LIMITS.position));
    if (kind === "HV") assert.ok(work.every((p) => Math.min(Math.abs(p[0] - 0.02), Math.abs(p[1] + 0.06)) <= IK_LIMITS.position));
    if (kind === "Parallel") {
      for (const y of [-0.06, -0.04, -0.02]) assert.ok(work.filter((p) => Math.abs(p[1] - y) <= IK_LIMITS.position).length >= 5);
    }

    const store = createRobotStore(FR5_PROFILE);
    let state = startReplay(plan, HOME);
    const samples = [];
    while (state.status === "playing") {
      state = advanceReplay(plan, state);
      assert.equal(state.error, undefined);
      assert.equal(validJoints(state.q), true);
      assert.equal(store.getState().setJointVector(state.q), true);
      const actual = FR5_PROFILE.joints.map(({ name }) => store.getState().positions[name]);
      samples.push({ t: state.time, target: tablePose(state.q, "marker"), actual: tablePose(actual, "marker") });
    }
    assert.equal(state.status, "complete");
    assert.equal(state.time, endpoint.t);
    assert.deepEqual(state.q, endpoint.q);
    metrics.push({ kind, durationS: endpoint.t, knots: plan.points.length, samples: samples.length, peakSpeed, peakAcceleration, endpointM: waypoint });
    if (evidence) {
      writeFileSync(resolve(evidence, `${kind.toLowerCase()}-trajectory.json`), exportPlan(plan) + "\n");
      writeFileSync(resolve(evidence, `${kind.toLowerCase()}-trace.json`), JSON.stringify({ frame: "table", units: "m/rad/s", controlPeriod: OUTPUT_PERIOD, samples }) + "\n");
    }
  });
}

test("stop holds pose, reset restarts the frozen trajectory, and invalid writes are atomic", () => {
  const plan = presetPlan("H", cell, 0.02);
  const fresh = startReplay(plan, HOME);
  const moved = advanceReplay(plan, fresh);
  assert.notDeepEqual(moved.q, HOME);
  const stopped = stopReplay(moved);
  assert.deepEqual(advanceReplay(plan, stopped), stopped);
  assert.throws(() => startReplay(plan, stopped.q), /differ/);
  const store = createRobotStore(FR5_PROFILE);
  assert.equal(store.getState().setJointVector(moved.q), true);
  const previous = store.getState().positions;
  assert.equal(store.getState().setJointVector([4, 0, 0, 0, 0, 0]), false);
  assert.equal(store.getState().positions, previous);
  store.getState().restoreInitialPose(true);
  const home = FR5_PROFILE.joints.map(({ name }) => store.getState().positions[name]);
  assert.equal(matchesStart(home, HOME), true);
  assert.deepEqual(startReplay(plan, home), fresh);
});

test("tool profiles and fixture all replay the frozen presets from Home", () => {
  for (const tool of ["marker", "dummy", "knife"]) {
    for (const kind of ["H", "V", "HV", "Parallel"]) {
      const plan = presetPlan(kind, { tool, fixture: true }, 0.02);
      assert.ok(plan.path.length > 1);
      assert.ok(plan.points.every(({ q }) => !collisionAt(q, plan.cell)));
      let state = startReplay(plan, HOME);
      while (state.status === "playing") state = advanceReplay(plan, state);
      assert.equal(state.status, "complete", state.error);
      // Confirm tool +Z points down at the final lifted target.
      const pose = tablePose(plan.points.at(-1).q, tool);
      const angles = new Euler().setFromQuaternion(new Quaternion(...pose.orientation), "ZYX");
      assert.ok(Math.abs(Math.abs(angles.x) - Math.PI) <= IK_LIMITS.angle);
    }
  }
});

test.after(() => {
  if (evidence) writeFileSync(resolve(evidence, "metrics.json"), JSON.stringify(metrics, null, 2) + "\n");
});
