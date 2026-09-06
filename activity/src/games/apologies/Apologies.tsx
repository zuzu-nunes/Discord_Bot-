import { useEffect, useMemo, useRef, useState } from "react";
import type { Session } from "../../discord";
import { celebrate } from "../../effects";
import { playSound } from "../../sounds";
import { ChipStack } from "../../components/ChipStack";
import { InviteButton } from "../../components/InviteButton";
import { ReconnectOverlay } from "../../components/ReconnectOverlay";
import { useReconnect } from "../../components/useReconnect";
import { useWalletSync } from "../../walletSync";
import { Board } from "./Board";
import { COLOUR_HEX } from "./geometry";
import { CARD_FACE } from "./types";
import type { APState, Move } from "./types";
import "./apologies.css";

interface Props {
  session: Session;
  onBack: () => void;
}

function useTurnTimer(deadline: number | null | undefined): number | null {
  const [secs, setSecs] = useState<number | null>(null);
  useEffect(() => {
    if (!deadline) {
      setSecs(null);
      return;
    }
    const tick = () => setSecs(Math.max(0, Math.round(deadline - Date.now() / 1000)));
    tick();
    const iv = setInterval(tick, 500);
    return () => clearInterval(iv);
  }, [deadline]);
  return secs;
}

export function Apologies({ session, onBack }: Props) {
  const [stake, setStake] = useState("100");
  const [joined, setJoined] = useState(false);
  const [state, setState] = useState<APState | null>(null);
  const [error, setError] = useState("");
  const [selectedPawn, setSelectedPawn] = useState<number | null>(null);
  const [preview, setPreview] = useState<Move | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const settledRef = useRef(false);
  const syncWallet = useWalletSync();

  const reconnect = useReconnect(
    () => connect(),
    () => setJoined(false),
  );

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
    const ws = new WebSocket(`${proto}://${location.host}/ws/apologies`);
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
      if (data.type === "error") {
        setError(data.error);
        return;
      }
      setError("");
      const next = data as APState;
      const settle = next.settle ?? null;
      const seated = next.players.some((p) => p.pid === next.you);
      syncWallet(
        seated && next.phase !== "gameover" && !settle ? -(next.stake ?? 0) : null,
        settle?.audit_id ?? (next.phase === "gameover" ? "over" : null),
      );
      setState(next);
      // A fresh board means last turn's preview is meaningless.
      setPreview(null);
      if (!next.your_turn) setSelectedPawn(null);
      if (next.phase === "gameover" && settle && !settledRef.current) {
        settledRef.current = true;
        celebrate(settle.net > 0 ? true : settle.net < 0 ? false : null);
      }
      if (next.phase !== "gameover") settledRef.current = false;
    };
    ws.onclose = () => {
      wsRef.current = null;
      if (!reconnect.onClose()) setJoined(false);
    };
    ws.onerror = () => setError("Connection error");
  }

  useEffect(() => {
    return () => {
      reconnect.markLeaving();
      try {
        wsRef.current?.send(JSON.stringify({ type: "leave" }));
        wsRef.current?.close();
      } catch {
        /* ignore */
      }
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const secsLeft = useTurnTimer(state?.turn_deadline);

  // Card changing is the moment worth a sound — not every state frame.
  const lastCardRef = useRef<string | null>(null);
  useEffect(() => {
    if (!state) return;
    if (state.card && state.card !== lastCardRef.current) playSound("flip");
    lastCardRef.current = state.card;
  }, [state?.card]); // eslint-disable-line react-hooks/exhaustive-deps

  const visibleMoves = useMemo(() => {
    const moves = state?.your_moves ?? [];
    if (selectedPawn === null) return moves;
    return moves.filter((m) => m.pawn === selectedPawn || m.pawn_b === selectedPawn);
  }, [state?.your_moves, selectedPawn]);

  // ── Join splash ───────────────────────────────────────────────────────
  if (!joined || !state) {
    return (
      <div className="ap-join center">
        <h1 className="ap-join__title">🎯 Apologies</h1>
        <p className="ap-join__rules muted">
          Race all your pawns from Start, round the board and into Home. Draw a
          card each turn and play it: <strong>1</strong> or <strong>2</strong>{" "}
          gets a pawn out of Start, <strong>7</strong> can be split between two
          pawns, <strong>11</strong> swaps with an opponent, <strong>4</strong>{" "}
          goes backwards, and <strong>Sorry!</strong> sends someone home. Land on
          another pawn and it goes back to Start. Land on a chute of a colour
          that isn't yours and you slide — sweeping everyone on it. First player
          Home takes the whole pot.
        </p>
        <div className="ap-join__form">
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
        <div className="ap-join__actions">
          <button className="ap-btn ap-btn--primary" onClick={connect}>
            Sit at table
          </button>
          <button className="ap-btn" onClick={onBack}>
            ← Back
          </button>
        </div>
        {error && <p className="muted">⚠️ {error}</p>}
      </div>
    );
  }

  const you = state.you;
  const isHost = you === state.host_pid;
  const me = state.players.find((p) => p.pid === you) ?? null;

  // ── Lobby ─────────────────────────────────────────────────────────────
  if (state.phase === "waiting") {
    return (
      <div className="ap-root">
        {reconnect.reconnecting && <ReconnectOverlay onLeave={onBack} />}
        <header className="ap-topbar">
          <button className="ap-btn" onClick={onBack}>
            ← Leave
          </button>
          <h1>🎯 Apologies</h1>
          <span className="ap-pot-chip">Stake {state.stake.toLocaleString()}</span>
        </header>
        <div className="ap-lobby">
          <h2>Lobby</h2>
          <p className="muted">
            {state.min_players}–{state.max_players} players. Everyone matches the
            stake and the winner takes the pot.
          </p>
          <div className="ap-join__actions">
            <InviteButton session={session} />
          </div>
          <ul className="ap-lobby__list">
            {state.players.map((p, i) => (
              <li key={p.pid} className={p.pid === you ? "is-you" : ""}>
                <span
                  className="ap-swatch"
                  style={{ background: COLOUR_HEX[p.colour ?? i] }}
                />
                {p.pid === state.host_pid ? "👑" : "🎯"} {p.name}
                {p.pid === you ? " (you)" : ""}
              </li>
            ))}
          </ul>

          <div className="ap-toggle-row">
            <span className="muted">Pawns each</span>
            <div className="ap-seg">
              {[2, 3, 4].map((n) => (
                <button
                  key={n}
                  className={`ap-seg__btn ${state.pawn_count === n ? "is-on" : ""}`}
                  disabled={!isHost}
                  onClick={() => send({ type: "pawns", count: n })}
                  title={isHost ? "Only the host can change this" : undefined}
                >
                  {n}
                </button>
              ))}
            </div>
            <span className="muted ap-hint">
              {state.pawn_count === 4 ? "Classic — long game" : "Shorter game"}
            </span>
          </div>

          <div className="ap-pot">
            <span className="muted">Pot</span>
            <ChipStack amount={state.pot} />
            <span className="ap-pot__amt">{state.pot.toLocaleString()}</span>
          </div>
          <div className="ap-join__actions">
            <button
              className="ap-btn ap-btn--primary"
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

  // ── Table ─────────────────────────────────────────────────────────────
  const over = state.phase === "gameover";
  const settle = state.settle ?? null;

  return (
    <div className="ap-root">
      {reconnect.reconnecting && <ReconnectOverlay onLeave={onBack} />}
      <header className="ap-topbar">
        <button className="ap-btn" onClick={onBack}>
          ← Leave
        </button>
        <h1>🎯 Apologies</h1>
        <span className="ap-pot-chip">Pot {state.pot.toLocaleString()}</span>
      </header>

      <div className="ap-table">
        <div className="ap-board-wrap">
          <Board
            state={state}
            preview={preview}
            selectedPawn={selectedPawn}
            onSelectPawn={setSelectedPawn}
          />
        </div>

        <aside className="ap-side">
          {/* players */}
          <ul className="ap-roster">
            {state.players.map((p) => (
              <li
                key={p.pid}
                className={`${p.pid === state.turn ? "is-turn" : ""} ${p.out ? "is-out" : ""}`}
              >
                <span
                  className="ap-swatch"
                  style={{ background: COLOUR_HEX[p.colour ?? 0] }}
                />
                <span className="ap-roster__name">
                  {p.name}
                  {p.pid === you ? " (you)" : ""}
                </span>
                <span className="ap-roster__home">
                  ★ {p.home}/{state.pawn_count}
                </span>
              </li>
            ))}
          </ul>

          {/* card + turn */}
          {!over && (
            <div className="ap-turn">
              {state.your_turn ? (
                <p className="ap-turn__who is-you">Your turn</p>
              ) : (
                <p className="ap-turn__who">{state.turn_name ?? "—"} is playing…</p>
              )}
              {secsLeft !== null && (
                <div className="ap-timer">
                  <div
                    className="ap-timer__bar"
                    style={{
                      width: `${Math.min(100, (secsLeft / (state.turn_seconds || 45)) * 100)}%`,
                    }}
                  />
                  <span className="ap-timer__num">{secsLeft}s</span>
                </div>
              )}
              <div className={`ap-card ${state.card ? "is-face-up" : ""}`}>
                {state.card ? (
                  <>
                    <span className="ap-card__face">{CARD_FACE[state.card] ?? state.card}</span>
                    <span className="ap-card__hint muted">{state.card_label}</span>
                  </>
                ) : (
                  <span className="ap-card__back">Apologies</span>
                )}
              </div>
              {state.needs_draw && (
                <button
                  className="ap-btn ap-btn--primary ap-draw"
                  onClick={() => send({ type: "draw" })}
                >
                  Draw a card
                </button>
              )}
            </div>
          )}

          {/* moves */}
          {!over && state.your_turn && state.your_moves.length > 0 && (
            <div className="ap-moves">
              <div className="ap-moves__head">
                <span className="muted">
                  {selectedPawn === null
                    ? `${state.your_moves.length} legal move${state.your_moves.length === 1 ? "" : "s"}`
                    : `Pawn ${selectedPawn + 1}`}
                </span>
                {selectedPawn !== null && (
                  <button className="ap-link" onClick={() => setSelectedPawn(null)}>
                    show all
                  </button>
                )}
              </div>
              <ul className="ap-moves__list">
                {visibleMoves.map((move) => (
                  <li key={move.id}>
                    <button
                      className="ap-move"
                      onMouseEnter={() => setPreview(move)}
                      onMouseLeave={() => setPreview(null)}
                      onFocus={() => setPreview(move)}
                      onBlur={() => setPreview(null)}
                      onClick={() => {
                        setPreview(null);
                        setSelectedPawn(null);
                        send({ type: "play", move: move.id });
                      }}
                    >
                      <span className="ap-move__label">{move.label}</span>
                      <span className="ap-move__tags">
                        {move.effects.slide && <em className="ap-tag ap-tag--slide">slide</em>}
                        {move.effects.bumps.some((b) => !b.mine) && (
                          <em className="ap-tag ap-tag--bump">bump</em>
                        )}
                        {move.effects.bumps.some((b) => b.mine) && (
                          <em className="ap-tag ap-tag--self">costs you a pawn</em>
                        )}
                        {move.effects.dest.some((d) => d.pos.zone === "home") && (
                          <em className="ap-tag ap-tag--home">home!</em>
                        )}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
              {visibleMoves.length === 0 && (
                <p className="muted">That pawn has no moves with this card.</p>
              )}
            </div>
          )}

          {/* gameover */}
          {over && (
            <div className="ap-over">
              <h2>{state.winner === you ? "🏆 You win!" : `${state.winner_name ?? "Nobody"} wins`}</h2>
              {settle && (
                <p className={settle.net > 0 ? "ap-net is-up" : settle.net < 0 ? "ap-net is-down" : "ap-net"}>
                  {settle.net > 0 ? "+" : ""}
                  {settle.net.toLocaleString()}
                </p>
              )}
              <div className="ap-join__actions">
                <button
                  className="ap-btn ap-btn--primary"
                  onClick={() => send({ type: "back_to_lobby" })}
                >
                  Play again
                </button>
                <button className="ap-btn" onClick={onBack}>
                  Leave
                </button>
              </div>
            </div>
          )}

          {/* log */}
          <ul className="ap-log">
            {(state.log ?? []).slice(-8).map((line, i) => (
              <li key={`${i}-${line}`}>{line}</li>
            ))}
          </ul>

          {error && <p className="muted">⚠️ {error}</p>}
          {me?.out && <p className="muted">You've left this game.</p>}
        </aside>
      </div>
    </div>
  );
}
