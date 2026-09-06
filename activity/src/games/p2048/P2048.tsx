import { useCallback, useEffect, useRef, useState } from "react";
import type { Session } from "../../discord";
import { getSession } from "../../discord";
import { celebrate } from "../../effects";
import "./p2048.css";

// ── Local API helper ────────────────────────────────────────────────────────
// We may not edit src/api.ts, so this duplicates its auth pattern: real Discord
// sends the Bearer token; mock dev mode relies on the Vite proxy's shared secret
// and passes the dev user_id (as a STRING — snowflakes overflow Number()).
async function p2048Fetch(path: string, body: Record<string, unknown>): Promise<P2048Payload> {
  const session = getSession();
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (!session.mock) headers["Authorization"] = `Bearer ${session.accessToken}`;
  const res = await fetch(`/api${path}`, {
    method: "POST",
    headers,
    body: JSON.stringify({ ...body, ...(session.mock ? { user_id: session.userId } : {}) }),
  });
  return res.json().catch(() => ({ success: false, reason: `HTTP ${res.status}` }));
}

type Direction = "up" | "down" | "left" | "right";

interface TraceEntry {
  from: [number, number];
  to: [number, number];
  merged: boolean;
}
interface MilestonePayout {
  tile: number;
  reward: number;
  audit_id: string | null;
  new_balance: number;
}
interface P2048Payload {
  success: boolean;
  reason?: string;
  board?: number[][];
  score?: number;
  highest?: number;
  move_count?: number;
  game_over?: boolean;
  last_spawn?: [number, number] | null;
  trace?: TraceEntry[];
  milestones?: Record<string, number>;
  claimed?: number[];
  payouts?: MilestonePayout[];
}

const SIZE = 4;
// Slide animation is 120ms — defined in p2048.css (.p2048-tile.sliding).
const LADDER = [512, 1024, 2048];

