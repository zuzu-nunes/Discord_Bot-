import { useEffect, useState } from "react";
import type { Session } from "../../discord";
import { getBalance, hlDeal, hlGuess } from "../../api";
import { celebrate } from "../../effects";
import { PlayingCard, type CardT } from "../../components/PlayingCard";
import { useBackGuard } from "../../components/useBackGuard";
import { BuffBanner, type BuffInfo } from "../../components/BuffBanner";
import { ChipStack } from "../../components/ChipStack";
import "../../components/cardtable.css";

interface HLState {
  success?: boolean;
  reason?: string;
  bet: number;
  resolved: boolean;
  base: CardT;
  new_balance?: number;
  audit_id?: string;
  buff?: BuffInfo | null;
  result?: { outcome: string; net: number; direction: string; next: CardT; base: CardT };
}

export function HighLow({ session, onBack }: { session: Session; onBack: () => void }) {
  const [balance, setBalance] = useState<number | null>(null);
  const [bet, setBet] = useState("100");
  const [game, setGame] = useState<HLState | null>(null);
  const [msg, setMsg] = useState("Set your bet and deal a card.");
  const [receipt, setReceipt] = useState("");
  const [buff, setBuff] = useState<BuffInfo | null>(null);
  const [busy, setBusy] = useState(false);

  function refresh() {
    getBalance(session.userId).then((b) => setBalance(b.currency)).catch(() => {});
  }
  useEffect(refresh, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function deal() {
    const betN = parseInt(bet, 10);
    if (!Number.isFinite(betN) || betN <= 0) { setMsg("❌ Enter a valid bet."); return; }
    if (balance !== null && betN > balance) { setMsg("❌ Insufficient balance — you only have " + balance.toLocaleString() + "."); return; }
    setBusy(true);
    setMsg("");
    setReceipt("");
    setBuff(null);
    try {
      const res = (await hlDeal(betN)) as unknown as HLState;
      if (!res.success) setMsg(`❌ ${res.reason ?? "failed"}`);
      else {
        setGame(res);
        setMsg("Higher or lower than this card?");
      }
    } catch (e) {
      setMsg(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function guess(direction: "higher" | "lower") {
    setBusy(true);
    try {
      const res = (await hlGuess(direction)) as unknown as HLState;
      if (!res.success) {
        setMsg(`❌ ${res.reason ?? "failed"}`);
        return;
      }
      setGame(res);
      if (typeof res.new_balance === "number") setBalance(res.new_balance);
      setBuff(res.buff ?? null);
      if (res.result) {
        const r = res.result;
        const sign = r.net > 0 ? "+" : "";
        setMsg(`${r.next.rank}${r.next.suit} — ${r.outcome.toUpperCase()} · net ${sign}${r.net.toLocaleString()}`);
        celebrate(r.net > 0 ? true : r.net < 0 ? false : null);
        if (res.audit_id) setReceipt(res.audit_id);
      }
    } catch (e) {
      setMsg(String(e));
    } finally {
      setBusy(false);
    }
  }

  const showNext = game?.resolved && game.result;
  const { requestBack, dialog } = useBackGuard({
    inProgress: !!(game && !game.resolved), onBack, game: "highlow", committed: game?.bet,
  });

  return (
    <div className="coinflip">
      {dialog}
      <header className="topbar">
        <button onClick={requestBack}>← Back</button>
        <h1>🔼 High-Low</h1>
      </header>

      <div className="card-table">
        <div className="card-table__felt">
          <div className="card-table__dealer-arc"><span>HIGH · LOW</span></div>
          {game && (
            <div className="card-table__row">
              <div className="row-cards" style={{ alignItems: "center" }}>
                <PlayingCard card={game.base} />
                {showNext && <span style={{ alignSelf: "center" }}>→</span>}
                {showNext && <PlayingCard card={game.result!.next} />}
              </div>
            </div>
          )}
          {game && !game.resolved && (
            <div className="card-table__bet-circle">
              <ChipStack amount={game.bet} />
              <span className="bet-amount">{game.bet.toLocaleString()}</span>
              <span className="bet-label">BET</span>
            </div>
          )}
          <p className="card-table__result">{msg}</p>
        </div>
      </div>
      <BuffBanner buff={buff} />
      {receipt && <p className="muted receipt">🧾 Transaction ID {receipt}</p>}

      {game && !game.resolved ? (
        <div className="cf-actions">
          <button disabled={busy} onClick={() => guess("higher")}>Higher ▲</button>
          <button disabled={busy} onClick={() => guess("lower")}>Lower ▼</button>
        </div>
      ) : (
        <div className="cf-controls">
          <input type="number" value={bet} onChange={(e) => setBet(e.target.value)} style={{ width: 160, textAlign: "center" }} />
          <button disabled={busy} onClick={deal}>{game ? "New round" : "Deal"}</button>
        </div>
      )}
    </div>
  );
}
