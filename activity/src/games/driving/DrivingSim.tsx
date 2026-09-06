import { useEffect, useRef, useState } from "react";
import Phaser from "phaser";
import { DrivingScene, TRACKS, TRACK_W, TRACK_H } from "./scene";
import { getLeaderboard, submitLap, type LapRow } from "../../api";
import { suspendThemeFx } from "../../themeFx";

function fmt(ms: number): string {
  // Clamp to whole ms so times always show at most 3 decimal places.
  const whole = Math.max(0, Math.round(ms));
  return `${Math.floor(whole / 1000)}.${String(whole % 1000).padStart(3, "0")}s`;
}

export function DrivingSim({ onBack }: { onBack: () => void }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const sceneRef = useRef<DrivingScene | null>(null);
  const [track, setTrack] = useState<string>("oval");
  const [board, setBoard] = useState<LapRow[]>([]);
  const [lastLap, setLastLap] = useState<number | null>(null);
  const [status, setStatus] = useState<string>("");

  function refreshBoard(t: string) {
    getLeaderboard(t)
      .then((r) => {
        setBoard(r.leaderboard);
        const best = r.leaderboard[0]?.best_ms ?? null;
        sceneRef.current?.setBest(best);
      })
      .catch(() => {});
  }

  // Pause the animated theme backdrop for the lifetime of this screen (its
  // canvas loop would compete with the Phaser game loop). Mount-only so a
  // track change doesn't flicker the backdrop on/off.
  useEffect(() => {
    suspendThemeFx(true);
    return () => suspendThemeFx(false);
  }, []);

  // Recreate the Phaser game whenever the selected track changes.
  useEffect(() => {
    setBoard([]);
    setLastLap(null);
    setStatus("");
    refreshBoard(track);

    const scene = new DrivingScene(track);
    sceneRef.current = scene;
    const game = new Phaser.Game({
      type: Phaser.AUTO,
      parent: containerRef.current!,
      width: TRACK_W,
      height: TRACK_H,
      backgroundColor: "#16171f",
      physics: { default: "arcade", arcade: { debug: false } },
      scale: { mode: Phaser.Scale.FIT, autoCenter: Phaser.Scale.CENTER_HORIZONTALLY },
      scene,
    });

    const onLap = (ms: number) => {
      const lap = Math.round(ms);
      setLastLap(lap);
      submitLap(track, lap)
        .then((res) => {
          setStatus(res.improved ? `🏁 New best: ${fmt(res.best_ms)}!` : `Lap ${fmt(lap)}`);
          if (res.improved) refreshBoard(track);
        })
        .catch((e) => setStatus(String(e)));
    };
    game.events.on("lap", onLap);

    return () => {
      game.events.off("lap", onLap);
      game.destroy(true);
      sceneRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [track]);

  return (
    <div className="driving">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>🏎️ Driving Sim</h1>
        <div className="track-picker">
          {Object.values(TRACKS).map((t) => (
            <button
              key={t.key}
              className={t.key === track ? "active" : ""}
              onClick={() => setTrack(t.key)}
            >
              {t.name}
            </button>
          ))}
        </div>
      </header>

      <div className="drive-layout">
        <div ref={containerRef} className="drive-canvas" />
        <aside className="drive-side">
          <h3>🏁 {TRACKS[track]?.name} times</h3>
          {board.length === 0 && <p className="muted">No times yet — set the first!</p>}
          <ol className="laps">
            {board.map((r) => (
              <li key={r.user_id}>
                <span>{r.username}</span>
                <span>{fmt(r.best_ms)}</span>
              </li>
            ))}
          </ol>
          {lastLap !== null && <p className="muted">Last lap: {fmt(lastLap)}</p>}
          {status && <p className="muted">{status}</p>}
        </aside>
      </div>
    </div>
  );
}
