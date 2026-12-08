"use client";

import { useEffect, useRef, useState } from "react";
import {
  acceptSnapshot, SCENARIOS, type Action, type PhysicsSnapshot, type PhysicsView, type Scenario,
} from "@/lib/physics/protocol";

const LABELS: Record<Scenario, string> = {
  free: "Free motion", H: "Marker H · X", V: "Marker V · Y", HV: "Marker HV",
  Parallel: "Marker parallel", Relocated: "Relocated paper", Rigid: "Rigid surrogate push",
  Forbidden: "Fixture collision check", MSM: "MSM deformable cut",
};
const ENDPOINT = "ws://127.0.0.1:8001/ws";
const ACTIVE = new Set(["running", "ready", "paused"]);

export default function PhysicsControls({ onView, onExit }: {
  onView: (view: PhysicsView) => void; onExit: () => void;
}) {
  const [scenario, setScenario] = useState<Scenario>("HV");
  const [state, setState] = useState<PhysicsSnapshot | null>(null);
  const [connection, setConnection] = useState("Disconnected");
  const [error, setError] = useState("");
  const ownedSocket = useRef<WebSocket | null>(null);
  const view = useRef<PhysicsView | null>(null);
  const commandSequence = useRef(0);

  useEffect(() => () => {
    const client = ownedSocket.current;
    ownedSocket.current = null;
    client?.close();
  }, []);

  function connect() {
    if (ownedSocket.current) return;
    setError("");
    setConnection("Connecting");
    const client = new WebSocket(ENDPOINT);
    ownedSocket.current = client;
    view.current = null;
    commandSequence.current = 0;
    client.onmessage = ({ data }) => {
      if (ownedSocket.current !== client) return;
      try {
        const message = JSON.parse(data);
        if (message.type === "error") {
          setError(String(message.message));
        } else if (message.type === "export" && message.sessionId === view.current?.state.sessionId) {
          const url = URL.createObjectURL(new Blob([JSON.stringify(message.data)], { type: "application/json" }));
          const download = Object.assign(document.createElement("a"), { href: url, download: "fr5-m3-episode.json" });
          download.click();
          setTimeout(() => URL.revokeObjectURL(url), 1000);
        } else if (message.type === "state") {
          const next = acceptSnapshot(view.current, message);
          if (!next) return;
          if (view.current?.state.runId !== next.state.runId) setScenario(next.state.scenario);
          view.current = next;
          setConnection("Connected");
          setState(next.state);
          onView(next);
        }
      } catch {
        setError("Invalid message from the physics service.");
      }
    };
    client.onerror = () => {
      if (ownedSocket.current === client) setError("Physics service unavailable, or another browser owns the session.");
    };
    client.onclose = () => {
      if (ownedSocket.current !== client) return;
      ownedSocket.current = null;
      view.current = null;
      setConnection("Disconnected");
    };
  }

  function send(action: Action) {
    const client = ownedSocket.current;
    const current = view.current?.state;
    if (!client || client.readyState !== WebSocket.OPEN || !current) return;
    setError("");
    client.send(JSON.stringify({
      sessionId: current.sessionId, commandSeq: ++commandSequence.current, action,
      ...(action === "reset" ? { scenario } : {}),
    }));
  }

  const connected = connection === "Connected";
  const running = state?.status === "running";
  const playable = state?.status === "ready" || state?.status === "paused";
  const toolContacts = state?.contacts.filter(({ pair }) => pair.includes("tool_tip")) ?? [];
  const force = toolContacts.reduce((sum, contact) => sum + contact.normalN, 0);
  const tangent = toolContacts.reduce((sum, contact) => sum + contact.tangentN, 0);
  const depth = Math.max(0, ...toolContacts.map(({ penetrationM }) => penetrationM));
  const target = state?.targetWaypointM;
  const format = (p: number[]) => p.map((value) => (value * 1000).toFixed(1)).join(", ");

  return (
    <section className="joint-panel workcell-panel" aria-labelledby="m3-controls">
      <header className="joint-panel-heading"><h2 id="m3-controls">MuJoCo Physics</h2></header>
      <div className="workcell-actions">
        <button type="button" onClick={connect} disabled={connection !== "Disconnected"}>Connect</button>
        <button type="button" onClick={() => {
          const client = ownedSocket.current;
          ownedSocket.current = null;
          client?.close();
          onExit();
        }}>Kinematic preview</button>
        <span role="status">{connection}{connected && state && ` · ${state.status}`}</span>
      </div>
      <div className="workcell-actions">
        <label>Scenario
          <select value={scenario} disabled={!connected || running} onChange={(e) => setScenario(e.target.value as Scenario)}>
            {SCENARIOS.map((name) => <option key={name} value={name}>{LABELS[name]}</option>)}
          </select>
        </label>
        <button type="button" disabled={!connected || running} onClick={() => send("reset")}>Reset</button>
        <button type="button" disabled={!connected || !playable || scenario !== state?.scenario} onClick={() => send("play")}>Play</button>
        <button type="button" disabled={!connected || !running} onClick={() => send("pause")}>Pause</button>
        <button type="button" disabled={!connected || !playable || scenario !== state?.scenario} onClick={() => send("step")}>Step</button>
        <button type="button" disabled={!connected || !state || !ACTIVE.has(state.status)} onClick={() => send("stop")}>Stop</button>
        <button type="button" disabled={!connected || running} onClick={() => send("export")}>Export episode</button>
      </div>
      {state && <div className="joint-details workcell-readout numerals">
        <p>Simulation time {state.timeS.toFixed(3)} s · {state.phase}</p>
        <p>Actual TCP XYZ (mm) {format(state.tcpM)}</p>
        <p>Target waypoint XYZ (mm) {target ? format(target) : "—"}</p>
        <p>Joint target J1–J6 (rad) {state.targetQ.map((q) => q.toFixed(3)).join(", ")}</p>
        <p>Actual joints J1–J6 (rad) {state.q.map((q) => q.toFixed(3)).join(", ")}</p>
        <p>Tool normal force {force.toFixed(2)} N · Tangential {tangent.toFixed(2)} N · Penetration {(depth * 1000).toFixed(2)} mm</p>
        {state.material && <p>One-way coupling · Broken bonds {state.material.failedBonds}/{state.material.damage.length}
          {" · "}Separated {state.material.separated ? "yes" : "no"}
          {" · "}Component mass (g) {state.material.componentMassKg.map((mass) => (mass * 1000).toFixed(1)).join(", ")}
          {" · "}Blade reaction (N) {Math.hypot(...state.material.reactionN).toFixed(2)}</p>}
        {state.surrogate && <p>Surrogate center XYZ (mm) {format(state.surrogate.positionM)}</p>}
        {toolContacts.length > 0 && <p>Tool contact {toolContacts.map(({ pair }) => pair.join(" / ")).join(", ")}</p>}
      </div>}
      {(state?.error || error) && <p className="model-error" role="alert">{error || state?.error}</p>}
    </section>
  );
}
