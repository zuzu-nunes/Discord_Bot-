import { useEffect, useRef, useState, useCallback } from "react";
import Phaser from "phaser";
import type { Session } from "../../discord";
import { suspendThemeFx } from "../../themeFx";
import { playSound } from "../../sounds";
import { flashWin, flashLoss, celebrate } from "../../effects";
import { OrbitalScene, VIEW_W, VIEW_H } from "./scene";
import { LEVELS } from "./levels";
import type { OGState, ShotOutcome } from "./types";
import "./orbital_golf.css";

interface Props {
  session: Session;
  onBack: () => void;
}

const DEFAULT_STAKE = 500;
const WS_URL = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/orbital_golf`;

// ── Helpers ───────────────────────────────────────────────────────────────────

const PARS = LEVELS.map((l) => l.par);
const TOTAL_PAR = PARS.reduce((a, b) => a + b, 0);

function scoreClass(strokes: number, par: number) {
  if (strokes < par) return "under-par";
  if (strokes > par) return "over-par";
  return "at-par";
}

function totalStr(scores: number[]) {
  const total = scores.reduce((a, b) => a + b, 0);
  const completedPar = PARS.slice(0, scores.length).reduce((a, b) => a + b, 0);
  const diff = total - completedPar;
  if (diff === 0) return "E";
  return diff > 0 ? `+${diff}` : `${diff}`;
}

function localBestKey() { return "og_solo_best_v1"; }

function getSoloBest(): number[] | null {
  try {
    const raw = localStorage.getItem(localBestKey());
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (Array.isArray(parsed) && parsed.length === LEVELS.length) return parsed;
  } catch { /* ignore */ }
  return null;
}

function saveSoloBest(scores: number[]) {
  try { localStorage.setItem(localBestKey(), JSON.stringify(scores)); } catch { /* ignore */ }
}

// ── Top-level component ───────────────────────────────────────────────────────

export function OrbitalGolf({ session, onBack }: Props) {
  const [mode, setMode] = useState<"pick" | "solo" | "multi">("pick");

  if (mode === "pick") {
    return <ModePicker onSolo={() => setMode("solo")} onMulti={() => setMode("multi")} onBack={onBack} />;
  }
  if (mode === "solo") {
    return <SoloMode session={session} onBack={() => setMode("pick")} />;
  }
  return <MultiMode session={session} onBack={() => setMode("pick")} />;
}

// ── Mode Picker ───────────────────────────────────────────────────────────────

function ModePicker({ onSolo, onMulti, onBack }: {
  onSolo: () => void; onMulti: () => void; onBack: () => void;
}) {
  return (
    <div className="og-root">
      <div className="og-lobby">
        <div className="og-title">🌌 Orbital Golf</div>
        <div className="og-subtitle">
          Fling a probe through gravity wells.<br />Fewest strokes across {LEVELS.length} holes wins.
        </div>
        <div className="og-mode-cards">
          <button className="og-mode-card" onClick={onSolo}>
            <span className="emoji">🚀</span>
            <span className="label">Solo Practice</span>
            <span className="desc">Play all {LEVELS.length} holes.<br />No stakes — just skill.</span>
          </button>
          <button className="og-mode-card" onClick={onMulti}>
            <span className="emoji">🏆</span>
            <span className="label">Challenge</span>
            <span className="desc">2–4 players.<br />Ante up — lowest score takes the pot.</span>
          </button>
        </div>
        <button className="og-btn og-btn-secondary" onClick={onBack}>← Back</button>
      </div>
    </div>
  );
}

// ── Solo Mode ─────────────────────────────────────────────────────────────────

function SoloMode({ onBack }: { session: Session; onBack: () => void }) {
  const mountRef = useRef<HTMLDivElement>(null);
  const gameRef  = useRef<Phaser.Game | null>(null);
  const sceneRef = useRef<OrbitalScene | null>(null);

  const [holeIdx, setHoleIdx]       = useState(0);
  const [strokes, setStrokes]       = useState(0);
  const [scores, setScores]         = useState<number[]>([]);
  const [canShoot, setCanShoot]     = useState(true);
  const [done, setDone]             = useState(false);

  const stateRef = useRef({ holeIdx: 0, strokes: 0, scores: [] as number[], canShoot: true });

  useEffect(() => {
    stateRef.current = { holeIdx, strokes, scores, canShoot };
  }, [holeIdx, strokes, scores, canShoot]);

  const onShotFired = useCallback((angle: number, power: number) => {
    const scene = sceneRef.current;
    if (!scene) return;
    const st = stateRef.current;
    setStrokes(st.strokes + 1);
    stateRef.current.strokes = st.strokes + 1;
    setCanShoot(false);
    stateRef.current.canShoot = false;
    scene.setCanShoot(false);
    scene.playbackShot(angle, power);
  }, []);

  const onShotResult = useCallback((outcome: ShotOutcome) => {
    const scene = sceneRef.current;
    if (!scene) return;
    const st = stateRef.current;

    if (outcome === "sink") {
      playSound("win");
      celebrate(true);
      const newScores = [...st.scores, st.strokes];
      setScores(newScores);
      stateRef.current.scores = newScores;

      const nextHole = st.holeIdx + 1;
      if (nextHole >= LEVELS.length) {
        // Course complete
        const best = getSoloBest();
        const newTotal = newScores.reduce((a, b) => a + b, 0);
        const bestTotal = best ? best.reduce((a, b) => a + b, 0) : Infinity;
        if (newTotal < bestTotal) saveSoloBest(newScores);
        setDone(true);
      } else {
        setTimeout(() => {
          setHoleIdx(nextHole);
          stateRef.current.holeIdx = nextHole;
          setStrokes(0);
          stateRef.current.strokes = 0;
          scene.loadLevel(nextHole);
          setCanShoot(true);
          stateRef.current.canShoot = true;
          scene.setCanShoot(true);
        }, 1400);
      }
    } else {
      playSound("tick");
      setTimeout(() => {
        setCanShoot(true);
        stateRef.current.canShoot = true;
        scene.setCanShoot(true);
      }, 750);
    }
  }, []);

  useEffect(() => {
    if (!mountRef.current) return;
    suspendThemeFx(true);

    const scene = new OrbitalScene(0);
    sceneRef.current = scene;
    scene.setCallbacks({ onShotFired, onShotResult });

    const game = new Phaser.Game({
      type: Phaser.AUTO,
      width: VIEW_W,
      height: VIEW_H,
      backgroundColor: "#04040f",
      parent: mountRef.current,
      scene,
      physics: { default: "arcade" },
      scale: { mode: Phaser.Scale.FIT, autoCenter: Phaser.Scale.CENTER_BOTH },
    });
    gameRef.current = game;
    scene.setCanShoot(true);

    return () => {
      game.destroy(true);
      gameRef.current = null;
      sceneRef.current = null;
      suspendThemeFx(false);
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const level = LEVELS[holeIdx];
  const best = getSoloBest();

  if (done) {
    const total = scores.reduce((a, b) => a + b, 0);
    const diff = total - TOTAL_PAR;
    return (
      <div className="og-root">
        <div className="og-lobby">
          <div className="og-title">Course Complete!</div>
          <div className="og-subtitle">
            {diff < 0 ? `${Math.abs(diff)} under par 🎉` :
             diff > 0 ? `${diff} over par` : "Even par ⚡"}
          </div>
          <SoloScorecard scores={scores} best={best} />
          <div style={{ display: "flex", gap: 10 }}>
            <button className="og-btn og-btn-primary" onClick={() => {
              setHoleIdx(0); setStrokes(0); setScores([]); setDone(false);
              stateRef.current = { holeIdx: 0, strokes: 0, scores: [], canShoot: true };
              sceneRef.current?.loadLevel(0);
              sceneRef.current?.setCanShoot(true);
            }}>
              Play Again
            </button>
            <button className="og-btn og-btn-secondary" onClick={onBack}>← Back</button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="og-root">
      <div className="og-game-wrap">
        <div className="og-hud">
          <span className="og-hud-hole">Hole {holeIdx + 1}/{LEVELS.length}</span>
          <span className="og-hud-par">Par {level.par}</span>
          <span className="og-hud-strokes">
            Stroke{strokes !== 1 ? "s" : ""}: <b>{strokes}</b>
          </span>
          <span style={{ color: "#668", fontSize: "0.75rem" }}>
            {scores.length > 0 && `Course: ${totalStr(scores)}`}
          </span>
          <button className="og-btn og-btn-secondary" style={{ padding: "4px 12px", fontSize: "0.78rem" }} onClick={onBack}>✕</button>
        </div>
        <div className="og-level-bar">
          <span className="og-level-name">{level.name}</span>
          <span>{level.flavor}</span>
        </div>
        <div className="og-canvas-wrap" ref={mountRef} />
        {best && (
          <div className="og-best-strip">
            Personal best: {best.reduce((a, b) => a + b, 0)} strokes
            ({totalStr(best)} vs par)
          </div>
        )}
      </div>
    </div>
  );
}

function SoloScorecard({ scores, best }: { scores: number[]; best: number[] | null }) {
  return (
    <div className="og-scorecard">
      <table>
        <thead>
          <tr>
            <th>Hole</th>
            <th>Par</th>
            <th>This Round</th>
            {best && <th>Best</th>}
          </tr>
        </thead>
        <tbody>
          {LEVELS.map((lvl, i) => (
            <tr key={i}>
              <td>{i + 1}. {lvl.name}</td>
              <td>{lvl.par}</td>
              <td>
                {scores[i] !== undefined ? (
                  <span className={scoreClass(scores[i], lvl.par)}>{scores[i]}</span>
                ) : "—"}
              </td>
              {best && (
                <td>
                  {best[i] !== undefined ? (
                    <span className={scoreClass(best[i], lvl.par)}>{best[i]}</span>
                  ) : "—"}
                </td>
              )}
            </tr>
          ))}
          <tr>
            <td><b>Total</b></td>
            <td>{TOTAL_PAR}</td>
            <td><b>{scores.reduce((a, b) => a + b, 0)}</b> ({totalStr(scores)})</td>
            {best && <td><b>{best.reduce((a, b) => a + b, 0)}</b></td>}
          </tr>
        </tbody>
      </table>
    </div>
  );
}

// ── Multiplayer Mode ──────────────────────────────────────────────────────────

type MultiScreen = "join" | "lobby" | "playing" | "gameover";

function MultiMode({ session, onBack }: { session: Session; onBack: () => void }) {
  const mountRef  = useRef<HTMLDivElement>(null);
  const gameRef   = useRef<Phaser.Game | null>(null);
  const sceneRef  = useRef<OrbitalScene | null>(null);
  const wsRef     = useRef<WebSocket | null>(null);

  const [screen, setScreen]   = useState<MultiScreen>("join");
  const [stake, setStake]     = useState(DEFAULT_STAKE);
  const [state, setState]     = useState<OGState | null>(null);
  const [error, setError]     = useState<string | null>(null);
  const [canShoot, setCanShoot] = useState(false);

  const stateRef    = useRef<OGState | null>(null);
  const canShootRef = useRef(false);

  useEffect(() => { stateRef.current = state; }, [state]);
  useEffect(() => { canShootRef.current = canShoot; }, [canShoot]);

  // Track my pid
  const [myPid, setMyPid] = useState<string | null>(null);

  const sendWs = useCallback((msg: object) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(msg));
  }, []);

  const onShotFired = useCallback((angle: number, power: number) => {
    sendWs({ type: "shot", angle, power });
  }, [sendWs]);

  const onShotResult = useCallback((outcome: ShotOutcome) => {
    const st = stateRef.current;
    if (!st || !st.awaiting_result) return;
    if (st.awaiting_result !== myPid) return;
    sendWs({ type: "result", outcome });
  }, [sendWs, myPid]);

  // Phaser setup (once)
  const setupPhaser = useCallback(() => {
    if (!mountRef.current || gameRef.current) return;
    suspendThemeFx(true);
    const scene = new OrbitalScene(0);
    sceneRef.current = scene;
    scene.setCallbacks({ onShotFired, onShotResult });
    const game = new Phaser.Game({
      type: Phaser.AUTO,
      width: VIEW_W,
      height: VIEW_H,
      backgroundColor: "#04040f",
      parent: mountRef.current,
      scene,
      physics: { default: "arcade" },
      scale: { mode: Phaser.Scale.FIT, autoCenter: Phaser.Scale.CENTER_BOTH },
    });
    gameRef.current = game;
  }, [onShotFired, onShotResult]);

  const destroyPhaser = useCallback(() => {
    gameRef.current?.destroy(true);
    gameRef.current = null;
    sceneRef.current = null;
    suspendThemeFx(false);
  }, []);

  useEffect(() => {
    return () => {
      wsRef.current?.close();
      destroyPhaser();
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const connect = useCallback(() => {
    setError(null);
    const ws = new WebSocket(WS_URL);
    wsRef.current = ws;

    ws.onopen = () => {
      const auth = session.mock
        ? { user_id: session.userId }
        : { token: session.accessToken };
      ws.send(JSON.stringify({ ...auth, type: "join", stake }));
    };

    ws.onmessage = (ev) => {
      let msg: OGState & { type?: string; error?: string };
      try { msg = JSON.parse(ev.data); } catch { return; }

      if (msg.type === "error") { setError(msg.error ?? "Unknown error"); return; }

      // Capture own pid from first state push
      if (msg.you && !myPid) setMyPid(msg.you);

      setState(msg);
      const st = msg;

      // Update screen
      if (st.phase === "waiting") setScreen("lobby");
      if (st.phase === "playing") {
        setScreen("playing");
        setupPhaser();
        // Load correct hole in scene
        const sc = sceneRef.current;
        if (sc) sc.loadLevel(st.current_hole);
      }
      if (st.phase === "gameover") {
        setScreen("gameover");
        if (st.settle?.outcome === "win") { flashWin(); celebrate(true); playSound("win"); }
        else if (st.settle?.outcome === "loss") { flashLoss(); playSound("lose"); }
      }

      // Handle incoming shot event
      if (st.shot_event && st.phase === "playing") {
        const ev = st.shot_event;
        const sc = sceneRef.current;
        if (sc) {
          sc.loadLevel(ev.hole);
          sc.playbackShot(ev.angle, ev.power);
        }
      }

      // Shooting permissions
      const mine = st.phase === "playing" && st.is_your_turn;
      if (mine !== canShootRef.current) {
        setCanShoot(mine);
        sceneRef.current?.setCanShoot(mine);
        if (mine) playSound("tick");
      }
    };

    ws.onerror = () => setError("Connection failed.");
    ws.onclose = () => {
      wsRef.current = null;
      if (screen !== "gameover") setError("Disconnected.");
    };
  }, [session, stake, myPid, setupPhaser, screen]); // eslint-disable-line react-hooks/exhaustive-deps

  // ── Render ────────────────────────────────────────────────────────────────

  if (screen === "join") {
    return (
      <div className="og-root">
        <div className="og-lobby">
          <div className="og-title">🌌 Orbital Golf</div>
          <div className="og-subtitle">Challenge — 2 to 4 players</div>
          {error && <div style={{ color: "#f88", fontSize: "0.85rem" }}>{error}</div>}
          <div className="og-stake-row">
            <label>Stake per player:</label>
            <input
              className="og-stake-input"
              type="number"
              min={100} max={50000} step={100}
              value={stake}
              onChange={(e) => setStake(Math.max(100, parseInt(e.target.value) || DEFAULT_STAKE))}
            />
            <span style={{ fontSize: "0.8rem", color: "#889" }}>🪙</span>
          </div>
          <div style={{ display: "flex", gap: 10 }}>
            <button className="og-btn og-btn-primary" onClick={connect}>Find Game</button>
            <button className="og-btn og-btn-secondary" onClick={onBack}>← Back</button>
          </div>
        </div>
      </div>
    );
  }

  if (screen === "lobby") {
    const players = state?.players ?? [];
    const isHost = players[0]?.pid === myPid;
    return (
      <div className="og-root">
        <div className="og-lobby">
          <div className="og-title">🌌 Orbital Golf</div>
          <div className="og-subtitle">Waiting for players… ({players.length}/4)</div>
          {error && <div style={{ color: "#f88", fontSize: "0.85rem" }}>{error}</div>}
          <div className="og-player-list">
            {players.map((p, i) => (
              <div key={p.pid} className="og-player-row">
                {i === 0 ? "👑" : "🚀"} {p.name}
                {p.pid === myPid && <span className="you-badge">YOU</span>}
              </div>
            ))}
          </div>
          <div style={{ color: "#668", fontSize: "0.8rem" }}>
            Stake: {state?.stake?.toLocaleString()} 🪙 · Pot: {state?.pot?.toLocaleString()} 🪙
          </div>
          <div style={{ display: "flex", gap: 10 }}>
            {isHost && players.length >= 2 && (
              <button className="og-btn og-btn-primary" onClick={() => sendWs({ type: "start" })}>
                Tee Off!
              </button>
            )}
            {!isHost && <div style={{ color: "#778", fontSize: "0.85rem" }}>Waiting for host…</div>}
            <button className="og-btn og-btn-secondary" onClick={() => { wsRef.current?.close(); onBack(); }}>
              Leave
            </button>
          </div>
        </div>
      </div>
    );
  }

  if (screen === "gameover" || (screen === "playing" && state?.phase === "gameover")) {
    return (
      <GameoverScreen
        state={state!}
        myPid={myPid}
        onBack={() => { wsRef.current?.close(); onBack(); }}
        onPlayAgain={() => sendWs({ type: "back_to_lobby" })}
      />
    );
  }

  // playing screen
  const st = state;
  const holeIdx = st?.current_hole ?? 0;
  const level = LEVELS[holeIdx];
  const me = st?.players.find((p) => p.pid === myPid);
  const currentTurner = st?.players.find((p) => p.pid === st?.current_player);
  const isMyTurn = st?.is_your_turn ?? false;

  return (
    <div className="og-root">
      <div className="og-game-wrap">
        <div className="og-hud">
          <span className="og-hud-hole">
            Hole {holeIdx + 1}/{LEVELS.length}
          </span>
          <span className="og-hud-par">Par {level?.par}</span>
          <span className="og-hud-strokes">
            You: <b>{me?.current_strokes ?? 0}</b>
          </span>
          <div className="og-hud-scores">
            {(st?.players ?? []).map((p) => (
              <span
                key={p.pid}
                className={[
                  "og-score-chip",
                  p.pid === myPid ? "is-you" : "",
                  p.pid === st?.current_player ? "is-turn" : "",
                  p.hole_done ? "is-done" : "",
                ].filter(Boolean).join(" ")}
              >
                {p.name.split(" ")[0]}: {totalStr(p.scores)}
              </span>
            ))}
          </div>
          <button
            className="og-btn og-btn-danger"
            style={{ padding: "3px 10px", fontSize: "0.76rem" }}
            onClick={() => { wsRef.current?.close(); onBack(); }}
          >
            Leave
          </button>
        </div>
        <div className="og-level-bar">
          <span className="og-level-name">{level?.name}</span>
          <span>{level?.flavor}</span>
        </div>
        <div
          className={`og-turn-banner${isMyTurn ? " is-yours" : ""}`}
        >
          {isMyTurn
            ? "🎯 Your turn — drag from the tee to aim and release to shoot!"
            : st?.awaiting_result
            ? `🚀 ${currentTurner?.name ?? "?"} is in flight…`
            : `⏳ ${currentTurner?.name ?? "?"}'s turn`}
        </div>
        <div className="og-canvas-wrap" ref={mountRef} />
        {error && <div style={{ color: "#f88", fontSize: "0.8rem", padding: 6 }}>{error}</div>}
      </div>
    </div>
  );
}

