// Shared types for Hide & Hunt (asymmetric prop hunt). Mirror the server's
// snapshot()/lobby payloads in cogs/activity_api.py + utils/prophunt_game.py.

export interface Settle {
  net: number;
  outcome: string;
  audit_id?: string;
}

export interface PropHuntLobby {
  phase: "lobby";
  stake: number;
  max_seats: number;
  seats: { pid: string; name: string; is_ai: boolean; uid: number | null }[];
  human_count: number;
  can_start: boolean;
  you?: string;
  avatars?: Record<string, string>;
  spectators?: string[];
  spectator?: boolean;
  server_now?: number;
}

export interface Hunter {
  pid: string;
  name: string;
  uid: number | null;
  x: number;
  y: number;
  angle: number;
  hp: number;
  alive: boolean;
}

export interface ScoreRow {
  pid: string;
  name: string;
  uid: number | null;
  is_ai: boolean;
  role: "prop" | "hunter";
  score: number;
  alive: boolean;
}

// [id, x, y, kind] — decoys and disguised props, indistinguishable.
export type GameObjectRow = [string, number, number, string];

export interface PropHuntSnapshot {
  phase: "hiding" | "hunting" | "intermission" | "over";
  round_no: number;
  total_rounds: number;
  room: { w: number; h: number; walls: number[][] };
  objects: GameObjectRow[];
  hunters: Hunter[];
  pings: [number, number, number][]; // [x, y, ttl]
  found_fx: [number, number][];
  phase_remaining: number;
  prop_count: number;
  found_count: number;
  scores: ScoreRow[];
  winner_pid: string | null;
  elapsed: number;
  // private slice
  you: string | null;
  your_team?: "prop" | "hunter";
  your_object_id?: string | null;
  your_disguise?: string | null;
  your_disguise_cd?: number | null;
  your_hp?: number | null;
  you_out?: boolean;
  your_score?: number;
  // cog-stamped
  seq?: number;
  server_now?: number;
  stake?: number;
  pot?: number;
  avatars?: Record<string, string>;
  settle?: Settle | null;
  spectators?: string[];
  spectator?: boolean;
}

export type PropHuntState = PropHuntLobby | PropHuntSnapshot;

export function isLobby(s: PropHuntState): s is PropHuntLobby {
  return s.phase === "lobby";
}

export const KINDS = ["crate", "barrel", "chair", "plant", "lamp", "stool"] as const;
export const KIND_EMOJI: Record<string, string> = {
  crate: "📦", barrel: "🛢️", chair: "🪑", plant: "🪴", lamp: "💡", stool: "🟤",
};
