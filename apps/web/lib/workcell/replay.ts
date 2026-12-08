import { collisionAt } from "./collision";
import { OUTPUT_PERIOD } from "./config";
import { validJoints } from "./kinematics";
import { matchesStart, samplePlan, type MotionPlan } from "./trajectory";

export type ReplayState = {
  time: number;
  q: number[];
  status: "playing" | "complete" | "stopped" | "rejected";
  error?: string;
};

export function startReplay(plan: MotionPlan, current: readonly number[]): ReplayState {
  if (!validJoints(current) || !matchesStart(current, plan.points[0].q)) {
    throw new Error("Current joints differ from the trajectory start. Reset or replan.");
  }
  return { time: 0, q: [...current], status: "playing" };
}

export function advanceReplay(plan: MotionPlan, state: ReplayState): ReplayState {
  if (state.status !== "playing") return state;
  const duration = plan.points.at(-1)!.t;
  const time = Math.min(state.time + OUTPUT_PERIOD, duration);
  const q = samplePlan(plan, time);
  if (!validJoints(q)) return { ...state, status: "rejected", error: "Joint command rejected." };
  const reason = collisionAt(q, plan.cell);
  if (reason) return { ...state, status: "rejected", error: reason };
  return { time, q, status: time === duration ? "complete" : "playing" };
}

export function stopReplay(state: ReplayState): ReplayState {
  return state.status === "playing" ? { ...state, status: "stopped" } : state;
}
