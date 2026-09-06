import { useEffect, useState } from "react";
import type { Session } from "../../discord";
import { getBalance, kenoPlay, challengeBonusText } from "../../api";
import { celebrate } from "../../effects";
import { playSound, playSoundThrottled } from "../../sounds";
import { BuffBanner, type BuffInfo } from "../../components/BuffBanner";

const BOARD = Array.from({ length: 80 }, (_, i) => i + 1);
const MAX_PICKS = 10;

export function Keno({ session, onBack }: { session: Session; onBack: () => void }) {
  const [balance, setBalance] = useState<number | null>(null);
  const [bet, setBet] = useState("100");
  const [picks, setPicks] = useState<number[]>([]);
  const [draws, setDraws] = useState<number[]>([]);
  const [msg, setMsg] = useState(`Pick up to ${MAX_PICKS} numbers.`);
  const [receipt, setReceipt] = useState("");
  const [buff, setBuff] = useState<BuffInfo | null>(null);
  const [busy, setBusy] = useState(false);

  function refresh() {
    getBalance(session.userId).then((b) => setBalance(b.currency)).catch(() => {});
  }
  useEffect(refresh, []); // eslint-disable-line react-hooks/exhaustive-deps

  function toggle(n: number) {
    if (busy) return;
    setPicks((p) => (p.includes(n) ? p.filter((x) => x !== n) : p.length < MAX_PICKS ? [...p, n] : p));
  }

  async function play() {
    if (picks.length === 0) {
      setMsg("Pick at least one number.");
      return;
    }
    const betN = parseInt(bet, 10);
    if (!Number.isFinite(betN) || betN <= 0) {
      setMsg("❌ Enter a valid bet.");
      return;
    }
    if (balance !== null && betN > balance) {
      setMsg("❌ Insufficient balance — you only have " + balance.toLocaleString() + ".");
      return;
    }
    setBusy(true);
    setReceipt("");
    setDraws([]);
    setBuff(null);
    try {
      const res = (await kenoPlay(betN, picks)) as unknown as {
        success: boolean; reason?: string; draws: number[]; matches: number; multiplier: number; net: number; new_balance: number; audit_id?: string; buff?: BuffInfo | null;
      };
      if (!res.success) {
        setMsg(`❌ ${res.reason ?? "failed"}`);
        return;
      }
      // Reveal the 20 draws one at a time — hits ping louder.
      setMsg("Drawing…");
      for (const d of res.draws) {
        await new Promise((r) => setTimeout(r, 95));
        setDraws((prev) => [...prev, d]);
        if (picks.includes(d)) playSound("flip");
        else playSoundThrottled("tick", 40);
      }
      setBalance(res.new_balance);
      const sign = res.net > 0 ? "+" : "";
      setMsg(`${res.matches} hits · ${res.multiplier}× · net ${sign}${res.net.toLocaleString()}${challengeBonusText(res)}`);
      celebrate(res.net > 0 ? true : res.net < 0 ? false : null);
      setBuff(res.buff ?? null);
      if (res.audit_id) setReceipt(res.audit_id);
    } catch (e) {
      setMsg(String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="keno">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>🎱 Keno</h1>
      </header>

      <div className="keno-board">
        {BOARD.map((n) => {
          const picked = picks.includes(n);
          const hit = draws.includes(n);
          return (
            <button key={n} className={`keno-cell ${picked ? "picked" : ""} ${hit ? "hit" : ""}`} onClick={() => toggle(n)}>
              {n}
            </button>
          );
        })}
      </div>

      <p className="cf-msg">{msg}</p>
      <BuffBanner buff={buff} />
      {receipt && <p className="muted receipt">🧾 Transaction ID {receipt}</p>}

      <div className="cf-controls">
        <input type="number" value={bet} onChange={(e) => setBet(e.target.value)} style={{ width: 120, textAlign: "center" }} disabled={busy} />
        <button disabled={busy} onClick={() => setPicks([])}>Clear</button>
        <button disabled={busy} onClick={play}>Play ({picks.length})</button>
      </div>
    </div>
  );
}
