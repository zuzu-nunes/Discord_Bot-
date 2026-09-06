// Shared types mirroring the backend Risk WS contract
// (utils/risk_game.py:state_for + cogs/activity_api.py:_risk_broadcast).

export type Phase = "lobby" | "reinforce" | "attack" | "fortify" | "gameover";

export interface Seat {
  pid: string;
  name: string;
  is_ai: boolean;
  uid?: number | null;
}

export interface TerritoryState {
  owner: string | null;
  armies: number;
}

export interface PlayerState {
  pid: string;
  name: string;
  uid: number | null;
  is_ai: boolean;
  alive: boolean;
  /** True when this human bailed — their seat plays on as AI. */
  left?: boolean;
  territories: number;
  armies: number;
  conquests: number;
}

export interface PendingOccupy {
  frm: string;
  to: string;
  min: number;
  max: number;
}

export interface Battle {
  frm: string;
  to: string;
  att_dice: number[];
  def_dice: number[];
  att_losses: number;
  def_losses: number;
  conquered: boolean;
}

export interface Settle {
  net: number;
  outcome: string;
  audit_id?: string;
}

/** Lobby snapshot from the backend. */
export interface LobbyState {
  phase: "lobby";
  you: string;
  stake: number;
  seats: Seat[];
  can_start: boolean;
  spectator?: boolean;
  spectators?: string[];
  avatars?: Record<string, string>;
}

/** In-game snapshot from the backend. */
export interface GameState {
  you: string;
  phase: Exclude<Phase, "lobby">;
  current: string;
  your_turn: boolean;
  your_pool: number;
  pending_occupy: PendingOccupy | null;
  territories: Record<string, TerritoryState>;
  players: PlayerState[];
  last_battle: Battle | null;
  log: string[];
  winner: string | null;
  eliminated: string[];
  turn_count: number;
  stake: number;
  pot: number;
  settle: Settle | null;
  spectator?: boolean;
  spectators?: string[];
  /** Idle deadline (unix seconds) for the current human turn; null on AI/lobby. */
  turn_deadline?: number | null;
  /** Server clock at broadcast (unix seconds) — corrects client clock drift. */
  server_now?: number;
}

export type RiskState = LobbyState | GameState;

export function isLobby(s: RiskState): s is LobbyState {
  return (s as LobbyState).phase === "lobby";
}
