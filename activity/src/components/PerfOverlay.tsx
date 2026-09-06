import { useEffect, useRef, useState } from "react";

export interface PerfStats {
  calls: number;
  triangles: number;
  programs?: number;
  geometries?: number;
  textures?: number;
  /** CPU ms in simulation, and CPU ms submitting the render. */
  simMs?: number;
  submitMs?: number;
  heading?: string;
}

/** A dev-only HUD for the Casino Experience. Toggle with Shift+P (persisted), or
 *  load with ?perf=1. Hidden for normal players.
 *
 *  Reports enough to say WHERE a frame goes, because "it feels slow" sent an
 *  optimisation pass chasing the wrong subsystem more than once:
 *
 *    fps            wall-clock frame rate
 *    sim / sub      CPU ms in the step/update logic, and CPU ms issuing the
 *                   render. NEITHER includes GPU execution — the driver runs
 *                   that asynchronously. So if sim + sub sits comfortably inside
 *                   the frame budget and the framerate is still bad, the GPU is
 *                   the wall and the fix is fill/passes, not JavaScript. If
 *                   `sub` is the big number it's draw-call submission: batch.
 *    draws / tris   what the whole frame costs, post-processing included
 *    prog           linked shader programs; a count that climbs during play
 *                   means something is minting material variants at runtime
 *    geo / tex      resident GPU resources; climbing across re-entries is a leak
 */
export function PerfOverlay({ getStats }: { getStats: () => PerfStats | null }) {
  const [fps, setFps] = useState(0);
  const [s, setS] = useState<PerfStats | null>(null);
  const [heading, setHeading] = useState("");
  const raf = useRef(0);
  const statsRef = useRef(getStats);
  statsRef.current = getStats;

  useEffect(() => {
    let last = performance.now();
    let frames = 0;
    let acc = 0;
    const tick = (now: number) => {
      frames += 1;
      acc += now - last;
      last = now;
      const cur = statsRef.current();
      // Heading every frame so the compass tracks turning live (setState with the
      // same string is a no-op re-render); perf numbers stay on the 500ms cadence.
      if (cur?.heading) setHeading(cur.heading);
      if (acc >= 500) {
        setFps(Math.round((frames * 1000) / acc));
        if (cur) setS(cur);
        frames = 0;
        acc = 0;
      }
      raf.current = requestAnimationFrame(tick);
    };
    raf.current = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf.current);
  }, []);

  const color = fps >= 50 ? "#57f287" : fps >= 30 ? "#f2c94c" : "#ff5b5b";
  const cpu = (s?.simMs ?? 0) + (s?.submitMs ?? 0);
  const budget = fps > 0 ? 1000 / fps : 0;
  const bound = budget > 0 ? (cpu > budget * 0.7 ? "CPU" : "GPU") : "";
  const ms = (v?: number) => (v ?? 0).toFixed(1);

  return (
    <div className="ce-perf" title="Dev perf HUD — Shift+P to toggle">
      <div className="ce-perf-row">
        <span style={{ color }}>{fps}</span> FPS
        {bound && <span style={{ opacity: 0.6 }}> · {bound}-bound</span>}
      </div>
      <div className="ce-perf-row">sim {ms(s?.simMs)} · sub {ms(s?.submitMs)} ms</div>
      <div className="ce-perf-row">{(s?.calls ?? 0).toLocaleString()} draws</div>
      <div className="ce-perf-row">{Math.round((s?.triangles ?? 0) / 1000).toLocaleString()}k tris</div>
      <div className="ce-perf-row" style={{ opacity: 0.75 }}>
        {s?.programs ?? 0} prog · {s?.geometries ?? 0} geo · {s?.textures ?? 0} tex
      </div>
      {heading && <div className="ce-perf-row">🧭 facing <span style={{ color: "#8fd0ff", fontWeight: 700 }}>{heading}</span></div>}
    </div>
  );
}

/** Read the initial perf-HUD preference (URL ?perf=1 wins, else localStorage). */
export function initialPerfVisible(): boolean {
  try {
    if (new URLSearchParams(location.search).get("perf") === "1") return true;
    return localStorage.getItem("ce-perf") === "1";
  } catch {
    return false;
  }
}
