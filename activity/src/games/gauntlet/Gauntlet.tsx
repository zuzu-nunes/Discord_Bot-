import { useEffect, useRef, useState } from "react";
import type { Session } from "../../discord";
import { celebrate } from "../../effects";
import { Avatar } from "../../components/Avatar";
import { useWalletSync } from "../../walletSync";
import { useReconnect } from "../../components/useReconnect";
import { ReconnectOverlay } from "../../components/ReconnectOverlay";
import { InviteButton } from "../../components/InviteButton";
import "./gauntlet.css";

// ── server payload shapes (utils/gauntlet_game.GauntletTable.state_for +
//    cog-added stake/pot/settle) ──────────────────────────────────────────────
type Phase = "waiting" | "round" | "intermission" | "gameover";
type RoundType =
  | "trivia" | "number" | "reaction" | "count" | "precision" | "math"
  | "sequence" | "oddone" | "tap" | "scramble";
type Mode = "easy" | "hard";

interface Standing {
  pid: string;
  name: string;
  uid: number;
  points: number;
  rank: number;
  tied: boolean;
}

interface AnswerView {
  pid: string;
  name: string;
  uid: number | null;
  answer: number | string;   // string only for the scramble round
  points: number;
}

interface Reveal {
  // trivia
  question?: string;
  options?: string[];
  correct?: number;
  // precision
  target?: number;
  // count
  count?: number;
  items?: string[];
  // number
  number?: number;
  range?: [number, number];
  // reaction
  go_delay?: number;
  false_starts?: string[];
  // math (hard mode)
  expr?: string;
  answer?: number | string;   // number for math/sequence, the word for scramble
  // sequence
  sequence?: number[];
  // oddone — reuses options/correct; rule explains the pattern
  rule?: string;
  // tap
  window_ms?: number;
  // scramble — reuses answer (the word); scramble holds the shuffled letters
  scramble?: string;
}

interface LastResults {
  round_no: number;
  type: RoundType;
  answers: AnswerView[];
  awarded: Record<string, number>;
  reveal: Reveal;
}

interface Settle {
  net: number;
  share: number;
  outcome: string;
  audit_id?: string;
}

interface GState {
  phase: Phase;
  you: string;
  round_no: number;
  rounds_total: number;
  round_type: RoundType | null;
  difficulty: Mode;
  standings: Standing[];
  log: string[];
  // round-only
  answered?: string[];
  your_answer?: number | string | null;   // string only for scramble
  accepting?: boolean;
  trivia?: { question: string; options: string[] } | null;
  precision?: { target: number; sweep_ms: number };
  count?: { items: string[]; flash_ms: number };
  number?: { range: [number, number] };
  reaction?: { go_delay: number };
  math?: { expr: string };
  sequence?: { shown: number[] };
  oddone?: { options: string[] };
  tap?: { window_ms: number };
  scramble?: { scramble: string };
  round_deadline?: number; // unix seconds; cog-added
  server_now?: number; // unix seconds at broadcast; cog-added (clock-skew fix)
  // intermission / gameover
  last_results?: LastResults | null;
  winner?: Standing | null;
  result?: { standings: Standing[]; podium: number[] };
  // cog-added
  stake: number;
  pot: number;
  settle?: Settle | null;
  avatars?: Record<string, string>; // uid -> avatar url
}

function initials(name: string): string {
  const parts = name.trim().split(/\s+/);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return name.slice(0, 2).toUpperCase();
}

/** 🎯 PRECISION — a horizontal power meter. A marker sweeps the track; lock it
 *  as close to the bullseye as you can. Reused at reveal to plot everyone's
 *  stops. Deliberately NOT the old semicircle dial — this is a carnival
 *  skill-stop bar. */
function PrecisionBar({ target, marker, locked, pins }: {
  target: number;
  marker?: number;           // live sweeping marker (during the round)
  locked?: number | null;    // your locked position
  pins?: { value: number; name: string; you: boolean }[]; // reveal markers
}) {
  const ZONE = 7; // visual bullseye band half-width (%)
  return (
    <div className="gt-prec">
      <div className="gt-prec-track">
        <div className="gt-prec-zone" style={{ left: `${Math.max(0, target - ZONE)}%`, width: `${Math.min(100, target + ZONE) - Math.max(0, target - ZONE)}%` }} />
        <div className="gt-prec-bull" style={{ left: `${target}%` }}>🎯</div>
        {marker != null && <div className="gt-prec-marker" style={{ left: `${marker}%` }} />}
        {locked != null && <div className="gt-prec-marker locked" style={{ left: `${locked}%` }} />}
        {pins?.map((m, i) => (
          <div key={i} className={`gt-prec-pin ${m.you ? "you" : ""}`} style={{ left: `${m.value}%` }} title={m.name}>
            {initials(m.name)}
          </div>
        ))}
      </div>
      <div className="gt-prec-scale"><span>0</span><span>50</span><span>100</span></div>
    </div>
  );
}

/** 🔢 QUICK COUNT — a brief flash of a scattered pile of emojis; estimate the
 *  total. The pile pops in, then vanishes. */
