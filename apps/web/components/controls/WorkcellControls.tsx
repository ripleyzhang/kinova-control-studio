"use client";

import { Euler, Quaternion } from "three";
import { useEffect, useRef, useState, type ChangeEvent } from "react";
import { useRobotProfile, useRobotStore } from "@/components/robot/RobotProfileProvider";
import { advanceReplay, startReplay, stopReplay, type ReplayState } from "@/lib/workcell/replay";
import { OUTPUT_PERIOD, TOOLS, type Cell, type Pose } from "@/lib/workcell/config";
import { fromRpy, tablePose } from "@/lib/workcell/kinematics";
import {
  compilePlan, DEFAULT_PARALLEL_SPACING_M, exportPlan, HOME, importPlan, matchesStart, presetPlan, type MotionPlan, type Preset,
} from "@/lib/workcell/trajectory";

const fields = ["X (mm)", "Y (mm)", "Z (mm)", "Roll (°)", "Pitch (°)", "Yaw (°)"];
const formatPosition = ({ position }: Pose) => position.map((value) => (value * 1000).toFixed(1)).join(", ");
const blankTarget = ["", "", "", "", "", ""];

type Props = {
  cell: Cell;
  plan: MotionPlan | null;
  playing: boolean;
  disabled: boolean;
  onCell: (cell: Cell) => void;
  onPlan: (plan: MotionPlan | null) => void;
  onPlaying: (playing: boolean) => void;
};