function prefersReducedMotion(): boolean {
  return typeof window !== "undefined"
    && !!window.matchMedia
    && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

// Tile-value -> css class suffix; high tiles get bright treatments.
function tileClass(v: number): string {
  if (v <= 2048) return `v${v}`;
  return "vsuper";
}

interface Toast {
  id: number;
  tile: number;
  reward: number;
  auditId: string | null;
}

export function P2048({ session: _session, onBack }: { session: Session; onBack: () => void }) {
  const [board, setBoard] = useState<number[][]>(emptyBoard());
  const [score, setScore] = useState(0);
  const [highest, setHighest] = useState(0);
  const [gameOver, setGameOver] = useState(false);
  const [claimed, setClaimed] = useState<number[]>([]);
  const [milestones, setMilestones] = useState<Record<string, number>>({ "512": 200, "1024": 600, "2048": 2000 });
  const [status, setStatus] = useState("Loading today's board…");
  const [loaded, setLoaded] = useState(false);
  const [toasts, setToasts] = useState<Toast[]>([]);

  // Per-cell animation hints for the most recent move, keyed "r-c".
  const [slideMap, setSlideMap] = useState<Record<string, { dx: number; dy: number }>>({});
  const [mergedCells, setMergedCells] = useState<Set<string>>(new Set());
  const [spawnCell, setSpawnCell] = useState<string | null>(null);

  // Synchronous re-entry guard — state can't stop two key events that land in
  // the same tick before React re-renders. Mirrors games/wordle/Wordle.tsx.
  const inFlightRef = useRef(false);
  const gameOverRef = useRef(false);
  const toastIdRef = useRef(0);

  useEffect(() => { gameOverRef.current = gameOver; }, [gameOver]);

  const applyPayload = useCallback((res: P2048Payload, withTrace: boolean) => {
    if (res.board) setBoard(res.board);
    if (typeof res.score === "number") setScore(res.score);
    if (typeof res.highest === "number") setHighest(res.highest);
    if (typeof res.game_over === "boolean") setGameOver(res.game_over);
    if (res.claimed) setClaimed(res.claimed);
    if (res.milestones) setMilestones(res.milestones);

    // Animation hints derived from the move trace + last spawn.
    if (withTrace && !prefersReducedMotion()) {
      const slides: Record<string, { dx: number; dy: number }> = {};
      const merges = new Set<string>();
      for (const t of res.trace ?? []) {
        const [tr, tc] = t.to;
        const [fr, fc] = t.from;
        const key = `${tr}-${tc}`;
        // Tile renders at its destination; slide it from origin by a negative
        // offset that resolves to 0 after the transition kicks in.
        slides[key] = { dx: fc - tc, dy: fr - tr };
        if (t.merged) merges.add(key);
      }
      setSlideMap(slides);
      setMergedCells(merges);
      setSpawnCell(res.last_spawn ? `${res.last_spawn[0]}-${res.last_spawn[1]}` : null);
      // Clear the slide offset on the next frame so transitions animate to home.
      requestAnimationFrame(() => requestAnimationFrame(() => setSlideMap({})));
    } else {
      setSlideMap({});
      setMergedCells(new Set());
      setSpawnCell(null);
    }

    // Milestone payouts -> golden toasts + confetti.
    for (const p of res.payouts ?? []) {
      const id = ++toastIdRef.current;
      setToasts((cur) => [...cur, { id, tile: p.tile, reward: p.reward, auditId: p.audit_id }]);
      setTimeout(() => setToasts((cur) => cur.filter((x) => x.id !== id)), 5000);
    }
    if ((res.payouts ?? []).length > 0) celebrate(true);
  }, []);

  // ── initial load ────────────────────────────────────────────────────────
  useEffect(() => {
    let alive = true;
    p2048Fetch("/games/2048/state", {})
      .then((res) => {
        if (!alive) return;
        if (!res.success) {
          setStatus(`❌ ${res.reason ?? "Could not load the board."}`);
          setLoaded(true);
          return;
        }
        applyPayload(res, false);
        setStatus("");
        setLoaded(true);
      })
      .catch((e) => {
        if (!alive) return;
        setStatus(String(e));
        setLoaded(true);
      });
    return () => { alive = false; };
  }, [applyPayload]);

  const move = useCallback(async (dir: Direction) => {
    if (inFlightRef.current || gameOverRef.current) return;
    inFlightRef.current = true;
    try {
      const res = await p2048Fetch("/games/2048/move", { direction: dir });
      if (!res.success) {
        // 400 = no tiles moved (invalid). Silent; not an error worth surfacing.
        return;
      }
      applyPayload(res, true);
      setStatus("");
    } catch (e) {
      setStatus(String(e));
    } finally {
      inFlightRef.current = false;
    }
  }, [applyPayload]);

  // ── keyboard: arrows + WASD ───────────────────────────────────────────────
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const dir = KEY_DIRS[e.key];
      if (!dir) return;
      e.preventDefault();
      void move(dir);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [move]);

  // ── touch swipe ───────────────────────────────────────────────────────────
  const touchStart = useRef<{ x: number; y: number } | null>(null);
  function onTouchStart(e: React.TouchEvent) {
    const t = e.touches[0];
    touchStart.current = { x: t.clientX, y: t.clientY };
  }
  function onTouchEnd(e: React.TouchEvent) {
    const start = touchStart.current;
    touchStart.current = null;
    if (!start) return;
    const t = e.changedTouches[0];
    const dx = t.clientX - start.x;
    const dy = t.clientY - start.y;
    const adx = Math.abs(dx);
    const ady = Math.abs(dy);
    if (Math.max(adx, ady) < 24) return; // ignore taps
    if (adx > ady) void move(dx > 0 ? "right" : "left");
    else void move(dy > 0 ? "down" : "up");
  }

  const milestonesEarned = LADDER.filter((t) => claimed.includes(t));

  return (
    <div className="p2048">
      <header className="p2048-topbar">
        <button onClick={onBack}>← Back</button>
        <h1>🔢 2048</h1>
        <span className="p2048-daily-note">Daily board — same for you all day</span>
      </header>

      <div className="p2048-stats">
        <div className="p2048-stat">
          <span className="p2048-stat-label">Score</span>
          <span className="p2048-stat-val">{score.toLocaleString()}</span>
        </div>
        <div className="p2048-stat">
          <span className="p2048-stat-label">Best Tile</span>
          <span className="p2048-stat-val">{highest.toLocaleString()}</span>
        </div>
      </div>

      <div className="p2048-ladder" aria-label="Milestone ladder">
        {LADDER.map((tile) => {
          const lit = claimed.includes(tile);
          const reward = milestones[String(tile)];
          return (
            <div key={tile} className={`p2048-chip${lit ? " lit" : ""}`}>
              <span className="p2048-chip-tile">{tile}</span>
              <span className="p2048-chip-reward">
                {lit && "✓ "}{reward != null ? `${reward.toLocaleString()} Bucks` : ""}
              </span>
            </div>
          );
        })}
      </div>

      <div
        className="p2048-board"
        onTouchStart={onTouchStart}
        onTouchEnd={onTouchEnd}
        aria-label="2048 board"
      >
        {/* Static background grid cells. */}
        {Array.from({ length: SIZE * SIZE }).map((_, i) => (
          <div key={`bg-${i}`} className="p2048-cell" />
        ))}
        {/* Value tiles, positioned over the grid. */}
        {board.map((row, r) =>
          row.map((v, c) => {
            if (v === 0) return null;
            const key = `${r}-${c}`;
            const slide = slideMap[key];
            const isMerged = mergedCells.has(key);
            const isSpawn = spawnCell === key && !slide && !isMerged;
            const style: React.CSSProperties = {
              gridRowStart: r + 1,
              gridColumnStart: c + 1,
              transform: slide ? `translate(${slide.dx * 100}%, ${slide.dy * 100}%)` : undefined,
            };
            return (
              <div
                key={key}
                className={
                  `p2048-tile ${tileClass(v)}` +
                  (slide ? " sliding" : "") +
                  (isMerged ? " merged" : "") +
                  (isSpawn ? " spawned" : "")
                }
                style={style}
              >
                <span className="p2048-tile-val">{v}</span>
              </div>
            );
          })
        )}

        {gameOver && (
          <div className="p2048-overlay">
            <h2>Game Over</h2>
            <p className="p2048-final-score">Final score: {score.toLocaleString()}</p>
            <p className="p2048-final-best">Best tile: {highest.toLocaleString()}</p>
            {milestonesEarned.length > 0 ? (
              <p className="p2048-final-milestones">
                Milestones today: {milestonesEarned.join(", ")}
              </p>
            ) : (
              <p className="p2048-final-milestones muted">No milestones earned today.</p>
            )}
            <p className="muted">Come back tomorrow for a new board.</p>
          </div>
        )}
      </div>

      {status && <p className="p2048-status" aria-live="polite">{status}</p>}
      {!status && loaded && !gameOver && (
        <p className="p2048-hint">Arrow keys / WASD / swipe to move.</p>
      )}

      {/* Golden milestone toasts. */}
      <div className="p2048-toasts">
        {toasts.map((t) => (
          <div key={t.id} className="p2048-toast">
            <strong>+{t.reward.toLocaleString()} Bucks</strong> — {t.tile} tile! 🎉
            {t.auditId && <span className="p2048-toast-id"> 🧾 {t.auditId}</span>}
          </div>
        ))}
      </div>
    </div>
  );
}

function emptyBoard(): number[][] {
  return Array.from({ length: SIZE }, () => Array.from({ length: SIZE }, () => 0));
}

const KEY_DIRS: Record<string, Direction | undefined> = {
  ArrowUp: "up",
  ArrowDown: "down",
  ArrowLeft: "left",
  ArrowRight: "right",
  w: "up", W: "up",
  s: "down", S: "down",
  a: "left", A: "left",
  d: "right", D: "right",
};
