import { useEffect, useState } from "react";
import type { Session } from "../../discord";
import { baccaratPlay, getBalance, challengeBonusText } from "../../api";
import { celebrate } from "../../effects";
import { PlayingCard, type CardT } from "../../components/PlayingCard";
import { BuffBanner, type BuffInfo } from "../../components/BuffBanner";
import { ChipStack } from "../../components/ChipStack";
import "../../components/cardtable.css";

export function Baccarat({ session, onBack }: { session: Session; onBack: () => void }) {
  const [balance, setBalance] = useState<number | null>(null);
  const [bet, setBet] = useState("100");
  const [hands, setHands] = useState<{ player?: CardT[]; banker?: CardT[]; ps?: number; bs?: number }>({});
  const [msg, setMsg] = useState("Bet on Player, Banker, or Tie.");
  const [receipt, setReceipt] = useState("");
  const [buff, setBuff] = useState<BuffInfo | null>(null);
  const [busy, setBusy] = useState(false);

  function refresh() {
    getBalance(session.userId).then((b) => setBalance(b.currency)).catch(() => {});
  }
  useEffect(refresh, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function play(side: string) {
    const betN = parseInt(bet, 10);
    if (!Number.isFinite(betN) || betN <= 0) { setMsg("❌ Enter a valid bet."); return; }
    if (balance !== null && betN > balance) { setMsg("❌ Insufficient balance — you only have " + balance.toLocaleString() + "."); return; }
    setBusy(true);
    setReceipt("");
    setBuff(null);
    try {
      const res = (await baccaratPlay(betN, side)) as unknown as {
        success: boolean; reason?: string; player: CardT[]; banker: CardT[]; player_score: number; banker_score: number; winner: string; net: number; new_balance: number; audit_id?: string; buff?: BuffInfo | null;
      };
      if (!res.success) {
        setMsg(`❌ ${res.reason ?? "failed"}`);
        return;
      }
      setHands({ player: res.player, banker: res.banker, ps: res.player_score, bs: res.banker_score });
      setBalance(res.new_balance);
      setBuff(res.buff ?? null);
      const sign = res.net > 0 ? "+" : "";
      setMsg(`${res.winner.toUpperCase()} wins · net ${sign}${res.net.toLocaleString()}${challengeBonusText(res)}`);
      celebrate(res.net > 0 ? true : res.net < 0 ? false : null);
      if (res.audit_id) setReceipt(res.audit_id);
    } catch (e) {
      setMsg(String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="xth">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>🃏 Baccarat</h1>
      </header>
      <div className="card-table">
        <div className="card-table__felt">
          <div className="card-table__dealer-arc"><span>BANKER</span></div>
          <div className="card-table__row">
            <span className="lbl">Banker {hands.bs !== undefined ? `(${hands.bs})` : ""}</span>
            <div className="row-cards">{(hands.banker ?? []).map((c, i) => <PlayingCard key={`${c.rank}${c.suit}-${i}`} card={c} />)}</div>
          </div>
          <div className="card-table__row">
            <span className="lbl">Player {hands.ps !== undefined ? `(${hands.ps})` : ""}</span>
            <div className="row-cards">{(hands.player ?? []).map((c, i) => <PlayingCard key={`${c.rank}${c.suit}-${i}`} card={c} />)}</div>
          </div>
          <div className="card-table__bet-circle">
            <ChipStack amount={parseInt(bet, 10) || 0} />
            <span className="bet-amount">{(parseInt(bet, 10) || 0).toLocaleString()}</span>
            <span className="bet-label">BET</span>
          </div>
          <p className="card-table__result">{msg}</p>
        </div>
      </div>
      <BuffBanner buff={buff} />
      {receipt && <p className="muted receipt">🧾 Transaction ID {receipt}</p>}
      <div className="cf-controls">
        <input type="number" value={bet} onChange={(e) => setBet(e.target.value)} style={{ width: 140, textAlign: "center" }} disabled={busy} />
      </div>
      <div className="cf-actions">
        <button disabled={busy} onClick={() => play("player")}>Player</button>
        <button disabled={busy} onClick={() => play("banker")}>Banker</button>
        <button disabled={busy} onClick={() => play("tie")}>Tie</button>
      </div>
    </div>
  );
}
