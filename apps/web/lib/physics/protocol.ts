import type { QuaternionTuple, Tool, Vec3 } from "@/lib/workcell/config";

export const SCENARIOS = ["free", "H", "V", "HV", "Parallel", "Relocated", "Rigid", "Forbidden", "MSM"] as const;
export type Scenario = typeof SCENARIOS[number];
export type Action = "reset" | "play" | "pause" | "step" | "stop" | "export";

export type TraceSample = { step: number; phase: string; pointM: Vec3; normalN: number };
export type PhysicsSnapshot = {
  type: "state";
  sessionId: string;
  snapshotSeq: number;
  runId: string;
  scenario: Scenario;
  status: "ready" | "running" | "paused" | "stopped" | "complete" | "fault";
  error: string | null;
  tool: Tool;
  fixture: boolean;
  paperOffsetM: [number, number];
  surrogateSizeM: Vec3;
  surrogate: { positionM: Vec3; orientation: QuaternionTuple } | null;
  step: number;
  timeS: number;
  phase: string;
  q: number[];
  targetQ: number[];
  tcpM: Vec3;
  targetWaypointM: Vec3 | null;
  contacts: { pair: string[]; allowed: boolean; normalN: number; tangentN: number; penetrationM: number }[];
  material?: { nodesM: Vec3[]; tetrahedra: number[][]; failedBonds: number;
    damage: number[]; componentMassKg: number[]; separated: boolean; reactionN: Vec3 } | null;
  traceAppend: TraceSample[];
};

export type PhysicsView = { state: PhysicsSnapshot; trace: TraceSample[] };

export function acceptSnapshot(previous: PhysicsView | null, state: PhysicsSnapshot): PhysicsView | null {
  if (typeof state.sessionId !== "string" || typeof state.runId !== "string" ||
    !Number.isSafeInteger(state.snapshotSeq) || !Array.isArray(state.q) ||
    state.q.length !== 6 || !state.q.every(Number.isFinite) ||
    !Array.isArray(state.traceAppend)) return null;
  if (previous && (state.sessionId !== previous.state.sessionId || state.snapshotSeq <= previous.state.snapshotSeq)) return null;
  const earlier = previous?.state.runId === state.runId ? previous.trace : [];
  return { state, trace: state.traceAppend.length ? [...earlier, ...state.traceAppend] : earlier };
}
