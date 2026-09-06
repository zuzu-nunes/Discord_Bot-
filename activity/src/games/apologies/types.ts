import type { Pos } from "./geometry";

export interface MoveDest {
  pawn: number;
  pos: Pos;
}

export interface MoveBump {
  pid: string;
  pawn: number;
  mine: boolean;
}

export interface MoveEffects {
  /** Where the mover's pawns end up — already past any slide. */
  dest: MoveDest[];
  bumps: MoveBump[];
  slide: boolean;
}

export interface Move {
  id: string;
  kind: "start" | "forward" | "back" | "split" | "swap" | "sorry";
  label: string;
  pawn: number;
  steps?: number;
  pawn_b?: number;
  steps_b?: number;
  target_pid?: string;
  target_pawn?: number;
  effects: MoveEffects;
}

export interface Player {
  pid: string;
  name: string;
  uid?: number;
  colour: number | null;
  colour_name: string;
  pawns: Pos[];
  home: number;
  bumps: number;
  out: boolean;
}

export interface Slide {
  colour: number;
  start: number;
  end: number;
  path: number[];
}

export interface Geometry {
  track: number;
  quadrant: number;
  safety: number;
  pawns: number;
  start_exit: number[];
  home_entry: number[];
  colour_names: string[];
  slides: Slide[];
}

export interface SettleInfo {
  net: number;
  outcome: string;
  audit_id?: string;
}

export interface LastAction {
  type: string;
  pid?: string;
  card?: string;
  move?: Move;
  events?: { type: string; pid?: string; pawn?: number }[];
}

export interface APState {
  type?: string;
  phase: "waiting" | "playing" | "gameover";
  you: string;
  pawn_count: number;
  players: Player[];
  turn: string | null;
  turn_name: string | null;
  your_turn: boolean;
  card: string | null;
  card_label: string | null;
  your_moves: Move[];
  needs_draw: boolean;
  winner: string | null;
  winner_name: string | null;
  last_action: LastAction | null;
  deck_left: number;
  turns_taken: number;
  log: string[];
  // ── grafted on by cogs/activity_api.py ──
  geometry: Geometry;
  stake: number;
  pot: number;
  host_pid: string | null;
  can_start: boolean;
  min_players: number;
  max_players: number;
  settle?: SettleInfo | null;
  turn_deadline?: number | null;
  turn_seconds?: number;
  spectators?: string[];
}

export const CARD_FACE: Record<string, string> = {
  "1": "1",
  "2": "2",
  "3": "3",
  "4": "4",
  "5": "5",
  "7": "7",
  "8": "8",
  "10": "10",
  "11": "11",
  "12": "12",
  sorry: "Sorry!",
};
