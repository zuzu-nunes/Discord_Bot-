// Shared types for the Custom Wheel activity — a non-gambling shared lobby where
// the "wheelmaster" owns the item list + spins, and everyone else can propose
// items for the master to accept/deny. Mirrors the server state in
// cogs/activity_api.py (handle_wheel_ws / _wheel_state_for).

export type WheelTheme =
  | "classic" | "neon" | "casino" | "sunset" | "forest"
  // Anime / sakura set — same visual family as the Casino Experience's anime
  // world style. Keep in sync with ActivityAPI.WHEEL_THEMES.
  | "sakura" | "yozakura" | "matcha" | "koi";

export interface WheelItem {
  id: string;
  label: string;
}

export interface WheelProposal {
  id: string;
  label: string;
  by: string;   // proposer's display name
  mine: boolean; // proposed by the local player
}

export interface WheelPlayer {
  pid: string;
  name: string;
  linked: boolean; // has a Steam account linked (v2 shared games)
}

/** An in-flight (or last) spin. The server picks `target` so every client lands
 *  on the same item; `nonce` changes per spin so clients know when to animate. */
export interface WheelSpin {
  nonce: number;
  target: number;      // winning item index at spin time
  label: string;       // winning item's label (authoritative result)
  count: number;       // item count at spin time (segment math)
  duration_ms: number;
}

/** One of your saved wheels. The item labels are NOT sent — the bar only needs
 *  the name/count/theme, and `load_wheel` restores the items server-side. */
export interface WheelSaved {
  id: string;
  name: string;
  count: number;    // how many items the save holds
  theme: WheelTheme;
  saved_at: number; // unix seconds
}

export interface WheelState {
  type: "state";
  you: string;
  master: string;
  is_master: boolean;
  players: WheelPlayer[];
  items: WheelItem[];
  proposals: WheelProposal[];
  spin: WheelSpin | null;
  theme: WheelTheme;
  steam_configured: boolean; // server has a STEAM_API_KEY
  you_linked: boolean;       // the local player has Steam linked
  saved: WheelSaved[];       // YOUR saved wheels only (the frame is per-player)
  saved_max: number;         // slots per player, enforced server-side
}

export interface SharedGame {
  appid: number;
  name: string;
}

/** Reply to a wheelmaster's "shared_games" request: the intersection of owned
 *  games across linked lobby players. */
export interface SharedGamesMsg {
  type: "shared_games";
  configured: boolean;
  games: SharedGame[];
  linked: number;        // how many linked libraries were considered
  private?: number;      // linked players whose library is private (skipped)
  unlinked?: string[];   // names of players without Steam linked
  error?: string;
}
