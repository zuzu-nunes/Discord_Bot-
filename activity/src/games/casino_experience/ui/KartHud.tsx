import { memo } from "react";
import { playSound } from "../../../sounds";
import type { CasinoScene } from "../scene";
import type { RaceView } from "../types";
import type { Station } from "../stations";

export interface KartHudProps {
  /** A nearby interactable station — suppresses the kart prompt so the two
   *  don't fight over the same corner of the screen. */
  near: Station | null;
  nearKart: boolean;
  /** True when the prompt is coming from the reception desk rather than a kart
   *  parked in the pit lane. */
  nearKartDesk: boolean;
  kartHud: {
    speed: number; drifting?: boolean; lapMs: number | null; lastMs: number | null; bestMs: number | null;
    deltaMs?: number | null; draft?: number; sectorIdx?: number; sectorBest?: boolean;
    sectors?: (number | null)[];
  } | null;
  race: RaceView | null;
  raceLaps: number;
  cycleRaceLaps: () => void;
  sceneRef: React.MutableRefObject<CasinoScene | null>;
  sendFloorMsg: (msg: Record<string, unknown>) => void;
  youRef: React.MutableRefObject<string>;
}

/** Apex karting: the hop-in prompt while walking, the telemetry HUD while
 *  driving, and the race board (countdown, live standings, podium).
 *
 *  memo'd — the telemetry updates from its own state, so it shouldn't also
 *  re-render on every floor snapshot. */
export const KartHud = memo(function KartHud(p: KartHudProps) {
  // Bound to a const so the null-narrowing survives into the .map callbacks
  // below — TypeScript won't carry a narrowed property access across a closure.
  const { race } = p;
  return (
    <>
            {/* Pit kart: hop-in prompt (walking) or the ride HUD (driving) */}
            {p.nearKart && !p.near && !p.kartHud && (
              <button className="ce-prompt" onClick={() => { p.sceneRef.current?.mountKart(); playSound("click"); }}>
                <span className="ce-prompt-emoji">🏁</span>
                {p.nearKartDesk ? "Rent a kart" : "Hop in the kart"}
                <span className="ce-prompt-key">E</span>
              </button>
            )}
            {p.kartHud && (
              <div className="ce-kart-hud">
                <span className="ce-kart-speed">
                  {Math.round(p.kartHud.speed * 2.237)} mph{p.kartHud.drifting ? " 🔥" : ""}
                  {(p.kartHud.draft ?? 0) > 0.35 && <span className="ce-kart-draft"> 🌀 TOW</span>}
                </span>
                <span>⏱ {p.kartHud.lapMs !== null ? (p.kartHud.lapMs / 1000).toFixed(1) : "—"}s</span>
                {/* Live gap to your own best at this point on the track. Green
                    when up, red when down — the number that actually tells you
                    whether the corner you just took was any good. */}
                {p.kartHud.deltaMs != null && (
                  <span className={p.kartHud.deltaMs <= 0 ? "ce-kart-delta-up" : "ce-kart-delta-down"}>
                    {p.kartHud.deltaMs <= 0 ? "▼" : "▲"} {(Math.abs(p.kartHud.deltaMs) / 1000).toFixed(2)}
                  </span>
                )}
                {/* Sector strip — the lap split into four chunks. A bar fills
                    once you've set a time for that chunk, flashes green when
                    you beat your own best, and goes gold while you hold the
                    quickest time on the grid for it. */}
                <span
                  className="ce-kart-sectors"
                  title="Lap split into 4 sections · green = your best · gold = fastest in the race"
                >
                  {[0, 1, 2, 3].map((i) => (
                    <i
                      key={i}
                      className={
                        "ce-kart-sector"
                        + (p.kartHud?.sectors?.[i] != null ? " ce-kart-sector-set" : "")
                        + (race?.sector_pids?.[i] === p.youRef.current ? " ce-kart-sector-fastest" : "")
                        + (p.kartHud?.sectorIdx === i && p.kartHud?.sectorBest ? " ce-kart-sector-best" : "")
                      }
                    />
                  ))}
                </span>
                {/* Only worth explaining the colours when there is a grid to be
                    fastest ON — solo, gold can never appear. */}
                {race?.state === "running" && (
                  <span className="ce-kart-legend">
                    <i className="ce-kart-sector ce-kart-sector-best" /> your best
                    <i className="ce-kart-sector ce-kart-sector-fastest" /> fastest here
                  </span>
                )}
                <span>last {p.kartHud.lastMs !== null ? (p.kartHud.lastMs / 1000).toFixed(2) : "—"}</span>
                <span>best {p.kartHud.bestMs !== null ? (p.kartHud.bestMs / 1000).toFixed(2) : "—"}</span>
                <span className="ce-kart-keys">WASD drive · Space drift · tuck in behind for a tow · E exit</span>
                {!race && (
                  <>
                    <button
                      className="ce-race-join"
                      onClick={() => { p.sendFloorMsg({ type: "race_join", laps: p.raceLaps }); playSound("click"); }}
                    >
                      🏁 Start a race
                    </button>
                    <button className="ce-race-laps" onClick={p.cycleRaceLaps} title="Laps (click to change)">
                      {p.raceLaps} lap{p.raceLaps === 1 ? "" : "s"} ▸
                    </button>
                  </>
                )}
                {race && race.state === "counting" && !race.entrants.some((e) => e.pid === p.youRef.current) && (
                  <button
                    className="ce-race-join"
                    onClick={() => { p.sendFloorMsg({ type: "race_join" }); playSound("click"); }}
                  >
                    🏁 Join race ({Math.ceil(race.start_in)}s)
                  </button>
                )}
              </div>
            )}

            {/* Race board: countdown / live standings / podium. */}
            {race && (p.kartHud || race.state !== "counting") && (
              <div className="ce-race-board">
                {race.state === "counting" && (
                  <div className="ce-race-count">
                    {race.entrants.some((e) => e.pid === p.youRef.current)
                      ? <>🏁 Race starts in <b>{Math.ceil(race.start_in)}</b> — {race.entrants.length} racer{race.entrants.length === 1 ? "" : "s"}</>
                      : <>🏁 Race forming — {race.entrants.length} in</>}
                  </div>
                )}
                {race.state === "running" && race.entrants.map((e, i) => (
                  <div key={e.pid} className={`ce-race-row${e.pid === p.youRef.current ? " ce-race-you" : ""}`}>
                    <span>{e.place ? `🏆${e.place}` : `${i + 1}.`}</span>
                    <span className="ce-race-name">{e.name}</span>
                    <span>{Math.min(e.laps + 1, race.laps)}/{race.laps}</span>
                  </div>
                ))}
                {race.state === "results" && (
                  <>
                    <div className="ce-race-count">🏁 Results</div>
                    {race.entrants.slice(0, 3).map((e) => (
                      <div key={e.pid} className={`ce-race-row${e.pid === p.youRef.current ? " ce-race-you" : ""}`}>
                        <span>{["🥇", "🥈", "🥉"][(e.place ?? 4) - 1] ?? "·"}</span>
                        <span className="ce-race-name">{e.name}</span>
                        <span>{e.prize ? `+${e.prize.toLocaleString()}` : e.place ? "" : "DNF"}</span>
                      </div>
                    ))}
                  </>
                )}
              </div>
            )}
    </>
  );
});
