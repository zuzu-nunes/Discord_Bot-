import type { WheelTheme } from "./types";

// Wheel-specific themes (separate from the app-wide ThemePicker). The wheelmaster
// picks one and it applies to everyone in the lobby. Each palette drives the
// canvas wheel colors; the matching `cw-theme-<key>` CSS class restyles the lobby
// chrome. v1 ships these palettes wired through state but without the picker UI —
// v3 adds the master's theme selector (server already accepts `set_theme`).
export interface WheelPalette {
  name: string;
  emoji: string;
  segments: string[]; // segment fills, cycled around the wheel
  rim: string;        // outer ring
  hub: string;        // center cap
  text: string;       // segment label color
}

export const THEMES: Record<WheelTheme, WheelPalette> = {
  classic: {
    name: "Classic", emoji: "🎡",
    segments: ["#e3556b", "#4f8cff", "#37c2a0", "#e0b13b", "#8b5bff", "#ef7d3b"],
    rim: "#d9a93b", hub: "#1a1d28", text: "#0c0e16",
  },
  neon: {
    name: "Neon", emoji: "🌃",
    segments: ["#ff2bd0", "#2bd0ff", "#2bff7a", "#ffd23b", "#8b5bff", "#ff4f6a"],
    rim: "#19f0ff", hub: "#0a0a16", text: "#06070d",
  },
  casino: {
    name: "Casino", emoji: "🎰",
    segments: ["#c81e2c", "#0e1626", "#d9a93b", "#7a1530", "#101826", "#b8862a"],
    rim: "#e6c050", hub: "#0a0c12", text: "#f6efdc",
  },
  sunset: {
    name: "Sunset", emoji: "🌅",
    segments: ["#ff6b6b", "#ff9f45", "#ffd166", "#f78fb3", "#c44dff", "#6a5acd"],
    rim: "#ffd166", hub: "#2a1733", text: "#241026",
  },
  forest: {
    name: "Forest", emoji: "🌲",
    segments: ["#2f7d3a", "#4fa85a", "#1f5c2c", "#7bbf4f", "#356859", "#a3c46b"],
    rim: "#c9a227", hub: "#10231a", text: "#0a160f",
  },
  // ── Anime / sakura set ──
  // Same visual family as the Casino Experience's anime world style (sakura,
  // chōchin lanterns, tatami, indigo + vermilion shrine reds). Segment colors
  // inside one palette are kept at a similar LIGHTNESS on purpose: the wheel
  // paints every label in a single `text` color, so a palette that mixes pale
  // and near-black slices makes half its labels unreadable.
  sakura: {
    name: "Sakura", emoji: "🌸",
    segments: ["#ffc3d4", "#fdeaf1", "#f7a8c4", "#e6c0ea", "#d6e8cf", "#ffd9e2"],
    rim: "#e58fae", hub: "#3b1f2b", text: "#4a2131",
  },
  yozakura: {
    name: "Night Sakura", emoji: "🌙",
    segments: ["#6d3aa8", "#a4318b", "#3f2b73", "#c2417f", "#52308f", "#8a2f7a"],
    rim: "#ffb0dc", hub: "#0b0818", text: "#ffe6f4",
  },
  matcha: {
    name: "Matcha", emoji: "🍵",
    segments: ["#b7c98a", "#8faa5c", "#d9dfae", "#a3bd6f", "#c7d296", "#e9e7cb"],
    rim: "#8a6f3a", hub: "#1d2416", text: "#2b3a17",
  },
  koi: {
    name: "Koi Pond", emoji: "🎏",
    segments: ["#c0392b", "#16305c", "#e0533f", "#1f4a7a", "#8c1f1f", "#0f2447"],
    rim: "#f0d08a", hub: "#0b1226", text: "#fff6ea",
  },
};

export const THEME_ORDER: WheelTheme[] = [
  "classic", "neon", "casino", "sunset", "forest",
  "sakura", "yozakura", "matcha", "koi",
];
