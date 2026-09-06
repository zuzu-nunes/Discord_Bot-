import { useEffect, useRef, useState } from "react";
import type { Session } from "../../discord";
import { celebrate } from "../../effects";
import { PlayingCard, type CardT } from "../../components/PlayingCard";
import { SideBetInputs, SideBetResults, type SideBetValues, type XthSide } from "./SideBets";
import { BonusWheel, type WheelKind } from "./BonusWheel";
import { BuffBanner, type BuffInfo } from "../../components/BuffBanner";
import { TipBox, tipTitle } from "./TipBox";
import { useWalletSync } from "../../walletSync";
import { useReconnect } from "../../components/useReconnect";
import { ReconnectOverlay } from "../../components/ReconnectOverlay";
import { InviteButton } from "../../components/InviteButton";
import "../../components/cardtable.css";

interface SeatRow {
  pid: string; name: string; ante: number; trips: number; hcb: number; spades: number; spin: number;
  in_hand: boolean; folded: boolean; locked: boolean; decided: boolean; play_bet: number;
  hole?: CardT[];
  result?: { outcome: string; net: number; player_rank: string; audit_id?: string; side?: XthSide; buff?: BuffInfo | null };
}

interface QueuedWheel {
  kind: WheelKind;
  label: string;
  payout?: number;
}
interface TState {
  stage: string; hand_no: number; community: CardT[]; dealer: CardT[];
  players: SeatRow[]; you: string; your_hole: CardT[];
  your_decision: null | { stage: string; play_bet: number; can_check: boolean; can_fold: boolean };
  can_start: boolean;
  /** Seats still owed a bonus-wheel animation, and the worst-case wait. Null
   * once everyone's wheels have landed. */
  wheel_wait?: { names: string[]; ms: number } | null;
  your_tip?: string | null;
  /** Which decision the tip belongs to, and whether the server has frozen it
   *  because this seat already committed at that stage. */
  your_tip_stage?: string | null;
  your_tip_locked?: boolean;
  your_recap?: string | null;
  your_strategy?: string | null;
}

