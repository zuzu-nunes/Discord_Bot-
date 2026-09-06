import { useEffect, useRef, useState } from "react";
import type { Session } from "../../discord";
import { celebrate } from "../../effects";
import { playSound, playSoundThrottled } from "../../sounds";
import { BuffBanner, type BuffInfo } from "../../components/BuffBanner";
import { Avatar } from "../../components/Avatar";
import { useWalletSync } from "../../walletSync";
import { useReconnect } from "../../components/useReconnect";
import { ReconnectOverlay } from "../../components/ReconnectOverlay";
import { InviteButton } from "../../components/InviteButton";
import "./wavelength.css";

// ── server payload shapes (utils/wavelength_table.py state_for) ──────────────
type Mode = "ffa" | "teams";
interface WLPlayer {
  pid: string;
  name: string;
  uid: number;
  is_psychic: boolean;
  guessed: boolean;
  countered: boolean;
  session_bucks: number;
  points: number;
  team: number | null;
}
interface WLResult {
  pid: string;
  name: string;
  uid: number;
  guess: number | null;
  dist: number | null;
  band: string | null;
  zone: number;
  counter_side: string | null;
  counter_ok: boolean | null;
  points: number;
  bucks: number;
  team?: number;
  buff?: BuffInfo | null;
}
interface WLReveal {
  round_no: number;
  mode: Mode;
  card: { left: string; right: string };
  target: number;
  clue: string;
  psychic: { pid: string; name: string; uid: number; bucks: number; team?: number } | null;
  results: WLResult[];
  team_round?: {
    team: number; locked_dial: number; zone: number;
    team_call: string | null; call_ok: boolean; catch_up: boolean;
    team_points: [number, number];
  };
  bonuses: { pid: string; uid: number; name: string; bucks: number }[];
  sudden_death?: boolean;
  gameover?: WLWinner | null;
}
interface WLWinner {
  kind: "player" | "team";
  pid?: string; name?: string; uid?: number;
  team?: number; names?: string[];
  points: number;
}
interface WLState {
  state: "waiting" | "clue" | "guessing" | "counter" | "reveal" | "gameover";
  mode: Mode;
  match_target: number;
  round_no: number;
  you: string;
  players: WLPlayer[];
  can_start: boolean;
  your_role: "psychic" | "guesser";
  team_points?: [number, number];
  your_team?: number | null;
  active_team?: number;
  card?: { left: string; right: string };
  clue?: string | null;
  target?: number; // psychic only
  rerolls_left?: number; // psychic only, during the clue phase
  your_guess?: number | null;
  can_edit?: boolean;
  shared_dial?: number;
  can_move?: boolean;
  counter?: { you_vote: boolean; your_call: string | null; your_guess: number | null; locked_dial: number | null };
  last?: WLReveal;
  winner?: WLWinner | null;
  // cog-injected extras (clue timer + notice)
  clue_deadline?: number | null; // unix seconds the clue expires
  guess_deadline?: number | null; // unix seconds the guess window expires
  notice?: string | null;
  spectator?: boolean;       // this connection is a read-only watcher
  spectators?: string[];     // names of everyone watching
  avatars?: Record<string, string>; // uid -> avatar url
}

/** "m:ss" countdown to a unix-seconds deadline, ticking locally. */
function ClueTimer({ deadline }: { deadline: number }) {
  const [, force] = useState(0);
  useEffect(() => {
    const id = window.setInterval(() => force((n) => n + 1), 500);
    return () => window.clearInterval(id);
  }, []);
  const left = Math.max(0, Math.round(deadline - Date.now() / 1000));
  const m = Math.floor(left / 60);
  const s = String(left % 60).padStart(2, "0");
  return (
    <span className={`wl-timer${left <= 15 ? " urgent" : ""}`}>⏱ {m}:{s}</span>
  );
}

