import { TERRITORIES } from "./riskmap";
import type { Battle } from "./types";

// Unicode pip layouts for die faces 1-6.
const PIPS: Record<number, [number, number][]> = {
  1: [[1, 1]],
  2: [[0, 0], [2, 2]],
  3: [[0, 0], [1, 1], [2, 2]],
  4: [[0, 0], [2, 0], [0, 2], [2, 2]],
  5: [[0, 0], [2, 0], [1, 1], [0, 2], [2, 2]],
  6: [[0, 0], [2, 0], [0, 1], [2, 1], [0, 2], [2, 2]],
};

function Die({ value, side, idx }: { value: number; side: "att" | "def"; idx: number }) {
  return (
    <div className={`rk-die rk-die--${side}`} style={{ animationDelay: `${idx * 0.12}s` }}>
      <div className="rk-die-grid">
        {[0, 1, 2].flatMap((row) =>
          [0, 1, 2].map((col) => {
            const on = PIPS[value]?.some(([c, r]) => c === col && r === row);
            return <span key={`${row}-${col}`} className={`rk-pip ${on ? "on" : ""}`} />;
          }),
        )}
      </div>
    </div>
  );
}

interface TheatreProps {
  battle: Battle;
  onDone: () => void;
  reducedMotion: boolean;
}

/**
 * Overlay that animates a single resolved battle: two dice clusters roll in,
 * loss floaters rise over each side, and a conquest banner shows if the
 * attacker took the territory. Auto-dismisses (~1.2s), click to skip.
 */
export function BattleTheatre({ battle, onDone }: TheatreProps) {
  const fromName = TERRITORIES[battle.frm]?.name ?? battle.frm;
  const toName = TERRITORIES[battle.to]?.name ?? battle.to;

  return (
    <div className="rk-theatre" onClick={onDone} role="presentation">
      <div className="rk-theatre-stage">
        <div className="rk-battle-side rk-battle-side--att">
          <div className="rk-battle-terr">{fromName}</div>
          <div className="rk-dice-cluster">
            {battle.att_dice.map((v, i) => (
              <Die key={i} value={v} side="att" idx={i} />
            ))}
          </div>
          {battle.att_losses > 0 && <div className="rk-floater rk-floater--loss">-{battle.att_losses}</div>}
        </div>

        <div className="rk-battle-vs">
          <span className="rk-vs-clash">⚔</span>
        </div>

        <div className="rk-battle-side rk-battle-side--def">
          <div className="rk-battle-terr">{toName}</div>
          <div className="rk-dice-cluster">
            {battle.def_dice.map((v, i) => (
              <Die key={i} value={v} side="def" idx={i} />
            ))}
          </div>
          {battle.def_losses > 0 && <div className="rk-floater rk-floater--loss">-{battle.def_losses}</div>}
        </div>
      </div>
      {battle.conquered && <div className="rk-conquer-banner">⚑ {toName} CONQUERED</div>}
      <div className="rk-theatre-hint">Click to skip</div>
    </div>
  );
}
