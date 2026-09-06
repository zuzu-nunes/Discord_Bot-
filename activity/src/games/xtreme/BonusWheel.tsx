import { useEffect, useMemo, useState } from "react";

/** Animated Xtreme Hold'em bonus wheels.
 *
 * Segment labels mirror the bot's `XTREME_HOLDEM_SPIN_SEGMENTS` /
 * `XTREME_HOLDEM_WHEEL_SEGMENTS` (utils/ServerLeaderboard.py) — the server
 * picks the winner; this component just lands the wheel on that label, the
 * same theatre the prefix-command game gets from its embed animation.
 */
export type WheelKind = "spin" | "wheel";

const SEGMENTS: Record<WheelKind, string[]> = {
  // Bonus Spin Xtreme (paid side bet, 5x–500x)
  spin: ["5x", "10x", "20x", "50x", "100x", "250x", "500x"],
  // Free Bonus Wheel (3oaK+ win, 2x–50x)
  wheel: ["2x", "3x", "5x", "8x", "10x", "25x", "50x"],
};

// One colour per segment, hot colours on the rare big ends.
const COLORS: Record<WheelKind, string[]> = {
  spin: ["#274690", "#1f6f3a", "#7a5c1e", "#8a4d1f", "#94322a", "#7c2f8c", "#c9a227"],
  wheel: ["#274690", "#2d5f8a", "#1f6f3a", "#7a5c1e", "#8a4d1f", "#94322a", "#c9a227"],
};

const SPIN_MS = 3200; // wheel rotation time
const SETTLE_MS = 900; // pause on the result before onDone

export function BonusWheel({
  kind, label, title, payout, onDone,
}: {
  kind: WheelKind;
  label: string; // winning segment label from the server, e.g. "20x"
  title: string;
  payout?: number; // shown once landed
  onDone: () => void;
}) {
  const segs = SEGMENTS[kind];
  const theta = 360 / segs.length;
  const [rotation, setRotation] = useState(0);
  const [landed, setLanded] = useState(false);

  const gradient = useMemo(
    () => segs.map((_, i) => `${COLORS[kind][i]} ${i * theta}deg ${(i + 1) * theta}deg`).join(", "),
    [kind, segs, theta]
  );

  useEffect(() => {
    const idx = Math.max(0, segs.indexOf(label));
    const target = (360 - (idx + 0.5) * theta + 360) % 360;
    // Kick on the next frame so the transition animates from 0.
    const t1 = setTimeout(() => setRotation(360 * 5 + target), 60);
    const t2 = setTimeout(() => setLanded(true), 60 + SPIN_MS);
    const t3 = setTimeout(onDone, 60 + SPIN_MS + SETTLE_MS);
    return () => { clearTimeout(t1); clearTimeout(t2); clearTimeout(t3); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="bwheel-overlay">
      <div className="bwheel-card">
        <h3>{title}</h3>
        <div className="bwheel-wrap">
          <div className="roul-pointer" />
          <div
            className="bwheel"
            style={{
              background: `conic-gradient(${gradient})`,
              transform: `rotate(${rotation}deg)`,
              transition: rotation ? `transform ${SPIN_MS / 1000}s cubic-bezier(0.15, 0.65, 0.1, 1)` : "none",
            }}
          >
            {segs.map((s, i) => (
              <span
                key={s}
                className="bwheel-label"
                style={{ transform: `rotate(${(i + 0.5) * theta}deg) translateY(-58px) rotate(90deg)` }}
              >
                {s}
              </span>
            ))}
          </div>
          <div className={`bwheel-hub ${landed ? "landed" : ""}`}>{landed ? label : "?"}</div>
        </div>
        <p className={`bwheel-msg ${landed ? "landed" : ""}`}>
          {landed
            ? payout !== undefined
              ? `${label} → +${payout.toLocaleString()} Bucks!`
              : `${label}!`
            : "Spinning…"}
        </p>
      </div>
    </div>
  );
}
