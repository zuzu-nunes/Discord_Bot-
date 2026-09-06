import { useEffect, useRef, useState } from "react";
import type { Session } from "../../discord";
import { celebrate } from "../../effects";
import { PlayingCard, type CardT } from "../../components/PlayingCard";
import { ChipStack } from "../../components/ChipStack";
import { BuffBanner, type BuffInfo } from "../../components/BuffBanner";
import { useWalletSync } from "../../walletSync";
import { useReconnect } from "../../components/useReconnect";
import { ReconnectOverlay } from "../../components/ReconnectOverlay";
import { InviteButton } from "../../components/InviteButton";
import "../../components/cardtable.css";
import "./rummy.css";

interface OpponentInfo {
  pid: string;
  name: string;
  hand_count: number;
}

interface MeldT extends Array<CardT> {}

interface SettleInfo {
  net: number;
  outcome: string;
  buff?: BuffInfo | null;
  audit_id?: string;
}

interface ResultT {
  winner_uid: number | null;
  points: number;
  gin: boolean;
  undercut: boolean;
  forfeit?: boolean;
}

interface GRState {
  phase: "waiting" | "first_upcard" | "draw" | "discard" | "gameover";
  you: string;
  turn: string | null;
  dealer: string | null;
  discard_top: CardT | null;
  stock_count: number;
  opponent: OpponentInfo | null;
  your_hand?: CardT[];
  your_melds?: MeldT[];
  your_deadwood?: CardT[];
  your_deadwood_value?: number;
  can_knock?: boolean;
  // gameover extras
  hands?: Record<string, CardT[]>;
  scores?: Record<string, unknown>;
  result?: ResultT | null;
  result_detail?: Record<string, unknown> | null;
  // cog extras
  stake: number;
  pot: number;
  vs_ai: boolean;
  names: Record<string, string>;
  settle?: SettleInfo | null;
}

const cardKey = (c: CardT) => `${c.rank}${c.suit}`;

/** Build a map cardKey -> meld-accent class for cards that belong to a meld. */
function meldClassMap(melds: MeldT[] | undefined): Map<string, string> {
  const map = new Map<string, string>();
  if (!melds) return map;
  melds.forEach((meld, i) => {
    const cls = `rummy-meld-${i % 3}`;
    meld.forEach((c) => map.set(cardKey(c), cls));
  });
  return map;
}

