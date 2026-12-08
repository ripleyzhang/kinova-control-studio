import { Box3, Vector3 } from "three";
import {
  BOARD_SIZE, BOARD_TOP, FIXTURE_CENTER, FIXTURE_SIZE, PAPER_SIZE, PAPER_TOP,
  TABLE_ORIGIN, TABLE_SIZE, TOOLS, type Cell, type Vec3,
} from "./config";
import { forward } from "./kinematics";

export type Obstacle = { id: string; center: Vec3; size: Vec3 };

export function obstacles(fixture: boolean): Obstacle[] {
  const result: Obstacle[] = [
    { id: "table", center: [0, 0, -TABLE_SIZE[2] / 2], size: TABLE_SIZE },
    { id: "board", center: [0, 0, BOARD_TOP / 2], size: BOARD_SIZE },
    { id: "paper", center: [0, 0, PAPER_TOP - PAPER_SIZE[2] / 2], size: PAPER_SIZE },
  ];
  if (fixture) result.push({ id: "fixture", center: FIXTURE_CENTER, size: FIXTURE_SIZE });
  return result;
}

const origin = new Vector3(...TABLE_ORIGIN);
const allowedTipPairs = new Set(["marker:paper", "marker:board"]);

function hitsBox(a: Vector3, b: Vector3, box: Box3, radius: number) {
  let near = 0;
  let far = 1;
  for (const axis of ["x", "y", "z"] as const) {
    const delta = b[axis] - a[axis];
    const low = box.min[axis] - radius - a[axis];
    const high = box.max[axis] + radius - a[axis];
    if (Math.abs(delta) < 1e-12) {
      if (low > 0 || high < 0) return false;
      continue;
    }
    near = Math.max(near, Math.min(low / delta, high / delta));
    far = Math.min(far, Math.max(low / delta, high / delta));
    if (near > far) return false;
  }
  return true;
}

function pointDistance(p: Vector3, a: Vector3, b: Vector3) {
  const d = b.clone().sub(a);
  const u = Math.max(0, Math.min(1, p.clone().sub(a).dot(d) / (d.lengthSq() || 1)));
  return p.distanceToSquared(a.clone().addScaledVector(d, u));
}

function segmentDistance(a: Vector3, b: Vector3, c: Vector3, d: Vector3) {
  const u = b.clone().sub(a), v = d.clone().sub(c), w = a.clone().sub(c);
  const ab = u.dot(v), aa = u.lengthSq(), bb = v.lengthSq();
  const det = aa * bb - ab * ab;
  if (det > 1e-12) {
    const s = (ab * v.dot(w) - bb * u.dot(w)) / det;
    const t = (aa * v.dot(w) - ab * u.dot(w)) / det;
    if (s >= 0 && s <= 1 && t >= 0 && t <= 1) return w.addScaledVector(u, s).addScaledVector(v, -t).lengthSq();
  }
  return Math.min(pointDistance(a, c, d), pointDistance(b, c, d), pointDistance(c, a, b), pointDistance(d, a, b));
}

export function collisionAt(q: readonly number[], cell: Cell): string | null {
  const { centers, mount, tip } = forward(q, cell.tool);
  const start = new Vector3().setFromMatrixPosition(mount);
  const tool = TOOLS[cell.tool];
  const shaftEnd = tip.clone().lerp(start, 0.022 / tool.length);
  const end = [...centers.slice(1), start];
  const radii = [0.064, 0.047, 0.041, 0.041, 0.037, 0.034];
  const links = centers.map((a, i) => ({ a, b: end[i], radius: radii[i], label: `arm segment ${i + 1}` }));
  links.push({ a: start, b: shaftEnd, radius: tool.radius, label: "tool body" });

  for (let i = 0; i < links.length; i++) {
    const a = links[i];
    for (let j = i + 3; j < links.length; j++) {
      const b = links[j];
      if (segmentDistance(a.a, a.b, b.a, b.b) < (a.radius + b.radius) ** 2) {
        return `Self collision: ${a.label} / ${b.label}.`;
      }
    }
  }

  for (const obstacle of obstacles(cell.fixture)) {
    const center = origin.clone().add(new Vector3(...obstacle.center));
    const box = new Box3().setFromCenterAndSize(center, new Vector3(...obstacle.size));
    for (const { a, b, radius, label } of links) {
      if (hitsBox(a, b, box, radius)) return `Collision: ${label} / ${obstacle.id}.`;
    }
    const allowed = allowedTipPairs.has(`${cell.tool}:${obstacle.id}`) &&
      tip.z >= box.max.z - 0.0006 && tip.x >= box.min.x && tip.x <= box.max.x &&
      tip.y >= box.min.y && tip.y <= box.max.y;
    if (!allowed && hitsBox(shaftEnd, tip, box, 0)) return `Collision: tool tip / ${obstacle.id}.`;
  }

  return null;
}