export function XtremeTableView({ session, onBack }: { session: Session; onBack: () => void }) {
  const [ante, setAnte] = useState("100");
  const [side, setSide] = useState<SideBetValues>({ trips: "0", hcb: "0", spades: "0", spin: "0" });
  const [joined, setJoined] = useState(false);
  const [state, setState] = useState<TState | null>(null);
  const [error, setError] = useState("");
  const [wheelQueue, setWheelQueue] = useState<QueuedWheel[]>([]);
  // Nobody deals the next hand out from under a player who is still watching a
  // bonus wheel land. The server holds the table (and refuses a deal outright);
  // this is the local mirror that greys the button. It's a DEADLINE, not a flag,
  // so the button frees itself if a holder's client dies without reporting in.
  const [wheelHold, setWheelHold] = useState<{ names: string[]; until: number } | null>(null);
  const [tips, setTips] = useState(() => localStorage.getItem("xth-tips") === "1");
  // Snapshot of the last resolved hand, kept visible (left rail) into the next
  // hand so fast tables still let players see how the previous round went.
  const [lastHand, setLastHand] = useState<{ handNo: number; rows: { name: string; outcome: string; net: number; you: boolean }[] } | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const lastSettledRef = useRef<number>(-1);
  const syncWallet = useWalletSync();
  const pendingNetRef = useRef<number | null>(null);

  const rc = useReconnect(() => connect(), () => setJoined(false));

  function send(obj: unknown) {
    wsRef.current?.send(JSON.stringify(obj));
  }

  // Side-bet values as integers, for join/setbet messages.
  function sideNums() {
    return {
      trips: parseInt(side.trips, 10) || 0,
      hcb: parseInt(side.hcb, 10) || 0,
      spades: parseInt(side.spades, 10) || 0,
      spin: parseInt(side.spin, 10) || 0,
    };
  }

  function pushBet(nextAnte: string, nextSide: SideBetValues) {
    send({
      type: "setbet", ante: parseInt(nextAnte, 10) || 0,
      trips: parseInt(nextSide.trips, 10) || 0, hcb: parseInt(nextSide.hcb, 10) || 0,
      spades: parseInt(nextSide.spades, 10) || 0, spin: parseInt(nextSide.spin, 10) || 0,
    });
  }

  function connect() {
    if (wsRef.current) return; // one socket per instance — block double/triple-join
    const a = parseInt(ante, 10);
    if (!Number.isFinite(a) || a <= 0) {
      setError("Enter a positive ante.");
      return;
    }
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/xtreme`);
    wsRef.current = ws;
    ws.onopen = () => {
      const join: Record<string, unknown> = { type: "join", ante: a, ...sideNums(), name: session.username, tips };
      if (session.mock) join.user_id = session.userId;
      else join.token = session.accessToken;
      ws.send(JSON.stringify(join));
      setJoined(true);
    };
    ws.onmessage = (ev) => {
      const data = JSON.parse(ev.data);
      rc.onMessage(data);
      if (data.type === "error") {
        setError(data.error);
        return;
      }
      setState(data);
      const wait = (data as TState).wheel_wait;
      setWheelHold(wait && wait.names.length ? { names: wait.names, until: Date.now() + wait.ms } : null);
      // Wallet pill: each hand settles to the wallet at showdown — refresh the
      // balance once per resolved hand.
      syncWallet(null, data.stage === "showdown" ? `xh-${data.hand_no}` : null);
      // Celebrate my own result once per showdown — after spinning any of my
      // bonus wheels first (the same theatre the command game's embed plays).
      if (data.stage === "showdown" && data.hand_no !== lastSettledRef.current) {
        lastSettledRef.current = data.hand_no;
        // Capture the resolved hand for the persistent "Last hand" rail.
        setLastHand({
          handNo: data.hand_no,
          rows: (data.players as SeatRow[])
            .filter((p) => p.result)
            .map((p) => ({ name: p.name, outcome: p.result!.outcome, net: p.result!.net, you: p.pid === data.you })),
        });
        const me = (data.players as SeatRow[]).find((p) => p.pid === data.you);
        if (me?.result) {
          const s = me.result.side;
          const queue: QueuedWheel[] = [];
          if (s?.spin?.triggered && s.spin.label) queue.push({ kind: "spin", label: s.spin.label, payout: s.spin.result });
          if (s?.wheel?.triggered && s.wheel.label) queue.push({ kind: "wheel", label: s.wheel.label, payout: s.wheel.bonus });
          if (queue.length) {
            pendingNetRef.current = me.result.net;
            setWheelQueue(queue);
          } else {
            celebrate(me.result.net > 0 ? true : me.result.net < 0 ? false : null);
          }
        }
      }
    };
    ws.onclose = () => {
      wsRef.current = null;
      if (!rc.onClose()) setJoined(false);
    };
    ws.onerror = () => setError("Connection error");
  }

  // Expire the hold locally when its deadline passes. Normally every holder
  // reports in first and a fresh state frame clears this — the timer only
  // matters when one of them never does.
  useEffect(() => {
    if (!wheelHold) return;
    const ms = wheelHold.until - Date.now();
    if (ms <= 0) {
      setWheelHold(null);
      return;
    }
    const t = setTimeout(() => setWheelHold(null), ms);
    return () => clearTimeout(t);
  }, [wheelHold]);

  useEffect(() => {
    return () => {
      // Cash table: leaving cashes out, so this is an intentional leave —
      // don't let useReconnect treat the imminent close as a droppable reconnect.
      rc.markLeaving();
      try {
        wsRef.current?.send(JSON.stringify({ type: "leave" }));
        wsRef.current?.close();
      } catch {
        /* ignore */
      }
    };
  }, []);

  if (!joined || !state) {
    return (
      <div className="center">
        <h1>♠️ Xtreme Table</h1>
        <p className="muted">Join the shared table. Open more tabs to add players.</p>
        <div className="cf-actions">
          <label className="muted">Ante <input type="number" value={ante} onChange={(e) => setAnte(e.target.value)} style={{ width: 90 }} /></label>
        </div>
        <SideBetInputs values={side} onChange={setSide} />
        <label className="xth-tips-toggle muted">
          <input
            type="checkbox"
            checked={tips}
            onChange={(e) => { setTips(e.target.checked); localStorage.setItem("xth-tips", e.target.checked ? "1" : "0"); }}
          />
          💡 Strategy tips (just for you)
        </label>
        <div className="cf-actions">
          <button onClick={connect}>Sit at table</button>
          <button onClick={onBack}>← Back</button>
        </div>
        {error && <p className="muted">⚠️ {error}</p>}
      </div>
    );
  }

  const d = state.your_decision;
  const showdown = state.stage === "showdown";
  const me = state.players.find((p) => p.pid === state.you);

  function toggleTips(on: boolean) {
    setTips(on);
    localStorage.setItem("xth-tips", on ? "1" : "0");
    send({ type: "settips", on });
  }

  // Each BonusWheel is keyed by the remaining queue length, so the onDone it
  // captured always belongs to the render that mounted it — reading wheelQueue
  // straight from the closure is correct, and keeps the socket send out of a
  // state updater (which StrictMode would run twice).
  function advanceWheel() {
    const rest = wheelQueue.slice(1);
    setWheelQueue(rest);
    if (rest.length > 0) return;
    // Release the table's hold on us the moment our last wheel lands, so the
    // group isn't stuck waiting out the server's worst-case timer.
    send({ type: "wheeldone" });
    if (pendingNetRef.current !== null) {
      const net = pendingNetRef.current;
      pendingNetRef.current = null;
      celebrate(net > 0 ? true : net < 0 ? false : null);
    }
  }

  return (
    <div className="xth">
      {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
      <header className="topbar">
        <button onClick={onBack}>← Leave</button>
        <h1>♠️ Xtreme Table</h1>
        <span className="balance">{state.stage}</span>
      </header>

      <div className="xth-main">
        {/* Left rail: how the previous hand resolved (kept visible into the next). */}
        <aside className="xth-side">
          {lastHand && lastHand.rows.length > 0 && (
            <div className="xth-lasthand">
              <div className="xth-lasthand-title">Last hand #{lastHand.handNo}</div>
              <ul className="xth-lasthand-list">
                {lastHand.rows.map((r, i) => (
                  <li key={i} className={r.you ? "you" : ""}>
                    <span className="ln">{r.name}{r.you ? " (you)" : ""}</span>
                    <span className={r.net >= 0 ? "win" : "loss"}>{r.outcome.toUpperCase()} {r.net >= 0 ? "+" : ""}{r.net.toLocaleString()}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </aside>

        {/* Center: the felt + your controls. */}
        <div className="xth-center">
          <div className="card-table">
            <div className="card-table__felt">
              <div className="card-table__dealer-arc"><span>DEALER</span></div>
              <div className="card-table__row">
                <span className="lbl">Dealer</span>
                <div className="row-cards">{state.dealer.map((c, i) => <PlayingCard key={`${c.rank}${c.suit}-${i}`} card={c} />)}</div>
              </div>
              <div className="card-table__row">
                <span className="lbl">Community</span>
                <div className="row-cards">{state.community.length ? state.community.map((c, i) => <PlayingCard key={`${c.rank}${c.suit}-${i}`} card={c} />) : <span className="muted">—</span>}</div>
              </div>
              <div className="card-table__row">
                <span className="lbl">Your hand</span>
                <div className="row-cards">{state.your_hole.length ? state.your_hole.map((c, i) => <PlayingCard key={`${c.rank}${c.suit}-${i}`} card={c} />) : <span className="muted">—</span>}</div>
              </div>
            </div>
          </div>

          {wheelQueue.length > 0 && (
            <BonusWheel
              key={`${wheelQueue[0].kind}-${wheelQueue.length}`}
              kind={wheelQueue[0].kind}
              label={wheelQueue[0].label}
              payout={wheelQueue[0].payout}
              title={wheelQueue[0].kind === "spin" ? "🎡 Bonus Spin Xtreme" : "🎡 Bonus Wheel"}
              onDone={advanceWheel}
            />
          )}
          {showdown && wheelQueue.length === 0 && <BuffBanner buff={me?.result?.buff} />}
          {!showdown && tips && (
            <TipBox
              kind="tip"
              title={tipTitle(state.your_tip_stage, state.your_tip_locked)}
              text={state.your_tip}
            />
          )}
          {showdown && wheelQueue.length === 0 && <TipBox kind="recap" title="💡 What Happened" text={state.your_recap} />}
          {showdown && wheelQueue.length === 0 && tips && <TipBox kind="strategy" title="🎯 Strategy Tips" text={state.your_strategy} />}

          {d ? (
            <div className="cf-actions">
              <button onClick={() => send({ type: "decide", decision: "play" })}>Play {d.play_bet.toLocaleString()}</button>
              {d.can_check && <button onClick={() => send({ type: "decide", decision: "check" })}>Check</button>}
              {d.can_fold && <button onClick={() => send({ type: "decide", decision: "fold" })}>Fold</button>}
            </div>
          ) : (
            <p className="muted">{state.stage === "showdown" || state.stage === "waiting" ? "" : "Waiting for other players…"}</p>
          )}

          {state.can_start && (
            <div className="cf-actions">
              <div className="cf-actions">
                <label className="muted">Ante <input type="number" value={ante} onChange={(e) => { setAnte(e.target.value); pushBet(e.target.value, side); }} style={{ width: 80 }} /></label>
              </div>
              <SideBetInputs values={side} onChange={(next) => { setSide(next); pushBet(ante, next); }} />
              <label className="xth-tips-toggle muted">
                <input type="checkbox" checked={tips} onChange={(e) => toggleTips(e.target.checked)} />
                💡 Strategy tips
              </label>
              <button onClick={() => send({ type: "deal" })} disabled={!!wheelHold}>Deal hand</button>
              <InviteButton session={session} />
              {wheelHold && (
                <p className="muted xth-wheel-wait">
                  🎡 Bonus {wheelHold.names.length > 1 ? "wheels" : "wheel"} still spinning — {wheelHold.names.join(", ")}
                </p>
              )}
            </div>
          )}
        </div>

        {/* Right rail: live seats / player hands (drops below on narrow screens). */}
        <div className="xth-seats">
          <div className="seats">
            {state.players.map((p) => (
              <div key={p.pid} className={`seat ${p.folded ? "folded" : ""} ${!p.decided && p.in_hand && !p.locked && !p.folded ? "turn" : ""}`}>
                <div className="seat-name">{p.name}{p.pid === state.you ? " (you)" : ""}</div>
                <div className="muted">Ante {p.ante.toLocaleString()}{p.trips ? ` · Trips ${p.trips.toLocaleString()}` : ""}</div>
                {p.in_hand && p.pid !== state.you && p.hole && p.hole.length > 0 && (
                  <div className="seat-hole">
                    {p.hole.map((c, i) => <PlayingCard key={`${c.rank}${c.suit}-${i}`} card={c} />)}
                  </div>
                )}
                {p.folded && <div className="muted">Folded</div>}
                {p.locked && !showdown && <div className="muted">Played {p.play_bet.toLocaleString()}</div>}
                {!p.folded && !p.locked && p.in_hand && !showdown && <div className="muted">{p.decided ? "Waiting…" : "Deciding…"}</div>}
                {showdown && p.result && <div className={p.result.net >= 0 ? "seat-stack" : "muted"}>{p.result.outcome.toUpperCase()} {p.result.net >= 0 ? "+" : ""}{p.result.net.toLocaleString()}</div>}
                {showdown && p.result?.side && <SideBetResults side={p.result.side} />}
              </div>
            ))}
          </div>
        </div>
      </div>
      {error && <p className="muted">⚠️ {error}</p>}
    </div>
  );
}
