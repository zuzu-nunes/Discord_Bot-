import { useEffect, useState } from "react";
import type { Session } from "../../discord";
import { getBalance, minesCashout, minesDeal, minesReveal } from "../../api";
import { celebrate } from "../../effects";
import { playSound } from "../../sounds";
import { useBackGuard } from "../../components/useBackGuard";
import { BuffBanner, type BuffInfo } from "../../components/BuffBanner";

interface MState {
  success?: boolean;
  reason?: string;
  bet: number;
  grid: number;
  mine_count: number;
  revealed: number[];
  busted: boolean;
  cashed: boolean;
  resolved: boolean;
  multiplier: number;
  next_multiplier: number;
  mines?: number[];
  new_balance?: number;
  audit_id?: string;
  buff?: BuffInfo | null;
  result?: { outcome: string; net: number; multiplier: number; payout: number };
}

export function Mines({ session, onBack }: { session: Session; onBack: () => void }) {
  const [balance, setBalance] = useState<number | null>(null);
  const [bet, setBet] = useState("100");
  const [mineCount, setMineCount] = useState("5");
  const [game, setGame] = useState<MState | null>(null);
  const [msg, setMsg] = useState("Set bet + mines, then deal.");
  const [receipt, setReceipt] = useState("");
  const [buff, setBuff] = useState<BuffInfo | null>(null);
  const [busy, setBusy] = useState(false);

  function refresh() {
    getBalance(session.userId).then((b) => setBalance(b.currency)).catch(() => {});
  }
  useEffect(refresh, []); // eslint-disable-line react-hooks/exhaustive-deps

  function applyResolved(res: MState) {
    setGame(res);
    if (typeof res.new_balance === "number") setBalance(res.new_balance);
    setBuff(res.buff ?? null);
    if (res.result) {
      const sign = res.result.net > 0 ? "+" : "";
      setMsg(`${res.result.outcome.toUpperCase()} · net ${sign}${res.result.net.toLocaleString()}`);
      celebrate(res.result.net > 0 ? true : res.result.net < 0 ? false : null);
      if (res.audit_id) setReceipt(res.audit_id);
    }
  }

  async function deal() {
    const betN = parseInt(bet, 10);
    if (!Number.isFinite(betN) || betN <= 0) { setMsg("❌ Enter a valid bet."); return; }
    if (balance !== null && betN > balance) { setMsg("❌ Insufficient balance — you only have " + balance.toLocaleString() + "."); return; }
    setBusy(true);
    setReceipt("");
    setBuff(null);
    try {
      const res = (await minesDeal(betN, parseInt(mineCount, 10))) as unknown as MState;
      if (!res.success) setMsg(`❌ ${res.reason ?? "failed"}`);
      else {
        setGame(res);
        setMsg(`Reveal tiles. Next: ${res.next_multiplier}×`);
      }
    } catch (e) {
      setMsg(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function reveal(idx: number) {
    if (busy || !game || game.resolved || game.revealed.includes(idx)) return;
    setBusy(true);
    try {
      const res = (await minesReveal(idx)) as unknown as MState;
      if (!res.success) return;
      if (res.resolved) applyResolved(res);
      else {
        setGame(res);
        playSound("flip"); // safe gem ping (bust/cashout sounds ride celebrate)
        setMsg(`Safe! Cash out for ${res.multiplier}× · next ${res.next_multiplier}×`);
      }
    } finally {
      setBusy(false);
    }
  }

  async function cashout() {
    setBusy(true);
    try {
      const res = (await minesCashout()) as unknown as MState;
      if (res.success) applyResolved(res);
    } finally {
      setBusy(false);
    }
  }

  const inGame = game && !game.resolved;
  const tiles = Array.from({ length: game?.grid ?? 24 }, (_, i) => i);
  const { requestBack, dialog } = useBackGuard({
    inProgress: !!inGame, onBack, game: "mines", committed: game?.bet,
  });

  return (
    <div className="mines">
      {dialog}
      <header className="topbar">
        <button onClick={requestBack}>← Back</button>
        <h1>💣 Mines</h1>
      </header>

      {game && (
        <div className="mines-grid">
          {tiles.map((i) => {
            const revealed = game.revealed.includes(i);
            const isMine = game.mines?.includes(i);
            let face = "";
            if (revealed) face = "💎";
            else if (game.resolved && isMine) face = "💣";
            return (
              <button
                key={i}
                className={`mtile ${revealed ? "safe" : ""} ${game.resolved && isMine ? "mine" : ""}`}
                onClick={() => reveal(i)}
                disabled={busy || !inGame || revealed}
              >
                {face}
              </button>
            );
          })}
        </div>
      )}

      <p className="cf-msg">{msg}</p>
      <BuffBanner buff={buff} />
      {receipt && <p className="muted receipt">🧾 Transaction ID {receipt}</p>}

      {inGame ? (
        <div className="cf-actions">
          <button disabled={busy || game!.revealed.length === 0} onClick={cashout}>
            Cash out {game!.multiplier}×
          </button>
        </div>
      ) : (
        <div className="cf-controls">
          <div className="cf-actions">
            <label className="muted">Bet <input type="number" value={bet} onChange={(e) => setBet(e.target.value)} style={{ width: 90 }} /></label>
            <label className="muted">Mines <input type="number" value={mineCount} onChange={(e) => setMineCount(e.target.value)} style={{ width: 60 }} /></label>
          </div>
          <button disabled={busy} onClick={deal}>{game ? "New game" : "Deal"}</button>
        </div>
      )}
    </div>
  );
}