export function Rummy({ session, onBack }: { session: Session; onBack: () => void }) {
  const [stake, setStake] = useState("100");
  const [joined, setJoined] = useState(false);
  const [state, setState] = useState<GRState | null>(null);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<number | null>(null);
  const [aiFlash, setAiFlash] = useState(false);

  const wsRef = useRef<WebSocket | null>(null);
  const syncWallet = useWalletSync();
  const settledRef = useRef(false);
  // Remember the chosen mode so an auto-reconnect rejoins the same table type.
  const vsAiRef = useRef(false);

  const rc = useReconnect(() => connect(vsAiRef.current), () => setJoined(false));

  function send(obj: unknown) {
    wsRef.current?.send(JSON.stringify(obj));
  }

  function connect(vsAi: boolean) {
    if (wsRef.current) return; // one socket per instance — block double-join
    vsAiRef.current = vsAi;
    const s = parseInt(stake, 10);
    if (!Number.isFinite(s) || s <= 0) {
      setError("Enter a positive stake.");
      return;
    }
    setError("");
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/rummy`);
    wsRef.current = ws;
    ws.onopen = () => {
      const join: Record<string, unknown> = {
        type: "join",
        stake: s,
        vs_ai: vsAi,
        name: session.username,
      };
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
      const st = data as GRState;
      const settle = st.settle ?? null;
      syncWallet(
        st.phase !== "gameover" && !settle ? -(st.stake ?? 0) : null,
        settle?.audit_id ?? (st.phase === "gameover" ? "over" : null),
      );
      setSelected(null);
      setState(st);
      // Brief "AI thinking" flash when it's the opponent's (house) turn.
      if (st.vs_ai && st.phase !== "gameover" && st.turn && st.turn !== st.you) {
        setAiFlash(true);
        setTimeout(() => setAiFlash(false), 600);
      }
      // Celebrate my own settled result once.
      if (st.phase === "gameover" && st.settle && !settledRef.current) {
        settledRef.current = true;
        const net = st.settle.net;
        celebrate(net > 0 ? true : net < 0 ? false : null);
      }
    };
    ws.onclose = () => {
      wsRef.current = null;
      if (!rc.onClose()) setJoined(false);
    };
    ws.onerror = () => setError("Connection error");
  }

  useEffect(() => {
    return () => {
      rc.markLeaving();
      try {
        wsRef.current?.send(JSON.stringify({ type: "leave" }));
        wsRef.current?.close();
      } catch {
        /* ignore */
      }
    };
  }, []);

  // ── Mode / join screen ────────────────────────────────────────────────
  if (!joined || !state) {
    return (
      <div className="rummy center">
        <h1>🃏 Gin Rummy</h1>
        <p className="muted rummy-blurb">
          Form melds — sets of the same rank or runs of the same suit. Knock when
          your unmatched <b>deadwood ≤ 10</b>, or go for <b>gin</b> (zero deadwood,
          <b> +25</b>). Knock too loose and your opponent can <b>undercut</b> you for
          <b> +25</b>. The winner takes the pot; gin vs the House pays a half-stake
          bonus.
        </p>
        <div className="cf-actions">
          <label className="muted">
            Stake{" "}
            <input
              type="number"
              value={stake}
              onChange={(e) => setStake(e.target.value)}
              style={{ width: 100 }}
            />
          </label>
        </div>
        <div className="cf-actions">
          <button onClick={() => connect(true)}>Solo vs the House 🤖</button>
          <button onClick={() => connect(false)}>Head-to-head</button>
        </div>
        <div className="cf-actions">
          <button onClick={onBack}>← Back</button>
        </div>
        {error && <p className="muted">⚠️ {error}</p>}
      </div>
    );
  }

  const st = state; // non-null in this scope; stable ref for nested closures
  const isMyTurn = state.turn === state.you;
  const meldMap = meldClassMap(state.your_melds);
  const oppName =
    state.opponent ? state.names[state.opponent.pid] ?? state.opponent.name : "Opponent";
  const gameover = state.phase === "gameover";
  const dead = state.your_deadwood_value ?? 0;

  // Waiting for a second player at a head-to-head table.
  const waitingForOpponent = state.phase === "waiting" || !state.opponent;

  // ── Turn indicator text ──────────────────────────────────────────────
  let turnLine = "";
  if (gameover) {
    turnLine = "";
  } else if (waitingForOpponent) {
    turnLine = "Waiting for an opponent to join…";
  } else if (isMyTurn) {
    turnLine = "Your turn";
  } else {
    turnLine = state.vs_ai ? "The House is thinking…" : `Waiting for ${oppName}…`;
  }

  // ── Result banner ────────────────────────────────────────────────────
  function resultBanner() {
    const r = st.result;
    const youWon = !!st.settle && st.settle.net > 0;
    const push = !!st.settle && st.settle.net === 0;
    let cls = "rummy-banner";
    let head: string;
    if (push || (r && r.winner_uid === null && !r.forfeit)) {
      cls += " draw";
      head = "DRAW";
    } else if (youWon) {
      cls += " win";
      head = "YOU WIN";
    } else {
      cls += " loss";
      head = "YOU LOSE";
    }
    const tag = r?.gin ? "GIN!" : r?.undercut ? "UNDERCUT!" : null;
    return (
      <div className={cls}>
        <span className="rummy-banner-head">{head}</span>
        {tag && <span className="rummy-banner-tag">{tag}</span>}
        {r && r.points > 0 && <span className="rummy-banner-pts">{r.points} pts</span>}
      </div>
    );
  }

  // Opponent's revealed hand at gameover.
  const oppRevealed: CardT[] =
    gameover && state.hands && state.opponent ? state.hands[state.opponent.pid] ?? [] : [];

  return (
    <div className="rummy">
      {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
      <header className="topbar">
        <button onClick={onBack}>← Leave</button>
        <h1>🃏 Gin Rummy</h1>
        <span className="balance">{state.vs_ai ? "vs House" : "PvP"}</span>
      </header>

      <div className="card-table">
        <div className="card-table__felt">
          <div className="card-table__label">GIN RUMMY</div>

          {/* Pot */}
          <div className="rummy-pot">
            <ChipStack amount={state.pot} />
            <span className="rummy-pot-amt">Pot {state.pot.toLocaleString()}</span>
          </div>

          {/* Opponent row */}
          <div className="card-table__row">
            <span className="lbl">
              {oppName}
              {state.turn && state.opponent && state.turn === state.opponent.pid && !gameover
                ? " — to act"
                : ""}
            </span>
            <div className="row-cards">
              {gameover ? (
                oppRevealed.length ? (
                  oppRevealed.map((c, i) => <PlayingCard key={`opp-${cardKey(c)}-${i}`} card={c} />)
                ) : (
                  <span className="muted">—</span>
                )
              ) : state.opponent && state.opponent.hand_count > 0 ? (
                Array.from({ length: state.opponent.hand_count }, (_, i) => (
                  <PlayingCard key={`back-${i}`} card={{ rank: "?", suit: "?" }} />
                ))
              ) : (
                <span className="muted">—</span>
              )}
            </div>
          </div>

          {/* Center: stock + discard */}
          <div className="card-table__row rummy-piles">
            <div className="rummy-pile">
              <span className="lbl">Stock</span>
              <PlayingCard card={{ rank: "?", suit: "?" }} />
              <span className="muted">{state.stock_count} left</span>
            </div>
            <div className="rummy-pile">
              <span className="lbl">Discard</span>
              {state.discard_top ? (
                <PlayingCard card={state.discard_top} />
              ) : (
                <span className="muted">—</span>
              )}
            </div>
          </div>

          {/* Your hand */}
          <div className="card-table__row">
            <span className="lbl">
              Your hand{" "}
              <span className={`rummy-deadwood ${dead === 0 ? "gin" : dead <= 10 ? "ok" : ""}`}>
                Deadwood: {dead}
              </span>
            </span>
            <div className="row-cards rummy-hand">
              {(state.your_hand ?? []).map((c, i) => {
                const meldCls = meldMap.get(cardKey(c)) ?? "";
                const selectable = state.phase === "discard" && isMyTurn;
                const isSel = selected === i;
                return (
                  <button
                    key={`hand-${cardKey(c)}-${i}`}
                    type="button"
                    className={`rummy-card ${meldCls} ${isSel ? "selected" : ""} ${
                      selectable ? "selectable" : ""
                    }`}
                    disabled={!selectable}
                    onClick={() => selectable && setSelected(isSel ? null : i)}
                  >
                    <PlayingCard card={c} />
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      </div>

      {/* Turn indicator */}
      {turnLine && (
        <p className={`rummy-turn ${aiFlash ? "flash" : ""}`}>
          {!gameover && state.vs_ai && !isMyTurn ? "🤖 " : ""}
          {turnLine}
        </p>
      )}

      {/* Lobby: waiting for a head-to-head opponent to join. */}
      {waitingForOpponent && !gameover && !state.vs_ai && (
        <div className="cf-actions">
          <InviteButton session={session} />
        </div>
      )}

      {/* ── Phase controls ─────────────────────────────────────────── */}
      {!gameover && !waitingForOpponent && (
        <div className="cf-actions rummy-controls">
          {state.phase === "first_upcard" && isMyTurn && (
            <>
              <button onClick={() => send({ type: "take_upcard" })}>
                Take upcard {state.discard_top ? `${state.discard_top.rank}${state.discard_top.suit}` : ""}
              </button>
              <button onClick={() => send({ type: "pass_upcard" })}>Pass</button>
            </>
          )}

          {state.phase === "draw" && isMyTurn && (
            <>
              <button onClick={() => send({ type: "draw", source: "stock" })}>
                Draw stock ({state.stock_count} left)
              </button>
              <button
                disabled={!state.discard_top}
                onClick={() => state.discard_top && send({ type: "draw", source: "discard" })}
              >
                Take discard{" "}
                {state.discard_top ? `${state.discard_top.rank}${state.discard_top.suit}` : ""}
              </button>
            </>
          )}

          {state.phase === "discard" && isMyTurn && (
            <>
              <button
                disabled={selected === null}
                onClick={() => selected !== null && send({ type: "discard", index: selected, knock: false })}
              >
                Discard
              </button>
              <button
                className="rummy-knock"
                disabled={selected === null || !state.can_knock}
                onClick={() => selected !== null && send({ type: "discard", index: selected, knock: true })}
              >
                Knock 🔔
              </button>
            </>
          )}
        </div>
      )}

      {state.phase === "discard" && isMyTurn && (
        <p className="muted rummy-hint">
          {selected === null
            ? "Select a card to discard."
            : state.can_knock
            ? "Discard it, or knock to end the hand."
            : "Discard it (deadwood too high to knock)."}
        </p>
      )}

      {/* ── Gameover ───────────────────────────────────────────────── */}
      {gameover && (
        <div className="rummy-over">
          {resultBanner()}
          {state.settle && (
            <p className="rummy-settle">
              {state.settle.net >= 0 ? "+" : ""}
              {state.settle.net.toLocaleString()} Bucks
              {state.settle.audit_id ? ` · 🧾 ${state.settle.audit_id}` : ""}
            </p>
          )}
          {state.settle?.buff && <BuffBanner buff={state.settle.buff} />}
          <div className="cf-actions">
            <button onClick={onBack}>← Back</button>
          </div>
        </div>
      )}

      {error && <p className="muted">⚠️ {error}</p>}
    </div>
  );
}
