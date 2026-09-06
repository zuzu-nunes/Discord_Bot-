export interface TheaterCosmetics {
  bodyColor: string;
  hat: string | null;
}

export interface TheaterPlayer {
  pid: string;
  name: string;
  seat_idx: number;
  cosmetics: TheaterCosmetics;
}

export interface PlaybackState {
  source_type: "youtube" | "direct" | null;
  source_id: string | null;
  is_playing: boolean;
  position_seconds: number;
  last_updated_server_ts: number;
  playback_rate: number;
}

export interface EmoteEvent {
  pid: string;
  emote: string;
  id: string;
  ts: number;
}

export interface TheaterState {
  host_pid: string;
  players: TheaterPlayer[];
  playback: PlaybackState;
  emotes: EmoteEvent[];
  you: string;
  server_now: number;
}

export const SEAT_COLORS: { label: string; value: string }[] = [
  { label: "Navy",     value: "#0f1e38" },
  { label: "Plum",     value: "#2a1040" },
  { label: "Forest",   value: "#0d2e1c" },
  { label: "Crimson",  value: "#2e0d0d" },
  { label: "Ember",    value: "#2e1a0d" },
  { label: "Teal",     value: "#0d2428" },
  { label: "Slate",    value: "#1a1a24" },
  { label: "Espresso", value: "#1e1208" },
];

export const HAT_OPTIONS: { label: string; value: string | null }[] = [
  { label: "None",       value: null      },
  { label: "🤠 Cowboy",  value: "cowboy"  },
  { label: "🎉 Party",   value: "party"   },
  { label: "🐱 Cat",     value: "cat"     },
  { label: "🎩 Top Hat", value: "tophat"  },
  { label: "👑 Crown",   value: "crown"   },
];

export const EMOTE_OPTIONS = ["😂", "😮", "❤️", "👏", "🔥", "😱", "🎉", "💀"];

// 3 rows: row 0 = front (closest to screen, smallest), row 2 = back (largest).
export const ROWS: { count: number; scale: number }[] = [
  { count: 5, scale: 0.58 },
  { count: 6, scale: 0.76 },
  { count: 7, scale: 1.00 },
];

export const MAX_SEATS = ROWS.reduce((s, r) => s + r.count, 0); // 18
