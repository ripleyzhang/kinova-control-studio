"use client";

import CpicReplay, { type CpicFrame } from "@/components/controls/CpicReplay";
import PhysicsControls from "@/components/controls/PhysicsControls";
import type { PhysicsView } from "@/lib/physics/protocol";
import WorkcellControls from "@/components/controls/WorkcellControls";
import type { Cell } from "@/lib/workcell/config";
import type { MotionPlan } from "@/lib/workcell/trajectory";
import JointControls from "@/components/controls/JointControls";
import dynamic from "next/dynamic";
import { useCallback, useRef, useState } from "react";
import { useRobotProfile } from "./RobotProfileProvider";
import type { ModelStatus } from "./RobotModel";

const WorkspaceScene = dynamic(() => import("./WorkspaceScene"), {
  ssr: false,
  loading: () => null,
});

export default function RobotViewer() {
  const { profile, store } = useRobotProfile();
  const [status, setStatus] = useState<ModelStatus>({ kind: "loading" });

  const [cell, setCell] = useState<Cell>({ tool: "marker", fixture: false });
  const [plan, setPlan] = useState<MotionPlan | null>(null);
  const [playing, setPlaying] = useState(false);
  const [physics, setPhysics] = useState(false);
  const [view, setView] = useState<PhysicsView | null>(null);
  const [cpic, setCpic] = useState(false);
  const [cpicFrame, setCpicFrame] = useState<CpicFrame | null>(null);
  const showCpic = useCallback((frame: CpicFrame | null) => {
    if (frame) store.getState().applySimulationVector(frame.q);
    setCpicFrame(frame);
  }, [store]);
  const previewPose = useRef<number[]>([]);
  const ready = status.kind === "ready";

  function enterPhysics() {
    previewPose.current = profile.joints.map(({ name }) => store.getState().positions[name]);
    setPhysics(true);
  }

  function leavePhysics() {
    store.getState().setJointVector(previewPose.current);
    setView(null);
    setPhysics(false);
  }

  function showPhysics(next: PhysicsView) {
    // The physics backend also reports small solver-side limit penetration.
    store.getState().applySimulationVector(next.state.q);
    setView(next);
  }

  return (
    <div className="workspace-layout">
      <section className="viewport" aria-labelledby="workspace-title">
        <div className="viewport-canvas">
          <WorkspaceScene onStatus={setStatus} cell={cpic ? { tool: "knife", fixture: false } : view ? { tool: view.state.tool, fixture: view.state.fixture } : cell}
            plan={physics || cpic ? null : plan} ready={ready} physics={view} cpicFrame={cpicFrame} />
        </div>
        <div className="viewport-top">
          <h2 id="workspace-title" className="technical overlay-tag">3D Workspace</h2>
          <p className="technical overlay-tag">XYZ · Z up · 0.1 m grid</p>
        </div>
        {status.kind === "error" && (
          <p role="alert" className="viewport-message model-error">
            Could not load {profile.modelName}. {status.message}
          </p>
        )}
        {status.kind === "loading" && (
          <p role="status" className="viewport-message">Loading {profile.modelName} model…</p>
        )}
        <div className="viewport-bottom">
          <span className="technical overlay-tag">{profile.verification}</span>
          <span className="technical overlay-tag" title="Drag to orbit around the table, scroll to zoom">
            Table orbit · Zoom
          </span>
        </div>
      </section>
      <JointControls disabled={!ready || playing || physics || cpic} />
      {cpic ? <CpicReplay onFrame={showCpic} onExit={() => {
        store.getState().setJointVector(previewPose.current);
        setCpicFrame(null);
        setCpic(false);
      }} /> : physics ? <PhysicsControls onView={showPhysics} onExit={leavePhysics} /> : (
        <>
          <div className="workcell-actions physics-mode-switch">
            <button type="button" disabled={!ready || playing} onClick={enterPhysics}>MuJoCo Physics mode</button>
            <button type="button" disabled={!ready || playing} onClick={() => {
              previewPose.current = profile.joints.map(({ name }) => store.getState().positions[name]);
              setCpic(true);
            }}>C1 offline replay</button>
          </div>
          <WorkcellControls
            cell={cell} plan={plan} playing={playing} disabled={!ready}
            onCell={setCell} onPlan={setPlan} onPlaying={setPlaying}
          />
        </>
      )}
    </div>
  );
}
