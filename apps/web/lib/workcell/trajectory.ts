import { Quaternion, Vector3 } from "three";
import { FR5_PROFILE } from "../robot-config";
import { FR5_CHAIN } from "./fr5-chain";
import { collisionAt } from "./collision";
import {
  ACCELERATION_LIMIT, CELL_ID, COLLISION_STEP, OUTPUT_PERIOD, PAPER_TOP, SPEED_LIMIT,
  type Cell, type Pose,
} from "./config";
import { fromRpy, solveIk, tablePose, validJoints } from "./kinematics";

export type JointPoint = { t: number; q: number[] };
export type CartesianPoint = { t: number; pose: Pose };
export type Keyframe = JointPoint | CartesianPoint;
export type MotionPlan = { cell: Cell; points: JointPoint[]; path: Pose["position"][] };
export type Preset = "H" | "V" | "HV" | "Parallel";
export const HOME = FR5_PROFILE.joints.map((joint) => joint.home);

const MAX_POINTS = 2000;
const MAX_TIME = 300;
const maxDelta = (a: readonly number[], b: readonly number[]) => Math.max(...b.map((value, i) => Math.abs(value - a[i])));
export const matchesStart = (a: readonly number[], b: readonly number[]) => maxDelta(a, b) <= 1e-6;

function interpolate(a: readonly number[], b: readonly number[], u: number) {
  const fraction = u * u * (3 - 2 * u);
  return a.map((value, i) => value + (b[i] - value) * fraction);
}

export function samplePlan(plan: MotionPlan, seconds: number) {
  const points = plan.points;
  const end = points.at(-1)!;
  if (seconds >= end.t) return end.q;
  if (seconds <= 0) return points[0].q;
  let lo = 0, hi = points.length - 1;
  while (hi - lo > 1) {
    const middle = (lo + hi) >> 1;
    if (points[middle].t <= seconds) lo = middle;
    else hi = middle;
  }
  return interpolate(points[lo].q, points[hi].q, (seconds - points[lo].t) / (points[hi].t - points[lo].t));
}

export function compilePlan(seed: readonly number[], frames: readonly Keyframe[], cell: Cell): MotionPlan {
  if (!validJoints(seed)) throw new Error("The initial pose exceeds the FR5 joint limits.");
  if (!frames.length || frames.length >= MAX_POINTS) throw new Error("Trajectory has an invalid number of waypoints.");
  const initialError = collisionAt(seed, cell);
  if (initialError) throw new Error(initialError);
  const points: JointPoint[] = [{ t: 0, q: [...seed] }];
  let requested = 0;

  function append(q: number[], minimumDuration: number) {
    if (!validJoints(q)) throw new Error("Waypoint exceeds the FR5 joint limits.");
    const previous = points.at(-1)!;
    const steps = Math.max(1, Math.ceil(maxDelta(previous.q, q) / COLLISION_STEP));
    // Smoothstep has peak speed 1.5*d/T and peak acceleration 6*d/T².
    let duration = Math.max(OUTPUT_PERIOD, minimumDuration);
    for (let j = 0; j < q.length; j++) {
      const distance = Math.abs(q[j] - previous.q[j]);
      duration = Math.max(duration, 1.5 * distance / Math.min(SPEED_LIMIT, FR5_CHAIN.joints[j].velocity),
        Math.sqrt(6 * distance / ACCELERATION_LIMIT));
    }
    if (points.length >= MAX_POINTS || previous.t + duration > MAX_TIME) throw new Error("Trajectory exceeds the preview duration or sample limit.");
    for (let step = 1; step <= steps; step++) {
      const sample = previous.q.map((value, j) => value + (q[j] - value) * step / steps);
      const reason = collisionAt(sample, cell);
      if (reason) throw new Error(reason);
    }
    points.push({ t: previous.t + duration, q });
  }

  for (const frame of frames) {
    if (!Number.isFinite(frame.t) || frame.t <= requested || frame.t > MAX_TIME) throw new Error("Waypoint times must increase and use seconds.");
    const interval = frame.t - requested;
    requested = frame.t;
    if ("q" in frame) {
      append(frame.q, interval);
      continue;
    }
    const start = tablePose(points.at(-1)!.q, cell.tool);
    const a = new Vector3(...start.position), b = new Vector3(...frame.pose.position);
    const qa = new Quaternion(...start.orientation), qb = new Quaternion(...frame.pose.orientation);
    const distance = a.distanceTo(b);
    if (!Number.isFinite(distance) || distance > 2 || !Number.isFinite(qb.length()) || Math.abs(qb.length() - 1) > 1e-5) {
      throw new Error("Invalid Cartesian target or outside the preview reach bound.");
    }
    const steps = Math.max(1, Math.ceil(distance / 0.012), Math.ceil(qa.angleTo(qb) / 0.10));
    for (let step = 1; step <= steps; step++) {
      const u = step / steps;
      const pose = { position: a.clone().lerp(b, u).toArray(), orientation: qa.clone().slerp(qb, u).toArray() };
      const result = solveIk(pose, points.at(-1)!.q, cell.tool);
      if (!result.ok) throw new Error(result.reason);
      append(result.q, interval / steps);
    }
  }
  return { cell, points, path: points.map(({ q }) => tablePose(q, cell.tool).position) };
}

