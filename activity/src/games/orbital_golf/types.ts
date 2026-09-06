export interface OGPlayer {
  pid: string;
  name: string;
  scores: number[];    // strokes per completed hole
  total: number;
  current_strokes: number;
  hole_done: boolean;
}

export interface ShotEvent {
  pid: string;
  hole: number;
  angle: number;
  power: number;
  strokes: number;
}

export interface OGSettle {
  delta: number;
  balance: number;
  outcome: "win" | "loss" | "tie";
}

export interface OGState {
  phase: "waiting" | "playing" | "gameover";
  you: string;
  players: OGPlayer[];
  current_hole: number;           // 0-based
  current_player: string | null;
  awaiting_result: string | null;
  is_your_turn: boolean;
  stake: number;
  pot: number;
  settle?: OGSettle;
  shot_event?: ShotEvent | null;
}

export type ShotOutcome = "sink" | "miss";
