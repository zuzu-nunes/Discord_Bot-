import { useEffect, useRef, useState, useCallback } from "react";
import { createPortal } from "react-dom";
import type { Session } from "../../discord";
import { flashWin, flashLoss } from "../../effects";
import { playSound } from "../../sounds";
import type { DogbowlState, DogbowlPlayer } from "./types";
import { ANIMAL_OPTIONS } from "./types";
import { useReconnect } from "../../components/useReconnect";
import { ReconnectOverlay } from "../../components/ReconnectOverlay";
import { InviteButton } from "../../components/InviteButton";
import "./dogbowl.css";

// ── Shiba Inu mascot SVG (Chinese hanfu attire, offering the bowl) ────────
function ShibaMascot() {
  return (
    <div className="db-shiba-wrap">
      <svg viewBox="0 0 200 220" xmlns="http://www.w3.org/2000/svg" aria-label="Shiba Inu mascot">
        {/* ── Body / robe (red hanfu) ── */}
        <ellipse cx="100" cy="150" rx="52" ry="60" fill="#c0392b" />
        {/* Robe collar gold trim */}
        <path d="M 60 118 Q 100 105 140 118 L 130 135 Q 100 125 70 135 Z" fill="#f39c12" />
        {/* Robe center panel */}
        <path d="M 88 120 L 100 115 L 112 120 L 108 200 L 92 200 Z" fill="#922b21" />
        {/* Left sleeve / arm extending forward with bowl */}
        <g className="db-shiba-paw-wave">
          <path d="M 60 138 Q 30 145 18 160 Q 22 172 35 170 Q 42 162 55 158 L 60 138 Z"
            fill="#c0392b" stroke="#922b21" strokeWidth="1" />
          {/* Paw at end of sleeve */}
          <ellipse cx="22" cy="168" rx="12" ry="9" fill="#e8b4a0" />
          <circle cx="17" cy="163" r="4" fill="#e8b4a0" />
          <circle cx="13" cy="169" r="3.5" fill="#e8b4a0" />
          <circle cx="21" cy="176" r="3.5" fill="#e8b4a0" />
          <circle cx="29" cy="174" r="3.5" fill="#e8b4a0" />
          <circle cx="32" cy="165" r="3.5" fill="#e8b4a0" />
        </g>
        {/* Right sleeve tucked back */}
        <path d="M 140 138 Q 162 148 168 162" stroke="#922b21" strokeWidth="8"
          fill="none" strokeLinecap="round" />
        {/* Gold cuffs */}
        <path d="M 55 155 Q 60 150 65 155 Q 60 162 55 155 Z" fill="#f39c12" />
        {/* Gold sash belt */}
        <rect x="55" y="162" width="90" height="10" rx="4" fill="#f39c12" />

        {/* ── Bowl being held out ── */}
        <g className="db-shiba-bowl">
          {/* Bowl body */}
          <ellipse cx="42" cy="180" rx="28" ry="14" fill="#5d4037" />
          <ellipse cx="42" cy="174" rx="28" ry="10" fill="#795548" />
          {/* Bowl rim */}
          <ellipse cx="42" cy="170" rx="28" ry="7" fill="#8d6e63" stroke="#4e342e" strokeWidth="1.5" />
          {/* Liquid inside */}
          <ellipse cx="42" cy="170" rx="22" ry="5" fill="#1a3a5c" opacity="0.9" />
          {/* Highlight */}
          <ellipse cx="35" cy="168" rx="8" ry="2.5" fill="rgba(255,255,255,0.18)" />
        </g>

        {/* ── Head ── */}
        {/* Main head shape */}
        <ellipse cx="100" cy="82" rx="38" ry="36" fill="#e8a262" />
        {/* Forehead / lighter area */}
        <ellipse cx="100" cy="70" rx="26" ry="22" fill="#f0b87a" />
        {/* Left ear */}
        <polygon points="68,55 58,22 80,42" fill="#e8a262" />
        <polygon points="70,50 62,28 78,42" fill="#e8734a" />
        {/* Right ear */}
        <polygon points="132,55 142,22 120,42" fill="#e8a262" />
        <polygon points="130,50 138,28 122,42" fill="#e8734a" />
        {/* Snout */}
        <ellipse cx="100" cy="96" rx="20" ry="15" fill="#f0b87a" />
        {/* Nose */}
        <ellipse cx="100" cy="90" rx="9" ry="6" fill="#3d1f0e" />
        <ellipse cx="97" cy="88" rx="3" ry="2" fill="rgba(255,255,255,0.3)" />
        {/* Mouth */}
        <path d="M 92 100 Q 100 108 108 100" stroke="#3d1f0e" strokeWidth="1.8"
          fill="none" strokeLinecap="round" />
        {/* Eyes */}
        <ellipse cx="84" cy="76" rx="8" ry="9" fill="#2c1810" />
        <ellipse cx="116" cy="76" rx="8" ry="9" fill="#2c1810" />
        <circle cx="86" cy="73" r="3" fill="white" />
        <circle cx="118" cy="73" r="3" fill="white" />
        <circle cx="87" cy="74" r="1.5" fill="#1a0f08" />
        <circle cx="119" cy="74" r="1.5" fill="#1a0f08" />
        {/* Cheek blush */}
        <ellipse cx="75" cy="88" rx="7" ry="5" fill="#e87d5a" opacity="0.5" />
        <ellipse cx="125" cy="88" rx="7" ry="5" fill="#e87d5a" opacity="0.5" />
        {/* Eyebrows — determined look */}
        <path d="M 78 68 Q 84 64 90 68" stroke="#3d1f0e" strokeWidth="2.5"
          fill="none" strokeLinecap="round" />
        <path d="M 110 68 Q 116 64 122 68" stroke="#3d1f0e" strokeWidth="2.5"
          fill="none" strokeLinecap="round" />

        {/* ── Chinese hat (douli / conical hat with red ribbon) ── */}
        <ellipse cx="100" cy="55" rx="44" ry="8" fill="#8d6e63" />
        <path d="M 56 55 L 100 8 L 144 55 Z" fill="#795548" />
        <path d="M 65 45 L 100 12 L 135 45" stroke="#f39c12" strokeWidth="2.5"
          fill="none" opacity="0.7" />
        {/* Hat tip gem */}
        <circle cx="100" cy="9" r="5" fill="#c0392b" />
        <circle cx="100" cy="9" r="3" fill="#e74c3c" />
        {/* Hat chin string */}
        <path d="M 75 55 Q 70 68 68 74" stroke="#c0392b" strokeWidth="2"
          fill="none" strokeLinecap="round" />
        <path d="M 125 55 Q 130 68 132 74" stroke="#c0392b" strokeWidth="2"
          fill="none" strokeLinecap="round" />

        {/* ── Tail (curly Shiba tail peeking behind robe) ── */}
        <path d="M 148 155 Q 170 140 168 120 Q 165 105 155 108 Q 148 112 152 125"
          stroke="#e8a262" strokeWidth="12" fill="none" strokeLinecap="round" />
        <path d="M 148 155 Q 170 140 168 120 Q 165 105 155 108 Q 148 112 152 125"
          stroke="#f0b87a" strokeWidth="6" fill="none" strokeLinecap="round" />

        {/* ── Gold ornament details on robe ── */}
        <circle cx="100" cy="145" r="5" fill="#f39c12" />
        <circle cx="100" cy="145" r="3" fill="#f7dc6f" />
        <path d="M 85 185 Q 100 195 115 185" stroke="#f39c12" strokeWidth="2.5"
          fill="none" strokeLinecap="round" />
      </svg>
    </div>
  );
}