// The authentic 2|3|4|3|2 wedge (mirror of utils/wavelength_table.ZONES).
// Drawn as five discrete labeled slices around the target, like the device.
const WEDGE: { lo: number; hi: number; pts: number }[] = [
  { lo: -20, hi: -12, pts: 2 },
  { lo: -12, hi: -4, pts: 3 },
  { lo: -4, hi: 4, pts: 4 },
  { lo: 4, hi: 12, pts: 3 },
  { lo: 12, hi: 20, pts: 2 },
];
const ZONE_COLOR: Record<number, string> = { 4: "#f2c94c", 3: "#e07a4d", 2: "#2f9ec9" };
const BAND_COLOR: Record<string, string> = {
  bullseye: "#f2c94c", hot: "#e07a4d", warm: "#2f9ec9", cold: "#8a8f98",
};
const BAND_LABEL: Record<string, string> = {
  bullseye: "🎯 Bullseye", hot: "🔥 Hot", warm: "🌤️ Warm", cold: "❄️ Cold",
};
const TEAM_NAME = ["🔵 Blue", "🔴 Red"];
const TEAM_CLASS = ["blue", "red"];

// ── gauge geometry (semicircle spanning 180°→0°, value 0=left, 100=right) ────
const GW = 360; // viewbox width
const GH = 200; // viewbox height
const CX = GW / 2;
const CY = GH - 18; // baseline
const R = 150; // outer radius
const R_IN = 92; // inner radius (band ring)

function valToAngle(v: number): number {
  // 0 → 180° (left), 100 → 0° (right). Returned in radians.
  const deg = 180 - (Math.max(0, Math.min(100, v)) / 100) * 180;
  return (deg * Math.PI) / 180;
}
function pt(angleRad: number, radius: number) {
  return { x: CX + radius * Math.cos(angleRad), y: CY - radius * Math.sin(angleRad) };
}
// SVG arc path for a band wedge between value lo..hi across the ring.
function wedgePath(lo: number, hi: number): string {
  const a0 = valToAngle(lo);
  const a1 = valToAngle(hi);
  const o0 = pt(a0, R);
  const o1 = pt(a1, R);
  const i1 = pt(a1, R_IN);
  const i0 = pt(a0, R_IN);
  return [
    `M ${o0.x.toFixed(2)} ${o0.y.toFixed(2)}`,
    `A ${R} ${R} 0 0 1 ${o1.x.toFixed(2)} ${o1.y.toFixed(2)}`,
    `L ${i1.x.toFixed(2)} ${i1.y.toFixed(2)}`,
    `A ${R_IN} ${R_IN} 0 0 0 ${i0.x.toFixed(2)} ${i0.y.toFixed(2)}`,
    "Z",
  ].join(" ");
}

function initials(name: string): string {
  const parts = name.trim().split(/\s+/);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return name.slice(0, 2).toUpperCase();
}

/** Semicircular gauge. Renders the 2|3|4|3|2 wedge (when target is known), a
 *  movable needle, and per-player markers at reveal. */
