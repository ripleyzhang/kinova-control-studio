import { Euler, Matrix4, Quaternion, Vector3 } from "three";
import { FR5_CHAIN } from "./fr5-chain";
import { IK_LIMITS, TABLE_ORIGIN, TOOLS, type Pose, type Tool } from "./config";

const joints = FR5_CHAIN.joints;

function fixedTransform(xyz: readonly [number, number, number], rpy: readonly [number, number, number]) {
  return new Matrix4().makeRotationFromEuler(new Euler(...rpy, "ZYX")).setPosition(...xyz);
}

const origins = joints.map((joint) => fixedTransform(joint.xyz, joint.rpy));
const axes = joints.map(({ axis }) => new Vector3(...axis).normalize());
const mountTransform = fixedTransform(FR5_CHAIN.mount.xyz, FR5_CHAIN.mount.rpy);
const tableOffset = new Vector3(...TABLE_ORIGIN);

export function validJoints(q: readonly number[]) {
  return q.length === joints.length && joints.every(({ min, max }, i) => Number.isFinite(q[i]) && q[i] >= min && q[i] <= max);
}

export function forward(q: readonly number[], tool: Tool) {
  const flange = new Matrix4();
  const rotation = new Matrix4();
  const centers: Vector3[] = [];
  const worldAxes: Vector3[] = [];
  for (let i = 0; i < joints.length; i++) {
    flange.multiply(origins[i]);
    centers.push(new Vector3().setFromMatrixPosition(flange));
    worldAxes.push(axes[i].clone().transformDirection(flange));
    flange.multiply(rotation.makeRotationAxis(axes[i], q[i]));
  }
  const mount = flange.clone().multiply(mountTransform);
  const tcp = mount.clone().multiply(new Matrix4().makeTranslation(0, 0, TOOLS[tool].length));
  return { flange, mount, tcp, centers, worldAxes, tip: new Vector3().setFromMatrixPosition(tcp) };
}

export function tablePose(q: readonly number[], tool: Tool): Pose {
  const { tcp, tip } = forward(q, tool);
  return {
    position: tip.sub(tableOffset).toArray(),
    orientation: new Quaternion().setFromRotationMatrix(tcp).normalize().toArray(),
  };
}

export function fromRpy(position: Pose["position"], rpy: Pose["position"]): Pose {
  return { position, orientation: new Quaternion().setFromEuler(new Euler(...rpy, "ZYX")).toArray() };
}

function solveLinear(matrix: number[][], rhs: number[], tolerance: number) {
  const rows = matrix.map((row, i) => [...row, rhs[i]]);
  for (let k = 0; k < rhs.length; k++) {
    let pivot = k;
    for (let i = k + 1; i < rhs.length; i++) {
      if (Math.abs(rows[i][k]) > Math.abs(rows[pivot][k])) pivot = i;
    }
    if (Math.abs(rows[pivot][k]) < tolerance) return null;
    [rows[k], rows[pivot]] = [rows[pivot], rows[k]];
    const factor = rows[k][k];
    for (let j = k; j <= rhs.length; j++) rows[k][j] /= factor;
    for (let i = 0; i < rhs.length; i++) {
      if (i === k) continue;
      const scale = rows[i][k];
      for (let j = k; j <= rhs.length; j++) rows[i][j] -= scale * rows[k][j];
    }
  }
  return rows.map((row) => row[rhs.length]);
}

export type IkResult = { ok: true; q: number[]; positionError: number; angleError: number }
  | { ok: false; reason: string };

export function solveIk(target: Pose, seed: readonly number[], tool: Tool): IkResult {
  const orientation = new Quaternion(...target.orientation);
  if (!validJoints(seed) || !target.position.every(Number.isFinite) ||
      !target.orientation.every(Number.isFinite) || Math.abs(orientation.length() - 1) > 1e-5) {
    return { ok: false, reason: "Invalid pose or joint seed." };
  }
  const goal = new Vector3(...target.position).add(tableOffset);
  const reach = joints.reduce((sum, joint) => sum + Math.hypot(...joint.xyz), 0) +
    Math.hypot(...FR5_CHAIN.mount.xyz) + TOOLS[tool].length;
  if (goal.length() > reach) return { ok: false, reason: "Target is outside the FR5 reach bound." };

  let q = [...seed];
  const rotationWeight = 0.30;
  for (let i = 0; i < IK_LIMITS.iterations; i++) {
    const { tcp, tip, centers, worldAxes } = forward(q, tool);
    const position = goal.clone().sub(tip);
    const delta = orientation.clone().multiply(new Quaternion().setFromRotationMatrix(tcp).invert()).normalize();
    const sign = delta.w < 0 ? -1 : 1;
    const angular = new Vector3(sign * delta.x, sign * delta.y, sign * delta.z);
    const angle = 2 * Math.atan2(angular.length(), Math.abs(delta.w));
    angular.setLength(angle * rotationWeight);
    const columns = worldAxes.map((axis, j) => [
      ...axis.clone().cross(tip.clone().sub(centers[j])).toArray(),
      ...axis.clone().multiplyScalar(rotationWeight).toArray(),
    ]);
    const j = columns.map((_, row) => columns.map((column) => column[row]));
    const error = [...position.toArray(), ...angular.toArray()];
    if (position.length() <= IK_LIMITS.position && angle <= IK_LIMITS.angle) {
      if (!solveLinear(j, error, 1e-4)) return { ok: false, reason: "Target is at or near a kinematic singularity." };
      return { ok: true, q, positionError: position.length(), angleError: angle };
    }
    const normal = j.map((row, a) => j.map((other, b) =>
      row.reduce((sum, value, k) => sum + value * other[k], a === b ? 0.0004 : 0)));
    const step = solveLinear(normal, error, 1e-10);
    if (!step) return { ok: false, reason: "Damped IK is numerically singular." };
    const increments = columns.map((column) => column.reduce((sum, value, k) => sum + value * step[k], 0));
    const scale = 0.18 / Math.max(0.18, ...increments.map(Math.abs));
    const next = q.map((angle, k) => Math.min(joints[k].max, Math.max(joints[k].min, angle + increments[k] * scale)));
    if (next.every((angle, k) => Math.abs(angle - q[k]) < 1e-9)) break;
    q = next;
  }
  return { ok: false, reason: "IK did not converge within joint limits from this seed." };
}
