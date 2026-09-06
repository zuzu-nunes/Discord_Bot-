// Nightclub playlist manifest — edit this file to add/swap tracks.
//
// LICENSING WARNING: This is a published Discord Activity (distributed web app).
// You CANNOT ship commercial/copyrighted tracks (no Spotify songs, GTA soundtrack, etc.)
// without a license — that is a real legal exposure and a likely takedown.
//
// Populate this with:
//   • Royalty-free CC-licensed music from Free Music Archive (freemusicarchive.org)
//   • Pixabay Music (pixabay.com/music) — free for commercial use
//   • Uppbeat (uppbeat.io) — free tier with attribution
//   • Music you commissioned or own outright
//   • AI-generated cuts you own
//
// Placeholder srcs point to /assets/nightclub/ — place your .mp3 files there.
// The player falls back gracefully if a file is missing (skips to next track).

export interface Track {
  title: string;
  artist: string;
  src: string;   // relative URL served from the activity build (e.g. /assets/nightclub/...)
  bpm: number;
}

// REPLACE WITH LICENSED/ROYALTY-FREE AUDIO
export const PLAYLIST: Track[] = [
  { title: "Neon Blvd",            artist: "Placeholder — replace me", src: "/assets/nightclub/neon_blvd.mp3",        bpm: 128 },
  { title: "High Roller",          artist: "Placeholder — replace me", src: "/assets/nightclub/high_roller.mp3",      bpm: 124 },
  { title: "House Edge",           artist: "Placeholder — replace me", src: "/assets/nightclub/house_edge.mp3",       bpm: 130 },
  { title: "Flush Rush",           artist: "Placeholder — replace me", src: "/assets/nightclub/flush_rush.mp3",       bpm: 126 },
  { title: "All In",               artist: "Placeholder — replace me", src: "/assets/nightclub/all_in.mp3",           bpm: 132 },
  { title: "Dealer's Choice",      artist: "Placeholder — replace me", src: "/assets/nightclub/dealers_choice.mp3",   bpm: 128 },
  { title: "The Jackpot Drop",     artist: "Placeholder — replace me", src: "/assets/nightclub/jackpot_drop.mp3",     bpm: 138 },
  { title: "Lucky Break",          artist: "Placeholder — replace me", src: "/assets/nightclub/lucky_break.mp3",      bpm: 120 },
];

// Dance styles selectable by the player. IDs are broadcast over the floor WebSocket.
export const DANCE_STYLES = [
  { id: "two_step",  label: "Two-Step",     emoji: "👣" },
  { id: "hands_up",  label: "Hands Up",     emoji: "🙌" },
  { id: "robot",     label: "The Robot",    emoji: "🤖" },
  { id: "gas_spin",  label: "Gas Gas Gas",  emoji: "🌀" },
  { id: "vogue",     label: "Vogue",        emoji: "💃" },
  { id: "shuffle",   label: "Shuffle",      emoji: "🃏" },
];
