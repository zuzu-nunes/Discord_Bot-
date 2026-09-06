// Shared types for Bucks Royale (real-time twin-stick battle royale).
// The server (cogs/activity_api.py) is authoritative; these mirror its
// snapshot()/lobby payloads. Big arrays are positional & index-aligned.

export interface Settle {
  net: number;
  outcome: string;
  audit_id?: string;
}

// Lobby phase (before the match starts).
export interface RoyaleLobby {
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

// Active / finished match snapshot.
export interface RoyaleSnapshot {
  phase: "playing" | "over";
  arena: [number, number];
  names: string[];
  uids: (number | null)[];
  bots: number[];
  // [x, y, angle, hp, weaponCode, alive] per fighter index
  players: number[][];
  bullets: number[][]; // [x, y]
  storm: { cx: number; cy: number; r: number };
  pickups: [number, number, number, string][]; // [id, x, y, kind]
  kills: number[];
  placements: (number | null)[];
  alive_count: number;
  human_alive_count: number;
  winner_pid: string | null;
  elapsed: number;
  grace_remaining?: number;
  // per-client private slice
  you: number | null;
  you_dead?: boolean;
  placement?: number | null;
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

export type RoyaleState = RoyaleLobby | RoyaleSnapshot;

export function isLobby(s: RoyaleState): s is RoyaleLobby {
  return s.phase === "lobby";
}

// Weapon codes from the server's WEAPONS table.
export const WEAPON_NAMES = ["Pistol", "SMG", "Shotgun", "Rifle"] as const;
export const WEAPON_EMOJI = ["🔫", "💥", "🦬", "🎯"] as const;

// Intent the client sends up (~20Hz, plus immediate on fire/dash edges).
export interface Intent {
  move: [number, number];
  aim: number;
  firing: boolean;
  dash: boolean;
}