// ── Finger token positioned on the bowl rim ───────────────────────────────
function FingerToken({
  player,
  angle,
  isYou,
  isGuesser,
  isPulled,
  isRevealing,
  delayMs,
}: {
  player: DogbowlPlayer;
  angle: number; // degrees, 0 = top
  isYou: boolean;
  isGuesser: boolean;
  isPulled: boolean;
  isRevealing: boolean;
  delayMs: number;
}) {
  const rad = (angle - 90) * (Math.PI / 180);
  // Radius of the bowl rim in the 320px arena
  const R = 42; // percent of arena half-width
  const cx = 50 + R * Math.cos(rad); // percent from left
  const cy = 50 + R * Math.sin(rad); // percent from top

  const classes = [
    "db-finger",
    isYou ? "db-finger--you" : "",
    isGuesser ? "db-finger--guesser" : "",
    player.safe ? "db-finger--safe" : "",
    isPulled ? "db-finger--pulled" : "",
    isRevealing ? "db-finger--reveal-pop" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <div
      className={classes}
      style={{
        left: `${cx}%`,
        top: `${cy}%`,
        transform: `translate(-50%, -50%)${isPulled ? " translateY(-32px) scale(0.88)" : ""}`,
        animationDelay: isRevealing ? `${delayMs}ms` : undefined,
      }}
      title={player.name}
    >
      {player.animal}
      {isGuesser && <span className="db-finger__crown">👑</span>}
      <span className="db-finger__label">{player.name}</span>
    </div>
  );
}

