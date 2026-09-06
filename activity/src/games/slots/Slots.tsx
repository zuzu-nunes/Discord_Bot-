import { useEffect, useRef, useState } from "react";
import type { Session } from "../../discord";
import { getBalance, slotsSpin, challengeBonusText } from "../../api";
import { celebrate } from "../../effects";
import { playSound } from "../../sounds";
import { BuffBanner, type BuffInfo } from "../../components/BuffBanner";
import "./slots.css";

const POOL = ["🍒", "🍋", "🔔", "⭐", "💎", "7️⃣"];
const rand = () => POOL[Math.floor(Math.random() * POOL.length)];

export function Slots({ session, onBack }: { session: Session; onBack: () => void }) {
  const [balance, setBalance] = useState<number | null>(null);
  const [bet, setBet] = useState("100");
  // Each reel is a visible 3-symbol column [top, MID, bottom]; the middle row
  // is the payline. While spinning, columns roll downward (new symbol on top).
  const [cols, setCols] = useState<string[][]>([
    ["⭐", "🍒", "🔔"], ["💎", "🍋", "7️⃣"], ["🍋", "🔔", "🍒"],
  ]);
  const [stopped, setStopped] = useState<boolean[]>([true, true, true]);
  const [spinning, setSpinning] = useState(false);
  const [won, setWon] = useState(false);
  const [msg, setMsg] = useState("Set your bet and spin!");
  const [receipt, setReceipt] = useState("");
  const [buff, setBuff] = useState<BuffInfo | null>(null);
  const cycleRef = useRef<number | null>(null);

  function refresh() {
    getBalance(session.userId).then((b) => setBalance(b.currency)).catch(() => {});
  }
  useEffect(() => {
    refresh();
    return () => {
      if (cycleRef.current) window.clearInterval(cycleRef.current);
    };
    // eslint-disable-line react-hooks/exhaustive-deps
  }, []);

  const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

  async function spin() {
    if (spinning) return;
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
    setSpinning(true);
    setWon(false);
    setReceipt("");
    setBuff(null);
    setMsg("Spinning…");
    playSound("chip");

    // Local mutable flags the cycle reads so stopped reels freeze.
    const frozen = [false, false, false];
    setStopped([false, false, false]);
    cycleRef.current = window.setInterval(() => {
      setCols((prev) => prev.map((col, i) => (frozen[i] ? col : [rand(), col[0], col[1]])));
    }, 70);

    let res: { success: boolean; reason?: string; reels: string[]; multiplier: number; net: number; new_balance: number; audit_id?: string; buff?: BuffInfo | null };
    try {
      res = (await slotsSpin(amt)) as unknown as typeof res;
    } catch (e) {
      if (cycleRef.current) window.clearInterval(cycleRef.current);
      setSpinning(false);
      setMsg(String(e));
      return;
    }
    if (!res.success) {
      if (cycleRef.current) window.clearInterval(cycleRef.current);
      setSpinning(false);
      setMsg(`❌ ${res.reason ?? "failed"}`);
      return;
    }

    // Stop reels left-to-right on the real result.
    const stopReel = async (i: number, delay: number) => {
      await wait(delay);
      frozen[i] = true;
      setCols((prev) => prev.map((col, j) => (j === i ? [rand(), res.reels[i], rand()] : col)));
      setStopped((prev) => prev.map((v, j) => (j === i ? true : v)));
      playSound("tick");
    };
    await stopReel(0, 650);
    await stopReel(1, 450);
    await stopReel(2, 450);

    if (cycleRef.current) window.clearInterval(cycleRef.current);
    setSpinning(false);
    setBalance(res.new_balance);
    const sign = res.net > 0 ? "+" : "";
    setMsg(res.multiplier > 0 ? `🎉 ${res.multiplier}× — net ${sign}${res.net.toLocaleString()}${challengeBonusText(res)}` : `No win — ${res.net.toLocaleString()}`);
    setBuff(res.buff ?? null);
    setWon(res.multiplier > 0);
    if (res.multiplier >= 10) playSound("bigwin");
    else celebrate(res.net > 0 ? true : res.net < 0 ? false : null);
    if (res.audit_id) setReceipt(res.audit_id);
  }

  return (
    <div className="coinflip">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>🎰 Slots</h1>
      </header>

      <div className={`slot-cabinet ${won ? "win" : ""}`}>
        <div className="slot-marquee">★ BOT SLOTS ★</div>
        <div className="slot-window">
          {cols.map((col, i) => (
            <div key={i} className={`slot-reel ${!stopped[i] ? "spinning" : "landed"}`}>
              <div className="slot-cell dim">{col[0]}</div>
              <div className="slot-cell mid">{col[1]}</div>
              <div className="slot-cell dim">{col[2]}</div>
            </div>
          ))}
        </div>
        <div className="slot-legend" title="Three of a kind: 🍒5× 🍋8× 🔔12× ⭐25× 💎50× 7️⃣100×">
          <span>🍒🍒 2×</span>
          <span>·</span>
          <span>3-of-a-kind 5–50×</span>
          <span>·</span>
          <span>7️⃣7️⃣7️⃣ 100×</span>
        </div>
      </div>

      <p className="cf-msg">{msg}</p>
      <BuffBanner buff={buff} />
      {receipt && <p className="muted receipt">🧾 Transaction ID {receipt}</p>}

      <div className="cf-controls">
        <input type="number" value={bet} onChange={(e) => setBet(e.target.value)} style={{ width: 160, textAlign: "center" }} disabled={spinning} />
        <button disabled={spinning} onClick={spin}>{spinning ? "Spinning…" : "Spin"}</button>
      </div>
    </div>
  );
}
