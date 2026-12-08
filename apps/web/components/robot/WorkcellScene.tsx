import { Line } from "@react-three/drei";
import { useMemo } from "react";
import { DoubleSide, Quaternion, Vector3 } from "three";
import { obstacles } from "@/lib/workcell/collision";
import { TABLE_ORIGIN, TOOLS, type Cell, type Vec3 } from "@/lib/workcell/config";
import { forward } from "@/lib/workcell/kinematics";
import type { PhysicsView } from "@/lib/physics/protocol";
import type { MotionPlan } from "@/lib/workcell/trajectory";
import { useRobotProfile, useRobotStore } from "./RobotProfileProvider";

const colors: Record<string, string> = { table: "#475569", board: "#a16242", paper: "#f1f5f9", fixture: "#a855f7" };

export default function WorkcellScene({ cell, plan, physics }: { cell: Cell; plan: MotionPlan | null; physics: PhysicsView | null }) {
  const { profile } = useRobotProfile();
  const position = useRobotStore((state) => state.positions);
  const { mount } = forward(profile.joints.map(({ name }) => position[name]), cell.tool);
  const tool = TOOLS[cell.tool];
  const geometry = useMemo(() => obstacles(cell.fixture), [cell.fixture]);

  const trace = physics?.trace;
  const lines = useMemo(() => {
    const result: Vec3[][] = [];
    let previous = -Infinity;
    for (const sample of trace ?? []) {
      if (sample.step - previous > 6) result.push([]);
      result.at(-1)!.push([sample.pointM[0], sample.pointM[1], sample.pointM[2] + 0.001]);
      previous = sample.step;
    }
    return result;
  }, [trace]);
  const surrogate = physics?.state.surrogate;
  const material = physics?.state.material;
  const surface = useMemo(() => {
    if (!material) return null;
    const faces = new Map<string, number[]>();
    for (const [a,b,c,d] of material.tetrahedra) {
      for (const face of [[a,b,c],[a,d,b],[a,c,d],[b,d,c]]) {
        const key = [...face].sort((x,y) => x-y).join(",");
        if (faces.has(key)) faces.delete(key);
        else faces.set(key, face);
      }
    }
    return { positions: new Float32Array(material.nodesM.flat()), indices: new Uint16Array([...faces.values()].flat()) };
  }, [material]);
  const paperOffset = physics?.state.paperOffsetM;
  return (
    <>
      <group position={TABLE_ORIGIN}>
        {geometry.filter(({ id }) => id !== "paper" || !surrogate || physics?.state.experiment).map(({ id, center, size }) => (
          <mesh key={id} position={id === "paper" && paperOffset
            ? [center[0] + paperOffset[0], center[1] + paperOffset[1], center[2] + (physics?.state.paperLiftM ?? 0)] : center}>
            <boxGeometry args={size} />
            <meshStandardMaterial color={colors[id]} roughness={0.82} />
          </mesh>
        ))}
        <axesHelper args={[0.13]} />
        {surface && physics?.state.status === "ready" && (
          <mesh position={[0, 0, 0.039]} rotation={[0, Math.PI / 2, 0]}>
            <planeGeometry args={[0.044, 0.062]} />
            <meshBasicMaterial color="#38bdf8" side={DoubleSide} transparent opacity={0.38} depthWrite={false} />
          </mesh>
        )}
        {surface && <mesh>
          <bufferGeometry>
            <bufferAttribute attach="attributes-position" args={[surface.positions, 3]} />
            <bufferAttribute attach="index" args={[surface.indices, 1]} />
          </bufferGeometry>
          <meshBasicMaterial color="#bd715d" side={DoubleSide} transparent opacity={0.82} />
        </mesh>}
        {surrogate && <mesh position={surrogate.positionM} quaternion={surrogate.orientation}>
          <boxGeometry args={physics?.state.surrogateSizeM} />
          <meshStandardMaterial color="#c97d66" />
        </mesh>}
        {lines.map((line, index) => line.length > 1 &&
          <Line key={index} points={line} color="#22c55e" lineWidth={3} />)}
        {plan && <Line points={plan.path} color="#38bdf8" lineWidth={2.3} />}
        {plan && <mesh position={plan.path.at(-1)}>
          <sphereGeometry args={[0.008, 12, 8]} />
          <meshBasicMaterial color="#38bdf8" />
        </mesh>}
      </group>
      <group
        position={new Vector3().setFromMatrixPosition(mount)}
        quaternion={new Quaternion().setFromRotationMatrix(mount)}
      >
        {cell.tool === "knife" ? (
          <mesh position={[0, 0, tool.length / 2]}>
            {/* The cutting plane is local YZ, with tool +Z running to the TCP. */}
            <boxGeometry args={[0.005, 0.032, tool.length]} />
            <meshStandardMaterial color={tool.color} />
          </mesh>
        ) : (
          <mesh position={[0, 0, (tool.length - 0.016) / 2]} rotation={[Math.PI / 2, 0, 0]}>
            <cylinderGeometry args={[tool.radius, tool.radius, tool.length - 0.016, 16]} />
            <meshStandardMaterial color={tool.color} />
          </mesh>
        )}
        <mesh position={[0, 0, tool.length]}>
          <sphereGeometry args={[0.004, 12, 8]} />
          <meshBasicMaterial color="#fb923c" />
        </mesh>
      </group>
    </>
  );
}
