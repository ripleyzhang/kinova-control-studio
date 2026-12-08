"use client";

import type { PhysicsSnapshot } from "@/lib/physics/protocol";

type Point = [time: number, value: number];
const PLOT_WIDTH = 350;
const PLOT_HEIGHT = 116;

function Plot({ label, series, duration }: { label: string; series: { color: string; points: Point[] }[]; duration: number }) {
  const values = series.flatMap(({ points }) => points.map(([, value]) => value));
  if (values.length === 0) return <p>{label} · N/A</p>;
  const low = Math.min(...values);
  const high = Math.max(low + 1e-8, ...values);
  return (
    <figure className="experiment-plot">
      <figcaption>{label}</figcaption>
      <svg viewBox={`0 0 ${PLOT_WIDTH} ${PLOT_HEIGHT}`} role="img" aria-label={`${label} over simulated time`}>
        <path d="M48 8V90H344" stroke="currentColor" fill="none" opacity=".4" />
        <text x="2" y="13">{high.toFixed(2)}</text>
        <text x="2" y="90">{low.toFixed(2)}</text>
        <text x="48" y="108">0 s</text>
        <text x="305" y="108">{duration.toFixed(2)} s</text>
        {series.map(({ color, points }) => (
          <polyline key={color} fill="none" stroke={color} strokeWidth="1.8" points={points.map(([time,value]) =>
            `${48+time/Math.max(duration,0.002)*296},${90-(value-low)/(high-low)*82}`).join(" ")} />
        ))}
      </svg>
    </figure>
  );
}

export default function ExperimentPlots({ state, samples }: { state: PhysicsSnapshot; samples: PhysicsSnapshot[] }) {
  const duration = samples.at(-1)?.timeS ?? 0;
  const points = (read: (sample: PhysicsSnapshot) => number | null | undefined): Point[] =>
    samples.flatMap((sample) => {
      const value = read(sample);
      return value == null ? [] : [[sample.timeS, value]];
    });
  const metrics = state.experiment?.metrics;
  const bounds = state.experiment?.parameters.comparisonBounds;
  const withinBounds = metrics && bounds && metrics.motionStatus === "complete" &&
    (metrics.peakTrackingMm ?? Infinity) <= bounds.peakTrackingMm &&
    metrics.peakPenetrationMm <= bounds.penetrationMm && (metrics.absoluteWorkJ ?? 0) <= bounds.absoluteWorkJ;
  const fmt = (value: number | null | undefined, unit: string) => value == null ? "N/A" : `${value.toFixed(2)} ${unit}`;
  return (
    <section aria-label="Experiment results" className="joint-details workcell-readout">
      <p>{state.experiment?.condition} · {state.experiment?.material} · {state.experiment?.parameters.version}</p>
      <p>{state.experiment?.parameters.calibration} · {state.coupling ?? "Native rigid contact"}</p>
      {state.experiment && <p>Initial mass {(state.experiment.parameters.nominalMassKg * 1000).toFixed(1)} g
        {" · "}Envelope {state.experiment.parameters.boxEnvelopeM.map((axis) => (axis * 1000).toFixed(1)).join(" × ")} mm
        {" · "}TCP peak limit {state.experiment.parameters.comparisonBounds.peakTrackingMm} mm
      </p>}
      {metrics && <p>
        Motion {metrics.motionStatus} · Bounds {withinBounds ? "passed" : "failed"} · Portion {metrics.portionOutcome ?? "N/A"}
        {" · "}TCP RMSE {fmt(metrics.tcpRmseMm,"mm")} ({metrics.trackingSamples}/{metrics.plannedSamples} samples)
        {" · "}Peak force {fmt(metrics.peakForceN,"N")} · Slip {fmt(metrics.finalSlipMm,"mm")}
        {" · "}Peak deformation {fmt(metrics.peakDeformationMm,"mm")}
        {" · "}Simulated portion {fmt(metrics.portionMassG,"g")}
      </p>}
      <div className="experiment-plots">
        {(["X","Y","Z"] as const).map((axis,index) => (
          <Plot key={axis} label={`TCP ${axis} (mm) · target orange · actual cyan`} duration={duration} series={[
            { color: "#ec941c", points: samples.flatMap(({ referenceTcpM, targetTimeS }) =>
              referenceTcpM && targetTimeS != null ? [[targetTimeS, referenceTcpM[index]*1000]] : []) },
            { color: "#159fb8", points: points((s) => s.tcpM[index]*1000) },
          ]} />
        ))}
        <Plot label="Blade reaction (N)" duration={duration} series={[
          { color: "#159fb8", points: points((s) => s.experimentSample?.forceN) },
        ]} />
        <Plot label="MSM deformation (mm)" duration={duration} series={[
          { color: "#159fb8", points: points((s) => s.experimentSample?.deformationMm) },
        ]} />
      </div>
    </section>
  );
}