// ── Bowl arena with finger tokens ─────────────────────────────────────────
function BowlArena({
  state,
  isReveal,
}: {
  state: DogbowlState;
  isReveal: boolean;
}) {
  const { players, active_pids, guesser, you, last_reveal, your_choice } = state;
  const activePlayers = players.filter((p) => active_pids.includes(p.pid));
  const n = activePlayers.length;

  return (
    <div className="db-arena">
      {/* Bowl */}
      <div className="db-bowl">
        <div className="db-bowl-inner" />
      </div>

      {/* Finger tokens around rim */}
      {activePlayers.map((player, i) => {
        const angle = (360 / n) * i;
        const isYou = player.pid === you;
        const isGuesser = player.pid === guesser;

        // Determine if this player's finger is pulled (lifted off bowl)
        let isPulled = false;
        if (isReveal && last_reveal) {
          isPulled = last_reveal.choices[player.pid] === "pull";
        } else if (state.phase === "guessing" || state.phase === "countdown") {
          // Show your own choice (guesser and non-guesser alike)
          if (isYou && your_choice === "pull") {
            isPulled = true;
          }
          // Show other players' choices only if explicitly revealed
          if (!isYou && player.choice === "pull") {
            isPulled = true;
          }
        }

        return (
          <FingerToken
            key={player.pid}
            player={player}
            angle={angle}
            isYou={isYou}
            isGuesser={isGuesser}
            isPulled={isPulled}
            isRevealing={isReveal}
            delayMs={i * 100}
          />
        );
      })}

      {/* Safe players shown as faded tokens outside the main circle */}
      {players
        .filter((p) => p.safe)
        .map((player, i) => {
          const angle = 270 + i * 45; // stack along the top
          return (
            <FingerToken
              key={`safe-${player.pid}`}
              player={player}
              angle={angle}
              isYou={player.pid === you}
              isGuesser={false}
              isPulled={false}
              isRevealing={false}
              delayMs={0}
            />
          );
        })}
    </div>
  );
}

// ── Countdown display ──────────────────────────────────────────────────────
function useCountdown(deadline: number | null, skew: number): number {
  const [remain, setRemain] = useState(0);
  useEffect(() => {
    if (!deadline) { setRemain(0); return; }
    function tick() {
      const r = Math.max(0, Math.ceil(deadline! - (Date.now() / 1000 + skew)));
      setRemain(r);
    }
    tick();
    const id = setInterval(tick, 250);
    return () => clearInterval(id);
  }, [deadline, skew]);
  return remain;
}

