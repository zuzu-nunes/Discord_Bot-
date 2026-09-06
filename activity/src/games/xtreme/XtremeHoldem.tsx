import { useRef, useState } from "react";
import type { Session } from "../../discord";
import { xthAction, xthDeal } from "../../api";
import { celebrate } from "../../effects";
import { XtremeTableView } from "./XtremeTableView";
import { useBackGuard } from "../../components/useBackGuard";
import { SideBetInputs, SideBetResults, type SideBetValues, type XthSide } from "./SideBets";
import { BonusWheel, type WheelKind } from "./BonusWheel";
import { BuffBanner, type BuffInfo } from "../../components/BuffBanner";
import { TipBox, tipTitle } from "./TipBox";
import { ChipStack } from "../../components/ChipStack";
import "../../components/cardtable.css";

type Mode = "choose" | "solo" | "table";

/** Xtreme Hold'em hub: pick solo-vs-house or the shared multiplayer table. */
export function XtremeHoldem({ session, onBack }: { session: Session; onBack: () => void }) {
  const [mode, setMode] = useState<Mode>("choose");
  if (mode === "solo") return <XtremeSolo session={session} onBack={() => setMode("choose")} />;
  if (mode === "table") return <XtremeTableView session={session} onBack={() => setMode("choose")} />;
  return (
    <div className="center">
      <h1>♠️ Xtreme Hold'em</h1>
      <p className="muted">Play heads-up against the house, or join a shared table with others.</p>
      <div className="cf-actions">
        <button onClick={() => setMode("solo")}>Solo (vs house)</button>
        <button onClick={() => setMode("table")}>Multiplayer table</button>
      </div>
      <button onClick={onBack}>← Back</button>
    </div>
  );
}

interface XCardT {
  rank: string;
  suit: string;
}
interface GameState {
  success?: boolean;
  reason?: string;
  phase: string;
  resolved: boolean;
  ante: number;
  trips: number;
  hcb: number;
  spades: number;
  spin: number;
  player: XCardT[];
  dealer: XCardT[];
  community: XCardT[];
  play_bet_for_phase: number;
  new_balance?: number;
  audit_id?: string;
  buff?: BuffInfo | null;
  tip?: string | null;
  /** Decision the tip belongs to. Solo hands resolve the moment you commit, so
   *  there is nothing to freeze here — the label just names the multiplier. */
  tip_stage?: string | null;
  recap?: string | null;
  strategy?: string | null;
  result?: {
    outcome: string;
    net: number;
    player_rank: string;
    dealer_rank: string;
    dealer_qualifies: boolean;
    side?: XthSide;
    buff?: BuffInfo | null;
  };
}

interface QueuedWheel {
  kind: WheelKind;
  label: string;
  payout?: number;
}

function XCard({ card }: { card: XCardT }) {
  if (!card || card.rank === "?") return <span className="pcard back">🂠</span>;
  const red = card.suit === "♥" || card.suit === "♦";
  return <span className={`pcard ${red ? "red" : ""}`}>{card.rank}{card.suit}</span>;
}

