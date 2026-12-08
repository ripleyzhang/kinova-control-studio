"use client";

import { Canvas, useThree } from "@react-three/fiber";
import { OrbitControls } from "@react-three/drei";
import { useTheme } from "next-themes";
import { useEffect, useState } from "react";
import type { OrbitControls as OrbitControlsImpl } from "three-stdlib";
import { useRobotProfile } from "./RobotProfileProvider";
import WorkcellScene from "./WorkcellScene";
import type { Cell } from "@/lib/workcell/config";
import type { PhysicsView } from "@/lib/physics/protocol";
import type { MotionPlan } from "@/lib/workcell/trajectory";
import RobotModel, { type ModelStatus } from "./RobotModel";

function CameraControls() {
  const [controls, setControls] = useState<OrbitControlsImpl | null>(null);
  const canvas = useThree((state) => state.gl.domElement);

  useEffect(() => {
    controls?.listenToKeyEvents(canvas);
    return () => controls?.stopListenToKeyEvents();
  }, [canvas, controls]);

  return <OrbitControls ref={setControls} makeDefault target={[0, 0, 0.49]} enableRotate enablePan enableZoom minDistance={0.55} maxDistance={4} />;
}

export default function WorkspaceScene({ onStatus, cell, plan, ready, physics }: {
  onStatus: (status: ModelStatus) => void; cell: Cell; plan: MotionPlan | null; ready: boolean; physics: PhysicsView | null;
}) {
  const { profile } = useRobotProfile();
  const { resolvedTheme } = useTheme();
  const light = resolvedTheme === "light";
  const [background, majorGrid, minorGrid] = light
    ? ["#eaf0f6", "#9aacc0", "#c3cfdd"]
    : ["#0e1829", "#465973", "#27364a"];

  return (
    <Canvas
      camera={{ position: [1.35, -1.8, 1.25], up: [0, 0, 1], fov: 38, near: 0.01, far: 20 }}
      dpr={[1, 2]}
      frameloop="demand"
      onCreated={({ gl }) => { gl.domElement.tabIndex = 0; }}
      fallback={<p className="p-6">WebGL is unavailable. Please use a WebGL-capable browser.</p>}
      aria-label={`Interactive 3D workspace with ${profile.modelName}, ground grid and XYZ axes`}
    >
      <color attach="background" args={[background]} />
      <ambientLight intensity={0.8} />
      <directionalLight position={[3, -4, 6]} intensity={2} />
      {/* GridHelper starts in XZ; rotate it into the Z-up world's XY plane. */}
      <gridHelper args={[2, 20, majorGrid, minorGrid]} position={[0, 0, -0.002]} rotation={[Math.PI / 2, 0, 0]} />
      <axesHelper args={[0.30]} />
      <RobotModel onStatus={onStatus} />
      {ready && <WorkcellScene cell={cell} plan={plan} physics={physics} />}
      <CameraControls />
    </Canvas>
  );
}
