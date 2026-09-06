import { useEffect, useMemo, useRef, useState } from "react";
import type { Session } from "../../discord";
import { celebrate } from "../../effects";
import { ChipStack } from "../../components/ChipStack";
import { useWalletSync } from "../../walletSync";
import { useReconnect } from "../../components/useReconnect";
import { ReconnectOverlay } from "../../components/ReconnectOverlay";
import { InviteButton } from "../../components/InviteButton";
import "./liarsdice.css";

const PIPS = ["", "⚀", "⚁", "⚂", "⚃", "⚄", "⚅"];

function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    !!window.matchMedia &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

interface Bid {
  quantity: number;
  face: number;
  by: string;
}

interface RevealCount {
  dice: number[];
  matched: number;
}

interface LastReveal {
  bid: Bid;
  counts: Record<string, RevealCount>;
  actual_count: number;
  loser_pid: string;
  stood: boolean;
  eliminated: boolean;
}

interface SettleInfo {
  net: number;
  outcome: string;
  audit_id?: string;
}

interface LDState {
  phase: "lobby" | "waiting" | "bidding" | "reveal" | "gameover";
  you: string;
  round_no?: number;
  your_dice?: number[];
  players: { pid: string; name: string; uid?: number; dice_count?: number; alive?: boolean }[];
  current_bid?: Bid | null;
  turn?: string | null;
  total_dice?: number;
  last_reveal?: LastReveal | null;
  winner?: string | null;
  log?: string[];
  can_start?: boolean;
  stake: number;
  pot: number;
  settle?: SettleInfo | null;
  ones_wild?: boolean;
  turn_deadline?: number | null;
  host_pid?: string | null;
}

// ── Perudo legality (mirrors utils/liars_dice._validate_raise) ────────────

function isLegalRaise(
  cur: Bid | null | undefined,
  total: number,
  quantity: number,
  face: number,
  onesWild: boolean,
): boolean {
  if (face < 1 || face > 6) return false;
  if (quantity < 1) return false;
  if (total > 0 && quantity > total) return false;
  if (!cur) {
    return onesWild ? face !== 1 : true;
  }
  const cq = cur.quantity;
  const cf = cur.face;
  if (!onesWild) {
    if (quantity > cq) return true;
    if (quantity === cq && face > cf) return true;
    return false;
  }
  const curAces = cf === 1;
  const newAces = face === 1;
  if (newAces && !curAces) return quantity >= Math.ceil(cq / 2);
  if (curAces && !newAces) return quantity >= cq * 2 + 1;
  if (quantity > cq) return true;
  if (quantity === cq && face > cf) return true;
  return false;
}

function minQtyForFace(cur: Bid | null | undefined, face: number, onesWild: boolean): number {
  if (!cur) return 1;
  const cq = cur.quantity;
  const cf = cur.face;
  if (!onesWild) {
    return face > cf ? cq : cq + 1;
  }
  const curAces = cf === 1;
  const newAces = face === 1;
  if (newAces && !curAces) return Math.ceil(cq / 2);
  if (curAces && !newAces) return cq * 2 + 1;
  return face > cf ? cq : cq + 1;
}

/** Does a die value count toward a bid? 1s are wild except on aces bids (when onesWild=true). */
function isHit(bid: Bid, value: number, onesWild: boolean): boolean {
  if (bid.face === 1 && onesWild) return value === 1;
  if (onesWild) return value === bid.face || value === 1;
  return value === bid.face;
}

// ── Turn timer hook ───────────────────────────────────────────────────────

function useTurnTimer(deadline: number | null | undefined): number | null {
  const [secs, setSecs] = useState<number | null>(null);
  useEffect(() => {
    if (!deadline) { setSecs(null); return; }
    const tick = () => setSecs(Math.max(0, Math.round(deadline - Date.now() / 1000)));
    tick();
    const iv = setInterval(tick, 500);
    return () => clearInterval(iv);
  }, [deadline]);
  return secs;
}

// ── Dice cup component (opponent hidden dice) ─────────────────────────────

type CupState = "hidden" | "lifting" | "shown";

function DiceCup({ count, state: cupState }: { count: number; state: CupState }) {
  return (
    <div className="ld-cup-wrap">
      {cupState !== "shown" && (
        <div className={`ld-cup ${cupState === "lifting" ? "is-lifting" : ""}`}>
          <div className="ld-cup__rim" />
          <div className="ld-cup__body">
            <span className="ld-cup__count">{count}</span>
          </div>
        </div>
      )}
    </div>
  );
}

