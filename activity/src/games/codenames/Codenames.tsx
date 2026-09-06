import { useEffect, useRef, useState } from "react";
import type { Session } from "../../discord";
import { celebrate } from "../../effects";
import { useWalletSync } from "../../walletSync";
import { useReconnect } from "../../components/useReconnect";
import { ReconnectOverlay } from "../../components/ReconnectOverlay";
import { InviteButton } from "../../components/InviteButton";
import "./codenames.css";

// ── server payload shapes (utils/codenames_game.py state_for + cog extras) ────
type Team = "red" | "blue";
type CardColor = "red" | "blue" | "neutral" | "assassin";

interface CNCard {
  word: string;
  revealed: boolean;
  color?: CardColor; // present when revealed, or always for spymasters via `key`
}
interface CNSeat {
  pid: string;
  name: string;
  is_spymaster: boolean;
  is_you: boolean;
}
interface CNClue {
  word: string;
  number: number;
  guesses_left: number;
}
interface CNSettle {
  net: number;
  share?: number;
  outcome?: string;
  audit_id?: string;
}
interface CNState {
  phase: "setup" | "clue" | "guessing" | "gameover";
  you: string;
  your_team: Team | null;
  your_role: "spymaster" | "guesser" | null;
  board: CNCard[];
  teams: Record<Team, CNSeat[]>;
  turn_team: Team | null;
  clue: CNClue | null;
  remaining: Record<Team, number>;
  starting_team: Team | null;
  winner: Team | null;
  assassin_hit: boolean;
  log: string[];
  key?: CardColor[]; // spymasters during play; everyone at gameover
  full_key?: CardColor[]; // gameover only
  // cog-injected extras
  stake?: number;
  pot?: number;
  settle?: CNSettle | null;
  spectator?: boolean;   // this connection is a read-only watcher
  spectators?: string[]; // names of everyone watching
  clue_deadline?: number | null; // unix ts the spymaster's clue clock expires (clue phase)
}

const TEAMS: Team[] = ["red", "blue"];
const TEAM_LABEL: Record<Team, string> = { red: "RED", blue: "BLUE" };
const TEAM_EMOJI: Record<Team, string> = { red: "🔴", blue: "🔵" };