function Gauge({
  left,
  right,
  target,
  needle,
  markers,
  interactive,
  onChange,
  reveal,
}: {
  left: string;
  right: string;
  target?: number | null;
  needle?: number | null;
  markers?: { value: number; name: string; you: boolean }[];
  interactive?: boolean;
  onChange?: (v: number) => void;
  reveal?: boolean;
}) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const dragging = useRef(false);

  function fromEvent(clientX: number, clientY: number) {
    const svg = svgRef.current;
    if (!svg) return;
    const rect = svg.getBoundingClientRect();
    // Map client coords into viewbox coords.
    const vx = ((clientX - rect.left) / rect.width) * GW;
    const vy = ((clientY - rect.top) / rect.height) * GH;
    const dx = vx - CX;
    const dy = CY - vy;
    let deg = (Math.atan2(dy, dx) * 180) / Math.PI; // 180=left .. 0=right
    deg = Math.max(0, Math.min(180, deg));
    const v = Math.round(((180 - deg) / 180) * 100);
    onChange?.(Math.max(0, Math.min(100, v)));
  }

  const needleAngle = needle != null ? valToAngle(needle) : null;
  const needleTip = needleAngle != null ? pt(needleAngle, R - 6) : null;

  return (
    <div className="wl-gauge">
      <svg
        ref={svgRef}
        viewBox={`0 0 ${GW} ${GH}`}
        className={`wl-gauge-svg ${interactive ? "interactive" : ""}`}
        role={interactive ? "slider" : undefined}
        aria-valuemin={interactive ? 0 : undefined}
        aria-valuemax={interactive ? 100 : undefined}
        aria-valuenow={interactive && needle != null ? needle : undefined}
        onPointerDown={
          interactive
            ? (e) => {
                dragging.current = true;
                (e.target as Element).setPointerCapture?.(e.pointerId);
                fromEvent(e.clientX, e.clientY);
              }
            : undefined
        }
        onPointerMove={
          interactive
            ? (e) => {
                if (dragging.current) fromEvent(e.clientX, e.clientY);
              }
            : undefined
        }
        onPointerUp={interactive ? () => (dragging.current = false) : undefined}
      >
        {/* base track */}
        <path
          d={wedgePath(0, 100)}
          fill="var(--surface-3)"
          stroke="var(--border)"
          strokeWidth={1}
        />
        {/* the 2|3|4|3|2 wedge (only when target is known) */}
        {target != null &&
          WEDGE.map((z, i) => {
            const lo = target + z.lo;
            const hi = target + z.hi;
            if (hi <= 0 || lo >= 100) return null; // fully off the dial
            const mid = (Math.max(0, lo) + Math.min(100, hi)) / 2;
            const lp = pt(valToAngle(mid), (R + R_IN) / 2);
            return (
              <g key={i} className={reveal ? "wl-wedge-reveal" : ""} style={reveal ? { animationDelay: `${i * 90}ms` } : undefined}>
                <path d={wedgePath(lo, hi)} fill={ZONE_COLOR[z.pts]} opacity={0.9}
                  stroke="rgba(0,0,0,0.35)" strokeWidth={0.8} />
                <text x={lp.x} y={lp.y + 5} textAnchor="middle" fontSize={15} fontWeight={800}
                  fill={z.pts === 4 ? "#3a2f08" : "#fff"} pointerEvents="none">
                  {z.pts}
                </text>
              </g>
            );
          })}
        {/* target center line */}
        {target != null && (
          <line
            className={reveal ? "wl-target-reveal" : ""}
            x1={pt(valToAngle(target), R_IN).x}
            y1={pt(valToAngle(target), R_IN).y}
            x2={pt(valToAngle(target), R).x}
            y2={pt(valToAngle(target), R).y}
            stroke="#fff"
            strokeWidth={2}
          />
        )}
        {/* per-player markers (reveal) */}
        {markers?.map((m, i) => {
          const p = pt(valToAngle(m.value), (R + R_IN) / 2);
          return (
            <g key={i} className="wl-marker" style={reveal ? { animationDelay: `${450 + i * 140}ms` } : undefined}>
              <circle cx={p.x} cy={p.y} r={13} fill={m.you ? "var(--accent)" : "var(--surface)"} stroke="#fff" strokeWidth={1.5} />
              <text x={p.x} y={p.y + 4} textAnchor="middle" fontSize={11} fontWeight={700} fill="#fff">
                {initials(m.name)}
              </text>
            </g>
          );
        })}
        {/* needle */}
        {needleTip && (
          <g className="wl-needle">
            <line x1={CX} y1={CY} x2={needleTip.x} y2={needleTip.y} stroke="var(--accent)" strokeWidth={4} strokeLinecap="round" />
            <circle cx={CX} cy={CY} r={9} fill="var(--accent)" stroke="#fff" strokeWidth={1.5} />
          </g>
        )}
      </svg>
      <div className="wl-gauge-labels">
        <span className="wl-concept left">◀ {left}</span>
        <span className="wl-concept right">{right} ▶</span>
      </div>
    </div>
  );
}

/** LEFT/RIGHT counter-call buttons (shared by both modes). */
function CounterButtons({ call, onCall }: { call: string | null; onCall: (s: "left" | "right") => void }) {
  return (
    <div className="wl-counter-row">
      <button className={`wl-counter-btn${call === "left" ? " active" : ""}`} onClick={() => onCall("left")}>
        ◀ Target is LEFT
      </button>
      <button className={`wl-counter-btn${call === "right" ? " active" : ""}`} onClick={() => onCall("right")}>
        Target is RIGHT ▶
      </button>
    </div>
  );
}

