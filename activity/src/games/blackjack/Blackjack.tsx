import { useEffect, useState } from "react";
import type { Session } from "../../discord";
import { bjAction, bjDeal, getBalance } from "../../api";
import { celebrate } from "../../effects";
import { PlayingCard, type CardT } from "../../components/PlayingCard";
import { useBackGuard } from "../../components/useBackGuard";
import { BuffBanner, type BuffInfo } from "../../components/BuffBanner";
import { ChipStack } from "../../components/ChipStack";
import "../../components/cardtable.css";
import "./blackjack.css";

interface BJHand {
  cards: CardT[];
  score: number;
  bet: number;
}

interface BJHandResult {
  outcome: string; // win | loss | push | blackjack
  net: number;
  return: number;
  bet: number;
  score: number;
}

interface BJInsurance {
  taken: boolean;
  outcome?: string; // win | loss
  net: number;
  payout: number;
  bet?: number;
}

interface BJResult {
  outcome: string;
  net: number;
  player_score: number;
  dealer_score: number;
  total_wagered?: number;
  hands?: BJHandResult[];
  insurance?: BJInsurance;
}

interface BJState {
  success?: boolean;
  reason?: string;
  phase: string;
  resolved: boolean;
  // Backward-compatible single-hand fields.
  player: CardT[];
  player_score: number;
  dealer: CardT[];
  dealer_score: number | null;
  can_double: boolean;
  // New parity fields.
  split?: boolean;
  hands?: BJHand[];
  active_hand?: number;
  can_split?: boolean;
  can_insure?: boolean;
  insured?: boolean;
  insurance_bet?: number;
  total_wagered?: number;
  new_balance?: number;
  audit_id?: string;
  buff?: BuffInfo | null;
  result?: BJResult;
}

function outcomeWord(o: string): string {
  if (o === "blackjack") return "BLACKJACK";
  if (o === "win") return "WIN";
  if (o === "loss") return "LOSS";
  if (o === "push") return "PUSH";
  return o.toUpperCase();
}

