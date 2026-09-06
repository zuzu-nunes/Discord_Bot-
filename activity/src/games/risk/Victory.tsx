import { playerColor } from "./colors";
import type { GameState } from "./types";

interface VictoryProps {
  state: GameState;
  colorMap: Record<string, number>;
  onBack: () => void;
  onPlayAgain: () => void;
}

/** Rankings: winner first, then survivors by territory count, then eliminated
 *  in reverse elimination order — mirrors RiskGame.result(). */
function rankPlayers(state: GameState): typeof state.players {
  const winner = state.players.find((p) => p.pid === state.winner);
  const survivors = state.players
    .filter((p) => p.alive && p.pid !== state.winner)
    .sort((a, b) => b.territories - a.territories);
  const elimOrder = [...state.eliminated].reverse();
  const elim = elimOrder
    .map((pid) => state.players.find((p) => p.pid === pid))
    .filter((p): p is GameState["players"][number] => !!p);
  return [...(winner ? [winner] : []), ...survivors, ...elim];
}

export function Victory({ state, colorMap, onBack, onPlayAgain }: VictoryProps) {
  const ranked = rankPlayers(state);
  const winner = state.players.find((p) => p.pid === state.winner);
  const winColor = playerColor(winner ? colorMap[winner.pid] : undefined);
  const settle = state.settle;
  const youWon = settle?.outcome === "win";

  // Podium ordering: 2nd, 1st, 3rd visually.
  const podium = [ranked[1], ranked[0], ranked[2]].filter(Boolean);
  const podiumRank = (p: GameState["players"][number]) => ranked.indexOf(p) + 1;

  return (
    <div className="rk-victory" style={{ ["--win-color" as string]: winColor }}>
      <div className="rk-victory-wash" />
      <div className="rk-victory-inner">
        <h1 className="rk-victory-title">
          {winner ? (
            <>
              <span style={{ color: winColor }}>{winner.is_ai ? "🤖 " : ""}{winner.name}</span> conquers the world
            </>
          ) : (
            "Campaign over"
          )}
        </h1>

        <div className="rk-podium">
          {podium.map((p) => {
            const r = podiumRank(p);
            return (
              <div key={p.pid} className={`rk-podium-col rk-podium-col--${r}`}>
                <span className="rk-podium-medal">{r === 1 ? "🥇" : r === 2 ? "🥈" : "🥉"}</span>
                <div className="rk-podium-block" style={{ background: playerColor(colorMap[p.pid]) }}>
                  <span className="rk-podium-rank">{r}</span>
                </div>
                <span className="rk-podium-name">
                  {p.is_ai ? "🤖 " : ""}
                  {p.name}
                </span>
                <span className="rk-podium-stat">{p.territories} terr · {p.conquests} conq</span>
              </div>
            );
          })}
        </div>

        {ranked.length > 3 && (
          <ol className="rk-rankings">
            {ranked.slice(3).map((p, i) => (
              <li key={p.pid}>
                <span className="rk-rank-num">{i + 4}</span>
                <span className="rk-rank-swatch" style={{ background: playerColor(colorMap[p.pid]) }} />
                <span className="rk-rank-name">{p.is_ai ? "🤖 " : ""}{p.name}</span>
                <span className="rk-rank-stat">{p.territories} terr</span>
              </li>
            ))}
          </ol>
        )}

        {settle && (
          <div className={`rk-settle ${youWon ? "rk-settle--win" : "rk-settle--loss"}`}>
            <span className="rk-settle-net">
              {settle.net >= 0 ? "+" : ""}
              {settle.net.toLocaleString()} Bucks
            </span>
            {settle.audit_id && <span className="rk-settle-audit">🧾 {settle.audit_id}</span>}
          </div>
        )}

        <div className="rk-victory-actions">
          <button className="rk-btn rk-btn--primary" onClick={onPlayAgain}>
            ↩ Play again (same group)
          </button>
          <button className="rk-btn rk-btn--ghost" onClick={onBack}>
            ← Back to arcade
          </button>
        </div>
      </div>
    </div>
  );
}
