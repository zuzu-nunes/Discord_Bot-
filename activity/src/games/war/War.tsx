import { useEffect, useState } from "react";
import type { Session } from "../../discord";
import { getBalance, warPlay, challengeBonusText } from "../../api";
import { celebrate } from "../../effects";
import { PlayingCard, type CardT } from "../../components/PlayingCard";
import { BuffBanner, type BuffInfo } from "../../components/BuffBanner";
import { ChipStack } from "../../components/ChipStack";
import "../../components/cardtable.css";

export function War({ session, onBack }: { session: Session; onBack: () => void }) {
  const [balance, setBalance] = useState<number | null>(null);
  const [bet, setBet] = useState("100");
  const [cards, setCards] = useState<{ player?: CardT; dealer?: CardT }>({});
  const [msg, setMsg] = useState("Set your bet and go to war!");
  const [receipt, setReceipt] = useState("");
  const [buff, setBuff] = useState<BuffInfo | null>(null);
  const [busy, setBusy] = useState(false);

  function refresh() {
    getBalance(session.userId).then((b) => setBalance(b.currency)).catch(() => {});
  }
  useEffect(refresh, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function play() {
    const betN = parseInt(bet, 10);
    if (!Number.isFinite(betN) || betN <= 0) { setMsg("❌ Enter a valid bet."); return; }
    if (balance !== null && betN > balance) { setMsg("❌ Insufficient balance — you only have " + balance.toLocaleString() + "."); return; }
    setBusy(true);
    setReceipt("");
    setBuff(null);
    try {
      const res = (await warPlay(betN)) as unknown as {
        success: boolean; reason?: string; player: CardT; dealer: CardT; outcome: string; net: number; new_balance: number; audit_id?: string; buff?: BuffInfo | null;
      };
      if (!res.success) {
        setMsg(`❌ ${res.reason ?? "failed"}`);
        return;
      }
      setCards({ player: res.player, dealer: res.dealer });
      setBalance(res.new_balance);
      setBuff(res.buff ?? null);
      const sign = res.net > 0 ? "+" : "";
      setMsg(`${res.outcome.toUpperCase()} · net ${sign}${res.net.toLocaleString()}${challengeBonusText(res)}`);
      celebrate(res.net > 0 ? true : res.net < 0 ? false : null);
      if (res.audit_id) setReceipt(res.audit_id);
    } catch (e) {
      setMsg(String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="coinflip">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>⚔️ War</h1>
      </header>
      <div className="card-table">
        <div className="card-table__felt">
          <div className="card-table__dealer-arc"><span>DEALER</span></div>
          <div className="card-table__row">
            <div className="row-cards" style={{ gap: 24 }}>
              <div><div className="lbl">Dealer</div>{cards.dealer ? <PlayingCard card={cards.dealer} /> : <span className="pcard back">🂠</span>}</div>
              <div><div className="lbl">You</div>{cards.player ? <PlayingCard card={cards.player} /> : <span className="pcard back">🂠</span>}</div>
            </div>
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
        <input type="number" value={bet} onChange={(e) => setBet(e.target.value)} style={{ width: 160, textAlign: "center" }} disabled={busy} />
        <button disabled={busy} onClick={play}>Go to War</button>
      </div>
    </div>
  );
}
