/** Shared Xtreme Hold'em side-bet inputs + resolved-results display. */
import type { ChangeEvent } from "react";

export interface XthSide {
  hcb?: { bet: number; mult: number; result: number };
  spades?: { bet: number; count: number; mult: number; result: number };
  spin?: { bet: number; triggered: boolean; label: string | null; mult: number; result: number };
  wheel?: { triggered: boolean; label: string; mult: number; bonus: number };
}

export interface SideBetValues { trips: string; hcb: string; spades: string; spin: string }

/** Numeric inputs for the four optional side bets. `onChange` fires with the
 *  full updated set so callers can both store it and push a `setbet` over WS. */
export function SideBetInputs({
  values, onChange, disabled = false,
}: {
  values: SideBetValues;
  onChange: (next: SideBetValues) => void;
  disabled?: boolean;
}) {
  const field = (key: keyof SideBetValues) => (e: ChangeEvent<HTMLInputElement>) =>
    onChange({ ...values, [key]: e.target.value });
  return (
    <div className="cf-actions xth-sidebets">
      <label className="muted" title="Pays on YOUR hand strength (3oaK+)">
        Trips <input type="number" value={values.trips} onChange={field("trips")} disabled={disabled} style={{ width: 70 }} />
      </label>
      <label className="muted" title="Pays on your two hole cards (pairs / big suited)">
        Hole Card <input type="number" value={values.hcb} onChange={field("hcb")} disabled={disabled} style={{ width: 70 }} />
      </label>
      <label className="muted" title="Pays on number of ♠ across all 9 cards (5+)">
        Spadez <input type="number" value={values.spades} onChange={field("spades")} disabled={disabled} style={{ width: 70 }} />
      </label>
      <label className="muted" title="Spin Xtreme wheel — triggers on a pocket pair or qualifying flop">
        Spin <input type="number" value={values.spin} onChange={field("spin")} disabled={disabled} style={{ width: 70 }} />
      </label>
    </div>
  );
}

function delta(n: number): string {
  return `${n >= 0 ? "+" : ""}${n.toLocaleString()}`;
}

/** Renders the resolved side-bet outcomes (incl. bonus wheel/spin flourishes). */
export function SideBetResults({ side }: { side?: XthSide }) {
  if (!side || Object.keys(side).length === 0) return null;
  return (
    <div className="sidebet-results">
      {side.hcb && (
        <div className={`sidebet-chip ${side.hcb.result >= 0 ? "win" : "loss"}`}>
          🃏 Hole Card {side.hcb.mult > 0 ? `${side.hcb.mult}× → ${delta(side.hcb.result)}` : `No pay ${delta(side.hcb.result)}`}
        </div>
      )}
      {side.spades && (
        <div className={`sidebet-chip ${side.spades.result >= 0 ? "win" : "loss"}`}>
          ♠ Spadez {side.spades.count}♠ {side.spades.mult > 0 ? `${side.spades.mult}× → ${delta(side.spades.result)}` : `— ${delta(side.spades.result)}`}
        </div>
      )}
      {side.spin && (
        <div className={`sidebet-chip ${side.spin.triggered ? "bonus-hit" : "loss"}`}>
          🎡 Bonus Spin {side.spin.triggered ? `${side.spin.mult}× → ${delta(side.spin.result)}` : `No trigger ${delta(side.spin.result)}`}
        </div>
      )}
      {side.wheel?.triggered && (
        <div className="sidebet-chip bonus-hit">
          🎡 Bonus Wheel {side.wheel.mult}× ante → +{side.wheel.bonus.toLocaleString()}
        </div>
      )}
    </div>
  );
}
