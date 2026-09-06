import { useEffect, useState } from "react";
import {
  getSessionStats, isWagerScreen, resetSession, screenLabel,
  sessionLines, sessionTotals, subscribeSessionStats, type GameLine,
} from "../sessionStats";

/** Detailed session P&L, opened by clicking the wallet pill.
 *
 * Everything here is derived from wallet movements (see sessionStats.ts), so it
 * needs no per-game wiring — but by the same token a "swing" is one balance
 * movement, not one round, and the copy says so. `net` is exact.
 *
 * Colour carries polarity, and never alone: every figure is signed and every
 * breakdown bar grows left of centre for a loss, right for a win. */
export function SessionStatsPanel({ onClose }: { onClose: () => void }) {
  const [, bump] = useState(0);

  useEffect(() => subscribeSessionStats(() => bump((n) => n + 1)), []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const stats = getSessionStats();
  const totals = sessionTotals();
  const lines = sessionLines();
  const games = lines.filter((l) => isWagerScreen(l.key));
  const other = lines.filter((l) => !isWagerScreen(l.key));
  // One shared scale for every bar, so row lengths are comparable across the
  // whole list rather than each row being drawn to its own maximum.
  const scale = Math.max(1, ...lines.map((l) => Math.abs(l.net)));

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        className="modal session-modal"
        role="dialog"
        aria-label="Session statistics"
        onClick={(e) => e.stopPropagation()}
      >
        <h3 className="modal-title">📊 This session</h3>

        <div className="sess-hero">
          <div className={`sess-hero-net ${tone(totals.gamesNet)}`}>{signed(totals.gamesNet)}</div>
          <div className="sess-hero-sub">
            net across {totals.gamesPlayed} {totals.gamesPlayed === 1 ? "game" : "games"}
            {" · "}{duration(Date.now() - stats.startedAt)}
          </div>
        </div>

        <div className="sess-kpis">
          <Kpi label="Won" value={signed(totals.gamesUp)} tone="up" />
          <Kpi label="Lost" value={signed(-totals.gamesDown)} tone="down" />
          <Kpi label="Best hit" value={totals.best ? signed(totals.best) : "—"} tone={totals.best ? "up" : "flat"} />
          <Kpi label="Worst hit" value={totals.worst ? signed(-totals.worst) : "—"} tone={totals.worst ? "down" : "flat"} />
        </div>

        {stats.startBalance !== null && stats.balance !== null && (
          <p className="sess-wallet">
            Wallet {stats.startBalance.toLocaleString()} → {stats.balance.toLocaleString()}
            <span className={`sess-inline ${tone(totals.walletChange)}`}> ({signed(totals.walletChange)})</span>
          </p>
        )}

        {lines.length === 0 ? (
          <p className="sess-empty">No money has moved yet this session — go win some.</p>
        ) : (
          <div className="sess-rows">
            {games.map((l) => <Row key={l.key} line={l} scale={scale} />)}
            {other.length > 0 && (
              <>
                <div className="sess-group">Other movement</div>
                {other.map((l) => <Row key={l.key} line={l} scale={scale} />)}
              </>
            )}
          </div>
        )}

        <p className="sess-note">
          Counted from wallet movements while the arcade has been open. A “move” is one
          balance change, which for some games is a stake and its payout separately.
        </p>

        <div className="modal-actions">
          <button className="modal-cancel" onClick={() => resetSession()}>Reset</button>
          <button className="modal-confirm" onClick={onClose}>Close</button>
        </div>
      </div>
    </div>
  );
}

function Kpi({ label, value, tone }: { label: string; value: string; tone: string }) {
  return (
    <div className="sess-kpi">
      <div className="sess-kpi-label">{label}</div>
      <div className={`sess-kpi-value ${tone}`}>{value}</div>
    </div>
  );
}

function Row({ line, scale }: { line: GameLine; scale: number }) {
  const { title, emoji } = screenLabel(line.key);
  const pct = (Math.abs(line.net) / scale) * 50; // half-width each side of centre
  const up = line.net > 0;
  return (
    <div className="sess-row">
      <div className="sess-row-name">
        <span aria-hidden>{emoji}</span> {title}
        <span className="sess-row-count">{line.swings} {line.swings === 1 ? "move" : "moves"}</span>
      </div>
      <div className="sess-bar" role="img" aria-label={`${title}: ${signed(line.net)}`}>
        <div className="sess-bar-zero" />
        <div
          className={`sess-bar-fill ${up ? "up" : "down"}`}
          style={up ? { left: "50%", width: `${pct}%` } : { right: "50%", width: `${pct}%` }}
        />
      </div>
      <div className={`sess-row-net ${tone(line.net)}`}>{signed(line.net)}</div>
    </div>
  );
}

function tone(n: number): string {
  return n > 0 ? "up" : n < 0 ? "down" : "flat";
}

/** Always signed, so polarity survives without colour. */
function signed(n: number): string {
  const r = Math.round(n);
  if (r === 0) return "0";
  return `${r > 0 ? "+" : "−"}${Math.abs(r).toLocaleString()}`;
}

function duration(ms: number): string {
  const mins = Math.max(0, Math.floor(ms / 60000));
  if (mins < 60) return `${mins}m`;
  return `${Math.floor(mins / 60)}h ${String(mins % 60).padStart(2, "0")}m`;
}
