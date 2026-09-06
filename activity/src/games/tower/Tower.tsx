import { useEffect, useRef, useState } from "react";
import type { Session } from "../../discord";
import { getBalance } from "../../api";
import { celebrate } from "../../effects";
import { useBackGuard } from "../../components/useBackGuard";
import { BuffBanner, type BuffInfo } from "../../components/BuffBanner";
import "./tower.css";

// ── Server state shapes (utils/tower_game.py state()) ──────────────────────
interface RungInfo {
  rung: number;        // 1-based
  survive_p: number;   // 0..1
  multiplier: number;  // cumulative
}
interface TState {
  success?: boolean;
  reason?: string;
  bet: number;
  rung: number;            // 0 = base, nothing banked
  alive: boolean;
  resolved: boolean;
  multiplier: number;      // banked-if-cashed-now
  next_survive_p: number | null;
  next_multiplier: number | null;
  max_rung: number;
  rungs: RungInfo[];
  // settle-only
  new_balance?: number;
  audit_id?: string;
  buff?: BuffInfo | null;
  result?: { payout: number; net: number; busted: boolean };
}

// ── Local POST helper (auth pattern copied from activity/src/api.ts; we may
//    not edit api.ts, so it lives here). ────────────────────────────────────
function makePost(session: Session) {
  return async function post(path: string, body: Record<string, unknown>): Promise<TState> {
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    if (!session.mock) headers["Authorization"] = `Bearer ${session.accessToken}`;
    const payload = session.mock ? { ...body, user_id: session.userId } : body;
    const res = await fetch(`/api${path}`, {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
    });
    return res.json().catch(() => ({ success: false, reason: `HTTP ${res.status}` } as TState));
  };
}