export function Codenames({ session, onBack }: { session: Session; onBack: () => void }) {
  const [stake, setStake] = useState("100");
  const [joined, setJoined] = useState(false);
  const [st, setSt] = useState<CNState | null>(null);
  const [error, setError] = useState("");
  const [clueWord, setClueWord] = useState("");
  const [clueNum, setClueNum] = useState(1);
  const [assassinFlash, setAssassinFlash] = useState(false);
  const syncWallet = useWalletSync();
  const wsRef = useRef<WebSocket | null>(null);
  const settledRef = useRef(false);
  const prevPhaseRef = useRef<string>("setup");
  // True between firing a guess and the server's next state broadcast — blocks
  // a second tap from consuming an unintended guess or racing the turn flip.
  const guessPendingRef = useRef(false);
  const [guessPending, setGuessPending] = useState(false);
  const [nowMs, setNowMs] = useState(() => Date.now()); // drives the clue countdown
  const spectateRef = useRef(false); // remember join mode so a reconnect rejoins the same way

  const rc = useReconnect(() => connect(spectateRef.current), () => setJoined(false));

  function send(o: unknown) {
    if (st?.spectator) return; // spectators are read-only
    wsRef.current?.send(JSON.stringify(o));
  }

  function connect(spectate = false) {
    if (wsRef.current) return; // one socket per instance — block double-join
    spectateRef.current = spectate;
    const s = parseInt(stake, 10);
    if (!spectate && (!Number.isFinite(s) || s <= 0)) {
      setError("Enter a positive stake.");
      return;
    }
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/codenames`);
    wsRef.current = ws;
    ws.onopen = () => {
      const join: Record<string, unknown> = { type: "join", stake: s, name: session.username };
      if (spectate) join.spectate = true;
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
        guessPendingRef.current = false;
        setGuessPending(false);
        return;
      }
      setError("");
      // Any fresh state from the server clears the in-flight guess guard.
      guessPendingRef.current = false;
      setGuessPending(false);
      const next = data as CNState;
      // Wallet pill: your stake is at risk while you're seated on a team and the pot hasn't settled.
      const settle = next.settle ?? null;
      const seated = next.your_team != null;
      syncWallet(
        seated && next.phase !== "gameover" && !settle ? -(next.stake ?? 0) : null,
        settle?.audit_id ?? (next.phase === "gameover" ? "over" : null),
      );
      setSt(next);

      // Reset per-turn clue inputs when a fresh clue phase opens for me.
      if (next.phase === "clue" && prevPhaseRef.current !== "clue") {
        setClueWord("");
        setClueNum(1);
      }

      // Assassin flash on transition into gameover via assassin.
      if (next.phase === "gameover" && prevPhaseRef.current !== "gameover" && next.assassin_hit) {
        setAssassinFlash(true);
        setTimeout(() => setAssassinFlash(false), 1100);
      }

      // Celebrate/flash my settle once, when it first arrives.
      if (next.phase === "gameover" && next.settle && !settledRef.current) {
        settledRef.current = true;
        const share = next.settle.share ?? 0;
        const net = next.settle.net;
        if (next.assassin_hit && net <= 0) celebrate(false);
        else celebrate(share > 0 ? true : net < 0 ? false : null);
      }
      if (next.phase !== "gameover") settledRef.current = false;

      prevPhaseRef.current = next.phase;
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
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Tick once a second during the clue phase so the spymaster countdown updates.
  useEffect(() => {
    if (st?.phase !== "clue" || !st?.clue_deadline) return;
    setNowMs(Date.now());
    const t = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [st?.phase, st?.clue_deadline]);

  // ── join screen ─────────────────────────────────────────────────────────
  if (!joined || !st) {
    return (
      <div className="center cn-join">
        <h1>🔤 Codenames</h1>
        <p className="muted cn-howto">
          Two teams — <b className="cn-red-txt">RED</b> vs <b className="cn-blue-txt">BLUE</b>.
          Each team's <b>spymaster</b> sees a secret key and gives one-word clues with a
          number; their guessers tap the matching word cards. Reveal your team's words to
          win — but avoid the lone <b>💀 assassin</b>, which loses the game instantly. The
          stake pot goes to the winning team.
        </p>
        <p className="muted">Joining as <b>{session.username}</b>. Need 2+ players per team, each with a spymaster.</p>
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
          <button onClick={() => connect(false)}>Sit at table</button>
          <button onClick={() => connect(true)}>👁 Spectate</button>
          <button onClick={onBack}>← Back</button>
        </div>
        {error && <p className="muted">⚠️ {error}</p>}
      </div>
    );
  }

  const cur: CNState = st; // non-null capture for use inside helper closures
  const youId = st.you;
  const spectating = !!st.spectator;
  const watchers = st.spectators ?? [];
  const isSpymaster = st.your_role === "spymaster";
  const myTurn = st.turn_team === st.your_team;
  const onTurnSpymaster = isSpymaster && myTurn && st.phase === "clue";
  const onTurnGuesser = st.your_role === "guesser" && myTurn && st.phase === "guessing";

  // ── setup lobby ───────────────────────────────────────────────────────────
  if (st.phase === "setup") {
    const valid = TEAMS.every(
      (t) => st.teams[t].length >= 2 && st.teams[t].some((p) => p.is_spymaster),
    );
    return (
      <div className="cn">
        <header className="topbar">
          <button onClick={onBack}>← Leave</button>
          <h1>🔤 Codenames</h1>
          <span className="balance">Lobby</span>
        </header>

        {st.pot != null && (
          <div className="cn-pot-banner">
            💰 Pot <b>{st.pot.toLocaleString()}</b>
            {st.stake != null && <span className="muted"> · stake {st.stake.toLocaleString()} each</span>}
          </div>
        )}

        {spectating ? (
          <p className="muted cn-spectating">👁 You're spectating — read only. Spymaster keys stay hidden until the game ends.</p>
        ) : (
          <p className="muted cn-howto cn-howto-lobby">
            Pick a team, claim a spymaster seat, then start when both teams have 2+ players
            and a spymaster. Spymasters give clues; everyone else guesses.
          </p>
        )}
        {watchers.length > 0 && (
          <p className="muted cn-watchers">👁 {watchers.length} watching: {watchers.join(", ")}</p>
        )}

        <div className="cn-team-panels">
          {TEAMS.map((team) => {
            const mine = st.your_team === team;
            const hasSpymaster = st.teams[team].some((p) => p.is_spymaster);
            return (
              <div key={team} className={`cn-team-panel cn-${team} ${mine ? "is-mine" : ""}`}>
                <div className="cn-team-head">
                  {TEAM_EMOJI[team]} {TEAM_LABEL[team]}
                  <span className="cn-team-count">{st.teams[team].length}</span>
                </div>
                <ul className="cn-roster">
                  {st.teams[team].length === 0 && <li className="muted cn-empty">No players yet</li>}
                  {st.teams[team].map((p) => (
                    <li key={p.pid} className={p.is_you ? "you" : ""}>
                      {p.is_spymaster ? "👁 " : "• "}
                      {p.name}
                      {p.is_you ? " (you)" : ""}
                    </li>
                  ))}
                </ul>
                <div className="cn-team-actions">
                  <button
                    className="cn-join-btn"
                    disabled={mine || spectating}
                    onClick={() => send({ type: "set_team", team })}
                  >
                    {mine ? "On this team" : `Join ${TEAM_LABEL[team]}`}
                  </button>
                  <button
                    className="cn-spy-btn"
                    disabled={!mine || isSpymaster || hasSpymaster || spectating}
                    onClick={() => send({ type: "set_spymaster" })}
                  >
                    {mine && isSpymaster ? "You're spymaster 👁" : "Claim spymaster 👁"}
                  </button>
                </div>
              </div>
            );
          })}
        </div>

        {!spectating && (
          <div className="cf-actions cn-lobby-controls">
            <button onClick={() => send({ type: "auto_teams" })}>🎲 Randomize teams</button>
            <button className="cn-start" disabled={!valid} onClick={() => send({ type: "start" })}>
              Start game
            </button>
          </div>
        )}
        {!spectating && !valid && (
          <p className="muted cn-valid-hint">Both teams need 2+ players and a spymaster to start.</p>
        )}
        <div className="cf-actions cn-lobby-controls">
          <InviteButton session={session} />
        </div>
        {error && <p className="muted">⚠️ {error}</p>}
      </div>
    );
  }

  // ── in-game / gameover ────────────────────────────────────────────────────
  const gameover = st.phase === "gameover";
  const key = st.key ?? st.full_key; // spymaster sees during play; everyone at gameover
  const clueRemaining =
    !gameover && cur.phase === "clue" && cur.clue_deadline
      ? Math.max(0, Math.ceil(cur.clue_deadline - nowMs / 1000))
      : null;

  function cardClass(card: CNCard, idx: number): string {
    const classes = ["cn-card"];
    if (card.revealed || gameover) {
      const col = card.color;
      classes.push("cn-revealed");
      if (col) classes.push(`cn-c-${col}`);
      if (gameover && !card.revealed) classes.push("cn-unhit"); // revealed-at-end but never tapped
    } else {
      classes.push("cn-hidden");
      // Spymasters get a subtle key tint on unrevealed cards.
      if (key && key[idx]) classes.push(`cn-tint-${key[idx]}`);
    }
    if (onTurnGuesser && !card.revealed) classes.push("cn-clickable");
    return classes.join(" ");
  }

  function turnBanner(): string {
    if (gameover) return "";
    const team = cur.turn_team;
    if (!team) return "";
    const tl = TEAM_LABEL[team];
    if (cur.phase === "clue") return `${TEAM_EMOJI[team]} ${tl}'s spymaster is thinking…`;
    if (cur.phase === "guessing" && cur.clue) {
      return `🔊 ${cur.clue.word.toUpperCase()}, ${cur.clue.number} — ${cur.clue.guesses_left} guess${
        cur.clue.guesses_left === 1 ? "" : "es"
      } left`;
    }
    return `${TEAM_EMOJI[team]} ${tl}'s turn`;
  }

  return (
    <div className={`cn cn-board-view cn-turn-${st.turn_team ?? "none"}`}>
      {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
      {assassinFlash && <div className="cn-assassin-flash" aria-hidden />}

      <header className="topbar">
        <button onClick={onBack}>← Leave</button>
        <h1>🔤 Codenames</h1>
        <span className="balance">
          {gameover ? "Game over" : st.phase === "clue" ? "Clue" : "Guessing"}
        </span>
      </header>

      {/* score chips */}
      <div className="cn-scorebar">
        {TEAMS.map((team) => (
          <div
            key={team}
            className={`cn-chip cn-chip-${team} ${st.turn_team === team && !gameover ? "active" : ""}`}
          >
            {TEAM_EMOJI[team]} {TEAM_LABEL[team]}
            <span className="cn-chip-num">{st.remaining[team]}</span>
          </div>
        ))}
        {st.pot != null && <div className="cn-chip cn-chip-pot">💰 {st.pot.toLocaleString()}</div>}
      </div>

      {/* turn banner */}
      {!gameover && (
        <div className={`cn-turn-banner cn-tb-${st.turn_team ?? "none"}`}>{turnBanner()}</div>
      )}

      {/* spymaster clue countdown — turn auto-skips at 0 so nobody can stall */}
      {clueRemaining !== null && (
        <div className={`cn-clue-timer${clueRemaining <= 30 ? " urgent" : ""}`}>
          ⏱ {Math.floor(clueRemaining / 60)}:{String(clueRemaining % 60).padStart(2, "0")}
          {onTurnSpymaster
            ? " — give your clue!"
            : spectating
              ? " — spymaster on the clock"
              : isSpymaster
                ? " — your clue is due"
                : " — spymaster on the clock"}
        </div>
      )}

      {/* gameover banner */}
      {gameover && (
        <div className="cn-gameover">
          {st.winner ? (
            <div className={`cn-winner-banner cn-${st.winner}`}>
              {st.assassin_hit ? "💀 " : "🏆 "}
              {TEAM_EMOJI[st.winner]} {TEAM_LABEL[st.winner]} wins
              {st.assassin_hit ? " — assassin struck!" : "!"}
              {st.your_team === st.winner ? " 🎉 (your team)" : ""}
            </div>
          ) : (
            <div className="cn-winner-banner cn-aborted">Game ended — no result.</div>
          )}
          {st.settle && (
            <div className={`cn-settle ${st.settle.net >= 0 ? "win" : "loss"}`}>
              🧾 Your settle:{" "}
              <b>
                {st.settle.net >= 0 ? "+" : ""}
                {st.settle.net.toLocaleString()}
              </b>
              {st.settle.share != null && st.settle.share > 0 && (
                <span className="muted"> · share {st.settle.share.toLocaleString()}</span>
              )}
              {st.settle.audit_id && <span className="muted"> · {st.settle.audit_id}</span>}
            </div>
          )}
          <div className="cn-gameover-actions">
            {!spectating && (
              <button className="cn-start" onClick={() => send({ type: "back_to_lobby" })}>
                ↩ Play again (same group)
              </button>
            )}
            <button onClick={onBack}>Leave</button>
          </div>
          <p className="muted cn-rematch-hint">
            Back to the lobby — pick teams again. Everyone is charged the stake
            when the next game starts.
          </p>
        </div>
      )}

      {/* the 5x5 word grid */}
      <div className="cn-grid" role="grid" aria-label="Codenames board">
        {st.board.map((card, idx) => {
          const clickable = onTurnGuesser && !card.revealed && !guessPending;
          return (
            <button
              key={`${card.word}-${idx}`}
              className={cardClass(card, idx)}
              disabled={!clickable}
              onClick={
                clickable
                  ? () => {
                      guessPendingRef.current = true;
                      setGuessPending(true);
                      send({ type: "guess", index: idx });
                    }
                  : undefined
              }
              aria-label={card.word}
            >
              <span className="cn-card-word">{card.word}</span>
            </button>
          );
        })}
      </div>

      {/* spymaster clue input on their turn */}
      {onTurnSpymaster && (
        <div className="cn-clue-form">
          <input
            type="text"
            maxLength={40}
            placeholder="One-word clue…"
            value={clueWord}
            onChange={(e) => setClueWord(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && clueWord.trim()) send({ type: "clue", word: clueWord.trim(), number: clueNum });
            }}
          />
          <div className="cn-num-stepper">
            <button aria-label="Decrease" onClick={() => setClueNum((n) => Math.max(0, n - 1))}>−</button>
            <span className="cn-num-val">{clueNum}</span>
            <button aria-label="Increase" onClick={() => setClueNum((n) => Math.min(9, n + 1))}>+</button>
          </div>
          <button
            className="cn-give-clue"
            disabled={!clueWord.trim()}
            onClick={() => send({ type: "clue", word: clueWord.trim(), number: clueNum })}
          >
            Give Clue
          </button>
        </div>
      )}

      {/* guesser pass on their turn */}
      {onTurnGuesser && (
        <div className="cf-actions cn-guess-controls">
          <span className="muted">Tap a card to guess, or</span>
          <button onClick={() => send({ type: "pass" })}>Pass ⏭</button>
        </div>
      )}

      {/* spectator / off-turn note */}
      {!gameover && !onTurnSpymaster && !onTurnGuesser && (
        <p className="muted cn-waiting">
          {spectating
            ? "👁 Spectating — keys are hidden until the game ends."
            : isSpymaster
              ? "You see the key. Waiting for the other team / your guessers…"
              : myTurn
                ? "Your spymaster is choosing a clue…"
                : "Other team's turn — sit tight."}
        </p>
      )}
      {watchers.length > 0 && (
        <p className="muted cn-watchers">👁 {watchers.length} watching: {watchers.join(", ")}</p>
      )}

      {/* teams + log */}
      <div className="cn-footer">
        <div className="cn-team-rosters">
          {TEAMS.map((team) => (
            <div key={team} className={`cn-mini-roster cn-${team}`}>
              <div className="cn-mini-head">
                {TEAM_EMOJI[team]} {TEAM_LABEL[team]} <span className="cn-team-count">{st.remaining[team]}</span>
              </div>
              <ul>
                {st.teams[team].map((p) => (
                  <li key={p.pid} className={p.pid === youId ? "you" : ""}>
                    {p.is_spymaster ? "👁 " : "• "}
                    {p.name}
                    {p.pid === youId ? " (you)" : ""}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
        {st.log.length > 0 && (
          <div className="cn-log">
            <h3>Log</h3>
            <ul>
              {st.log.slice(-8).map((line, i) => (
                <li key={i}>{line}</li>
              ))}
            </ul>
          </div>
        )}
      </div>

      {error && <p className="muted">⚠️ {error}</p>}
    </div>
  );
}
