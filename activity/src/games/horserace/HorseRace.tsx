import { useEffect, useState } from "react";
import type { Session } from "../../discord";
import { getBalance, getHorses, runRace, challengeBonusText, type Horse } from "../../api";
import { celebrate } from "../../effects";
import { playSound } from "../../sounds";
import { BuffBanner, type BuffInfo } from "../../components/BuffBanner";

interface Lane {
  pct: number;
  dur: number;
}

export function HorseRace({ session, onBack }: { session: Session; onBack: () => void }) {
  const [balance, setBalance] = useState<number | null>(null);
  const [bet, setBet] = useState("100");
  const [horses, setHorses] = useState<Horse[]>([]);
  const [pick, setPick] = useState<number | null>(null);
  const [lanes, setLanes] = useState<Record<number, Lane>>({});
  const [racing, setRacing] = useState(false);
  const [winnerId, setWinnerId] = useState<number | null>(null);
  const [msg, setMsg] = useState("Pick a horse and bet.");
  const [receipt, setReceipt] = useState("");
  const [buff, setBuff] = useState<BuffInfo | null>(null);

  function refresh() {
    getBalance(session.userId).then((b) => setBalance(b.currency)).catch(() => {});
  }
  useEffect(() => {
    refresh();
    getHorses().then((r) => setHorses(r.horses)).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function resetLanes(dur: number) {
    const z: Record<number, Lane> = {};
    horses.forEach((h) => (z[h.id] = { pct: 0, dur }));
    setLanes(z);
  }

  async function race() {
    if (racing || pick === null) return;
    const betN = parseInt(bet, 10);
    if (!Number.isFinite(betN) || betN <= 0) {
      setMsg("❌ Enter a valid bet.");
      return;
    }
    if (balance !== null && betN > balance) {
      setMsg("❌ Insufficient balance — you only have " + balance.toLocaleString() + ".");
      return;
    }
    const amt = betN;
    setRacing(true);
    setWinnerId(null);
    setReceipt("");
    setBuff(null);
    setMsg("And they're off! 🏁");
    playSound("chip");
    resetLanes(0); // snap to start

    let res: { success: boolean; reason?: string; won: boolean; winner_id: number; winner_name: string; odds: number; payout: number; net: number; new_balance: number; audit_id?: string; buff?: BuffInfo | null };
    try {
      res = (await runRace(amt, pick)) as unknown as typeof res;
    } catch (e) {
      setRacing(false);
      setMsg(String(e));
      return;
    }
    if (!res.success) {
      setRacing(false);
      setMsg(`❌ ${res.reason ?? "failed"}`);
      return;
    }

    // Animate: winner reaches the line first; others trail.
    setTimeout(() => {
      const next: Record<number, Lane> = {};
      horses.forEach((h) => {
        const winner = h.id === res.winner_id;
        next[h.id] = { pct: winner ? 88 : 50 + Math.random() * 24, dur: winner ? 2.2 : 2.5 + Math.random() * 0.9 };
      });
      setLanes(next);
    }, 40);

    setTimeout(() => {
      setRacing(false);
      setWinnerId(res.winner_id);
      setBalance(res.new_balance);
      const sign = res.net > 0 ? "+" : "";
      setMsg(`🏆 ${res.winner_name} wins! ${res.won ? `You won ${res.payout.toLocaleString()}` : "You lost"} · net ${sign}${res.net.toLocaleString()}${challengeBonusText(res)}`);
      setBuff(res.buff ?? null);
      celebrate(res.net > 0 ? true : res.net < 0 ? false : null);
      if (res.audit_id) setReceipt(res.audit_id);
    }, 2700);
  }

  return (
    <div className="horserace">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>🏇 Horse Race</h1>
      </header>

      <div className="track">
        {horses.map((h) => {
          const lane = lanes[h.id];
          return (
            <div key={h.id} className={`lane ${winnerId === h.id ? "won" : ""}`}>
              <span className="lane-tag">{h.name}<br />{h.odds}×</span>
              <span
                className={`horse ${racing ? "running" : ""}`}
                style={{ left: `${lane?.pct ?? 0}%`, transition: `left ${lane?.dur ?? 0}s ease-out` }}
              >
                {h.emoji}
              </span>
              <span className="finish">{winnerId === h.id ? "🏆" : "🏁"}</span>
            </div>
          );
        })}
      </div>

      <p className="cf-msg">{msg}</p>
      <BuffBanner buff={buff} />
      {receipt && <p className="muted receipt">🧾 Transaction ID {receipt}</p>}

      <div className="horse-pick">
        {horses.map((h) => (
          <button
            key={h.id}
            className={`pick-btn ${pick === h.id ? "active" : ""}`}
            disabled={racing}
            onClick={() => setPick(h.id)}
          >
            {h.emoji} {h.name} <small>{h.odds}×</small>
          </button>
        ))}
      </div>

      <div className="cf-controls">
        <input type="number" value={bet} onChange={(e) => setBet(e.target.value)} style={{ width: 160, textAlign: "center" }} disabled={racing} />
        <button disabled={racing || pick === null} onClick={race}>{racing ? "Racing…" : "Race!"}</button>
      </div>
    </div>
  );
}