function prefersReducedMotion(): boolean {
  return typeof window !== "undefined"
    && window.matchMedia
    && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

export function Tower({ session, onBack }: { session: Session; onBack: () => void }) {
  const post = useRef(makePost(session)).current;

  const [balance, setBalance] = useState<number | null>(null);
  const [bet, setBet] = useState("100");
  const [game, setGame] = useState<TState | null>(null);
  const [msg, setMsg] = useState("Set your bet and start the climb.");
  const [receipt, setReceipt] = useState("");
  const [buff, setBuff] = useState<BuffInfo | null>(null);
  const [busy, setBusy] = useState(false);

  // transient animation flags
  const [hop, setHop] = useState(false);     // climb-success bounce
  const [fall, setFall] = useState(false);   // bust fall + rotate
  const [shake, setShake] = useState(false); // screen shake on bust
  const [flash, setFlash] = useState(false); // red flash on bust
  const [goldRung, setGoldRung] = useState<number | null>(null); // cashed rung glow
  const reduced = useRef(prefersReducedMotion());

  function refresh() {
    getBalance(session.userId).then((b) => setBalance(b.currency)).catch(() => {});
  }
  useEffect(refresh, []); // eslint-disable-line react-hooks/exhaustive-deps

  function applyResolved(res: TState) {
    setGame(res);
    if (typeof res.new_balance === "number") setBalance(res.new_balance);
    setBuff(res.buff ?? null);
    if (res.audit_id) setReceipt(res.audit_id);
    if (res.result) {
      const net = res.result.net;
      if (res.result.busted) {
        const fallenRung = res.rung; // last rung stood on before bust
        if (!reduced.current) {
          setFall(true);
          setShake(true);
          setFlash(true);
          window.setTimeout(() => setFall(false), 900);
          window.setTimeout(() => setShake(false), 600);
          window.setTimeout(() => setFlash(false), 600);
        }
        setMsg(`💥 BUSTED on rung ${fallenRung + 1}! Lost ${res.bet.toLocaleString()}.`);
      } else {
        setGoldRung(res.rung);
        const sign = net > 0 ? "+" : "";
        setMsg(`💰 Cashed out at ${res.multiplier}× · payout ${res.result.payout.toLocaleString()} (net ${sign}${net.toLocaleString()})`);
      }
      celebrate(net > 0 ? true : net < 0 ? false : null);
    }
  }

  async function start() {
    const betN = parseInt(bet, 10);
    if (!Number.isFinite(betN) || betN <= 0) { setMsg("❌ Enter a valid bet."); return; }
    if (balance !== null && betN > balance) {
      setMsg(`❌ Insufficient balance — you only have ${balance.toLocaleString()}.`);
      return;
    }
    setBusy(true);
    setReceipt("");
    setBuff(null);
    setGoldRung(null);
    try {
      const res = await post("/games/tower/deal", { bet: betN });
      if (!res.success) { setMsg(`❌ ${res.reason ?? "failed"}`); return; }
      setGame(res);
      setMsg(`At the base. Next rung: ${pct(res.next_survive_p)}% survive → ${res.next_multiplier}×`);
    } catch (e) {
      setMsg(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function climb() {
    if (busy || !game || game.resolved) return;
    setBusy(true);
    const prevRung = game.rung;
    try {
      const res = await post("/games/tower/climb", {});
      if (!res.success) { setMsg(`❌ ${res.reason ?? "failed"}`); return; }
      if (res.resolved) {
        if (res.result?.busted) {
          applyResolved(res);
        } else {
          // climbed to the top and auto-cashed
          if (!reduced.current) bounce();
          applyResolved(res);
        }
      } else {
        setGame(res);
        if (res.rung > prevRung && !reduced.current) bounce();
        setMsg(`Climbed to rung ${res.rung}! Next: ${pct(res.next_survive_p)}% → ${res.next_multiplier}×`);
      }
    } finally {
      setBusy(false);
    }
  }

  async function cashout() {
    if (busy || !game || game.resolved || game.rung < 1) return;
    setBusy(true);
    try {
      const res = await post("/games/tower/cashout", {});
      if (res.success && res.resolved) applyResolved(res);
      else if (!res.success) setMsg(`❌ ${res.reason ?? "failed"}`);
    } finally {
      setBusy(false);
    }
  }

  function bounce() {
    setHop(true);
    window.setTimeout(() => setHop(false), 420);
  }

  const inGame = !!game && !game.resolved;
  const { requestBack, dialog } = useBackGuard({
    inProgress: inGame, onBack, game: "tower", committed: game?.bet,
  });

  // Rungs to render: from server ladder, or a default 12 placeholder so the
  // tower is visible before dealing.
  const rungs: RungInfo[] = game?.rungs ?? Array.from({ length: 12 }, (_, i) => ({
    rung: i + 1, survive_p: 0, multiplier: 0,
  }));
  const maxRung = game?.max_rung ?? 12;
  const currentRung = game?.rung ?? 0; // 0 = at base
  const climberHere = (rungNum: number) => currentRung === rungNum;
  const busted = !!game?.resolved && !!game.result?.busted;
  const cashed = !!game?.resolved && !game.result?.busted;

  const cashValue = game ? Math.floor(game.bet * game.multiplier) : 0;

  return (
    <div className={`tower-game ${shake ? "shaking" : ""}`}>
      {dialog}
      {flash && <div className="tw-flash" />}
      <header className="topbar">
        <button onClick={requestBack}>← Back</button>
        <h1>🗼 The Tower</h1>
      </header>

      <div className="tw-stage">
        <div className="tw-ladder" role="list" aria-label="Tower rungs">
          {/* render top-down (rung 12 at top) so the tower reads bottom-up */}
          {[...rungs].reverse().map((r) => {
            const num = r.rung;
            const passed = num <= currentRung;       // lit
            const isNext = num === currentRung + 1 && inGame;
            const here = climberHere(num) && currentRung > 0;
            const atBaseGhost = currentRung === 0 && num === 0; // never (base handled separately)
            const isGold = goldRung === num;
            const isFallRung = busted && num === currentRung;
            return (
              <div
                key={num}
                role="listitem"
                className={[
                  "tw-rung",
                  passed ? "lit" : "dim",
                  isNext ? "next" : "",
                  isGold ? "gold" : "",
                ].join(" ").trim()}
              >
                <span className="tw-rung-num">#{num}</span>
                <span className="tw-rung-mult">{r.multiplier ? `${r.multiplier}×` : "—"}</span>
                <span className="tw-rung-odds">{r.survive_p ? `${pct(r.survive_p)}%` : ""}</span>
                {(here || (cashed && isGold) || isFallRung) && (
                  <span
                    className={[
                      "tw-climber",
                      hop && here ? "hop" : "",
                      fall && isFallRung ? "falling" : "",
                      cashed && isGold ? "cashed" : "",
                    ].join(" ").trim()}
                    aria-label="climber"
                  >
                    {busted ? "😵" : "🧗"}
                  </span>
                )}
                {atBaseGhost && null}
              </div>
            );
          })}
          {/* Base platform — climber starts here before any rung is cleared */}
          <div className={`tw-base ${currentRung === 0 ? "active" : ""}`}>
            <span className="tw-base-label">BASE</span>
            {currentRung === 0 && !busted && (
              <span className="tw-climber base" aria-label="climber">🧗</span>
            )}
          </div>
        </div>

        <div className="tw-side">
          {game && !game.resolved && (
            <div className="tw-live">
              <div className="tw-current-mult">{game.multiplier}×</div>
              <div className="tw-cash-value">💰 {cashValue.toLocaleString()}</div>
              <div className="tw-progress muted">Rung {currentRung} / {maxRung}</div>
            </div>
          )}
        </div>
      </div>

      <p className="tw-msg">{msg}</p>
      <BuffBanner buff={buff} />
      {receipt && <p className="muted tw-receipt">🧾 Transaction ID {receipt}</p>}

      {inGame ? (
        <div className="tw-actions">
          <button
            className="tw-btn-climb"
            disabled={busy || game!.next_multiplier == null}
            onClick={climb}
          >
            CLIMB ⬆ ({pct(game!.next_survive_p)}% survive → {game!.next_multiplier}×)
          </button>
          <button
            className="tw-btn-cash"
            disabled={busy || game!.rung < 1}
            onClick={cashout}
          >
            CASH OUT 💰 {cashValue.toLocaleString()}
          </button>
        </div>
      ) : (
        <div className="tw-controls">
          <label className="muted">
            Bet&nbsp;
            <input
              type="number"
              value={bet}
              onChange={(e) => setBet(e.target.value)}
              style={{ width: 110 }}
            />
          </label>
          <button className="tw-btn-start" disabled={busy} onClick={start}>
            {game ? "Climb Again" : "Start Climb"}
          </button>
        </div>
      )}
    </div>
  );
}

function pct(p: number | null | undefined): number {
  return p == null ? 0 : Math.round(p * 100);
}