function download(name: string, json: string) {
  const url = URL.createObjectURL(new Blob([json], { type: "application/json" }));
  const link = Object.assign(document.createElement("a"), { href: url, download: name });
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function WorkcellControls({ cell, plan, playing, disabled, onCell, onPlan, onPlaying }: Props) {
  const { store, profile } = useRobotProfile();
  const joints = useRobotStore((state) => state.positions);
  const q = profile.joints.map(({ name }) => joints[name]);
  const actual = tablePose(q, cell.tool);
  const target = plan ? tablePose(plan.points.at(-1)!.q, cell.tool) : null;
  const [draft, setDraft] = useState(blankTarget);
  const [spacingMm, setSpacingMm] = useState(String(DEFAULT_PARALLEL_SPACING_M * 1000));
  const [message, setMessage] = useState("Select a preset or enter a target pose.");
  const [progress, setProgress] = useState(0);
  const [fault, setFault] = useState(false);
  const frame = useRef<number | null>(null);
  const sequence = useRef(0);
  const replay = useRef<ReplayState | null>(null);
  const observations = useRef<{ t: number; target: Pose; actual: Pose }[]>([]);
  const [hasTrace, setHasTrace] = useState(false);

  function clearTrace() {
    observations.current = [];
    setHasTrace(false);
  }

  useEffect(() => () => {
    if (frame.current !== null) cancelAnimationFrame(frame.current);
  }, []);

  function report(text: string, error = false) {
    setMessage(text);
    setFault(error);
  }

  function prepare(compute: () => MotionPlan) {
    sequence.current++;
    try {
      onPlan(compute());
      setProgress(0);
      clearTrace();
      report("Trajectory ready. Press Play.");
    } catch (error) {
      onPlan(null);
      clearTrace();
      report(error instanceof Error ? error.message : String(error), true);
    }
  }

  function choosePreset(kind: Preset) {
    prepare(() => {
      if (!matchesStart(q, HOME)) throw new Error("Reset to Home before preparing a fixed preset.");
      return kind === "Parallel" ? presetPlan(kind, cell, Number(spacingMm) / 1000) : presetPlan(kind, cell);
    });
  }

  function planTarget() {
    prepare(() => {
      const raw = draft.map((value) => value.trim() === "" ? NaN : Number(value));
      if (!raw.every(Number.isFinite)) throw new Error("Enter all six finite TCP pose values.");
      const pose = fromRpy(
        [raw[0] / 1000, raw[1] / 1000, raw[2] / 1000],
        [raw[3] * Math.PI / 180, raw[4] * Math.PI / 180, raw[5] * Math.PI / 180],
      );
      return compilePlan(q, [{ t: 1, pose }], cell);
    });
  }

  function copyPose() {
    const rpy = new Euler().setFromQuaternion(new Quaternion(...actual.orientation), "ZYX");
    setDraft([...actual.position.map((value) => (value * 1000).toFixed(2)),
      ...[rpy.x, rpy.y, rpy.z].map((value) => (value * 180 / Math.PI).toFixed(2))]);
  }

  function stop() {
    if (frame.current !== null) cancelAnimationFrame(frame.current);
    frame.current = null;
    if (replay.current) replay.current = stopReplay(replay.current);
    onPlaying(false);
    report("Stopped. The robot is holding the last preview pose.");
  }

  function reset() {
    sequence.current++;
    if (frame.current !== null) cancelAnimationFrame(frame.current);
    frame.current = null;
    onPlaying(false);
    store.getState().restoreInitialPose(true);
    if (plan && !matchesStart(HOME, plan.points[0].q)) onPlan(null);
    setProgress(0);
    clearTrace();
    setDraft(blankTarget);
    report("Home restored.");
  }

  function play() {
    if (!plan || frame.current !== null) return;
    const start = profile.joints.map(({ name }) => store.getState().positions[name]);
    try {
      replay.current = startReplay(plan, start);
    } catch (error) {
      report(error instanceof Error ? error.message : String(error), true);
      return;
    }
    sequence.current++;
    const currentPlan = plan;
    const duration = currentPlan.points.at(-1)!.t;
    let previous = performance.now(), elapsed = 0;
    onPlaying(true);
    setProgress(0);
    clearTrace();
    report("Playing trajectory.");

    function tick(now: number) {
      elapsed = Math.min(duration, elapsed + Math.min(0.1, (now - previous) / 1000));
      previous = now;
      let state = replay.current!;
      while (state.status === "playing" && (state.time + OUTPUT_PERIOD <= elapsed || elapsed === duration)) {
        state = advanceReplay(currentPlan, state);
        replay.current = state;
        if (state.status === "rejected" || !store.getState().setJointVector(state.q)) {
          frame.current = null;
          onPlaying(false);
          setHasTrace(observations.current.length > 0);
          report(state.error ?? "Joint command rejected.", true);
          return;
        }
        const applied = profile.joints.map(({ name }) => store.getState().positions[name]);
        observations.current.push({ t: state.time, target: tablePose(state.q, currentPlan.cell.tool),
          actual: tablePose(applied, currentPlan.cell.tool) });
      }
      setProgress(state.time);
      setHasTrace(observations.current.length > 0);
      if (state.status === "complete") {
        frame.current = null;
        onPlaying(false);
        report("Trajectory complete.");
      } else {
        frame.current = requestAnimationFrame(tick);
      }
    }

    frame.current = requestAnimationFrame(tick);
  }

  async function loadFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    if (file.size > 1_000_000) {
      report("Trajectory file exceeds 1 MB.", true);
      return;
    }
    const request = ++sequence.current;
    try {
      const content = await file.text();
      if (request !== sequence.current) return;
      prepare(() => importPlan(content, cell, profile.joints.map(({ name }) => store.getState().positions[name])));
    } catch (error) {
      if (request === sequence.current) report(error instanceof Error ? error.message : String(error), true);
    }
  }

  function changeCell(next: Cell) {
    sequence.current++;
    onPlan(null);
    clearTrace();
    setProgress(0);
    onCell(next);
    report("Workcell updated. Prepare a trajectory for this configuration.");
  }

  return (
    <section className="joint-panel workcell-panel" aria-labelledby="workcell-title">
      <header className="joint-panel-heading">
        <h2 id="workcell-title">Workcell Motion</h2>
        <p className="technical muted">Synthetic station · Table frame</p>
      </header>
      <fieldset disabled={disabled || playing} className="workcell-fields">
        <legend className="sr-only">Workcell and motion setup</legend>
        <div className="workcell-actions">
          <label>Tool <select value={cell.tool} onChange={(event) => changeCell({ ...cell, tool: event.target.value as Cell["tool"] })}>
            {Object.entries(TOOLS).map(([id, tool]) => <option key={id} value={id}>{tool.label}</option>)}
          </select></label>
          <label><input type="checkbox" checked={cell.fixture} onChange={(event) => changeCell({ ...cell, fixture: event.target.checked })} /> Fixture</label>
        </div>
        <div className="workcell-actions">
          <button type="button" onClick={() => choosePreset("H")}>H · X</button>
          <button type="button" onClick={() => choosePreset("V")}>V · Y</button>
          <button type="button" onClick={() => choosePreset("HV")}>HV</button>
          <button type="button" onClick={() => choosePreset("Parallel")}>Parallel</button>
          <label>Parallel spacing (mm) <input type="number" min="5" max="60" value={spacingMm} onChange={(event) => setSpacingMm(event.target.value)} /></label>
        </div>
        <div className="workcell-target">
          {fields.map((field, index) => (
            <label key={field}>{field}<input type="number" step="any" value={draft[index]}
              onChange={(event) => setDraft(draft.map((value, i) => i === index ? event.target.value : value))} /></label>
          ))}
        </div>
        <div className="workcell-actions">
          <button type="button" onClick={copyPose}>Use current TCP</button>
          <button type="button" onClick={planTarget}>Plan TCP target</button>
          <label>Import trajectory <input type="file" accept=".json,application/json" onChange={(event) => void loadFile(event)} /></label>
        </div>
      </fieldset>
      <div className="joint-details workcell-readout numerals">
        <p>Actual TCP XYZ (mm) {formatPosition(actual)}</p>
        <p>Planned endpoint XYZ (mm) {target ? formatPosition(target) : "—"}</p>
        <p>Tool quaternion (X, Y, Z, W) {actual.orientation.map((value) => value.toFixed(3)).join(", ")}</p>
      </div>
      <div className="workcell-actions">
        <button type="button" onClick={play} disabled={disabled || playing || !plan}>Play</button>
        <button type="button" onClick={stop} disabled={!playing}>Stop</button>
        <button type="button" onClick={reset} disabled={disabled}>Reset to Home</button>
        <button type="button" onClick={() => plan && download("fr5-trajectory.json", exportPlan(plan))} disabled={!plan}>Export plan</button>
        <button type="button" onClick={() => download("fr5-preview-trace.json", JSON.stringify({
          version: 1, frame: "table", lengthUnit: "m", timeUnit: "s", controlPeriod: OUTPUT_PERIOD, ...cell, observations: observations.current,
        }, null, 2))} disabled={playing || !hasTrace}>Export trace</button>
      </div>
      {plan && <progress aria-label="Replay progress" max={plan.points.at(-1)!.t} value={progress} />}
      <p role="status" className={fault ? "model-error" : "muted"}>{message}</p>
    </section>
  );
}
