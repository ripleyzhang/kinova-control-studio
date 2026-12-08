"use client";

import { createContext, useContext, useState, type ReactNode } from "react";
import { useStore } from "zustand";
import type { RobotProfile } from "@/lib/robot-config";
import { createRobotStore, type RobotState } from "@/stores/robotStore";

const RobotContext = createContext<{
  profile: RobotProfile;
  store: ReturnType<typeof createRobotStore>;
} | null>(null);

export function RobotProfileProvider({ profile, children }: { profile: RobotProfile; children: ReactNode }) {
  const [store] = useState(() => createRobotStore(profile));
  return <RobotContext.Provider value={{ profile, store }}>{children}</RobotContext.Provider>;
}

export function useRobotProfile() {
  const context = useContext(RobotContext);
  if (!context) throw new Error("Robot workspace requires a robot profile provider");
  return context;
}

export function useRobotStore<T>(selector: (state: RobotState) => T): T {
  return useStore(useRobotProfile().store, selector);
}
