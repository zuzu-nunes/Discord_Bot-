import { useEffect, useRef, useState } from "react";
import type { Session } from "../../discord";
import { celebrate } from "../../effects";
import { PlayingCard, type CardT } from "../../components/PlayingCard";
import { ChipStack } from "../../components/ChipStack";
import { useWalletSync } from "../../walletSync";
import { useReconnect } from "../../components/useReconnect";
import { ReconnectOverlay } from "../../components/ReconnectOverlay";
import { InviteButton } from "../../components/InviteButton";
import "../../components/cardtable.css";
import "./cribbage.css";

// ── Backend state shape (utils/cribbage_game.py state_for + cog extras) ──
interface PlayerRow {
  pid: string;
  name: string;
  score: number;
  played: CardT[];
  is_dealer: boolean;
  hand?: CardT[];      // revealed (you, or at the show)
  hand_size?: number;  // opponent's count before the show
  dealt?: CardT[];     // your 6 dealt during discard (own seat only)
}

interface Settle {
  net: number;
  outcome: string;
  audit_id?: string;
}

interface CribState {
  phase: "waiting" | "discard" | "pegging" | "show" | "gameover";
  you: string;
  // waiting-only payload (cog builds this when game is None):
  players: PlayerRow[] | string[];
  stake: number;
  pot: number;
  settle?: Settle | null;
  // in-game fields:
  hand_no?: number;
  dealer?: string | null;
  turn?: string | null;
  count?: number;
  pile?: CardT[];
  play_history?: CardT[];
  crib_size?: number;
  scores?: Record<string, number>;
  log?: string[];
  can_start?: boolean;
  starter?: CardT | null;
  your_dealt?: CardT[];
  your_discarded?: boolean;
  your_hand?: CardT[];
  your_playable?: number[];
  must_go?: boolean;
  crib?: CardT[];   // revealed at the show
  winner?: string | null;
  skunk?: boolean;
}

const WIN = 121;
const SKUNK_LINE = 90;
const PEG_COLORS = ["#5865f2", "#eb459e"]; // seat 0 / seat 1