// ── Gameover screen ───────────────────────────────────────────────────────────

function GameoverScreen({ state, myPid, onBack, onPlayAgain }: {
  state: OGState; myPid: string | null; onBack: () => void; onPlayAgain: () => void;
}) {
  const players = [...state.players].sort((a, b) => a.total - b.total);
  const winner = players[0];
  const diff = winner.total - TOTAL_PAR;

  return (
    <div className="og-root">
      <div className="og-lobby">
        <div className="og-title">🏆 Round Over</div>
        <div className="og-subtitle">
          {winner.name} wins!{" "}
          {diff < 0 ? `${Math.abs(diff)} under par` : diff > 0 ? `${diff} over par` : "Even par"}
        </div>
        {state.settle && (
          <div style={{
            background: state.settle.outcome === "win" ? "#0a1a0a" : "#1a0a0a",
            border: `1px solid ${state.settle.outcome === "win" ? "#2a4a2a" : "#4a2a2a"}`,
            borderRadius: 8, padding: "10px 18px", fontSize: "0.85rem", textAlign: "center",
          }}>
            {state.settle.outcome === "win"
              ? `+${state.settle.delta.toLocaleString()} 🪙 — you won the pot!`
              : state.settle.outcome === "tie"
              ? `Tie — stake returned`
              : `-${Math.abs(state.settle.delta).toLocaleString()} 🪙`}
          </div>
        )}
        <div className="og-scorecard">
          <table>
            <thead>
              <tr>
                <th>#</th>
                <th>Player</th>
                {LEVELS.map((_l, i) => <th key={i}>{i + 1}</th>)}
                <th>Total</th>
              </tr>
            </thead>
            <tbody>
              {players.map((p, rank) => {
                const isWinner = rank === 0;
                const diff2 = p.total - TOTAL_PAR;
                return (
                  <tr key={p.pid} className={isWinner ? "winner-row" : ""}>
                    <td>{rank === 0 ? "🥇" : rank === 1 ? "🥈" : "🥉"}</td>
                    <td>
                      {p.name}
                      {p.pid === myPid && " (you)"}
                    </td>
                    {LEVELS.map((l, i) => (
                      <td key={i}>
                        {p.scores[i] !== undefined ? (
                          <span className={scoreClass(p.scores[i], l.par)}>
                            {p.scores[i]}
                          </span>
                        ) : "—"}
                      </td>
                    ))}
                    <td>
                      <b>{p.total}</b>
                      <span style={{ color: "#668", fontSize: "0.75rem", marginLeft: 4 }}>
                        {diff2 === 0 ? "E" : diff2 > 0 ? `+${diff2}` : diff2}
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <div style={{ display: "flex", gap: 10 }}>
          <button className="og-btn og-btn-primary" onClick={onPlayAgain}>
            ↩ Play again (same group)
          </button>
          <button className="og-btn og-btn-secondary" onClick={onBack}>Leave</button>
        </div>
      </div>
    </div>
  );
}
