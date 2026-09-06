import { useEffect, useRef, useState } from "react";

/** A tiny FPS readout in the bottom-right control cluster (left of the sound /
 *  help buttons). Measures the page's animation-frame rate over a 500ms window. */
export function FpsMeter() {
  const [fps, setFps] = useState(0);
  const raf = useRef(0);

  useEffect(() => {
    let last = performance.now();
    let frames = 0;
    let acc = 0;
    const tick = (now: number) => {
      frames += 1;
      acc += now - last;
      last = now;
      if (acc >= 500) {
        setFps(Math.round((frames * 1000) / acc));
        frames = 0;
        acc = 0;
      }
      raf.current = requestAnimationFrame(tick);
    };
    raf.current = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf.current);
  }, []);

  const color = fps >= 50 ? "#57f287" : fps >= 30 ? "#f2c94c" : "#ff5b5b";
  return (
    <div className="fps-meter" title="Frames per second">
      <span style={{ color }}>{fps}</span> FPS
    </div>
  );
}
