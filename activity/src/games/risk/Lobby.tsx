import { ChipStack } from "../../components/ChipStack";
import { Avatar } from "../../components/Avatar";
import { InviteButton } from "../../components/InviteButton";
import { PLAYER_COLORS } from "./colors";
import type { LobbyState } from "./types";
import type { Session } from "../../discord";

interface LobbyProps {
  state: LobbyState;
  session: Session;
  onAddAi: () => void;
  onRemoveAi: () => void;
  onStart: () => void;
  onLeave: () => void;
}

export function Lobby({ state, session, onAddAi, onRemoveAi, onStart, onLeave }: LobbyProps) {
  const aiCount = state.seats.filter((s) => s.is_ai).length;
  const spectating = !!state.spectator;
  return (
    <div className="rk-lobby">
      <div className="rk-lobby-card">
        <div className="rk-title-wrap">
          <h1 className="rk-title">RISK</h1>
          <p className="rk-subtitle">World Conquest</p>
        </div>

        {spectating && <p className="rk-spectating">👁 Spectating — read only</p>}
        {!!state.spectators?.length && (
          <p className="rk-watchers">👁 {state.spectators.length} watching: {state.spectators.join(", ")}</p>
        )}

        <div className="rk-stake-row">
          <ChipStack amount={state.stake} />
          <span className="rk-stake-label">
            Ante <strong>{state.stake.toLocaleString()}</strong> Bucks
          </span>
        </div>

        <div className="rk-seats">
          {state.seats.map((s, i) => {
            const you = s.pid === state.you;
            return (
              <div key={s.pid} className={`rk-seat ${you ? "rk-seat--you" : ""}`}>
                <span className="rk-seat-swatch" style={{ background: PLAYER_COLORS[i % PLAYER_COLORS.length] }} />
                {s.is_ai ? null : <Avatar url={state.avatars?.[String(s.uid)]} name={s.name} size={22} />}
                <span className="rk-seat-name">
                  {s.is_ai ? "🤖 " : ""}
                  {s.name}
                  {you ? " (you)" : ""}
                </span>
              </div>
            );
          })}
          {Array.from({ length: Math.max(0, 5 - state.seats.length) }, (_, i) => (
            <div key={`empty${i}`} className="rk-seat rk-seat--empty">
              <span className="rk-seat-swatch rk-seat-swatch--empty" />
              <span className="rk-seat-name">Open seat</span>
            </div>
          ))}
        </div>

        {!spectating && (
          <>
            <div className="rk-lobby-actions">
              <button className="rk-btn rk-btn--ghost" onClick={onAddAi} disabled={state.seats.length >= 5}>
                Add AI 🤖
              </button>
              <button className="rk-btn rk-btn--ghost" onClick={onRemoveAi} disabled={aiCount === 0}>
                Remove AI
              </button>
            </div>

            <button className="rk-btn rk-btn--primary rk-start" onClick={onStart} disabled={!state.can_start}>
              ⚔ Start Campaign
            </button>

            <InviteButton session={session} />
          </>
        )}

        <p className="rk-rules">
          {spectating
            ? "Waiting for the generals to march. The campaign will appear here when it begins."
            : "Every seat antes the pot — AI stakes are matched by the house. The winner takes ALL. Eliminate every rival or seize 25 territories for domination."}
        </p>

        <button className="rk-btn rk-btn--link" onClick={onLeave}>
          ← Leave {spectating ? "" : "lobby"}
        </button>
      </div>
    </div>
  );
}