function CountPile({ items, revealed }: { items: string[]; revealed?: boolean }) {
  return (
    <div className={`gt-count-pile ${revealed ? "revealed" : ""}`}>
      {items.map((it, i) => (
        <span
          key={i}
          className="gt-count-item"
          style={{
            transform: `translate(${((i * 53) % 22) - 11}px, ${((i * 29) % 16) - 8}px) rotate(${((i * 47) % 50) - 25}deg)`,
            animationDelay: `${(i % 10) * 20}ms`,
          }}
        >
          {it}
        </span>
      ))}
    </div>
  );
}

const RANK_BADGE = ["🥇", "🥈", "🥉"];

function rankBadge(rank: number): string {
  return RANK_BADGE[rank - 1] ?? `#${rank}`;
}

export function Gauntlet({ session, onBack }: { session: Session; onBack: () => void }) {
  const [stake, setStake] = useState("100");
  const [mode, setMode] = useState<Mode>("easy");
  const [joined, setJoined] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const [st, setSt] = useState<GState | null>(null);
  const [error, setError] = useState("");

  // per-round local UI
  const [numInput, setNumInput] = useState("");
  // precision — sweeping marker
  const [sweepVal, setSweepVal] = useState(0);
  const sweepRef = useRef(0);
  // count — flash visibility
  const [countShown, setCountShown] = useState(false);
  // round countdown tick
  const [nowMs, setNowMs] = useState(() => performance.now());
  const autoResolvedRound = useRef(-1);
  // reaction
  const [reactState, setReactState] = useState<"idle" | "wait" | "go" | "done">("idle");
  const [reactMsg, setReactMsg] = useState("");
  const reactStartRef = useRef<number>(0); // perf timestamp of GO
  const reactArmedRef = useRef<number>(0); // perf timestamp armed (for false start)
  const reactTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // rapid tap — local mash counter + the window timer that auto-submits.
  const [tapCount, setTapCount] = useState(0);
  const tapCountRef = useRef(0);
  const tapDeadlineRef = useRef<number | null>(null); // perf ms the window ends
  const tapDoneRef = useRef(false);
  const tapTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const syncWallet = useWalletSync();
  const wsRef = useRef<WebSocket | null>(null);
  // serverNow - clientNow (seconds): corrects the user's clock drift so the
  // server-time round deadline doesn't auto-resolve every round instantly.
  const skewRef = useRef(0);
  const lastIntermissionRound = useRef(-1);
  const celebratedGameover = useRef(false);
  const seenRoundKey = useRef("");

  const rc = useReconnect(() => connect(), () => { setJoined(false); setConnecting(false); });

  function send(o: unknown) {
    wsRef.current?.send(JSON.stringify(o));
  }

  function clearReactTimer() {
    if (reactTimerRef.current) {
      clearTimeout(reactTimerRef.current);
      reactTimerRef.current = null;
    }
  }

  function clearTapTimer() {
    if (tapTimerRef.current) {
      clearTimeout(tapTimerRef.current);
      tapTimerRef.current = null;
    }
  }

  function resetTap() {
    clearTapTimer();
    tapCountRef.current = 0;
    tapDeadlineRef.current = null;
    tapDoneRef.current = false;
    setTapCount(0);
  }

  // Rapid-tap: the FIRST tap opens a fixed window and schedules the auto-submit;
  // every tap bumps the count. When the window closes we send the final tally.
  function handleTap() {
    if (!st || tapDoneRef.current) return;
    if (tapDeadlineRef.current == null) {
      const win = st.tap?.window_ms ?? 4000;
      tapDeadlineRef.current = performance.now() + win;
      clearTapTimer();
      tapTimerRef.current = setTimeout(() => {
        tapDoneRef.current = true;
        send({ type: "answer", value: tapCountRef.current });
      }, win);
    }
    tapCountRef.current += 1;
    setTapCount(tapCountRef.current);
  }

  function connect() {
    if (wsRef.current) return; // already connecting/joined — block a double-join
    const a = parseInt(stake, 10);
    if (!Number.isFinite(a) || a <= 0) {
      setError("Enter a positive stake.");
      return;
    }
    setConnecting(true);
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/gauntlet`);
    wsRef.current = ws;
    ws.onopen = () => {
      const join: Record<string, unknown> = { type: "join", stake: a, name: session.username, mode };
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
      if (typeof data.server_now === "number") {
        skewRef.current = data.server_now - Date.now() / 1000;
      }
      // Wallet pill: your stake is at risk until the pot settles.
      const settle = (data as GState).settle ?? null;
      syncWallet(
        data.phase !== "gameover" && !settle ? -(data.stake ?? 0) : null,
        settle?.audit_id ?? (data.phase === "gameover" ? "over" : null),
      );
      setError("");
      setSt(data as GState);
    };
    ws.onclose = () => {
      wsRef.current = null;
      if (!rc.onClose()) {
        setJoined(false);
        setConnecting(false);
      }
    };
    ws.onerror = () => {
      setError("Connection error");
      setConnecting(false);
    };
  }

  useEffect(() => {
    return () => {
      rc.markLeaving();
      clearReactTimer();
      clearTapTimer();
      try {
        wsRef.current?.send(JSON.stringify({ type: "leave" }));
        wsRef.current?.close();
      } catch {
        /* ignore */
      }
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Reset per-round local UI when a fresh round (type) opens.
  useEffect(() => {
    if (!st) return;
    if (st.phase === "round") {
      const key = `${st.round_no}-${st.round_type}`;
      if (key !== seenRoundKey.current) {
        seenRoundKey.current = key;
        setNumInput("");
        clearReactTimer();
        setReactState("idle");
        setReactMsg("");
        sweepRef.current = 0;
        setSweepVal(0);
        setCountShown(st.round_type === "count");
        resetTap();
      }
    } else {
      seenRoundKey.current = "";
    }
  }, [st?.phase, st?.round_no, st?.round_type]); // eslint-disable-line react-hooks/exhaustive-deps

  // Precision: animate the marker ping-ponging across the track until you lock.
  useEffect(() => {
    if (!st || st.phase !== "round" || st.round_type !== "precision" || st.your_answer != null) return;
    const sweep = st.precision?.sweep_ms ?? 2000;
    let raf = 0;
    let start = 0;
    const loop = (t: number) => {
      if (!start) start = t;
      const e = (t - start) % (sweep * 2);
      const v = e < sweep ? (e / sweep) * 100 : 100 - ((e - sweep) / sweep) * 100;
      sweepRef.current = v;
      setSweepVal(v);
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, [st?.phase, st?.round_type, st?.round_no, st?.your_answer, st?.precision?.sweep_ms]); // eslint-disable-line react-hooks/exhaustive-deps

  // Count: show the pile, then hide it after the flash window (once per round).
  useEffect(() => {
    if (!st || st.phase !== "round" || st.round_type !== "count") return;
    if (st.your_answer != null) { setCountShown(false); return; }
    setCountShown(true);
    const flash = st.count?.flash_ms ?? 1500;
    const t = setTimeout(() => setCountShown(false), flash);
    return () => clearTimeout(t);
  }, [st?.phase, st?.round_type, st?.round_no]); // eslint-disable-line react-hooks/exhaustive-deps

  // Round countdown: tick while a deadline is live, and auto-resolve once it
  // expires so a stalled round can't drag (the relentless-pace guarantee).
  useEffect(() => {
    if (!st || st.phase !== "round" || !st.round_deadline) return;
    const id = setInterval(() => {
      setNowMs(performance.now());
      const remain = (st.round_deadline ?? 0) - (Date.now() / 1000 + skewRef.current);
      if (remain <= 0 && autoResolvedRound.current !== st.round_no) {
        autoResolvedRound.current = st.round_no;
        send({ type: "resolve" });
      }
    }, 250);
    return () => clearInterval(id);
  }, [st?.phase, st?.round_no, st?.round_deadline]); // eslint-disable-line react-hooks/exhaustive-deps

  // Reaction round: arm a client-side timer from the payload go_delay.
  useEffect(() => {
    if (!st || st.phase !== "round" || st.round_type !== "reaction") return;
    if (st.your_answer != null) return; // already submitted this round
    const delay = st.reaction?.go_delay;
    if (delay == null) return;
    if (reactState !== "idle") return;
    setReactState("wait");
    setReactMsg("");
    reactArmedRef.current = performance.now();
    clearReactTimer();
    reactTimerRef.current = setTimeout(() => {
      reactStartRef.current = performance.now();
      setReactState("go");
    }, delay);
    // no cleanup here — clearReactTimer runs on round change / unmount
  }, [st?.phase, st?.round_type, st?.reaction?.go_delay, st?.your_answer]); // eslint-disable-line react-hooks/exhaustive-deps

  // Confetti once per intermission/gameover based on MY result.
  useEffect(() => {
    if (!st) return;
    if (st.phase === "intermission" && st.last_results) {
      const r = st.last_results.round_no;
      if (r !== lastIntermissionRound.current) {
        lastIntermissionRound.current = r;
        const mine = st.last_results.answers.find((a) => a.pid === st.you);
        if (mine && mine.points > 0) celebrate(true);
      }
    }
    if (st.phase === "gameover" && !celebratedGameover.current) {
      celebratedGameover.current = true;
      const me = st.result?.standings.find((s) => s.pid === st.you);
      celebrate(me?.rank === 1 ? true : (st.settle && st.settle.net < 0 ? false : null));
    }
  }, [st?.phase, st?.last_results?.round_no]); // eslint-disable-line react-hooks/exhaustive-deps

  // ── join screen ───────────────────────────────────────────────────────────
  if (!joined || !st) {
    return (
      <div className="center gt-lobby">
        <h1 className="gt-marquee">🎪 THE GAUNTLET</h1>
        <div className="gt-rules">
          <p className="gt-rules-lead">Rotating minigames. Cumulative points. Last laugh on the podium.</p>
          <ul>
            <li>❓ <b>Trivia</b> — pick the right answer (everyone correct scores)</li>
            <li>🎯 <b>Precision</b> — a marker races; STOP it on the bullseye (closest 3 pts)</li>
            <li>🔢 <b>Quick Count</b> — a pile of emojis flashes; estimate how many (closest 3 pts)</li>
            <li>🔢 <b>Number</b> — closest to the secret number <i>without going over</i> (closest 3 pts)</li>
            <li>⚡ <b>Reaction</b> — tap when it turns green, fastest wins (closest 3 pts)</li>
            <li>🔢 <b>Sequence</b> — spot the pattern; guess the next number (closest 3 pts)</li>
            <li>🃏 <b>Odd One Out</b> — pick the number that doesn't belong (everyone correct scores)</li>
            <li>👆 <b>Rapid Tap</b> — mash the button; most taps wins (closest 3 pts)</li>
            <li>🔤 <b>Word Scramble</b> — unscramble the letters into a word (everyone correct scores)</li>
            {mode === "hard" && (
              <li>🧮 <b>Math</b> — mental arithmetic, closest answer wins (hard only)</li>
            )}
          </ul>
          <p className="gt-rules-pot">🏆 Podium splits the pot <b>60 / 30 / 10</b> (heads-up: 70 / 30).</p>
        </div>
        <div className="gt-mode-row" role="radiogroup" aria-label="Difficulty">
          <button
            className={`gt-mode-btn ${mode === "easy" ? "active" : ""}`}
            role="radio"
            aria-checked={mode === "easy"}
            onClick={() => setMode("easy")}
          >
            🎈 Easy
            <small>5 rounds · 30s each · classic gauntlet</small>
          </button>
          <button
            className={`gt-mode-btn hard ${mode === "hard" ? "active" : ""}`}
            role="radio"
            aria-checked={mode === "hard"}
            onClick={() => setMode("hard")}
          >
            🔥 Hard
            <small>10 rounds · 20s each · hard trivia · numbers to 10,000 · mental math · faster sweeps & flashes</small>
          </button>
        </div>
        <p className="muted">The first player to enter picks the mode for everyone.</p>
        <div className="gt-actions">
          <label className="muted">
            Stake <input type="number" value={stake} onChange={(e) => setStake(e.target.value)} style={{ width: 100 }} />
          </label>
        </div>
        <p className="muted">Joining as <b>{session.username}</b>. Need 2–8 players — open more tabs to add some.</p>
        <div className="gt-actions">
          <button className="gt-primary" onClick={connect} disabled={connecting}>
            {connecting ? "Joining…" : "Enter the Gauntlet"}
          </button>
          <button onClick={onBack}>← Back</button>
        </div>
        {error && <p className="muted">⚠️ {error}</p>}
      </div>
    );
  }

  const youId = st.you;
  const standings = st.phase === "gameover" && st.result ? st.result.standings : st.standings;
  const answeredSet = new Set(st.answered ?? []);
  const youAnswered = st.your_answer != null;

  // ── standings strip (always visible) ──────────────────────────────────────
  const StandingsStrip = (
    <div className="gt-standings" role="list" aria-label="Standings">
      {standings.map((s) => (
        <div
          key={s.pid}
          role="listitem"
          className={`gt-stand ${s.pid === youId ? "you" : ""} ${s.rank <= 3 ? `r${s.rank}` : ""}`}
        >
          <span className="gt-stand-rank">{rankBadge(s.rank)}{s.tied ? "ᵀ" : ""}</span>
          <Avatar url={st.avatars?.[String(s.uid)]} name={s.name} size={20} />
          <span className="gt-stand-name">{s.name}{s.pid === youId ? " (you)" : ""}</span>
          <span className="gt-stand-pts">{s.points}</span>
        </div>
      ))}
    </div>
  );

  // ── header subtitle ──
  const headerRight =
    (st.difficulty === "hard" ? "🔥 " : "") +
    (st.phase === "waiting"
      ? "Lobby"
      : st.phase === "gameover"
      ? "Final"
      : `Round ${st.round_no}/${st.rounds_total}`);

  return (
    <div className="gt">
      {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
      <header className="gt-topbar">
        <button onClick={onBack}>← Leave</button>
        <h1 className="gt-marquee gt-marquee-sm">🎪 THE GAUNTLET</h1>
        <span className="gt-pot">{headerRight} · 💰 {st.pot.toLocaleString()}</span>
      </header>

      {StandingsStrip}

      <div className="gt-stage">
        {/* ── WAITING ── */}
        {st.phase === "waiting" && (
          <div className="gt-block">
            <p className="muted">
              {st.standings.length < 2
                ? "Waiting for at least 2 players…"
                : "Everyone's in. Start when ready!"}
            </p>
            <p className="muted">
              Mode: <b>{st.difficulty === "hard" ? "🔥 Hard" : "🎈 Easy"}</b> ({st.rounds_total} rounds)
              · Stake: <b>{st.stake.toLocaleString()}</b> · Pot: <b>{st.pot.toLocaleString()}</b>
            </p>
            <div className="gt-actions">
              <InviteButton session={session} />
            </div>
            <div className="gt-actions">
              <button
                className="gt-primary"
                disabled={st.standings.length < 2}
                onClick={() => send({ type: "start" })}
              >
                ▶ Start the Gauntlet
              </button>
            </div>
          </div>
        )}

        {/* ── ROUND ── */}
        {st.phase === "round" && (
          <div className="gt-block">
            {/* round countdown — relentless pace */}
            {st.round_deadline && (() => {
              const total = st.difficulty === "hard" ? 20 : 30;
              const remain = Math.max(0, (st.round_deadline ?? 0) - (Date.now() / 1000 + skewRef.current));
              const pct = Math.max(0, Math.min(100, (remain / total) * 100));
              void nowMs; // re-render driver
              return (
                <div className="gt-timer" aria-label={`${Math.ceil(remain)} seconds left`}>
                  <div className={`gt-timer-fill ${remain <= 5 ? "danger" : ""}`} style={{ width: `${pct}%` }} />
                  <span className="gt-timer-num">{Math.ceil(remain)}s</span>
                </div>
              );
            })()}

            {/* TRIVIA */}
            {st.round_type === "trivia" && (
              st.trivia ? (
                <>
                  <div className="gt-card gt-trivia-card">
                    <div className="gt-round-tag">❓ Trivia</div>
                    <p className="gt-question">{decodeHtml(st.trivia.question)}</p>
                  </div>
                  <div className="gt-trivia-grid">
                    {st.trivia.options.map((opt, i) => {
                      const picked = st.your_answer === i;
                      return (
                        <button
                          key={i}
                          className={`gt-answer ${picked ? "picked" : ""}`}
                          disabled={youAnswered || !st.accepting}
                          onClick={() => send({ type: "answer", value: i })}
                        >
                          <span className="gt-answer-key">{String.fromCharCode(65 + i)}</span>
                          {decodeHtml(opt)}
                        </button>
                      );
                    })}
                  </div>
                  {youAnswered && <p className="muted">🔒 Locked in. Waiting for the others…</p>}
                </>
              ) : (
                <p className="muted">Fetching a question…</p>
              )
            )}

            {/* PRECISION — stop the sweeping marker on the bullseye */}
            {st.round_type === "precision" && st.precision && (
              <>
                <div className="gt-card">
                  <div className="gt-round-tag">🎯 Precision — stop on the bullseye</div>
                  <p className="muted">The marker is racing. Tap <b>STOP</b> the instant it hits the 🎯.</p>
                </div>
                {youAnswered ? (
                  <>
                    <PrecisionBar target={st.precision.target} locked={typeof st.your_answer === "number" ? st.your_answer : null} />
                    <p className="muted">🔒 Stopped at {st.your_answer} (bullseye {st.precision.target}). Waiting…</p>
                  </>
                ) : (
                  <>
                    <PrecisionBar target={st.precision.target} marker={sweepVal} />
                    <button
                      className="gt-stop-btn"
                      disabled={!st.accepting}
                      onClick={() => send({ type: "answer", value: Math.round(sweepRef.current) })}
                    >
                      🛑 STOP
                    </button>
                  </>
                )}
              </>
            )}

            {/* COUNT — flash a pile of emojis, then estimate */}
            {st.round_type === "count" && st.count && (
              <>
                <div className="gt-card">
                  <div className="gt-round-tag">🔢 Quick Count — how many?</div>
                  <p className="muted">{countShown ? "Count fast — they're about to vanish!" : "How many did you see? Closest wins."}</p>
                </div>
                {countShown ? (
                  <CountPile items={st.count.items} />
                ) : youAnswered ? (
                  <p className="muted">🔒 Guessed {st.your_answer}. Waiting…</p>
                ) : (
                  <div className="gt-number-controls">
                    <input
                      className="gt-number-input"
                      type="number"
                      min={0}
                      value={numInput}
                      placeholder="?"
                      aria-label="How many"
                      autoFocus
                      onChange={(e) => setNumInput(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && numInput.trim()) send({ type: "answer", value: parseInt(numInput, 10) });
                      }}
                    />
                    <button
                      className="gt-primary"
                      disabled={!st.accepting || !numInput.trim()}
                      onClick={() => send({ type: "answer", value: parseInt(numInput, 10) || 0 })}
                    >
                      Lock in
                    </button>
                  </div>
                )}
              </>
            )}

            {/* NUMBER */}
            {st.round_type === "number" && st.number && (
              <>
                <div className="gt-card">
                  <div className="gt-round-tag">🔢 Number — closest <i>without going over</i></div>
                  <p className="gt-question">Guess the secret number ({st.number.range[0]}–{st.number.range[1]}). Go over and you're <b>out</b> — play it cool!</p>
                </div>
                {youAnswered ? (
                  <p className="muted">🔒 Locked at {st.your_answer}. Waiting…</p>
                ) : (
                  <div className="gt-number-controls">
                    <input
                      className="gt-number-input"
                      type="number"
                      min={st.number.range[0]}
                      max={st.number.range[1]}
                      value={numInput}
                      placeholder="?"
                      aria-label="Your number guess"
                      onChange={(e) => setNumInput(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && numInput.trim()) send({ type: "answer", value: parseInt(numInput, 10) });
                      }}
                    />
                    <button
                      className="gt-primary"
                      disabled={!st.accepting || !numInput.trim()}
                      onClick={() => send({ type: "answer", value: parseInt(numInput, 10) || 0 })}
                    >
                      Lock in
                    </button>
                  </div>
                )}
              </>
            )}

            {/* MATH (hard mode) */}
            {st.round_type === "math" && st.math && (
              <>
                <div className="gt-card">
                  <div className="gt-round-tag">🧮 Mental math — closest wins</div>
                  <p className="gt-bignum gt-expr">{st.math.expr} = ?</p>
                </div>
                {youAnswered ? (
                  <p className="muted">🔒 Locked at {st.your_answer}. Waiting…</p>
                ) : (
                  <div className="gt-number-controls">
                    <input
                      className="gt-number-input"
                      type="number"
                      value={numInput}
                      placeholder="?"
                      aria-label="Your answer"
                      onChange={(e) => setNumInput(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && numInput.trim()) send({ type: "answer", value: parseInt(numInput, 10) });
                      }}
                    />
                    <button
                      className="gt-primary"
                      disabled={!st.accepting || !numInput.trim()}
                      onClick={() => send({ type: "answer", value: parseInt(numInput, 10) || 0 })}
                    >
                      Lock in
                    </button>
                  </div>
                )}
              </>
            )}

            {/* REACTION */}
            {st.round_type === "reaction" && (
              <>
                <div className="gt-card">
                  <div className="gt-round-tag">⚡ Reaction — quick draw</div>
                </div>
                {youAnswered ? (
                  <p className="muted">🔒 Submitted {st.your_answer} ms. Waiting…</p>
                ) : reactState === "go" ? (
                  <button
                    className="gt-react gt-react-go"
                    onClick={() => {
                      const ms = Math.round(performance.now() - reactStartRef.current);
                      setReactState("done");
                      send({ type: "answer", value: ms });
                    }}
                  >
                    TAP NOW!
                  </button>
                ) : reactState === "wait" ? (
                  <button
                    className="gt-react gt-react-wait"
                    onClick={() => {
                      // tapped before GO → false start
                      const since = Math.round(performance.now() - reactArmedRef.current);
                      if (since < 120) setReactMsg("⚠️ Too early! Anything under 120 ms is a false start.");
                      else setReactMsg("⚠️ Wait for green!");
                    }}
                  >
                    WAIT FOR IT…
                  </button>
                ) : (
                  <p className="muted">Arming…</p>
                )}
                {reactMsg && <p className="gt-warn">{reactMsg}</p>}
              </>
            )}

            {/* SEQUENCE — spot the next number in the pattern */}
            {st.round_type === "sequence" && st.sequence && (
              <>
                <div className="gt-card">
                  <div className="gt-round-tag">🔢 Sequence — what comes next?</div>
                  <p className="gt-bignum gt-seq">
                    {st.sequence.shown.join("   ")}   <span className="gt-seq-q">?</span>
                  </p>
                </div>
                {youAnswered ? (
                  <p className="muted">🔒 Locked at {st.your_answer}. Waiting…</p>
                ) : (
                  <div className="gt-number-controls">
                    <input
                      className="gt-number-input"
                      type="number"
                      value={numInput}
                      placeholder="?"
                      aria-label="Next number in the sequence"
                      onChange={(e) => setNumInput(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && numInput.trim()) send({ type: "answer", value: parseInt(numInput, 10) });
                      }}
                    />
                    <button
                      className="gt-primary"
                      disabled={!st.accepting || !numInput.trim()}
                      onClick={() => send({ type: "answer", value: parseInt(numInput, 10) || 0 })}
                    >
                      Lock in
                    </button>
                  </div>
                )}
              </>
            )}

            {/* ODD ONE OUT — which number doesn't belong */}
            {st.round_type === "oddone" && st.oddone && (
              <>
                <div className="gt-card">
                  <div className="gt-round-tag">🃏 Odd One Out — which doesn't belong?</div>
                </div>
                <div className="gt-trivia-grid">
                  {st.oddone.options.map((opt, i) => {
                    const picked = st.your_answer === i;
                    return (
                      <button
                        key={i}
                        className={`gt-answer ${picked ? "picked" : ""}`}
                        disabled={youAnswered || !st.accepting}
                        onClick={() => send({ type: "answer", value: i })}
                      >
                        <span className="gt-answer-key">{String.fromCharCode(65 + i)}</span>
                        {opt}
                      </button>
                    );
                  })}
                </div>
                {youAnswered && <p className="muted">🔒 Locked in. Waiting for the others…</p>}
              </>
            )}

            {/* RAPID TAP — mash the button; most taps wins */}
            {st.round_type === "tap" && st.tap && (
              <>
                <div className="gt-card">
                  <div className="gt-round-tag">👆 Rapid Tap — mash as fast as you can!</div>
                  <p className="muted">
                    {tapDeadlineRef.current == null
                      ? "Tap the button to start your window — most taps wins!"
                      : "GO GO GO!"}
                  </p>
                </div>
                {youAnswered ? (
                  <p className="muted">🔒 {st.your_answer} taps. Waiting…</p>
                ) : (() => {
                  void nowMs; // re-render driver for the countdown
                  const remain = tapDeadlineRef.current != null
                    ? Math.max(0, tapDeadlineRef.current - performance.now())
                    : st.tap.window_ms;
                  return (
                    <div className="gt-tap-wrap">
                      <button className="gt-tap-btn" onClick={handleTap} disabled={!st.accepting}>
                        TAP!<span className="gt-tap-count">{tapCount}</span>
                      </button>
                      <div className="gt-tap-timer">{(remain / 1000).toFixed(1)}s</div>
                    </div>
                  );
                })()}
              </>
            )}

            {/* WORD SCRAMBLE — unscramble the letters */}
            {st.round_type === "scramble" && st.scramble && (
              <>
                <div className="gt-card">
                  <div className="gt-round-tag">🔤 Word Scramble — unscramble it!</div>
                  <p className="gt-bignum gt-scramble">{st.scramble.scramble.split("").join(" ")}</p>
                </div>
                {youAnswered ? (
                  <p className="muted">🔒 Guessed “{st.your_answer}”. Waiting…</p>
                ) : (
                  <div className="gt-number-controls">
                    <input
                      className="gt-number-input gt-word-input"
                      type="text"
                      value={numInput}
                      placeholder="your word"
                      aria-label="Unscrambled word"
                      autoComplete="off"
                      autoCapitalize="characters"
                      onChange={(e) => setNumInput(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && numInput.trim()) send({ type: "answer", value: numInput.trim() });
                      }}
                    />
                    <button
                      className="gt-primary"
                      disabled={!st.accepting || !numInput.trim()}
                      onClick={() => send({ type: "answer", value: numInput.trim() })}
                    >
                      Lock in
                    </button>
                  </div>
                )}
              </>
            )}

            {/* answered roster + force resolve */}
            <div className="gt-answered-row">
              <span className="muted">
                Answered: {(st.answered?.length ?? 0)}/{st.standings.length}
              </span>
              <div className="gt-answered-chips">
                {st.standings.map((s) => (
                  <span key={s.pid} className={`gt-chip ${answeredSet.has(s.pid) ? "done" : ""}`}>
                    {answeredSet.has(s.pid) ? "✓ " : "… "}{s.name}
                  </span>
                ))}
              </div>
            </div>
            <button className="gt-ghost" onClick={() => send({ type: "resolve" })}>Force resolve ⏱</button>
          </div>
        )}

        {/* ── INTERMISSION ── */}
        {st.phase === "intermission" && st.last_results && (
          <Intermission lr={st.last_results} youId={youId} onNext={() => send({ type: "next" })} />
        )}

        {/* ── GAMEOVER ── */}
        {st.phase === "gameover" && (
          <Gameover st={st} youId={youId} onBackToLobby={() => send({ type: "back_to_lobby" })} onLeave={onBack} />
        )}

        {error && <p className="muted">⚠️ {error}</p>}
      </div>
    </div>
  );
}

// ── intermission reveal ──────────────────────────────────────────────────────
function Intermission({ lr, youId, onNext }: { lr: LastResults; youId: string; onNext: () => void }) {
  const rv = lr.reveal;
  let revealNode: React.ReactNode = null;

  if (lr.type === "trivia" && rv.options && rv.correct != null) {
    revealNode = (
      <div className="gt-reveal-card">
        <div className="gt-round-tag">❓ Answer</div>
        {rv.question && <p className="gt-question">{decodeHtml(rv.question)}</p>}
        <div className="gt-trivia-grid">
          {rv.options.map((opt, i) => (
            <div key={i} className={`gt-answer reveal ${i === rv.correct ? "correct" : ""}`}>
              <span className="gt-answer-key">{String.fromCharCode(65 + i)}</span>
              {decodeHtml(opt)}{i === rv.correct ? " ✓" : ""}
            </div>
          ))}
        </div>
      </div>
    );
  } else if (lr.type === "precision" && rv.target != null) {
    revealNode = (
      <div className="gt-reveal-card">
        <div className="gt-round-tag">🎯 Bullseye was {rv.target}</div>
        <PrecisionBar
          target={rv.target}
          pins={lr.answers.map((a) => ({ value: Number(a.answer), name: a.name, you: a.pid === youId }))}
        />
      </div>
    );
  } else if (lr.type === "count" && rv.count != null) {
    revealNode = (
      <div className="gt-reveal-card">
        <div className="gt-round-tag">🔢 There were…</div>
        <p className="gt-bignum">{rv.count}</p>
        {rv.items && <CountPile items={rv.items} revealed />}
      </div>
    );
  } else if (lr.type === "number" && rv.number != null) {
    revealNode = (
      <div className="gt-reveal-card">
        <div className="gt-round-tag">🔢 The number was</div>
        <p className="gt-bignum">{rv.number}</p>
        <p className="muted">Closest without going over wins.</p>
      </div>
    );
  } else if (lr.type === "math" && rv.answer != null) {
    revealNode = (
      <div className="gt-reveal-card">
        <div className="gt-round-tag">🧮 The answer</div>
        <p className="gt-bignum">{rv.expr} = {rv.answer}</p>
      </div>
    );
  } else if (lr.type === "reaction") {
    revealNode = (
      <div className="gt-reveal-card">
        <div className="gt-round-tag">⚡ Quick draw results</div>
        <p className="muted">GO fired after {rv.go_delay} ms.</p>
      </div>
    );
  } else if (lr.type === "sequence" && rv.answer != null) {
    revealNode = (
      <div className="gt-reveal-card">
        <div className="gt-round-tag">🔢 The next number was</div>
        <p className="gt-bignum">{(rv.sequence ?? []).join("   ")}   {String(rv.answer)}</p>
      </div>
    );
  } else if (lr.type === "oddone" && rv.options && rv.correct != null) {
    revealNode = (
      <div className="gt-reveal-card">
        <div className="gt-round-tag">🃏 Odd one out</div>
        <div className="gt-trivia-grid">
          {rv.options.map((opt, i) => (
            <div key={i} className={`gt-answer reveal ${i === rv.correct ? "correct" : ""}`}>
              <span className="gt-answer-key">{String.fromCharCode(65 + i)}</span>
              {opt}{i === rv.correct ? " ✓" : ""}
            </div>
          ))}
        </div>
        {rv.rule && <p className="muted">It’s the odd one out — {rv.rule}.</p>}
      </div>
    );
  } else if (lr.type === "tap") {
    revealNode = (
      <div className="gt-reveal-card">
        <div className="gt-round-tag">👆 Most taps wins</div>
        <p className="muted">{rv.window_ms != null ? `${(rv.window_ms / 1000).toFixed(1)}s of pure mashing.` : "Fingers of fury."}</p>
      </div>
    );
  } else if (lr.type === "scramble" && rv.answer != null) {
    revealNode = (
      <div className="gt-reveal-card">
        <div className="gt-round-tag">🔤 The word was</div>
        <p className="gt-bignum">{String(rv.answer).toUpperCase()}</p>
      </div>
    );
  }

  const fs = new Set(rv.false_starts ?? []);
  const sorted = [...lr.answers].sort((a, b) => b.points - a.points);

  return (
    <div className="gt-block">
      {revealNode}
      <ul className="gt-results">
        {sorted.map((a) => (
          <li key={a.pid} className={a.pid === youId ? "you" : ""}>
            <span className="gt-r-name">{a.name}{a.pid === youId ? " (you)" : ""}</span>
            <span className="gt-r-ans">
              {lr.type === "trivia"
                ? `Option ${String.fromCharCode(65 + Number(a.answer))}`
                : lr.type === "oddone"
                ? `${(rv.options ?? [])[Number(a.answer)] ?? a.answer}`
                : lr.type === "reaction"
                ? (fs.has(a.pid) ? "False start ✗" : `${a.answer} ms`)
                : lr.type === "tap"
                ? `${a.answer} taps`
                : lr.type === "scramble"
                ? `“${a.answer}”`
                : `${a.answer}`}
            </span>
            {a.points > 0 ? (
              <span className="gt-r-pop">+{a.points}</span>
            ) : (
              <span className="gt-r-zero">+0</span>
            )}
          </li>
        ))}
      </ul>
      <div className="gt-actions">
        <button className="gt-primary" onClick={onNext}>Next round ▶</button>
      </div>
    </div>
  );
}

// ── gameover podium ──────────────────────────────────────────────────────────
function Gameover({ st, youId, onBackToLobby, onLeave }: { st: GState; youId: string; onBackToLobby: () => void; onLeave: () => void }) {
  const standings = st.result?.standings ?? st.standings;
  const top3 = standings.slice(0, 3);
  const me = standings.find((s) => s.pid === youId);
  const settle = st.settle;
  // Podium display order: 2nd, 1st, 3rd
  const order = [top3[1], top3[0], top3[2]].filter(Boolean);

  return (
    <div className="gt-block">
      <h2 className="gt-marquee gt-marquee-md">🏆 FINAL PODIUM</h2>
      <div className="gt-podium">
        {order.map((s) => (
          <div key={s.pid} className={`gt-pod gt-pod-${s.rank} ${s.pid === youId ? "you" : ""}`}>
            <div className="gt-pod-badge">{rankBadge(s.rank)}</div>
            <div className="gt-pod-name">{s.name}{s.pid === youId ? " (you)" : ""}</div>
            <div className="gt-pod-block">
              <div className="gt-pod-pts">{s.points} pts</div>
            </div>
          </div>
        ))}
      </div>

      {/* full standings for >3 players */}
      {standings.length > 3 && (
        <ul className="gt-results">
          {standings.slice(3).map((s) => (
            <li key={s.pid} className={s.pid === youId ? "you" : ""}>
              <span className="gt-r-name">{rankBadge(s.rank)} {s.name}{s.pid === youId ? " (you)" : ""}</span>
              <span className="gt-r-ans" />
              <span className="gt-r-zero">{s.points} pts</span>
            </li>
          ))}
        </ul>
      )}

      {settle ? (
        <div className="gt-settle">
          <div className={`gt-settle-net ${settle.net > 0 ? "win" : settle.net < 0 ? "loss" : ""}`}>
            {settle.net > 0 ? "+" : ""}{settle.net.toLocaleString()} Bucks
          </div>
          <div className="muted">
            {me ? `Finished ${rankBadge(me.rank)} ` : ""}
            · share {settle.share.toLocaleString()} of {st.pot.toLocaleString()} pot
          </div>
          {settle.audit_id && <div className="muted gt-receipt">🧾 {settle.audit_id}</div>}
        </div>
      ) : (
        <p className="muted">Settling the pot…</p>
      )}

      <div className="gt-actions">
        <button className="gt-primary" onClick={onBackToLobby}>↩ Play again (same group)</button>
        <button onClick={onLeave}>← Leave</button>
      </div>
    </div>
  );
}

// ── helpers ──────────────────────────────────────────────────────────────────
let _decoder: HTMLTextAreaElement | null = null;
function decodeHtml(s: string): string {
  // opentdb questions arrive HTML-escaped on the wire after unescape on the
  // server too, but guard against any residual entities defensively.
  if (!s.includes("&")) return s;
  if (!_decoder) _decoder = document.createElement("textarea");
  _decoder.innerHTML = s;
  return _decoder.value;
}
