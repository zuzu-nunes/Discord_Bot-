import { useEffect, useRef, useState } from "react";
import Phaser from "phaser";
import { CrossyScene, VIEW_W, VIEW_H } from "./scene";
import { celebrate } from "../../effects";
import { suspendThemeFx } from "../../themeFx";
import type { Session } from "../../discord";
import {
  submitCrossyScore,
  getCrossyLeaderboard,
  type CrossyRow,
  type CrossyScoreResult,
} from "./crossyApi";
import "./crossy.css";

// Live HUD estimate of Bucks earned mid-run (server is authoritative; the
// real value, plus any daily-cap clip, comes back in the score response).
const BUCKS_PER_ROW = 1 / 5; // 1 Buck per 5 rows

export function Crossy({ session, onBack }: { session: Session; onBack: () => void }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const sceneRef = useRef<CrossyScene | null>(null);
  // Guards a single submit per death (StrictMode / rapid re-renders can re-fire).
  const submittingRef = useRef(false);

  const [distance, setDistance] = useState(0);
  const [best, setBest] = useState<number | null>(null);
  const [board, setBoard] = useState<CrossyRow[]>([]);
  const [result, setResult] = useState<CrossyScoreResult | null>(null);
  const [dead, setDead] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  function refreshBoard() {
    getCrossyLeaderboard(session)
      .then((rows) => {
        setBoard(rows);
        const mine = rows.find((r) => String(r.user_id) === session.userId);
        if (mine) setBest((b) => (b === null ? mine.best : Math.max(b, mine.best)));
      })
      .catch(() => {});
  }

  // Build the Phaser game once; wire scene events to React.
  useEffect(() => {
    refreshBoard();
    // Crossy runs its own Phaser rAF loop — pause the animated theme backdrop
    // (a second canvas loop) while we're here so they don't fight for frames.
    suspendThemeFx(true);

    const scene = new CrossyScene();
    sceneRef.current = scene;
    const game = new Phaser.Game({
      type: Phaser.AUTO,
      parent: containerRef.current!,
      width: VIEW_W,
      height: VIEW_H,
      backgroundColor: "#10131a",
      scale: { mode: Phaser.Scale.FIT, autoCenter: Phaser.Scale.CENTER_BOTH },
      scene,
    });

    const onDeath = (finalDistance: number) => {
      setDistance(finalDistance);
      setDead(true);
      if (submittingRef.current) return; // double-submit guard
      submittingRef.current = true;
      setSubmitting(true);
      submitCrossyScore(session, finalDistance)
        .then((res) => {
          setResult(res);
          if (typeof res.best === "number") setBest(res.best);
          celebrate(res.improved ? true : null);
          if (res.improved) refreshBoard();
        })
        .catch(() => setResult(null))
        .finally(() => setSubmitting(false));
    };

    // The scene emits "death" on game over. Distance is polled (cheap) so we
    // don't spam an event on every hop.
    game.events.on("death", onDeath);
    const poll = window.setInterval(() => {
      const d = sceneRef.current?.getDistance();
      if (typeof d === "number") setDistance(d);
    }, 120);

    return () => {
      window.clearInterval(poll);
      game.events.off("death", onDeath);
      game.destroy(true);
      sceneRef.current = null;
      suspendThemeFx(false); // resume the theme backdrop on the way out
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function hopAgain() {
    setDead(false);
    setResult(null);
    setDistance(0);
    submittingRef.current = false;
    sceneRef.current?.restart();
  }

  const estBucks = Math.floor(distance * BUCKS_PER_ROW);
  const capped = result ? result.reward < Math.floor(result.distance * BUCKS_PER_ROW) : false;

  return (
    <div className="crossy">
      <header className="crossy-topbar">
        <button onClick={onBack}>← Back</button>
        <h1>🐔 Crossy Bucks</h1>
        <div className="crossy-best">Best: {best ?? "—"}</div>
      </header>

      <div className="crossy-stage">
        <div ref={containerRef} className="crossy-canvas" />

        {/* HUD overlay over the canvas */}
        <div className="crossy-hud" aria-hidden={dead}>
          <div className="hud-pill">
            <span className="hud-label">Rows</span>
            <span className="hud-val">{distance}</span>
          </div>
          <div className="hud-pill">
            <span className="hud-label">Bucks ~</span>
            <span className="hud-val">{estBucks}</span>
          </div>
          <div className="hud-pill subtle">Cap 2,000/day</div>
        </div>

        {dead && (
          <div className="crossy-overlay" role="dialog" aria-label="Run over">
            <div className="crossy-card">
              <h2>Splat! 💥</h2>
              <p className="crossy-dist">
                You crossed <strong>{result?.distance ?? distance}</strong> rows
              </p>

              {submitting && <p className="crossy-muted">Submitting score…</p>}

              {result && (
                <>
                  <p className="crossy-reward">
                    +{result.reward.toLocaleString()} Bucks 🧾
                  </p>
                  {result.improved && (
                    <p className="crossy-improved">🏆 New personal best!</p>
                  )}
                  {capped && (
                    <p className="crossy-capped">
                      Daily cap reached — {result.daily_earned.toLocaleString()}/
                      {result.daily_cap.toLocaleString()} earned today. Reward clipped.
                    </p>
                  )}
                  {!result.success && result.reason && (
                    <p className="crossy-capped">⚠ {result.reason}</p>
                  )}
                </>
              )}

              <div className="crossy-board">
                <h3>🏁 Top 10 — furthest crossings</h3>
                {board.length === 0 ? (
                  <p className="crossy-muted">No runs yet — set the first!</p>
                ) : (
                  <ol className="crossy-laps">
                    {board.map((r, i) => (
                      <li
                        key={r.user_id}
                        className={String(r.user_id) === session.userId ? "me" : ""}
                      >
                        <span className="rank">{i + 1}</span>
                        <span className="who">{r.username}</span>
                        <span className="score">{r.best}</span>
                      </li>
                    ))}
                  </ol>
                )}
              </div>

              <div className="crossy-actions">
                <button className="primary" onClick={hopAgain}>
                  Hop Again
                </button>
                <button onClick={onBack}>Back</button>
              </div>
            </div>
          </div>
        )}
      </div>

      <p className="crossy-help">
        Arrows / WASD to hop · tap to hop forward · swipe to steer. Dodge cars and
        trains, ride logs across water, and don't fall behind the rising water.
      </p>
    </div>
  );
}