// ── DOGBOWL rain loser sequence ────────────────────────────────────────────
function triggerDogbowlRain(durationMs = 7000): void {
  const count = 55;
  const colors = ["#ed4245", "#f2c94c", "#ffffff", "#eb459e", "#5865f2", "#ff6b6b"];
  const wrap = document.createElement("div");
  wrap.style.cssText =
    "position:fixed;inset:0;pointer-events:none;z-index:8050;overflow:hidden;";
  document.body.appendChild(wrap);

  for (let i = 0; i < count; i++) {
    const el = document.createElement("div");
    el.className = "db-rain-word";
    const size = 1.8 + Math.random() * 5.0;   // 1.8rem – 6.8rem
    const rot = (Math.random() - 0.5) * 60;   // −30° – +30°
    const dur = 1.8 + Math.random() * 3.0;    // 1.8s – 4.8s
    const delay = Math.random() * 3.5;
    const left = Math.random() * 92;
    const color = colors[Math.floor(Math.random() * colors.length)];
    el.style.cssText = `
      left: ${left}vw;
      font-size: ${size}rem;
      color: ${color};
      --rot: ${rot}deg;
      animation-duration: ${dur}s;
      animation-delay: ${delay}s;
      text-shadow: 0 0 ${Math.round(size * 4)}px ${color}88;
    `;
    el.textContent = "DOGBOWL";
    wrap.appendChild(el);
  }

  // Also fire the existing confetti burst underneath
  flashWin();
  playSound("lose");

  setTimeout(() => wrap.remove(), durationMs + 200);
}