export function Cribbage({ session, onBack }: { session: Session; onBack: () => void }) {
  const [stake, setStake] = useState("1000");
  const [joined, setJoined] = useState(false);
  const [state, setState] = useState<CribState | null>(null);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<number[]>([]);
  const wsRef = useRef<WebSocket | null>(null);
  const syncWallet = useWalletSync();
  const settledRef = useRef(false);

  function send(obj: unknown) {
    wsRef.current?.send(JSON.stringify(obj));
  }

  const rc = useReconnect(() => connect(), () => setJoined(false));

  function connect() {
    if (wsRef.current) return; // one socket per instance — block double-join
    const s = parseInt(stake, 10);
    if (!Number.isFinite(s) || s <= 0) {
      setError("Enter a positive stake.");
      return;
    }
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/cribbage`);
    wsRef.current = ws;
    ws.onopen = () => {
      const join: Record<string, unknown> = { type: "join", stake: s, name: session.username };
      if (session.mock) join.user_id = session.userId;
      else join.token = session.accessToken;
      ws.send(JSON.stringify(join));
      setJoined(true);
    };
    ws.onmessage = (ev) => {
      const data = JSON.parse(ev.data) as CribState | { type: "error"; error: string };
      rc.onMessage(data);
      if ((data as { type?: string }).type === "error") {
        setError((data as { error: string }).error);
        return;
      }
      const st = data as CribState;
      const settle = st.settle ?? null;
      syncWallet(
        st.phase !== "gameover" && !settle ? -(st.stake ?? 0) : null,
        settle?.audit_id ?? (st.phase === "gameover" ? "over" : null),
      );
      setState(st);
      // Clear stale discard selection when we leave the discard phase.
      if (st.phase !== "discard") setSelected([]);
      // Celebrate my settled result exactly once.
      if (st.phase === "gameover" && st.settle && !settledRef.current) {
        settledRef.current = true;
        const net = st.settle.net;
        celebrate(net > 0 ? true : net < 0 ? false : null);
      }
    };
    ws.onclose = () => { wsRef.current = null; if (!rc.onClose()) setJoined(false); };
    ws.onerror = () => setError("Connection error");
  }

  // Leave + close on unmount (mirror Xtreme).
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
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // ── Join screen ────────────────────────────────────────────────────────
  if (!joined || !state) {
    return (
      <div className="cribbage center">
        <h1>📌 Cribbage</h1>
        <p className="muted cb-blurb">
          Heads-up classic cribbage. Discard 2 cards to the crib, peg your way to 31,
          and race to <strong>121</strong>. The winner takes the whole pot — skunk your
          opponent (under 91) for a bonus.
        </p>
        <div className="cf-actions">
          <label className="muted">
            Stake{" "}
            <input
              type="number"
              value={stake}
              onChange={(e) => setStake(e.target.value)}
              style={{ width: 110 }}
            />
          </label>
        </div>
        <div className="cf-actions">
          <button onClick={connect}>Sit at table</button>
          <button onClick={onBack}>← Back</button>
        </div>
        {error && <p className="muted">⚠️ {error}</p>}
      </div>
    );
  }

  // ── Waiting room (cog sends {phase:"waiting", players:[names], ...}) ──────
  if (state.phase === "waiting") {
    const names = Array.isArray(state.players)
      ? (state.players as (string | PlayerRow)[]).map((p) =>
          typeof p === "string" ? p : p.name,
        )
      : [];
    return (
      <div className="cribbage center">
        {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
        <h1>📌 Cribbage</h1>
        <div className="cb-pot">
          <ChipStack amount={state.pot} />
          <span className="cb-pot-amt">Pot {state.pot.toLocaleString()}</span>
        </div>
        <p className="muted">Stake: {state.stake.toLocaleString()} Bucks</p>
        <p className="cb-waiting">Waiting for an opponent…</p>
        {names.length > 0 && <p className="muted">Seated: {names.join(", ")}</p>}
        <InviteButton session={session} />
        <button onClick={onBack}>← Leave</button>
        {error && <p className="muted">⚠️ {error}</p>}
      </div>
    );
  }

  // ── In-game ──────────────────────────────────────────────────────────────
  const players = (state.players as PlayerRow[]) || [];
  const me = players.find((p) => p.pid === state.you);
  const opp = players.find((p) => p.pid !== state.you);
  const scores = state.scores || {};
  const yourTurn = state.turn === state.you;
  const dealerPid = state.dealer ?? null;
  const cribIsMine = me?.is_dealer ?? false;

  function toggleSelect(i: number) {
    setSelected((cur) => {
      if (cur.includes(i)) return cur.filter((x) => x !== i);
      if (cur.length >= 2) return [cur[1], i];
      return [...cur, i];
    });
  }

  function sendDiscard() {
    if (selected.length !== 2) return;
    send({ type: "discard", indexes: selected });
    setSelected([]);
  }

  const log = state.log || [];
  const tickerLines = log.slice(-6);

  return (
    <div className="cribbage">
      {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
      <header className="topbar cb-topbar">
        <button onClick={onBack}>← Leave</button>
        <h1>📌 Cribbage</h1>
        <span className="balance">{phaseLabel(state.phase)}</span>
      </header>

      {/* Signature cribbage board: two peg tracks 0→121. */}
      <CribbageBoard players={players} scores={scores} you={state.you} />

      <div className="card-table cb-table">
        <div className="card-table__felt">
          <div className="card-table__label">CRIBBAGE</div>

          {/* Hand counter + crib owner + pot */}
          <div className="cb-meta">
            <span>Hand {state.hand_no ?? 1}</span>
            <span>
              Crib 🂠 {cribIsMine ? "yours" : opp ? `${opp.name}'s` : "—"}
            </span>
            <span className="cb-meta-pot">
              <ChipStack amount={state.pot} /> {state.pot.toLocaleString()}
            </span>
          </div>

          {/* Starter card (after the cut) */}
          {state.starter && (
            <div className="card-table__row cb-starter-row">
              <span className="lbl">Starter (cut)</span>
              <div className="row-cards">
                <PlayingCard card={state.starter} />
              </div>
            </div>
          )}

          {/* ── DISCARD ── */}
          {state.phase === "discard" && (
            <div className="cb-discard">
              {state.your_discarded ? (
                <p className="cb-notice">
                  Waiting for {opp ? opp.name : "your opponent"} to discard…
                </p>
              ) : (
                <>
                  <span className="lbl">
                    Your hand — pick 2 for {cribIsMine ? "your" : "their"} crib
                  </span>
                  <div className="row-cards cb-dealt">
                    {(state.your_dealt || []).map((c, i) => (
                      <button
                        key={`${c.rank}${c.suit}-${i}`}
                        className={`cb-cardbtn ${selected.includes(i) ? "sel" : ""}`}
                        onClick={() => toggleSelect(i)}
                        type="button"
                      >
                        <PlayingCard card={c} />
                      </button>
                    ))}
                  </div>
                  <button
                    className="cb-action"
                    disabled={selected.length !== 2}
                    onClick={sendDiscard}
                  >
                    Send to crib ({selected.length}/2)
                  </button>
                </>
              )}
            </div>
          )}

          {/* ── PEGGING ── */}
          {state.phase === "pegging" && (
            <div className="cb-pegging">
              <div className="cb-count">Count: <strong>{state.count ?? 0}</strong></div>

              <div className="card-table__row">
                <span className="lbl">The play</span>
                <div className="row-cards cb-pile">
                  {(state.pile || []).length ? (
                    (state.pile || []).map((c, i) => (
                      <PlayingCard key={`pile-${c.rank}${c.suit}-${i}`} card={c} />
                    ))
                  ) : (
                    <span className="muted">— new count —</span>
                  )}
                </div>
              </div>

              {/* Opponent's remaining cards as backs. */}
              <div className="card-table__row">
                <span className="lbl">{opp ? opp.name : "Opponent"}</span>
                <div className="row-cards">
                  {oppRemaining(opp).map((_, i) => (
                    <span key={`back-${i}`} className="pcard back">🂠</span>
                  ))}
                  {oppRemaining(opp).length === 0 && <span className="muted">—</span>}
                </div>
              </div>

              {/* Your hand: playable enabled, others dimmed. */}
              <div className="card-table__row">
                <span className="lbl">Your hand{yourTurn ? " — your turn" : ""}</span>
                <div className="row-cards cb-yourhand">
                  {(state.your_hand || []).map((c, i) => {
                    const playable =
                      yourTurn && (state.your_playable || []).includes(i);
                    const alreadyPlayed = wasPlayed(c, me);
                    if (alreadyPlayed) return null;
                    return (
                      <button
                        key={`${c.rank}${c.suit}-${i}`}
                        className={`cb-cardbtn ${playable ? "play" : "dim"}`}
                        disabled={!playable}
                        onClick={() => send({ type: "play", index: i })}
                        type="button"
                      >
                        <PlayingCard card={c} />
                      </button>
                    );
                  })}
                </div>
              </div>

              {state.must_go && (
                <p className="cb-notice cb-go">GO — no playable card</p>
              )}
              {!yourTurn && !state.must_go && (
                <p className="muted">Waiting for {opp ? opp.name : "opponent"}…</p>
              )}

              {tickerLines.length > 0 && <Ticker lines={tickerLines} />}
            </div>
          )}

          {/* ── SHOW ── */}
          {state.phase === "show" && (
            <div className="cb-show">
              <Ticker lines={log} title="The show" />
              <div className="cb-reveal">
                {players.map((p) => (
                  <div key={p.pid} className="cb-reveal-row">
                    <span className="lbl">
                      {p.name}
                      {p.pid === state.you ? " (you)" : ""}
                      {p.is_dealer ? " 🂠" : ""} — {scores[p.pid] ?? p.score}
                    </span>
                    <div className="row-cards">
                      {(p.hand || []).map((c, i) => (
                        <PlayingCard key={`${p.pid}-${c.rank}${c.suit}-${i}`} card={c} />
                      ))}
                    </div>
                  </div>
                ))}
                {state.crib && state.crib.length > 0 && (
                  <div className="cb-reveal-row cb-crib">
                    <span className="lbl">
                      Crib 🂠 ({dealerName(players, dealerPid)})
                    </span>
                    <div className="row-cards">
                      {state.crib.map((c, i) => (
                        <PlayingCard key={`crib-${c.rank}${c.suit}-${i}`} card={c} />
                      ))}
                    </div>
                  </div>
                )}
              </div>
              {state.can_start && (
                <button className="cb-action" onClick={() => send({ type: "next" })}>
                  Next hand ▶
                </button>
              )}
            </div>
          )}

          {/* ── GAMEOVER ── */}
          {state.phase === "gameover" && (
            <div className="cb-gameover">
              <div className="cb-winner-banner">
                🏆 {winnerName(players, state.winner)} wins!
              </div>
              {state.skunk && <div className="cb-skunk">🦨 SKUNK!</div>}
              <Ticker lines={log} title="Final tally" />
              {state.settle && (
                <p className="cb-settle">
                  {state.settle.net >= 0 ? "+" : ""}
                  {state.settle.net.toLocaleString()} Bucks
                  {state.settle.audit_id ? ` · 🧾 ${state.settle.audit_id}` : ""}
                </p>
              )}
              <div className="cf-actions">
                <button
                  className="cb-action"
                  onClick={() => send({ type: "play_again" })}
                >
                  ↩ Play again (same group)
                </button>
                <button onClick={onBack}>Leave</button>
              </div>
            </div>
          )}
        </div>
      </div>

      {error && <p className="muted">⚠️ {error}</p>}
    </div>
  );
}