// session is in the prop type for call-site symmetry; solo mode no longer
// reads it (balance display moved to the global WalletPill).
function XtremeSolo({ onBack }: { session: Session; onBack: () => void }) {
  const [ante, setAnte] = useState("100");
  const [side, setSide] = useState<SideBetValues>({ trips: "0", hcb: "0", spades: "0", spin: "0" });
  const [game, setGame] = useState<GameState | null>(null);
  const [msg, setMsg] = useState("Set your ante and deal.");
  const [receipt, setReceipt] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [wheelQueue, setWheelQueue] = useState<QueuedWheel[]>([]);
  const [tips, setTips] = useState(() => localStorage.getItem("xth-tips") === "1");
  const finalResRef = useRef<GameState | null>(null);

  function toggleTips(on: boolean) {
    setTips(on);
    localStorage.setItem("xth-tips", on ? "1" : "0");
  }

  async function deal() {
    setBusy(true);
    setMsg("");
    setReceipt("");
    try {
      const res = (await xthDeal(parseInt(ante, 10), {
        trips: parseInt(side.trips, 10) || 0,
        hcb: parseInt(side.hcb, 10) || 0,
        spades: parseInt(side.spades, 10) || 0,
        spin: parseInt(side.spin, 10) || 0,
      }, tips)) as unknown as GameState;
      if (!res.success) setMsg(`❌ ${res.reason ?? "failed"}`);
      else {
        setGame(res);
        setMsg("Preflop — Play 4× or Check.");
      }
    } catch (e) {
      setMsg(String(e));
    } finally {
      setBusy(false);
    }
  }

  function reveal(res: GameState) {
    const r = res.result!;
    const sign = r.net > 0 ? "+" : "";
    setMsg(`${r.outcome.toUpperCase()} — ${r.player_rank.replace(/_/g, " ")} vs ${r.dealer_rank.replace(/_/g, " ")} · net ${sign}${r.net.toLocaleString()}`);
    celebrate(r.net > 0 ? true : r.net < 0 ? false : null);
    if (res.audit_id) setReceipt(res.audit_id);
  }

  function advanceWheel() {
    setWheelQueue((q) => {
      const rest = q.slice(1);
      if (rest.length === 0 && finalResRef.current) {
        reveal(finalResRef.current);
        finalResRef.current = null;
      }
      return rest;
    });
  }

  async function action(decision: string) {
    setBusy(true);
    try {
      const res = (await xthAction(decision)) as unknown as GameState;
      if (!res.success) {
        setMsg(`❌ ${res.reason ?? "failed"}`);
        return;
      }
      setGame(res);
      if (res.resolved && res.result) {
        const r = res.result;
        // Queue the spinner theatre before revealing the totals — the same
        // wheel animations the prefix-command game plays in its embed.
        const queue: QueuedWheel[] = [];
        if (r.side?.spin?.triggered && r.side.spin.label) {
          queue.push({ kind: "spin", label: r.side.spin.label, payout: r.side.spin.result });
        }
        if (r.side?.wheel?.triggered && r.side.wheel.label) {
          queue.push({ kind: "wheel", label: r.side.wheel.label, payout: r.side.wheel.bonus });
        }
        if (queue.length) {
          finalResRef.current = res;
          setWheelQueue(queue);
          setMsg("🎡 Bonus round!");
        } else {
          reveal(res);
        }
      } else {
        setMsg(res.phase === "flop" ? "Flop — Play 2× or Check." : "River — Play 1× or Fold.");
      }
    } catch (e) {
      setMsg(String(e));
    } finally {
      setBusy(false);
    }
  }

  const inHand = game && !game.resolved;
  const animating = wheelQueue.length > 0;
  const { requestBack, dialog } = useBackGuard({
    inProgress: !!inHand, onBack, game: "xtreme",
    committed: game ? game.ante * 2 + game.trips + game.hcb + game.spades + game.spin : undefined,
  });

  return (
    <div className="xth">
      {dialog}
      <header className="topbar">
        <button onClick={requestBack}>← Back</button>
        <h1>♠️ Xtreme Hold'em</h1>
      </header>

      <div className="card-table">
        <div className="card-table__felt">
          <div className="card-table__dealer-arc"><span>DEALER</span></div>
          {game && (
            <>
              <div className="card-table__row">
                <span className="lbl">Dealer{game.result?.dealer_qualifies === false ? " (didn't qualify)" : ""}</span>
                <div className="row-cards">{game.dealer.map((c, i) => <XCard key={`${c.rank}${c.suit}-${i}`} card={c} />)}</div>
              </div>
              <div className="card-table__row">
                <span className="lbl">Community</span>
                <div className="row-cards">{game.community.map((c, i) => <XCard key={`${c.rank}${c.suit}-${i}`} card={c} />)}</div>
              </div>
              <div className="card-table__row">
                <span className="lbl">You</span>
                <div className="row-cards">{game.player.map((c, i) => <XCard key={`${c.rank}${c.suit}-${i}`} card={c} />)}</div>
              </div>
            </>
          )}
          {inHand && (
            <div className="card-table__bet-circle">
              <ChipStack amount={game!.ante} />
              <span className="bet-amount">{game!.ante.toLocaleString()}</span>
              <span className="bet-label">ANTE</span>
            </div>
          )}
          <p className="card-table__result">{msg}</p>
        </div>
      </div>
      {inHand && tips && <TipBox kind="tip" title={tipTitle(game?.tip_stage ?? game?.phase)} text={game?.tip} />}
      {game?.resolved && !animating && <BuffBanner buff={game.buff ?? game.result?.buff} />}
      {game?.resolved && !animating && <SideBetResults side={game.result?.side} />}
      {game?.resolved && !animating && <TipBox kind="recap" title="💡 What Happened" text={game.recap} />}
      {game?.resolved && !animating && tips && <TipBox kind="strategy" title="🎯 Strategy Tips" text={game.strategy} />}
      {receipt && !animating && <p className="muted receipt">🧾 Transaction ID {receipt}</p>}

      {animating && (
        <BonusWheel
          key={`${wheelQueue[0].kind}-${wheelQueue.length}`}
          kind={wheelQueue[0].kind}
          label={wheelQueue[0].label}
          payout={wheelQueue[0].payout}
          title={wheelQueue[0].kind === "spin" ? "🎡 Bonus Spin Xtreme" : "🎡 Bonus Wheel"}
          onDone={advanceWheel}
        />
      )}

      {!inHand && !animating && (
        <div className="cf-controls">
          <div className="cf-actions">
            <label className="muted">Ante <input type="number" value={ante} onChange={(e) => setAnte(e.target.value)} style={{ width: 90 }} /></label>
          </div>
          <SideBetInputs values={side} onChange={setSide} disabled={busy} />
          <label className="xth-tips-toggle muted">
            <input type="checkbox" checked={tips} onChange={(e) => toggleTips(e.target.checked)} />
            💡 Strategy tips
          </label>
          <button disabled={busy} onClick={deal}>{game ? "New hand" : "Deal"}</button>
        </div>
      )}

      {inHand && (
        <div className="cf-actions">
          {game!.phase === "preflop" && (
            <>
              <button disabled={busy} onClick={() => action("play4")}>Play 4×</button>
              <button disabled={busy} onClick={() => action("check")}>Check</button>
            </>
          )}
          {game!.phase === "flop" && (
            <>
              <button disabled={busy} onClick={() => action("play2")}>Play 2×</button>
              <button disabled={busy} onClick={() => action("check")}>Check</button>
            </>
          )}
          {game!.phase === "river" && (
            <>
              <button disabled={busy} onClick={() => action("play1")}>Play 1×</button>
              <button disabled={busy} onClick={() => action("fold")}>Fold</button>
            </>
          )}
        </div>
      )}
    </div>
  );
}