// ── Loser full-screen overlay (portal) ────────────────────────────────────
function LoserOverlay({
  loserPlayer,
  isYouTheLoser,
  settle,
  onPlayAgain,
  onPlayAgainSameGroup,
  onBack,
}: {
  loserPlayer: DogbowlPlayer | null;
  isYouTheLoser: boolean;
  settle: DogbowlState["settle"];
  onPlayAgain: () => void;
  onPlayAgainSameGroup: () => void;
  onBack: () => void;
}) {
  const firedRef = useRef(false);

  useEffect(() => {
    if (firedRef.current) return;
    firedRef.current = true;
    triggerDogbowlRain(7500);
    if (isYouTheLoser) {
      flashLoss();
    }
  }, [isYouTheLoser]);

  const initials = loserPlayer
    ? loserPlayer.name.trim().split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase() || "?"
    : "?";
  let hash = 0;
  const nameStr = loserPlayer?.name ?? "";
  for (let i = 0; i < nameStr.length; i++) hash = (hash * 31 + nameStr.charCodeAt(i)) | 0;
  const hue = Math.abs(hash) % 360;

  return createPortal(
    <div className="db-loser-overlay" role="dialog" aria-label="Game over — loser revealed">
      <div className="db-loser-spotlight">
        <div className="db-loser-avatar-wrap">
          <div
            className="db-loser-avatar-fallback"
            style={{ background: `hsl(${hue} 45% 32%)` }}
          >
            {initials}
          </div>
        </div>
        <div className="db-loser-banner">💀 LOSER 💀</div>
        <div className="db-loser-name">{loserPlayer?.name ?? "Someone"}</div>
        <div className="db-loser-animal">{loserPlayer?.animal ?? "🐕"}</div>

        {settle && (
          <div className="db-settle">
            <span
              className={`db-settle__net ${settle.net >= 0 ? "db-settle__net--win" : "db-settle__net--loss"}`}
            >
              {settle.net >= 0 ? "+" : ""}{settle.net.toLocaleString()}
            </span>
            {settle.audit_id && (
              <span className="db-settle__audit">🧾 {settle.audit_id}</span>
            )}
          </div>
        )}

        <div className="db-loser-btns">
          <button className="db-btn db-btn--primary" onClick={onPlayAgainSameGroup}>
            ↩ Play again (same group)
          </button>
          <button className="db-btn" onClick={onPlayAgain}>
            🔁 Play Again
          </button>
          <button className="db-btn" onClick={onBack}>
            ← Leave
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}

// ── Main component ─────────────────────────────────────────────────────────
export function Dogbowl({ session, onBack }: { session: Session; onBack: () => void }) {
  const [stake, setStake] = useState("100");
  const [animal, setAnimal] = useState("🐕");
  const [joined, setJoined] = useState(false);
  const [state, setState] = useState<DogbowlState | null>(null);
  const [error, setError] = useState("");
  const [selectedGuess, setSelectedGuess] = useState<number | null>(null);
  const [shaking, setShaking] = useState(false);
  const wsRef = useRef<WebSocket | null>(null);
  const settledRef = useRef(false);
  const rootRef = useRef<HTMLDivElement>(null);
  // Clock skew correction (server_now - client_now, in seconds)
  const skewRef = useRef(0);

  function send(obj: unknown) {
    wsRef.current?.send(JSON.stringify(obj));
  }

  const rc = useReconnect(() => connect(), () => setJoined(false));

  const connect = useCallback(() => {
    if (wsRef.current) return;
    const s = parseInt(stake, 10);
    if (!Number.isFinite(s) || s <= 0) {
      setError("Enter a positive stake.");
      return;
    }
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/dogbowl`);
    wsRef.current = ws;

    ws.onopen = () => {
      const join: Record<string, unknown> = {
        type: "join",
        stake: s,
        name: session.username,
        animal,
      };
      if (session.mock) join.user_id = session.userId;
      else join.token = session.accessToken;
      ws.send(JSON.stringify(join));
      setJoined(true);
      setError("");
    };

    ws.onmessage = (ev) => {
      const data = JSON.parse(ev.data) as DogbowlState & { type?: string; error?: string };
      rc.onMessage(data);
      if (data.type === "error") {
        setError(data.error ?? "Unknown error");
        return;
      }
      setError("");
      const s = data as DogbowlState;
      setState(s);
      // Sync local picker with server-confirmed guess during countdown;
      // reset to null in all other phases so it's fresh for next round.
      setSelectedGuess(s.your_guess ?? null);

      if (data.phase === "reveal" && !settledRef.current) {
        // Screen shake on reveal
        setShaking(true);
        setTimeout(() => setShaking(false), 600);
        playSound("flip");
      }
      if (data.phase === "gameover" && data.settle && !settledRef.current) {
        settledRef.current = true;
        setShaking(true);
        setTimeout(() => setShaking(false), 600);
      }
    };

    ws.onclose = () => {
      wsRef.current = null;
      if (!rc.onClose()) setJoined(false);
    };
    ws.onerror = () => setError("Connection lost.");
  }, [stake, animal, session]);

  // Reconnect (Play Again)
  const reconnect = useCallback(() => {
    settledRef.current = false;
    setState(null);
    setJoined(false);
    setSelectedGuess(null);
    setError("");
    if (wsRef.current) {
      wsRef.current.close();
      wsRef.current = null;
    }
    setTimeout(connect, 200);
  }, [connect]);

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

  // Sound ticks on countdown
  const skew = skewRef.current;
  const countdownRemain = useCountdown(state?.countdown_deadline ?? null, skew);
  const guessRemain = useCountdown(state?.guess_deadline ?? null, skew);
  const prevCountRef = useRef<number>(-1);
  useEffect(() => {
    if (state?.phase !== "countdown") { prevCountRef.current = -1; return; }
    const c = Math.min(countdownRemain, 3);
    if (c !== prevCountRef.current && c > 0 && c <= 3) {
      playSound("tick");
      prevCountRef.current = c;
    }
  }, [countdownRemain, state?.phase]);

  // ── Join screen ──────────────────────────────────────────────────────────
  if (!joined || !state) {
    return (
      <div className="db-join">
        <h1 className="db-join__title">🎳 Dogbowl</h1>
        <p className="db-join__subtitle">
          Fingers on the bowl. When it's your turn to guess, pick how many fingers stay on.
          Guess right and you're safe. Last one in is the <strong>LOSER</strong>.
        </p>

        <ShibaMascot />

        <p className="db-animal-label">Choose your finger token:</p>
        <div className="db-animal-picker">
          {ANIMAL_OPTIONS.map((opt) => (
            <button
              key={opt.emoji}
              className={`db-animal-btn${animal === opt.emoji ? " is-sel" : ""}`}
              onClick={() => setAnimal(opt.emoji)}
              title={opt.label}
              type="button"
            >
              {opt.emoji}
            </button>
          ))}
        </div>

        <div className="db-stake-row">
          <label htmlFor="db-stake">Stake</label>
          <input
            id="db-stake"
            type="number"
            value={stake}
            min="1"
            onChange={(e) => setStake(e.target.value)}
          />
          <span>Bucks</span>
        </div>

        <div className="db-btn-row" style={{ marginTop: 16 }}>
          <button className="db-btn db-btn--primary" onClick={connect}>
            Put your finger in 🫵
          </button>
          <button className="db-btn" onClick={onBack}>← Back</button>
        </div>
        {error && <p className="db-error">⚠️ {error}</p>}
      </div>
    );
  }

  const you = state.you;
  const guesserPlayer = state.players.find((p) => p.pid === state.guesser) ?? null;
  const isGuesser = state.guesser === you;
  const iAmActive = state.active_pids.includes(you);
  const loserPlayer = state.loser
    ? (state.players.find((p) => p.pid === state.loser) ?? null)
    : null;
  // For gameover: who was the last guesser (may have gone safe)
  const lastGuesserPlayer = state.last_reveal?.guesser_pid
    ? (state.players.find((p) => p.pid === state.last_reveal!.guesser_pid) ?? null)
    : null;

  // ── Lobby ─────────────────────────────────────────────────────────────────
  if (state.phase === "lobby") {
    return (
      <div className={`db-root${shaking ? " is-shaking" : ""}`} ref={rootRef}>
        {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
        <header className="db-topbar">
          <button className="db-btn" onClick={onBack}>← Leave</button>
          <h1>🎳 Dogbowl</h1>
          <span className="db-pot-chip">Stake {state.stake.toLocaleString()}</span>
        </header>

        <ShibaMascot />

        <div className="db-lobby">
          <h2>Lobby</h2>
          <p className="db-lobby-hint">Need at least 3 players.</p>
          <InviteButton session={session} />

          <ul className="db-lobby-list">
            {state.players.map((p) => (
              <li key={p.pid} className={`db-lobby-item${p.pid === you ? " is-you" : ""}`}>
                <span className="db-lobby-item__animal">{p.animal}</span>
                <span className="db-lobby-item__name">{p.name}</span>
                {p.pid === you && <span className="db-lobby-item__badge">You</span>}
              </li>
            ))}
          </ul>

          <div className="db-pot">
            <span>Pot</span>
            <span className="db-pot__val">{state.pot.toLocaleString()}</span>
            <span className="db-muted">Bucks</span>
          </div>

          <div className="db-btn-row">
            <button
              className="db-btn db-btn--primary"
              disabled={!state.can_start}
              onClick={() => send({ type: "start" })}
            >
              {state.can_start ? "Start game 🎳" : `Waiting… (${state.players.length}/3 min)`}
            </button>
          </div>
        </div>
        {error && <p className="db-error">⚠️ {error}</p>}
      </div>
    );
  }

  // ── Gameover — loser sequence ──────────────────────────────────────────────
  if (state.phase === "gameover" && state.loser) {
    const isYouLoser = state.loser === you;
    return (
      <div className={`db-root${shaking ? " is-shaking" : ""}`} ref={rootRef}>
        {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
        <header className="db-topbar">
          <button className="db-btn" onClick={onBack}>← Leave</button>
          <h1>🎳 Dogbowl</h1>
          <span className="db-pot-chip">Round {state.round_no}</span>
        </header>

        {/* Safe feedback for the player whose correct guess ended the game */}
        {state.last_reveal?.guesser_safe && lastGuesserPlayer && (
          <div className="db-reveal db-reveal--gameover-safe">
            <div className="db-reveal__headline db-reveal__headline--safe">✅ SAFE!</div>
            <p className="db-reveal__detail">
              {lastGuesserPlayer.animal}{" "}
              <strong>{lastGuesserPlayer.name}</strong> guessed{" "}
              <strong>{state.last_reveal.guess}</strong> —{" "}
              {state.last_reveal.count} finger{state.last_reveal.count !== 1 ? "s" : ""} on the bowl.
            </p>
          </div>
        )}

        {/* Non-loser settle info shown in main body while overlay plays */}
        {!isYouLoser && state.settle && (
          <div className="db-settle" style={{ marginTop: 16 }}>
            <span
              className={`db-settle__net ${state.settle.net >= 0 ? "db-settle__net--win" : "db-settle__net--loss"}`}
            >
              {state.settle.net >= 0 ? "+" : ""}{state.settle.net.toLocaleString()}
            </span>
            {state.settle.audit_id && (
              <span className="db-settle__audit">🧾 {state.settle.audit_id}</span>
            )}
          </div>
        )}

        <LoserOverlay
          loserPlayer={loserPlayer}
          isYouTheLoser={isYouLoser}
          settle={isYouLoser ? state.settle : null}
          onPlayAgain={reconnect}
          onPlayAgainSameGroup={() => send({ type: "back_to_lobby" })}
          onBack={onBack}
        />
      </div>
    );
  }

  // ── Active game phases ─────────────────────────────────────────────────────
  const isReveal = state.phase === "reveal";
  const isCountdown = state.phase === "countdown";
  const isGuessing = state.phase === "guessing";
  const choiceSubmitted = !!state.your_choice && isCountdown;
  // Guesser tracks keep/pull AND their pre-submitted guess separately
  const guessSubmittedDuringCountdown = isCountdown && isGuesser && state.your_guess !== null;
  const maxGuess = state.active_count;

  return (
    <div className={`db-root${shaking ? " is-shaking" : ""}`} ref={rootRef}>
      {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
      <header className="db-topbar">
        <button className="db-btn" onClick={onBack}>← Leave</button>
        <h1>🎳 Dogbowl</h1>
        <span className="db-pot-chip">
          Round {state.round_no} · {state.active_count} in game
        </span>
      </header>

      {/* Phase label */}
      <div className="db-phase-label">
        {isCountdown && !isGuesser && "📍 Fingers on the bowl — choose!"}
        {isCountdown && isGuesser && "👑 Choose keep/pull AND lock in your guess!"}
        {isGuessing && isGuesser && "🤔 Your guess — how many stay on?"}
        {isGuessing && !isGuesser && "⏳ Waiting for guess…"}
        {isReveal && "👀 Reveal!"}
      </div>

      {/* Countdown number */}
      {isCountdown && (
        <div className={`db-countdown${countdownRemain === 0 ? " is-zero" : ""}`}>
          {countdownRemain > 0 ? countdownRemain : "GO!"}
        </div>
      )}

      {/* Who is guessing */}
      {(isCountdown || isGuessing) && (
        <div className="db-muted" style={{ marginBottom: 4 }}>
          {isGuesser
            ? "👑 It's YOUR turn to guess!"
            : `👑 ${guesserPlayer?.name ?? "?"} is guessing`}
        </div>
      )}

      {/* Bowl arena */}
      <BowlArena state={state} isReveal={isReveal} />

      {/* Choice buttons — shown to ALL active players during countdown (including guesser) */}
      {isCountdown && iAmActive && (
        <div>
          <div className="db-muted" style={{ marginBottom: 8 }}>
            {choiceSubmitted
              ? `Locked in: ${state.your_choice === "keep" ? "🤚 Keeping" : "✌️ Pulling"}`
              : "Keep your finger on or pull off?"}
          </div>
          <div className="db-choice-row">
            <button
              className={`db-choice-btn db-choice-btn--keep${state.your_choice === "keep" ? " is-sel" : ""}`}
              onClick={() => send({ type: "choice", value: "keep" })}
            >
              <span className="db-choice-icon">🤚</span>
              Keep
              {state.your_choice === "keep" && <span className="db-choice-check">✓</span>}
            </button>
            <button
              className={`db-choice-btn db-choice-btn--pull${state.your_choice === "pull" ? " is-sel" : ""}`}
              onClick={() => send({ type: "choice", value: "pull" })}
            >
              <span className="db-choice-icon">✌️</span>
              Pull
              {state.your_choice === "pull" && <span className="db-choice-check">✓</span>}
            </button>
          </div>

          {/* Guesser also picks their number guess during countdown */}
          {isGuesser && (
            <div className="db-guess-section db-guess-section--countdown">
              <div className="db-guess-label">
                👑 Also lock in your guess — how many fingers stay on?
              </div>
              <div className="db-guess-btns">
                {Array.from({ length: maxGuess + 1 }, (_, i) => (
                  <button
                    key={i}
                    className={`db-guess-num${selectedGuess === i ? " is-sel" : ""}`}
                    onClick={() => setSelectedGuess(i)}
                    type="button"
                  >
                    {i}
                  </button>
                ))}
              </div>
              <div className="db-btn-row">
                <button
                  className={`db-btn${guessSubmittedDuringCountdown ? "" : " db-btn--primary"}`}
                  disabled={selectedGuess === null}
                  onClick={() => {
                    if (selectedGuess !== null) {
                      send({ type: "guess", value: selectedGuess });
                    }
                  }}
                >
                  {guessSubmittedDuringCountdown
                    ? `✓ Guess locked: ${state.your_guess}`
                    : `Lock in guess: ${selectedGuess ?? "—"}`}
                </button>
              </div>
              {!guessSubmittedDuringCountdown && (
                <p className="db-muted" style={{ fontSize: "0.8rem", marginTop: 4 }}>
                  No guess = automatic miss
                </p>
              )}
            </div>
          )}
        </div>
      )}

      {/* Guess picker — guesser's turn */}
      {isGuessing && isGuesser && (
        <div className="db-guess-section">
          <div className="db-guess-label">How many fingers are on the bowl?</div>
          <div className="db-guess-btns">
            {Array.from({ length: maxGuess + 1 }, (_, i) => (
              <button
                key={i}
                className={`db-guess-num${selectedGuess === i ? " is-sel" : ""}`}
                onClick={() => setSelectedGuess(i)}
                type="button"
              >
                {i}
              </button>
            ))}
          </div>
          <div className="db-btn-row">
            <button
              className="db-btn db-btn--primary"
              disabled={selectedGuess === null}
              onClick={() => {
                if (selectedGuess !== null) {
                  send({ type: "guess", value: selectedGuess });
                }
              }}
            >
              Lock in guess: {selectedGuess ?? "—"}
            </button>
          </div>
          {guessRemain > 0 && guessRemain <= 5 && (
            <p className="db-muted" style={{ color: "#ed4245", marginTop: 6 }}>
              ⚠️ Auto-guess in {guessRemain}s!
            </p>
          )}
        </div>
      )}

      {/* Waiting for guesser */}
      {isGuessing && !isGuesser && (
        <p className="db-status db-waiting-dots">
          {guesserPlayer?.name ?? "?"} is thinking
        </p>
      )}

      {/* Reveal panel */}
      {isReveal && state.last_reveal && (
        <div className="db-reveal">
          <div
            className={`db-reveal__headline ${state.guesser_safe ? "db-reveal__headline--safe" : "db-reveal__headline--miss"}`}
          >
            {state.guesser_safe ? "✅ SAFE!" : "❌ Miss!"}
          </div>
          <p className="db-reveal__detail">
            {lastGuesserPlayer?.animal ?? "🐕"}{" "}
            <strong>{lastGuesserPlayer?.name ?? "?"}</strong>{" "}
            {state.guess !== null ? <>guessed <strong>{state.guess}</strong></> : "didn't guess"} —{" "}
            {state.fingers_on_bowl} finger{state.fingers_on_bowl !== 1 ? "s" : ""} stayed on the bowl.
          </p>
          {state.guesser_safe && (
            <p className="db-reveal__detail" style={{ color: "#57f287" }}>
              They're out safely. {state.active_count} player{state.active_count !== 1 ? "s" : ""} remain.
            </p>
          )}
          {!state.guesser_safe && (
            <p className="db-reveal__detail">
              Play continues. Next guesser:{" "}
              {/* The server already advanced `guesser` to the next player, so
                  use it directly — do NOT add +1 (that double-advances). */}
              <strong>{guesserPlayer?.name ?? "?"}</strong>
            </p>
          )}

          <div className="db-btn-row">
            <button
              className="db-btn db-btn--primary"
              onClick={() => send({ type: "next_round" })}
            >
              Next round →
            </button>
          </div>
        </div>
      )}

      {/* Pot */}
      <div className="db-pot">
        <span>Pot</span>
        <span className="db-pot__val">{state.pot.toLocaleString()}</span>
        <span className="db-muted">Bucks</span>
      </div>

      {/* Log */}
      {state.log && state.log.length > 0 && (
        <div className="db-log">
          {state.log.slice(-6).map((line, i) => (
            <div key={(state.log_base ?? 0) + i} className="db-log__line">{line}</div>
          ))}
        </div>
      )}

      {error && <p className="db-error">⚠️ {error}</p>}
    </div>
  );
}