// ── helpers ────────────────────────────────────────────────────────────────
function phaseLabel(phase: CribState["phase"]): string {
  switch (phase) {
    case "discard":
      return "Discard";
    case "pegging":
      return "The Play";
    case "show":
      return "The Show";
    case "gameover":
      return "Game Over";
    default:
      return phase;
  }
}

function oppRemaining(opp?: PlayerRow): CardT[] {
  if (!opp) return [];
  // We don't know the opponent's hand mid-play; size = dealt 4 minus played.
  const total = opp.hand_size ?? 4;
  const played = (opp.played || []).length;
  const left = Math.max(0, total - played);
  return Array.from({ length: left }, () => ({ rank: "?", suit: "?" }));
}

function wasPlayed(card: CardT, me?: PlayerRow): boolean {
  if (!me) return false;
  return (me.played || []).some((p) => p.rank === card.rank && p.suit === card.suit);
}

function dealerName(players: PlayerRow[], dealerPid: string | null): string {
  return players.find((p) => p.pid === dealerPid)?.name ?? "dealer";
}

function winnerName(players: PlayerRow[], winnerPid?: string | null): string {
  return players.find((p) => p.pid === winnerPid)?.name ?? "Winner";
}

// ── Scoring-log ticker ───────────────────────────────────────────────────
function Ticker({ lines, title }: { lines: string[]; title?: string }) {
  const ref = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    const el = ref.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [lines]);
  return (
    <div className="cb-ticker">
      {title && <div className="cb-ticker-title">{title}</div>}
      <div className="cb-ticker-body" ref={ref}>
        {lines.length === 0 ? (
          <div className="cb-ticker-line muted">—</div>
        ) : (
          lines.map((l, i) => (
            <div key={i} className="cb-ticker-line">
              {l}
            </div>
          ))
        )}
      </div>
    </div>
  );
}

