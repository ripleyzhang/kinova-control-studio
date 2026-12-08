import { createStore } from "zustand/vanilla";
import type { RobotProfile } from "../lib/robot-config";

export type RobotState = {
  positions: Readonly<Record<string, number>>;
  selectedJoint: string;
  selectJoint: (name: string) => void;
  restoreInitialPose: (resetSelection?: boolean) => void;
  applySimulationVector: (q: readonly number[]) => boolean;
  setJointVector: (q: readonly number[]) => boolean;
  setPosition: (name: string, radians: number) => number | undefined;
};

export function createRobotStore(profile: RobotProfile) {
  const initialPositions = Object.fromEntries(profile.joints.map(({ name, home }) => [name, home]));
  const firstJoint = profile.joints[0].name;

  return createStore<RobotState>((set) => ({
    positions: initialPositions,
    selectedJoint: firstJoint,
    selectJoint(name) {
      if (profile.joints.some((entry) => entry.name === name)) set({ selectedJoint: name });
    },
    restoreInitialPose(resetSelection = false) {
      set((state) => ({
        positions: initialPositions,
        selectedJoint: resetSelection ? firstJoint : state.selectedJoint,
      }));
    },
    applySimulationVector(q) {
      if (q.length !== profile.joints.length || !q.every(Number.isFinite)) return false;
      set({ positions: Object.fromEntries(profile.joints.map(({ name }, index) => [name, q[index]])) });
      return true;
    },
    setJointVector(q) {
      if (q.length !== profile.joints.length || !profile.joints.every(({ min, max }, i) =>
        Number.isFinite(q[i]) && q[i] >= min && q[i] <= max)) return false;
      set({ positions: Object.fromEntries(profile.joints.map(({ name }, i) => [name, q[i]])) });
      return true;
    },
    setPosition(name, radians) {
      const joint = profile.joints.find((entry) => entry.name === name);
      if (!joint || !Number.isFinite(radians)) return;
      const applied = Math.max(joint.min, Math.min(joint.max, radians));
      set((state) => state.positions[name] === applied ? state : {
        positions: { ...state.positions, [name]: applied },
      });
      return applied;
    },
  }));
}
