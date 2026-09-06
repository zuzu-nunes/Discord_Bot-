import { useEffect, useState } from "react";
import "./splash.css";

const LINES = [
  "Shuffling the deck…",
  "Stacking the chips…",
  "Warming up the dealers…",
  "Polishing the dice…",
  "Counting the pot…",
];

/** Branded boot screen shown while the Discord session connects. The active
 *  theme's canvas backdrop (themeFx) still renders behind this. */
export function Splash({ fading }: { fading?: boolean }) {
  const [line, setLine] = useState(0);
  useEffect(() => {
    const id = setInterval(() => setLine((l) => (l + 1) % LINES.length), 1400);
    return () => clearInterval(id);
  }, []);
  return (
    <div className={`splash${fading ? " splash--out" : ""}`}>
      <div className="splash-glow" aria-hidden="true" />
      <div className="splash-logo">
        <span className="splash-emoji" aria-hidden="true">🎰</span>
        <h1 className="splash-word">BOT ARCADE</h1>
        <div className="splash-suit" aria-hidden="true">
          <span>♠</span><span>♥</span><span>♦</span><span>♣</span>
        </div>
      </div>
      <div className="splash-bar" role="progressbar" aria-label="Loading">
        <div className="splash-bar-fill" />
      </div>
      <p className="splash-sub">{LINES[line]}</p>
    </div>
  );
}
