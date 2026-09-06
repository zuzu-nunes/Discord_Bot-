import { useEffect, useState } from "react";
import type { Session } from "../discord";
import { getGameStats, type GameStatsSummary } from "../api";

const NAMES: Record<string, string> = {
  visualcoinflip: "Coin Flip", visualpoker: "Poker", visualxtremeholdem: "Xtreme",
  visualvideopoker: "Video Poker", visualblackjack: "Blackjack", visualslots: "Slots",
  visualhighlow: "High-Low", visualhorserace: "Horse Race", visualwar: "War",
  visualbaccarat: "Baccarat", visualroulette: "Roulette", visualkeno: "Keno",
  visualplinko: "Plinko", visualmines: "Mines", pets: "Pet Battles", quest: "Quests",
};
const RANGES = [["today", "Today"], ["week", "Week"], ["month", "Month"], ["all", "All"]];

export function GameStats({ session: _session, onBack }: { session: Session; onBack: () => void }) {
  const [scope, setScope] = useState<"self" | "server">("self");
  const [range, setRange] = useState("week");
  const [s, setS] = useState<GameStatsSummary | null>(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    setS(null);
    getGameStats(scope, range).then((r) => setS(r.summary)).catch((e) => setErr(String(e)));
  }, [scope, range]);

  const games = s ? Object.entries(s.games).sort((a, b) => b[1].total - a[1].total) : [];

  return (
    <div className="bank">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>📊 Game Stats</h1>
        <div className="track-picker">
          <button className={scope === "self" ? "active" : ""} onClick={() => setScope("self")}>You</button>
          <button className={scope === "server" ? "active" : ""} onClick={() => setScope("server")}>Server</button>
        </div>
      </header>

      <div className="roul-bets">
        {RANGES.map(([id, label]) => (
          <button key={id} className={range === id ? "gs-range active" : "gs-range"} onClick={() => setRange(id)}>{label}</button>
        ))}
      </div>

      {err && <p className="muted">⚠️ {err}</p>}
      {!s ? (
        <p className="muted">Loading…</p>
      ) : s.total === 0 ? (
        <p className="muted">No gambling activity in this period.</p>
      ) : (
        <>
          <section className="pstats">
            <div className="pstat"><span className="pstat-v">{s.total.toLocaleString()}</span><span className="pstat-l">Plays</span></div>
            <div className="pstat"><span className="pstat-v" style={{ color: "#57f287" }}>{s.win}</span><span className="pstat-l">Wins</span></div>
            <div className="pstat"><span className="pstat-v" style={{ color: "#eb6b6b" }}>{s.loss}</span><span className="pstat-l">Losses</span></div>
            <div className="pstat"><span className="pstat-v">{s.win_rate.toFixed(1)}%</span><span className="pstat-l">Win rate</span></div>
          </section>

          <h3 className="bank-h">By game</h3>
          <div className="gs-games">
            {games.map(([key, g]) => {
              const eff = g.win + g.loss;
              const wr = eff ? Math.round((g.win / eff) * 100) : 0;
              return (
                <div key={key} className="gs-row">
                  <div className="gs-head"><span>{NAMES[key] ?? key}</span><span className="muted">{g.win}W / {g.loss}L · {wr}%</span></div>
                  <div className="gs-bar">
                    <div className="gs-win" style={{ width: `${eff ? (g.win / eff) * 100 : 0}%` }} />
                    <div className="gs-loss" style={{ width: `${eff ? (g.loss / eff) * 100 : 0}%` }} />
                  </div>
                </div>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
}