// ── The signature cribbage board (two peg tracks 0→121) ──────────────────
function CribbageBoard({
  players,
  scores,
  you,
}: {
  players: PlayerRow[];
  scores: Record<string, number>;
  you: string;
}) {
  // Stable seat order so colors don't swap; "you" first for readability.
  const ordered = [...players].sort((a, b) =>
    a.pid === you ? -1 : b.pid === you ? 1 : a.pid.localeCompare(b.pid),
  );
  return (
    <div className="cb-board" role="img" aria-label="Cribbage scoreboard">
      <div className="cb-board-lines">
        {/* skunk + win markers (positioned by %) */}
        <span className="cb-board-marker skunk" style={{ left: `${(SKUNK_LINE / WIN) * 100}%` }}>
          <span className="cb-marker-label">Skunk</span>
        </span>
        <span className="cb-board-marker win" style={{ left: "100%" }}>
          <span className="cb-marker-label">121</span>
        </span>
        {ordered.map((p, idx) => {
          const score = Math.min(WIN, scores[p.pid] ?? p.score ?? 0);
          const pct = (score / WIN) * 100;
          const color = PEG_COLORS[idx % PEG_COLORS.length];
          return (
            <div className="cb-track" key={p.pid}>
              <div className="cb-track-name" style={{ color }}>
                {p.name}
                {p.pid === you ? " (you)" : ""}
                {p.is_dealer ? " 🂠" : ""}
                <span className="cb-track-score"> {scores[p.pid] ?? p.score ?? 0}</span>
              </div>
              <div className="cb-track-rail" style={{ ["--peg" as string]: color }}>
                <span
                  className="cb-peg"
                  style={{ left: `${pct}%`, background: color }}
                />
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