export function Wavelength({ session, onBack }: { session: Session; onBack: () => void }) {
  const [joined, setJoined] = useState(false);
  const [st, setSt] = useState<WLState | null>(null);
  const [error, setError] = useState("");
  const [dial, setDial] = useState(50); // local needle while guessing
  const [clueText, setClueText] = useState("");
  const syncWallet = useWalletSync();
  const wsRef = useRef<WebSocket | null>(null);
  const lastRevealRound = useRef(-1);
  const lastRoundSeen = useRef(-1);
  const lastDialSent = useRef(0);
  const lastLocalMove = useRef(0);          // teams: when I last touched the dial
  const dialFlushTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const gameoverSeen = useRef(false);
  const spectateRef = useRef(false); // remember join mode so a reconnect rejoins the same way

  const rc = useReconnect(() => connect(spectateRef.current), () => setJoined(false));

  function send(o: unknown) {
    if (st?.spectator) return; // spectators are read-only
    wsRef.current?.send(JSON.stringify(o));
  }

  function connect(spectate = false) {
    spectateRef.current = spectate;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/wavelength`);
    wsRef.current = ws;
    ws.onopen = () => {
      const join: Record<string, unknown> = { type: "join", name: session.username };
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
        return;
      }
      setError("");
      const next = data as WLState;
      // Wallet pill: rewards are house-funded and banked each reveal (no stake
      // at risk), so just refresh the balance once per scored round.
      syncWallet(null, next.last ? `wl-${next.last.round_no}` : null);
      setSt(next);
      // Reset per-round local UI when a fresh round opens.
      if (next.state === "clue" && next.round_no !== lastRoundSeen.current) {
        lastRoundSeen.current = next.round_no;
        setClueText("");
        setDial(50);
        gameoverSeen.current = false;
      }
      // Confetti / flash once per reveal, based on MY outcome this round.
      if ((next.state === "reveal" || next.state === "gameover") && next.last &&
          next.last.round_no !== lastRevealRound.current) {
        lastRevealRound.current = next.last.round_no;
        playSoundThrottled("deal", 200);
        const youId = next.you;
        const isPsychic = next.last.psychic?.pid === youId;
        if (isPsychic) {
          celebrate((next.last.psychic?.bucks ?? 0) > 0 ? true : null);
        } else {
          const mine = next.last.results.find((r) => r.pid === youId);
          if (mine) celebrate(mine.bucks > 0 ? true : false);
        }
      }
      // Match-win fanfare if I'm on the podium.
      if (next.state === "gameover" && next.winner && !gameoverSeen.current) {
        gameoverSeen.current = true;
        const w = next.winner;
        const meWon = w.kind === "player"
          ? w.pid === next.you
          : next.players.find((p) => p.pid === next.you)?.team === w.team;
        if (meWon) playSound("bigwin");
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
      if (dialFlushTimer.current) clearTimeout(dialFlushTimer.current);
      try {
        wsRef.current?.send(JSON.stringify({ type: "leave" }));
        wsRef.current?.close();
      } catch {
        /* ignore */
      }
    };
  }, []);

  // Teams: follow the SHARED dial from the server so every driver sees the same
  // needle. We only adopt the server value when I haven't just moved it myself
  // (a 250ms grace window), so my own drag never gets yanked back mid-gesture.
  useEffect(() => {
    if (!st || st.state !== "guessing" || st.mode !== "teams" || !st.can_move) return;
    if (typeof st.shared_dial !== "number") return;
    if (performance.now() - lastLocalMove.current < 250) return;
    setDial(st.shared_dial);
  }, [st?.shared_dial, st?.state, st?.mode, st?.can_move]); // eslint-disable-line react-hooks/exhaustive-deps

  /** Teams: drag the SHARED dial — throttled live broadcast with a trailing
   *  flush so the FINAL position is never dropped (otherwise the server — and
   *  the value that gets locked — lags behind what the driver sees). */
  function moveSharedDial(v: number) {
    setDial(v);
    lastLocalMove.current = performance.now();
    if (dialFlushTimer.current) {
      clearTimeout(dialFlushTimer.current);
      dialFlushTimer.current = null;
    }
    const now = performance.now();
    if (now - lastDialSent.current > 80) {
      lastDialSent.current = now;
      send({ type: "dial", value: v });
    } else {
      // Within the throttle window — schedule the latest value to land shortly.
      dialFlushTimer.current = setTimeout(() => {
        lastDialSent.current = performance.now();
        dialFlushTimer.current = null;
        send({ type: "dial", value: v });
      }, 90);
    }
  }

  // ── join screen ───────────────────────────────────────────────────────────
  if (!joined || !st) {
    return (
      <div className="center">
        <h1>🌈 Wavelength</h1>
        <p className="muted wl-howto">
          One player is the <b>Psychic</b> — they see a hidden target on a 0–100
          dial between two opposing ideas and write a one-word-ish clue (no
          numbers!). Everyone else dials in where they think it lands, then
          calls whether the truth sits <b>left or right</b> of their guess.
          Zone points (2|3|4|3|2) race to 10 — and Bucks flow the whole way.
          Switch to <b>team mode</b> in the lobby for the full board-game
          experience: one shared dial, opposing team steals.
        </p>
        <p className="muted">Joining as <b>{session.username}</b>. Need 2+ players to start (4+ for teams).</p>
        <div className="cf-actions">
          <button onClick={() => connect(false)}>Sit at table</button>
          <button onClick={() => connect(true)}>👁 Spectate</button>
          <button onClick={onBack}>← Back</button>
        </div>
        {error && <p className="muted">⚠️ {error}</p>}
      </div>
    );
  }

  const youId = st.you;
  const spectating = !!st.spectator;
  const isPsychic = !spectating && st.your_role === "psychic";
  const teams = st.mode === "teams";
  const card = st.card ?? st.last?.card;
  const left = card?.left ?? "—";
  const right = card?.right ?? "—";
  const me = st.players.find((p) => p.pid === youId);
  const youGuessed = me?.guessed ?? false;
  const inLobby = st.state === "waiting" || st.state === "gameover";

  const headerNote =
    st.state === "waiting" ? "Lobby"
    : st.state === "gameover" ? "Match over"
    : `Round ${st.round_no}`;

  return (
    <div className="wl">
      {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
      <header className="topbar">
        <button onClick={onBack}>← Leave</button>
        <h1>🌈 Wavelength</h1>
        <span className="balance">{teams ? "👥 " : ""}{headerNote}</span>
      </header>

      {/* Teams: the big A-vs-B score strip rides above everything. */}
      {teams && st.team_points && (
        <div className="wl-teamscore">
          {[0, 1].map((t) => (
            <div key={t} className={`wl-teamscore-side ${TEAM_CLASS[t]}${st.active_team === t ? " active" : ""}`}>
              <span className="wl-ts-name">{TEAM_NAME[t]}</span>
              <span className="wl-ts-pts">{st.team_points![t]}</span>
              <span className="wl-ts-target">/ {st.match_target}</span>
            </div>
          ))}
        </div>
      )}

      <div className="wl-body">
        <div className="wl-main">
          {/* Spectator banner + watcher count */}
          {spectating && <p className="wl-spectating">👁 You're spectating — read only.</p>}
          {!!st.spectators?.length && (
            <p className="wl-watchers">👁 {st.spectators.length} watching: {st.spectators.join(", ")}</p>
          )}

          {/* Server notice (e.g. clue timer expired) */}
          {st.notice && <p className="wl-notice">{st.notice}</p>}

          {/* ── WAITING / GAMEOVER lobby controls ── */}
          {st.state === "waiting" && (
            <div className="wl-center-block">
              <p className="muted">
                {!st.can_start
                  ? teams
                    ? "Team mode needs 2+ players per team — recruit or rebalance below."
                    : "Waiting for at least 2 players…"
                  : "Ready when you are. The Psychic seat rotates each round."}
              </p>
              {!spectating && (
                <div className="cf-actions">
                  <InviteButton session={session} />
                </div>
              )}
            </div>
          )}

          {/* ── GAMEOVER podium ── */}
          {st.state === "gameover" && st.winner && (
            <div className="wl-center-block">
              <h2 className="wl-victory">
                🏆 {st.winner.kind === "team"
                  ? `${TEAM_NAME[st.winner.team!]} wins the match!`
                  : `${st.winner.name} wins the match!`}
              </h2>
              <p className="muted">
                {st.winner.points} points
                {st.winner.kind === "team" && st.winner.names ? ` — ${st.winner.names.join(", ")}` : ""}
                {" "}· match bonus paid 💰
              </p>
            </div>
          )}

          {/* Mode picker — lobby only */}
          {inLobby && !spectating && (
            <div className="wl-mode-row" role="radiogroup" aria-label="Game mode">
              <button
                className={`wl-mode-btn${!teams ? " active" : ""}`}
                role="radio" aria-checked={!teams}
                onClick={() => send({ type: "mode", mode: "ffa" })}
              >
                🎯 Free-for-all
                <small>Everyone guesses · own dial · 2+ players</small>
              </button>
              <button
                className={`wl-mode-btn${teams ? " active" : ""}`}
                role="radio" aria-checked={teams}
                onClick={() => send({ type: "mode", mode: "teams" })}
              >
                👥 Teams
                <small>One shared dial · L/R steals · 2+ per team</small>
              </button>
            </div>
          )}

          {/* Shuffle teams — re-roll a balanced random split (teams lobby only) */}
          {teams && inLobby && !spectating && (
            <div className="cf-actions wl-shuffle-row">
              <button className="wl-shuffle" onClick={() => send({ type: "shuffle_teams" })}>
                🎲 Shuffle teams
              </button>
            </div>
          )}

          {/* ── CLUE (psychic writes) ── */}
          {st.state === "clue" && (
            <>
              {isPsychic ? (
                <>
                  <p className="wl-role">
                    🔮 You're the Psychic — sell this target without saying a number.
                    {st.clue_deadline ? <> <ClueTimer deadline={st.clue_deadline} /></> : null}
                  </p>
                  <p className="muted wl-mute-note">
                    🔇 You're muted in voice {teams ? "until the clue is out." : "until everyone locks in their guess."}
                  </p>
                  <Gauge left={left} right={right} target={st.target} />
                  <div className="wl-reroll-row">
                    <button
                      className="wl-reroll-btn"
                      disabled={(st.rerolls_left ?? 0) <= 0}
                      onClick={() => send({ type: "reroll" })}
                      title="Don't like this spectrum? Draw a new one (the target stays the same)."
                    >
                      🎲 Reroll spectrum{(st.rerolls_left ?? 0) > 0 ? ` (${st.rerolls_left} left)` : " (none left)"}
                    </button>
                  </div>
                  <div className="wl-clue-form">
                    <input
                      type="text"
                      maxLength={120}
                      placeholder="Your clue (no digits, no left/right/middle)…"
                      value={clueText}
                      onChange={(e) => setClueText(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && clueText.trim()) send({ type: "clue", text: clueText.trim() });
                      }}
                    />
                    <button disabled={!clueText.trim()} onClick={() => send({ type: "clue", text: clueText.trim() })}>
                      Submit clue
                    </button>
                  </div>
                  <p className="muted wl-charcount">{clueText.length}/120</p>
                </>
              ) : (
                <div className="wl-center-block">
                  <Gauge left={left} right={right} />
                  <p className="muted">
                    🔮 {st.players.find((p) => p.is_psychic)?.name ?? "The Psychic"} is thinking of a clue…
                    {st.clue_deadline ? <> <ClueTimer deadline={st.clue_deadline} /></> : null}
                  </p>
                </div>
              )}
            </>
          )}

          {/* ── GUESSING ── */}
          {st.state === "guessing" && (
            <>
              <p className="wl-clue">
                📡 Clue: <b>{st.clue}</b>
                {st.guess_deadline ? <> <ClueTimer deadline={st.guess_deadline} /></> : null}
              </p>
              {isPsychic ? (
                <div className="wl-center-block">
                  <Gauge left={left} right={right} target={st.target}
                    needle={teams ? st.shared_dial : undefined} />
                  <p className="muted">
                    {teams
                      ? "Your team is turning the dial — poker face time."
                      : "🔇 Still muted — your clue's out, waiting for everyone to lock in."}
                  </p>
                </div>
              ) : teams ? (
                st.can_move ? (
                  <>
                    <Gauge left={left} right={right} needle={dial} interactive onChange={moveSharedDial} />
                    <p className="muted">🎚 The whole team shares this dial — talk it out, then lock.</p>
                    <div className="wl-dial-controls">
                      <input
                        type="range" min={0} max={100} value={dial}
                        aria-label="Shared dial position"
                        onChange={(e) => moveSharedDial(parseInt(e.target.value, 10))}
                      />
                      <button onClick={() => {
                        playSound("flip");
                        if (dialFlushTimer.current) { clearTimeout(dialFlushTimer.current); dialFlushTimer.current = null; }
                        send({ type: "dial", value: dial }); // flush final position
                        send({ type: "lock" });               // …then lock exactly that
                      }}>
                        Lock team answer ({dial})
                      </button>
                    </div>
                  </>
                ) : (
                  <div className="wl-center-block">
                    <Gauge left={left} right={right} needle={st.shared_dial ?? 50} />
                    <p className="muted">
                      👀 {TEAM_NAME[st.active_team ?? 0]} team is dialing in… you'll get the LEFT/RIGHT call next.
                    </p>
                  </div>
                )
              ) : spectating ? (
                <div className="wl-center-block">
                  <Gauge left={left} right={right} />
                  <p className="muted">👀 Players are dialing in their guesses…</p>
                </div>
              ) : (
                <>
                  <Gauge left={left} right={right} needle={dial} interactive onChange={setDial} />
                  <div className="wl-dial-controls">
                    <input
                      type="range" min={0} max={100} value={dial}
                      aria-label="Dial position"
                      onChange={(e) => setDial(parseInt(e.target.value, 10))}
                      onKeyDown={(e) => {
                        if (e.key === "ArrowLeft") setDial((d) => Math.max(0, d - 1));
                        if (e.key === "ArrowRight") setDial((d) => Math.min(100, d + 1));
                      }}
                    />
                    <button onClick={() => { playSound("flip"); send({ type: "guess", value: dial }); }}>
                      {youGuessed ? `Update guess (${dial})` : `Lock in (${dial})`}
                    </button>
                  </div>
                  {youGuessed && (
                    <p className="muted">
                      🔒 Locked at {st.your_guess} — you can adjust until everyone locks.
                    </p>
                  )}
                </>
              )}
            </>
          )}

          {/* ── COUNTER (the LEFT/RIGHT call) ── */}
          {st.state === "counter" && st.counter && (
            <>
              <p className="wl-clue">📡 Clue: <b>{st.clue}</b></p>
              {st.counter.you_vote ? (
                <>
                  <Gauge left={left} right={right}
                    needle={teams ? st.counter.locked_dial ?? 50 : st.counter.your_guess ?? 50} />
                  <p className="wl-role">
                    {teams
                      ? `🕵️ ${TEAM_NAME[st.active_team ?? 0]} locked the dial — is the target LEFT or RIGHT of it? Majority call steals a point.`
                      : "🤔 Last call: is the true target LEFT or RIGHT of your locked guess? Correct = +1 pt + Bucks."}
                  </p>
                  <CounterButtons
                    call={st.counter.your_call}
                    onCall={(s) => { playSound("click"); send({ type: "counter", side: s }); }}
                  />
                  {st.counter.your_call && (
                    <p className="muted">Called {st.counter.your_call.toUpperCase()} — you can switch until everyone's in.</p>
                  )}
                </>
              ) : (
                <div className="wl-center-block">
                  <Gauge left={left} right={right}
                    needle={teams ? st.counter.locked_dial ?? 50 : undefined} />
                  <p className="muted">
                    {teams
                      ? `🕵️ ${TEAM_NAME[1 - (st.active_team ?? 0)]} team is making their LEFT/RIGHT call…`
                      : "Counter-calls coming in…"}
                  </p>
                </div>
              )}
            </>
          )}

          {/* ── REVEAL / final round of GAMEOVER ── */}
          {(st.state === "reveal" || st.state === "gameover") && st.last && (
            <>
              <p className="wl-clue">
                📡 Clue: <b>{st.last.clue}</b>
                {st.last.psychic && (
                  <span className="muted">
                    {" "}— 🔮 {st.last.psychic.name} {st.last.psychic.bucks > 0 ? `+${st.last.psychic.bucks}` : "+0"} Bucks
                  </span>
                )}
              </p>
              <Gauge
                left={left}
                right={right}
                target={st.last.target}
                reveal
                needle={st.last.team_round ? st.last.team_round.locked_dial : undefined}
                markers={st.last.results
                  .filter((r) => r.guess != null)
                  .map((r) => ({ value: r.guess!, name: r.name, you: r.pid === youId }))}
              />
              {st.last.team_round && (
                <p className="wl-teamround">
                  {TEAM_NAME[st.last.team_round.team]} scores <b>+{st.last.team_round.zone}</b>
                  {st.last.team_round.zone === 4 ? " — BULLSEYE, no steal allowed!" : ""}
                  {st.last.team_round.team_call && (
                    <>
                      {" · "}{TEAM_NAME[1 - st.last.team_round.team]} called {st.last.team_round.team_call.toUpperCase()}
                      {st.last.team_round.call_ok ? " ✓ steal +1" : " ✗"}
                    </>
                  )}
                  {st.last.team_round.team_call === null && st.last.team_round.zone !== 4 ? " · split vote — no steal" : ""}
                  {st.last.team_round.catch_up ? " · 🔁 catch-up: they keep the turn!" : ""}
                </p>
              )}
              {st.last.sudden_death && (
                <p className="wl-sudden">⚡ SUDDEN DEATH — tied at the top, play on!</p>
              )}
              {(() => {
                const mine = st.last!.results.find((r) => r.pid === youId);
                return mine?.buff ? <BuffBanner buff={mine.buff} /> : null;
              })()}
              <ul className="wl-results">
                {st.last.results.map((r) => (
                  <li key={r.pid} className={r.pid === youId ? "you" : ""}>
                    <span className="wl-r-name">{r.name}{r.pid === youId ? " (you)" : ""}</span>
                    <span className="wl-r-guess">
                      {r.guess != null ? `Guessed ${r.guess}` : r.counter_side ? `Called ${r.counter_side.toUpperCase()}` : "—"}
                    </span>
                    <span className="wl-r-band" style={{ color: r.band ? BAND_COLOR[r.band] : undefined }}>
                      {r.band ? BAND_LABEL[r.band] ?? r.band : r.counter_ok != null ? (r.counter_ok ? "✓ steal" : "✗") : ""}
                      {r.counter_side && r.guess != null && r.counter_ok != null
                        ? ` · ${r.counter_side === "left" ? "◀" : "▶"}${r.counter_ok ? "✓" : "✗"}`
                        : ""}
                    </span>
                    <span className="wl-r-pts">{r.points > 0 ? `+${r.points} pt${r.points > 1 ? "s" : ""}` : ""}</span>
                    <span className={r.bucks > 0 ? "wl-r-bucks win" : "wl-r-bucks"}>{r.bucks > 0 ? `+${r.bucks}` : "+0"}</span>
                  </li>
                ))}
              </ul>
            </>
          )}

          {st.can_start && !spectating && (
            <div className="cf-actions">
              <button onClick={() => send({ type: "start" })}>
                {st.state === "gameover" ? "↩ Play again (same group)" : st.state === "reveal" ? "Next round" : "Start round"}
              </button>
            </div>
          )}
          {error && <p className="muted">⚠️ {error}</p>}
        </div>

        {/* ── players / scoreboard strip ── */}
        <aside className="wl-players">
          <h3>{teams ? "Teams" : `Race to ${st.match_target}`}</h3>
          {(teams ? [0, 1] : [null]).map((teamFilter) => (
            <div key={String(teamFilter)} className={teams ? `wl-team-group ${TEAM_CLASS[teamFilter!]}` : undefined}>
              {teams && (
                <div className="wl-team-head">
                  <span>{TEAM_NAME[teamFilter!]}</span>
                  {inLobby && me?.team === teamFilter && (
                    <button className="wl-switch" onClick={() => send({ type: "team" })}>Switch ⇄</button>
                  )}
                </div>
              )}
              {st.players
                .filter((p) => !teams || p.team === teamFilter)
                .map((p) => (
                  <div key={p.pid} className={`wl-player ${p.guessed && st.state === "guessing" ? "ready" : ""}`}>
                    <span className="wl-p-name">
                      <Avatar url={st.avatars?.[String(p.uid)]} name={p.name} size={20} />{" "}
                      {p.is_psychic ? "🔮 " : ""}
                      {p.name}
                      {p.pid === youId ? " (you)" : ""}
                    </span>
                    <span className="wl-p-status">
                      {st.state === "guessing" && !p.is_psychic && !teams ? (p.guessed ? "🔒" : "…") : ""}
                      {st.state === "counter" && p.countered ? "✓" : ""}
                    </span>
                    {!teams && (
                      <span className="wl-p-pts" title={`${p.points}/${st.match_target} points`}>
                        {p.points}
                        <i className="wl-p-bar"><i style={{ width: `${Math.min(100, (p.points / st.match_target) * 100)}%` }} /></i>
                      </span>
                    )}
                    <span className="wl-p-bucks">{p.session_bucks.toLocaleString()}</span>
                  </div>
                ))}
            </div>
          ))}
        </aside>
      </div>
    </div>
  );
}
