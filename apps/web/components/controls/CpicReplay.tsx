"use client";

import { useEffect, useState } from "react";

export type CpicFrame = {
  timeS: number;
  q: number[];
  tcpM: number[];
  forceN: number[];
  particlesM: number[];
  massKg: number;
  components: { particles: number; massSolverUnits: number }[];
};

function vector(value: unknown, length?: number): value is number[] {
  return Array.isArray(value) && (length === undefined || value.length === length) &&
    value.every((entry) => typeof entry === "number" && Number.isFinite(entry));
}

function parseFrames(text: string): CpicFrame[] {
  const replay = JSON.parse(text);
  if (replay?.version !== "fr5-c1-v1" || !Array.isArray(replay.frames) ||
      replay.frames.length < 2 || replay.frames.length > 1000) {
    throw new Error("Expected a C1 replay export.");
  }
  let previous = -Infinity;
  for (const f of replay.frames) {
    if (!f || !Number.isFinite(f.timeS) || f.timeS <= previous || !vector(f.q, 6) ||
        !vector(f.forceN, 3) || !vector(f.tcpM, 3) || !vector(f.particlesM) ||
        !f.particlesM.length || f.particlesM.length % 3 || !Number.isFinite(f.massKg) ||
        !Array.isArray(f.components) || !f.components.every((c: CpicFrame["components"][number]) =>
          c && Number.isFinite(c.massSolverUnits) && Number.isInteger(c.particles))) {
      throw new Error("The C1 replay contains an invalid frame.");
    }
    previous = f.timeS;
  }
  return replay.frames;
}

export default function CpicReplay({ onFrame, onExit }: {
  onFrame: (frame: CpicFrame | null) => void;
  onExit: () => void;
}) {
  const [frames, setFrames] = useState<CpicFrame[]>([]);
  const [index, setIndex] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [error, setError] = useState("");
  const frame = frames[index];

  useEffect(() => { onFrame(frame ?? null); }, [frame, onFrame]);
  useEffect(() => {
    if (!playing || index >= frames.length - 1) return;
    const delay = 1000 * (frames[index + 1].timeS - frames[index].timeS);
    const timer = window.setTimeout(() => {
      setIndex(index + 1);
      if (index + 1 === frames.length - 1) setPlaying(false);
    }, delay);
    return () => window.clearTimeout(timer);
  }, [playing, index, frames]);

  return <section aria-label="C1 offline replay">
    <div className="workcell-actions">
      <label>C1 replay file <input type="file" accept=".json,application/json" onChange={async (event) => {
        const file = event.currentTarget.files?.[0];
        if (!file) return;
        setPlaying(false);
        setError("");
        try {
          if (file.size > 30_000_000) throw new Error("Replay exceeds the 30 MB limit.");
          setFrames(parseFrames(await file.text()));
          setIndex(0);
        } catch (error) {
          setFrames([]);
          setIndex(0);
          setError(error instanceof Error ? error.message : "Could not read the replay.");
        }
      }} /></label>
      <button type="button" onClick={onExit}>Exit C1 replay</button>
    </div>
    {error && <p role="alert">{error}</p>}
    {frame && <>
      <div className="workcell-actions">
        <button type="button" onClick={() => {
          if (!playing && index === frames.length - 1) setIndex(0);
          setPlaying(!playing);
        }}>{playing ? "Pause" : "Play"}</button>
        <button type="button" onClick={() => { setPlaying(false); setIndex(0); }}>Reset</button>
        <label>Frame <input type="range" min={0} max={frames.length - 1} value={index}
          onChange={(event) => { setPlaying(false); setIndex(Number(event.target.value)); }} /></label>
      </div>
      <p className="technical">
        M6 time {frame.timeS.toFixed(3)} s · Blade reaction {Math.hypot(...frame.forceN).toFixed(3)} N
        {" · "}Mass {(frame.massKg * 1000).toFixed(3)} g
        {" · "}Largest spatial clusters {frame.components.map((c) => (c.massSolverUnits * 1000).toFixed(2)).join(", ")} g
      </p>
    </>}
  </section>;
}
