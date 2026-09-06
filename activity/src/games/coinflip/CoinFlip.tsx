import { useEffect, useState } from "react";
import type { Session } from "../../discord";
import { coinflip, getBalance, challengeBonusText } from "../../api";
import { celebrate } from "../../effects";
import { playSound } from "../../sounds";
import { BuffBanner, type BuffInfo } from "../../components/BuffBanner";

const QUICK_BETS = [100, 1000, 10000, 100000];

export function CoinFlip({ session, onBack }: { session: Session; onBack: () => void }) {
  const [balance, setBalance] = useState<number | null>(null);
  const [bet, setBet] = useState("1000");
  const [flipping, setFlipping] = useState(false);
  const [face, setFace] = useState<"heads" | "tails">("heads");
  const [msg, setMsg] = useState("Pick a side and flip!");
  const [receipt, setReceipt] = useState<string>("");
  const [buff, setBuff] = useState<BuffInfo | null>(null);

  function refresh() {
    getBalance(session.userId).then((b) => setBalance(b.currency)).catch(() => {});
  }
  useEffect(refresh, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function play(choice: "heads" | "tails") {
    if (flipping) return;
    const betN = parseInt(bet, 10);
    if (!Number.isFinite(betN) || betN <= 0) {
      setMsg("❌ Enter a valid bet.");
      return;
    }
    if (balance !== null && betN > balance) {
      setMsg("❌ Insufficient balance — you only have " + balance.toLocaleString() + ".");
      return;
    }
    setBuff(null);
    setMsg("Flipping…");
    let res: Awaited<ReturnType<typeof coinflip>> & { buff?: BuffInfo | null };
    try {
      res = (await coinflip(choice, betN)) as typeof res;
    } catch (e) {
      setMsg(String(e));
      return;
    }
    if (!res.success) {
      setMsg(res.reason || "Flip failed.");
      return;
    }
    // Only start the flip animation once the server has accepted the bet.
    setFlipping(true);
    playSound("flip");
    try {
      await new Promise((r) => setTimeout(r, 1100)); // let the coin spin
      setFace(res.result);
      setBalance(res.new_balance);
      setMsg(
        res.won
          ? `🎉 ${res.result.toUpperCase()} — you won ${res.payout.toLocaleString()}!${challengeBonusText(res)}`
          : `💀 ${res.result.toUpperCase()} — you lost ${res.bet.toLocaleString()}.`
      );
      setBuff(res.buff ?? null);
      celebrate(res.won);
      if (res.audit_id) setReceipt(res.audit_id);
    } finally {
      setFlipping(false);
    }
  }

  return (
    <div className="coinflip">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>🪙 Coin Flip</h1>
      </header>

      <div className={`coin ${flipping ? "spin" : ""}`} data-face={face}>
        {face === "heads" ? "H" : "T"}
      </div>

      <p className="cf-msg">{msg}</p>
      <BuffBanner buff={buff} />
      {receipt && <p className="muted receipt">🧾 Transaction ID {receipt}</p>}

      <div className="cf-controls">
        <label>
          Bet
          <input
            type="number"
            inputMode="numeric"
            value={bet}
            onChange={(e) => setBet(e.target.value)}
          />
        </label>
        <div className="cf-quick">
          {QUICK_BETS.map((q) => (
            <button key={q} onClick={() => setBet(String(q))}>
              {q.toLocaleString()}
            </button>
          ))}
        </div>
      </div>

      <div className="cf-actions">
        <button disabled={flipping} onClick={() => play("heads")}>
          Heads
        </button>
        <button disabled={flipping} onClick={() => play("tails")}>
          Tails
        </button>
      </div>
    </div>
  );
}