export function Blackjack({ session, onBack }: { session: Session; onBack: () => void }) {
  const [balance, setBalance] = useState<number | null>(null);
  const [bet, setBet] = useState("100");
  const [game, setGame] = useState<BJState | null>(null);
  const [msg, setMsg] = useState("Set your bet and deal.");
  const [receipt, setReceipt] = useState("");
  const [buff, setBuff] = useState<BuffInfo | null>(null);
  const [busy, setBusy] = useState(false);

  function refresh() {
    getBalance(session.userId).then((b) => setBalance(b.currency)).catch(() => {});
  }
  useEffect(refresh, []); // eslint-disable-line react-hooks/exhaustive-deps

  function applyResolved(res: BJState) {
    setGame(res);
    if (typeof res.new_balance === "number") setBalance(res.new_balance);
    setBuff(res.buff ?? null);
    if (res.result) {
      const r = res.result;
      const sign = r.net > 0 ? "+" : "";
      setMsg(`${r.outcome.toUpperCase()} · net ${sign}${r.net.toLocaleString()}`);
      celebrate(r.net > 0 ? true : r.net < 0 ? false : null);
      if (res.audit_id) setReceipt(res.audit_id);
    }
  }

  async function deal() {
    const betN = parseInt(bet, 10);
    if (!Number.isFinite(betN) || betN <= 0) { setMsg("❌ Enter a valid bet."); return; }
    if (balance !== null && betN > balance) { setMsg("❌ Insufficient balance — you only have " + balance.toLocaleString() + "."); return; }
    setBusy(true);
    setMsg("");
    setReceipt("");
    setBuff(null);
    try {
      const res = (await bjDeal(betN)) as unknown as BJState;
      if (!res.success) setMsg(`❌ ${res.reason ?? "failed"}`);
      else if (res.resolved) applyResolved(res);
      else {
        setGame(res);
        setMsg(actionHint(res));
      }
    } catch (e) {
      setMsg(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function action(a: string) {
    setBusy(true);
    try {
      const res = (await bjAction(a)) as unknown as BJState;
      if (!res.success) {
        // 402 (insufficient funds) returns JSON with a clear reason; 400
        // (unavailable action) returns "HTTP 400" via the tolerant client.
        const reason = res.reason && !/^HTTP \d+$/.test(res.reason)
          ? res.reason
          : a === "split"
            ? "Split is not available right now."
            : a === "insure"
              ? "Insurance is not available right now."
              : "That move isn't available.";
        setMsg(`❌ ${reason}`);
        return;
      }
      if (res.resolved) applyResolved(res);
      else {
        setGame(res);
        setMsg(actionHint(res));
      }
    } catch (e) {
      setMsg(String(e));
    } finally {
      setBusy(false);
    }
  }

  function actionHint(res: BJState): string {
    if (res.split) {
      const which = (res.active_hand ?? 0) + 1;
      return `Playing hand ${which}/2 — Hit or Stand.`;
    }
    return "Hit, Stand, or Double.";
  }

  const inHand = game && !game.resolved;
  const betN = parseInt(bet, 10) || 0;
  // Doubling / splitting each stake an extra `bet`; insurance stakes bet/2.
  const canAffordDouble = balance !== null ? balance >= betN : true;
  const canAffordSplit = balance !== null ? balance >= betN : true;
  const insuranceCost = Math.floor(betN / 2);
  const canAffordInsure = balance !== null ? balance >= insuranceCost : true;

  const { requestBack, dialog } = useBackGuard({
    inProgress: !!inHand, onBack, game: "blackjack", committed: betN || undefined,
  });

  // Hands to render: prefer the new `hands` list; fall back to the legacy
  // single-hand fields so older backends keep working.
  const handsToRender: BJHand[] = game
    ? game.hands && game.hands.length
      ? game.hands
      : [{ cards: game.player, score: game.player_score, bet: betN }]
    : [];
  const isSplit = !!game?.split && handsToRender.length > 1;
  const activeIdx = game?.active_hand ?? 0;
  const resultHands = game?.result?.hands ?? [];
  const insurance = game?.result?.insurance;

  return (
    <div className="xth">
      {dialog}
      <header className="topbar">
        <button onClick={requestBack}>← Back</button>
        <h1>🃏 Blackjack</h1>
      </header>

      <div className="card-table">
        <div className="card-table__felt">
          <div className="card-table__dealer-arc"><span>DEALER</span></div>
          {game && (
            <>
              <div className="card-table__row">
                <span className="lbl">
                  Dealer {game.dealer_score !== null ? `(${game.dealer_score})` : ""}
                  {game.insured && <span className="bj-insure-chip" title="Insured">🛡</span>}
                </span>
                <div className="row-cards">{game.dealer.map((c, i) => <PlayingCard key={`${c.rank}${c.suit}-${i}`} card={c} />)}</div>
              </div>

              {isSplit ? (
                <div className="bj-hands">
                  {handsToRender.map((h, hi) => {
                    const isActive = !game.resolved && hi === activeIdx;
                    const hr = resultHands[hi];
                    return (
                      <div key={`hand-${hi}`} className={`bj-hand${isActive ? " bj-hand--active" : ""}`}>
                        <span className="bj-hand__tag">
                          HAND {hi + 1}/{handsToRender.length}
                          {isActive && <span className="bj-hand__turn"> • YOUR TURN</span>}
                        </span>
                        <div className="row-cards">
                          {h.cards.map((c, i) => <PlayingCard key={`${c.rank}${c.suit}-${i}`} card={c} />)}
                        </div>
                        <span className="bj-hand__score">
                          {h.score}{hr && <span className={`bj-hand__outcome bj-${hr.outcome}`}> · {outcomeWord(hr.outcome)}</span>}
                        </span>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="card-table__row">
                  <span className="lbl">You ({handsToRender[0]?.score ?? game.player_score})</span>
                  <div className="row-cards">
                    {(handsToRender[0]?.cards ?? game.player).map((c, i) => <PlayingCard key={`${c.rank}${c.suit}-${i}`} card={c} />)}
                  </div>
                </div>
              )}
            </>
          )}
          {inHand && (
            <div className="card-table__bet-circle">
              <ChipStack amount={betN} />
              <span className="bet-amount">{betN.toLocaleString()}</span>
              <span className="bet-label">BET</span>
            </div>
          )}
          <p className="card-table__result">{msg}</p>
          {game?.resolved && insurance?.taken && (
            <p className="bj-insurance-line">
              🛡 Insurance {insurance.outcome === "win"
                ? `paid 2:1 (+${(insurance.payout - (insurance.bet ?? 0)).toLocaleString()})`
                : `lost (-${(insurance.bet ?? 0).toLocaleString()})`}
            </p>
          )}
        </div>
      </div>

      <BuffBanner buff={buff} />
      {receipt && <p className="muted receipt">🧾 Transaction ID {receipt}</p>}

      {inHand ? (
        <div className="cf-actions">
          <button disabled={busy} onClick={() => action("hit")}>Hit</button>
          <button disabled={busy} onClick={() => action("stand")}>Stand</button>
          {game!.can_double && (
            <button
              disabled={busy || !canAffordDouble}
              title={!canAffordDouble ? "Not enough Bucks to double" : undefined}
              onClick={() => action("double")}
            >
              Double
            </button>
          )}
          {game!.can_split && (
            <button
              disabled={busy || !canAffordSplit}
              title={!canAffordSplit ? "Not enough Bucks to split" : undefined}
              onClick={() => action("split")}
            >
              Split ✂
            </button>
          )}
          {game!.can_insure && (
            <button
              disabled={busy || !canAffordInsure}
              title={!canAffordInsure ? "Not enough Bucks for insurance" : undefined}
              onClick={() => action("insure")}
            >
              Insurance 🛡 ({insuranceCost.toLocaleString()})
            </button>
          )}
        </div>
      ) : (
        <div className="cf-controls">
          <input type="number" value={bet} onChange={(e) => setBet(e.target.value)} style={{ width: 160, textAlign: "center" }} />
          <button disabled={busy} onClick={deal}>{game ? "New hand" : "Deal"}</button>
        </div>
      )}
    </div>
  );
}
