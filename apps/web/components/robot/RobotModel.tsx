"use client";

import { useThree } from "@react-three/fiber";
import { parseVisualMesh } from "@/lib/parse-visual-mesh";
import { initializeRobot } from "@/lib/initialize-robot";
import type { RobotState } from "@/stores/robotStore";
import { useEffect, useState } from "react";
import { Box3, Mesh, type BufferGeometry, type Material } from "three";
import URDFLoader, { type URDFRobot } from "urdf-loader";

import JointHighlight from "./JointHighlight";

import { useRobotProfile } from "./RobotProfileProvider";

export type ModelStatus =
  | { kind: "loading" }
  | { kind: "ready"; meshCount: number; height: number }
  | { kind: "error"; message: string };

async function fetchAsset(url: string, signal: AbortSignal) {
  const response = await fetch(url, { signal });
  if (!response.ok) throw new Error(`${url} (HTTP ${response.status})`);
  return response;
}

export default function RobotModel({ onStatus }: { onStatus: (status: ModelStatus) => void }) {
  const { profile, store } = useRobotProfile();
  const modelUrl = profile.urdfUrl;
  const invalidate = useThree((state) => state.invalidate);
  const [robot, setRobot] = useState<URDFRobot | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const geometries = new Set<BufferGeometry>();
    const materials = new Set<Material>();
    const dispose = () => {
      geometries.forEach((geometry) => geometry.dispose());
      materials.forEach((material) => material.dispose());
      geometries.clear();
      materials.clear();
    };

    async function load() {
      onStatus({ kind: "loading" });
      try {
        const xml = await (await fetchAsset(modelUrl, signal)).text();
        signal.throwIfAborted();
        const loader = new URDFLoader();
        const pending: Promise<void>[] = [];
        loader.parseCollision = false;
        loader.loadMeshCb = (url, _manager, material, attach) => {
          materials.add(material);
          pending.push((async () => {
            const data = await (await fetchAsset(url, signal)).arrayBuffer();
            signal.throwIfAborted();
            const mesh = parseVisualMesh(url, data, material);
            mesh.traverse((object) => {
              if (!(object instanceof Mesh)) return;
              geometries.add(object.geometry);
              const objectMaterials = Array.isArray(object.material) ? object.material : [object.material];
              objectMaterials.forEach((entry) => materials.add(entry));
            });
            attach(mesh);
          })());
        };

        // These asset URLs are root-relative, so do not prepend the URDF directory.
        let model: URDFRobot;
        try {
          model = loader.parse(xml);
        } catch {
          await Promise.allSettled(pending);
          throw new Error(`${modelUrl} (invalid URDF)`);
        }
        await Promise.all(pending);
        if (pending.length === 0) throw new Error(`${modelUrl} (no visual meshes found)`);
        signal.throwIfAborted();

        initializeRobot(model, profile);
        const bounds = new Box3().setFromObject(model, true);
        setRobot(model);
        onStatus({ kind: "ready", meshCount: pending.length, height: bounds.max.z - bounds.min.z });
      } catch (error) {
        if (signal.aborted) return;
        controller.abort();
        dispose();
        onStatus({ kind: "error", message: error instanceof Error ? error.message : String(error) });
      }
    }

    void load();
    return () => {
      controller.abort();
      dispose();
    };
  }, [modelUrl, onStatus, profile]);

  useEffect(() => {
    if (!robot) return;
    const apply = (positions: RobotState["positions"],
      previous?: typeof positions) => {
      for (const { name } of profile.joints) {
        if (positions[name] !== previous?.[name]) {
          const joint = robot.joints[name];
          joint.ignoreLimits = true;
          robot.setJointValue(name, positions[name]);
        }
      }
      invalidate();
    };

    apply(store.getState().positions);
    return store.subscribe((state, previous) => {
      if (state.positions !== previous.positions) apply(state.positions, previous.positions);
    });
  }, [robot, invalidate, profile, store]);

  if (!robot) return null;
  return (
    <>
      <primitive object={robot} />
      <JointHighlight robot={robot} />
    </>
  );
}