export const DEFAULT_PARALLEL_SPACING_M = 0.02;

export function presetPlan(kind: Preset, cell: Cell, spacingM = DEFAULT_PARALLEL_SPACING_M) {
  if (kind === "Parallel" && (!Number.isFinite(spacingM) || spacingM < 0.005 || spacingM > 0.06)) {
    throw new Error("Parallel spacing must be 5–60 mm.");
  }
  const height = cell.tool === "marker" ? PAPER_TOP + 0.0005 : PAPER_TOP + 0.025;
  const x = -0.06, y = -0.06, length = 0.08, lift = 0.055;
  const pose = (px: number, py: number, z: number) => fromRpy([px, py, z], [Math.PI, 0, 0]);
  const approach = pose(x, y, height + lift);
  const solved = solveIk(approach, HOME, cell.tool);
  if (!solved.ok) throw new Error(solved.reason);
  const frames: Keyframe[] = [{ t: 1.5, q: solved.q }, { t: 2.0, pose: pose(x, y, height) }];
  let t = 2.0, endX = x, endY = y;
  const add = (px: number, py: number, z: number) => frames.push({ t: t += 0.7, pose: pose(px, py, z) });
  if (kind !== "V") add(endX += length, endY, height);
  if (kind === "V" || kind === "HV") add(endX, endY += length, height);
  if (kind === "Parallel") {
    for (let line = 1; line < 3; line++) {
      add(endX, endY, height + lift);
      endY = y + line * spacingM;
      add(endX, endY, height + lift);
      add(endX, endY, height);
      endX = endX === x ? x + length : x;
      add(endX, endY, height);
    }
  }
  add(endX, endY, height + lift);
  return compilePlan(HOME, frames, cell);
}

const header = { version: 1, cellId: CELL_ID, frame: "table", lengthUnit: "m", angleUnit: "rad", timeUnit: "s" };

export function exportPlan(plan: MotionPlan) {
  return JSON.stringify({ ...header, ...plan.cell, interpolation: "joint-smoothstep", waypoints: plan.points }, null, 2);
}

function record(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function numericArray(value: unknown, count: number): value is number[] {
  return Array.isArray(value) && value.length === count && value.every(Number.isFinite);
}

export function importPlan(json: string, cell: Cell, current: readonly number[]) {
  if (json.length > 1_000_000) throw new Error("Trajectory file is too large.");
  const document: unknown = JSON.parse(json);
  if (!record(document) || Object.entries(header).some(([key, value]) => document[key] !== value) ||
    document.tool !== cell.tool || document.fixture !== cell.fixture || !Array.isArray(document.waypoints)) {
    throw new Error("Trajectory schema, units, tool, or fixture do not match the current workcell.");
  }
  const input: unknown[] = document.waypoints;
  if (input.length < 2 || input.length > MAX_POINTS) throw new Error("Trajectory has an invalid number of waypoints.");
  const first = input[0];
  if (!record(first) || first.t !== 0 || !numericArray(first.q, 6) || !validJoints(first.q) || !matchesStart(current, first.q)) {
    throw new Error("The trajectory must start at t=0 with the current six joint angles.");
  }
  const frames = input.slice(1).map((value): Keyframe => {
    if (!record(value) || typeof value.t !== "number") throw new Error("Invalid timestamped waypoint.");
    if (numericArray(value.q, 6) && !("pose" in value)) return { t: value.t, q: value.q };
    if (!("q" in value) && record(value.pose) && numericArray(value.pose.position, 3) && numericArray(value.pose.orientation, 4)) {
      return { t: value.t, pose: { position: value.pose.position as Pose["position"], orientation: value.pose.orientation as Pose["orientation"] } };
    }
    throw new Error("A waypoint needs a six-angle q or a Cartesian pose with a quaternion.");
  });
  return compilePlan(first.q, frames, cell);
}