// ── Die ───────────────────────────────────────────────────────────────────

function Die({ value, size = "md", flip = false, delayMs = 0, highlight = false }:
  { value: number; size?: "sm" | "md" | "lg"; flip?: boolean; delayMs?: number; highlight?: boolean }) {
  return (
    <span
      className={`ld-die ld-die--${size} ${flip ? "ld-die--flip" : ""} ${highlight ? "ld-die--hit" : ""}`}
      style={flip ? { animationDelay: `${delayMs}ms` } : undefined}
      aria-label={`die showing ${value}`}
    >
      {PIPS[value] ?? "?"}
    </span>
  );
}

// ── Main component ────────────────────────────────────────────────────────

export function LiarsDice({ session, onBack }: { session: Session; onBack: () => void }) {
  const [stake, setStake] = useState("100");
  const [joined, setJoined] = useState(false);
  const [state, setState] = useState<LDState | null>(null);
  const [error, setError] = useState("");
  const [bidQty, setBidQty] = useState(1);
  const [bidFace, setBidFace] = useState(2);
  // cup states for staggered reveal: pid → CupState
  const [cupStates, setCupStates] = useState<Record<string, CupState>>({});
  const syncWallet = useWalletSync();
  const wsRef = useRef<WebSocket | null>(null);
  const settledRef = useRef(false);
  const reduced = useMemo(prefersReducedMotion, []);

  const onesWild = state?.ones_wild ?? true;
  const secsLeft = useTurnTimer(state?.turn_deadline);

  const reconnect = useReconnect(() => connect(), () => setJoined(false));

  function send(obj: unknown) {
    wsRef.current?.send(JSON.stringify(obj));
  }

  function connect() {
    if (wsRef.current) return;
    const s = parseInt(stake, 10);
    if (!Number.isFinite(s) || s <= 0) {
      setError("Enter a positive stake.");
      return;
    }
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/liarsdice`);
    wsRef.current = ws;
    ws.onopen = () => {
      const join: Record<string, unknown> = { type: "join", stake: s, name: session.username };
      if (session.mock) join.user_id = session.userId;
      else join.token = session.accessToken;
      ws.send(JSON.stringify(join));
      setJoined(true);
    };
    ws.onmessage = (ev) => {
      const data = JSON.parse(ev.data);
      reconnect.onMessage(data);
      if (data.type === "error") { setError(data.error); return; }
      setError("");
      const next = data as LDState;
      const settle = next.settle ?? null;
      const seated = next.players.some((p) => p.pid === next.you);
      syncWallet(
        seated && next.phase !== "gameover" && !settle ? -(next.stake ?? 0) : null,
        settle?.audit_id ?? (next.phase === "gameover" ? "over" : null),
      );
      setState(next);
      if (data.phase === "gameover" && data.settle && !settledRef.current) {
        settledRef.current = true;
        const net = data.settle.net as number;
        celebrate(net > 0 ? true : net < 0 ? false : null);
      }
    };
    ws.onclose = () => { wsRef.current = null; if (!reconnect.onClose()) setJoined(false); };
    ws.onerror = () => setError("Connection error");
  }

  useEffect(() => {
    return () => {
      reconnect.markLeaving();
      try {
        wsRef.current?.send(JSON.stringify({ type: "leave" }));
        wsRef.current?.close();
      } catch { /* ignore */ }
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Staggered cup-lift reveal: when phase becomes reveal, lift cups one by one
  const prevPhaseRef = useRef<string | null>(null);
  useEffect(() => {
    if (!state) return;
    const didReveal = state.phase === "reveal" && prevPhaseRef.current === "bidding";
    prevPhaseRef.current = state.phase;

    if (state.phase !== "reveal" && state.phase !== "gameover") {
      // Reset cup states for the next round
      setCupStates({});
      return;
    }
    if (!didReveal && Object.keys(cupStates).length > 0) return;

    // Start all cups hidden, then lift each one staggered
    const allPids = state.players.map((p) => p.pid);
    setCupStates(Object.fromEntries(allPids.map((p) => [p, "hidden" as CupState])));

    const timers: ReturnType<typeof setTimeout>[] = [];
    allPids.forEach((pid, i) => {
      if (reduced) {
        // No animation — just show immediately
        timers.push(setTimeout(() => {
          setCupStates((prev) => ({ ...prev, [pid]: "shown" }));
        }, i * 80));
      } else {
        timers.push(setTimeout(() => {
          setCupStates((prev) => ({ ...prev, [pid]: "lifting" }));
        }, i * 550));
        timers.push(setTimeout(() => {
          setCupStates((prev) => ({ ...prev, [pid]: "shown" }));
        }, i * 550 + 480));
      }
    });
    return () => timers.forEach(clearTimeout);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state?.phase, state?.round_no]);

  // Keep bid stepper at smallest legal value whenever turn/bid changes.
  const curBid = state?.current_bid ?? null;
  const total = state?.total_dice ?? 0;
  useEffect(() => {
    if (!state || state.phase !== "bidding") return;
    if (state.turn !== state.you) return;
    const minForFace = minQtyForFace(curBid, bidFace, onesWild);
    if (bidQty < minForFace || bidQty > Math.max(total, minForFace)) {
      setBidQty(minForFace);
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [curBid?.quantity, curBid?.face, state?.turn, state?.phase, bidFace, onesWild]);

  // ── Join screen ───────────────────────────────────────────────────────
  if (!joined || !state) {
    return (
      <div className="ld-join center">
        <h1 className="ld-join__title">🎲 Liar's Dice</h1>
        <p className="ld-join__rules muted">
          Everyone rolls five dice and keeps them hidden. On your turn, raise the
          bid — claim how many of a face are on the whole table — or call{" "}
          <strong>LIAR</strong> if you think the last bid is a bluff. Ones are
          wild and count for any face (except on aces bids). Lose a call, lose a
          die; last player with dice standing takes the whole pot.
        </p>
        <div className="ld-join__form">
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
        <div className="ld-join__actions">
          <button className="ld-btn ld-btn--primary" onClick={connect}>Sit at table</button>
          <button className="ld-btn" onClick={onBack}>← Back</button>
        </div>
        {error && <p className="muted">⚠️ {error}</p>}
      </div>
    );
  }

  const you = state.you;
  const myTurn = state.phase === "bidding" && state.turn === you;
  const me = state.players.find((p) => p.pid === you);
  const reveal = state.last_reveal ?? null;
  const showReveal = (state.phase === "reveal" || state.phase === "gameover") && !!reveal;

  // ── Lobby ─────────────────────────────────────────────────────────────
  if (state.phase === "lobby") {
    const isHost = you === state.host_pid;
    return (
      <div className="ld-root">
        {reconnect.reconnecting && <ReconnectOverlay onLeave={onBack} />}
        <header className="ld-topbar">
          <button className="ld-btn" onClick={onBack}>← Leave</button>
          <h1>🎲 Liar's Dice</h1>
          <span className="ld-pot-chip">Stake {state.stake.toLocaleString()}</span>
        </header>
        <div className="ld-lobby">
          <h2>Lobby</h2>
          <p className="muted">Need at least 2 players to start.</p>
          <div className="ld-join__actions">
            <InviteButton session={session} />
          </div>
          <ul className="ld-lobby__list">
            {state.players.map((p) => (
              <li key={p.pid} className={p.pid === you ? "is-you" : ""}>
                {p.pid === state.host_pid ? "👑" : "🎲"} {p.name}{p.pid === you ? " (you)" : ""}
              </li>
            ))}
          </ul>

          {/* 1s-wild toggle */}
          <div className="ld-toggle-row">
            <span className="muted">1s are wild</span>
            <button
              className={`ld-toggle ${onesWild ? "is-on" : ""}`}
              disabled={!isHost}
              onClick={() => send({ type: "set_ones_wild", value: !onesWild })}
              title={isHost ? "Toggle ones-wild rule" : "Only the host can change this"}
            >
              <span className="ld-toggle__knob" />
            </button>
            <span className="muted" style={{ fontSize: "0.78rem" }}>
              {onesWild ? "Classic Perudo" : "Face-only"}
            </span>
          </div>

          <div className="ld-pot">
            <span className="muted">Pot</span>
            <ChipStack amount={state.pot} />
            <span className="ld-pot__amt">{state.pot.toLocaleString()}</span>
          </div>
          <div className="ld-join__actions">
            <button
              className="ld-btn ld-btn--primary"
              disabled={!state.can_start}
              onClick={() => send({ type: "start" })}
            >
              Start game
            </button>
          </div>
          {error && <p className="muted">⚠️ {error}</p>}
        </div>
      </div>
    );
  }

  // ── Table (bidding / reveal / gameover) ───────────────────────────────
  const others = state.players.filter((p) => p.pid !== you);
  const myDice = state.your_dice ?? [];

  function bidName(pid: string): string {
    return state!.players.find((p) => p.pid === pid)?.name ?? "?";
  }

  const minForCurFace = minQtyForFace(curBid, bidFace, onesWild);
  const qtyCeiling = Math.max(total, minForCurFace);
  const raiseLegal = isLegalRaise(curBid, total, bidQty, bidFace, onesWild);

  return (
    <div className="ld-root">
      {reconnect.reconnecting && <ReconnectOverlay onLeave={onBack} />}
      <header className="ld-topbar">
        <button className="ld-btn" onClick={onBack}>← Leave</button>
        <h1>🎲 Liar's Dice{!onesWild ? " · Face-only" : ""}</h1>
        <span className="ld-pot-chip">
          Round {state.round_no ?? 1} · {state.total_dice ?? 0} dice
        </span>
      </header>

      {/* Turn timer bar */}
      {secsLeft !== null && state.phase === "bidding" && (
        <div className="ld-turn-timer">
          <span className={`ld-turn-timer__label ${secsLeft <= 5 ? "warn" : ""}`}>
            {myTurn ? "Your turn" : `${bidName(state.turn ?? "")} thinking`}
          </span>
          <div className="ld-turn-timer__bar">
            <div
              className={`ld-turn-timer__fill ${secsLeft <= 5 ? "warn" : ""}`}
              style={{ width: `${(secsLeft / 30) * 100}%` }}
            />
          </div>
          <span className={`ld-turn-timer__secs ${secsLeft <= 5 ? "warn" : ""}`}>
            {secsLeft}s
          </span>
        </div>
      )}

      {/* Opponents — cup UI with staggered reveal */}
      <div className="ld-opponents">
        {others.map((p) => {
          const isTurn = state.phase === "bidding" && state.turn === p.pid;
          const dead = p.alive === false;
          const rc = showReveal ? reveal!.counts[p.pid] : null;
          const cst: CupState = cupStates[p.pid] ?? "hidden";

          return (
            <div
              key={p.pid}
              className={`ld-opp ${isTurn ? "is-turn" : ""} ${dead ? "is-dead" : ""}`}
            >
              <div className="ld-opp__name">{p.name}{dead ? " 💀" : ""}</div>

              {showReveal && rc ? (
                <>
                  {/* Cup lifts away during reveal */}
                  {cst !== "shown" && (
                    <DiceCup count={p.dice_count ?? 0} state={cst} />
                  )}
                  {/* Dice appear once cup is "shown" (lifted) */}
                  {cst === "shown" && (
                    <div className={`ld-opp__dice ${!reduced ? "ld-dice-appear" : ""}`}>
                      {rc.dice.map((v, i) => (
                        <Die
                          key={i}
                          value={v}
                          size="sm"
                          flip={!reduced}
                          delayMs={i * 80}
                          highlight={isHit(reveal!.bid, v, onesWild)}
                        />
                      ))}
                    </div>
                  )}
                </>
              ) : (
                <DiceCup count={p.dice_count ?? 0} state="hidden" />
              )}
            </div>
          );
        })}
      </div>

      {/* Current bid — center stage */}
      <div className="ld-center">
        {curBid && !showReveal ? (
          <div className="ld-bid-banner">
            <span className="ld-bid-banner__qty">{curBid.quantity}</span>
            <span className="ld-bid-banner__x">×</span>
            <span className="ld-bid-banner__face">{PIPS[curBid.face]}</span>
            <span className="ld-bid-banner__by">by {bidName(curBid.by)}</span>
          </div>
        ) : !showReveal ? (
          <div className="ld-bid-banner ld-bid-banner--empty">No bid yet — open the round</div>
        ) : null}

        {showReveal && (
          <div className="ld-reveal">
            <div className="ld-reveal__tally">
              <span className="ld-reveal__bid">
                Bid: {reveal!.bid.quantity} × {PIPS[reveal!.bid.face]}
              </span>
              <span className="ld-reveal__actual">
                Actual: <strong>{reveal!.actual_count}</strong>{" "}
                {reveal!.bid.face === 1 && onesWild ? "ace(s)" : onesWild ? "(+ wild 1s)" : ""}
              </span>
              <span className={`ld-reveal__verdict ${reveal!.stood ? "stood" : "failed"}`}>
                {reveal!.stood ? "Bid STANDS" : "Bid FAILS"}
              </span>
            </div>
            <div className="ld-reveal__loser">
              {bidName(reveal!.loser_pid)} loses a die
              {reveal!.eliminated ? " — eliminated! 💀" : ""}
            </div>
          </div>
        )}

        <div className="ld-pot">
          <span className="muted">Pot</span>
          <ChipStack amount={state.pot} />
          <span className="ld-pot__amt">{state.pot.toLocaleString()}</span>
        </div>
      </div>

      {/* Your dice */}
      <div className="ld-you">
        <div className="ld-you__label">
          Your dice{me && me.alive === false ? " — eliminated 💀" : ""}
        </div>
        <div className="ld-you__dice">
          {myDice.length ? (
            myDice.map((v, i) => (
              <Die
                key={i}
                value={v}
                size="lg"
                flip={!!showReveal && !reduced}
                delayMs={i * 120}
                highlight={!!(showReveal && reveal && isHit(reveal.bid, v, onesWild))}
              />
            ))
          ) : (
            <span className="muted">— no dice —</span>
          )}
        </div>
      </div>

      {/* Action bar */}
      {myTurn && (
        <div className="ld-actions">
          <div className="ld-stepper">
            <span className="muted">Quantity</span>
            <button
              className="ld-btn ld-step"
              onClick={() => setBidQty((q) => Math.max(minForCurFace, q - 1))}
              disabled={bidQty <= minForCurFace}
            >−</button>
            <span className="ld-stepper__val">{bidQty}</span>
            <button
              className="ld-btn ld-step"
              onClick={() => setBidQty((q) => Math.min(qtyCeiling, q + 1))}
              disabled={bidQty >= qtyCeiling}
            >+</button>
          </div>
          <div className="ld-facepick">
            {[1, 2, 3, 4, 5, 6].map((f) => {
              const legal = isLegalRaise(curBid, total, minQtyForFace(curBid, f, onesWild), f, onesWild);
              return (
                <button
                  key={f}
                  className={`ld-face ${bidFace === f ? "is-sel" : ""}`}
                  disabled={!legal}
                  onClick={() => {
                    setBidFace(f);
                    setBidQty(minQtyForFace(curBid, f, onesWild));
                  }}
                  title={f === 1 ? (onesWild ? "Aces (wild)" : "Ones") : `Face ${f}`}
                >
                  {PIPS[f]}
                </button>
              );
            })}
          </div>
          <div className="ld-actions__btns">
            <button
              className="ld-btn ld-btn--primary"
              disabled={!raiseLegal}
              onClick={() => send({ type: "bid", quantity: bidQty, face: bidFace })}
            >
              Raise {bidQty} × {PIPS[bidFace]}
            </button>
            <button
              className="ld-btn ld-btn--call"
              disabled={!curBid}
              onClick={() => send({ type: "call" })}
            >
              LIAR! 🔥
            </button>
          </div>
        </div>
      )}

      {!myTurn && state.phase === "bidding" && (
        <p className="muted ld-waiting">
          Waiting for {state.turn ? bidName(state.turn) : "…"} to act…
        </p>
      )}

      {state.phase === "reveal" && (
        <div className="ld-actions__btns">
          <button className="ld-btn ld-btn--primary" onClick={() => send({ type: "next_round" })}>
            Next round →
          </button>
        </div>
      )}

      {/* Gameover */}
      {state.phase === "gameover" && (
        <div className="ld-gameover">
          <div className="ld-gameover__banner">
            🏆 {state.winner ? bidName(state.winner) : "Nobody"} wins the pot!
          </div>
          {state.settle && (
            <div className="ld-settle">
              <span className={state.settle.net >= 0 ? "ld-settle__net win" : "ld-settle__net loss"}>
                {state.settle.net >= 0 ? "+" : ""}{state.settle.net.toLocaleString()}
              </span>
              {state.settle.audit_id && (
                <span className="ld-settle__audit muted">🧾 {state.settle.audit_id}</span>
              )}
            </div>
          )}
          <div className="ld-gameover__actions">
            <button
              className="ld-btn ld-btn--primary"
              onClick={() => send({ type: "back_to_lobby" })}
            >
              ↩ Play again (same group)
            </button>
            <button className="ld-btn" onClick={onBack}>← Leave</button>
          </div>
        </div>
      )}

      {/* Log */}
      {state.log && state.log.length > 0 && (
        <div className="ld-log">
          {state.log.slice(-5).map((line, i) => (
            <div key={i} className="ld-log__line muted">{line}</div>
          ))}
        </div>
      )}

      {error && <p className="muted">⚠️ {error}</p>}
    </div>
  );
}
