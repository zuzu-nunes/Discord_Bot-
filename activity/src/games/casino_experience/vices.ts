// Client-side display catalogue for casino "vices" (bar drinks + dealer drugs).
// Prices / luck% / durations MIRROR the server-authoritative _VICE_CATALOG in
// cogs/activity_api.py — the server is the source of truth for the economy; this
// is only for rendering the menus and driving the cosmetic screen FX.

export interface ViceItem {
  id: string;
  name: string;
  emoji: string;
  kind: "drink" | "drug";
  price: number;
  luckPct: number;
  durationSec: number;
  desc: string;
  /** Screen-wonkiness weight added per dose (0..1); stacks toward fully blitzed. */
  fx: number;
}

export const DRINKS: ViceItem[] = [
  { id: "lager",   name: "Cold Lager",     emoji: "🍺", kind: "drink", price: 500,   luckPct: 2,  durationSec: 150, fx: 0.16, desc: "Crisp and easy. A little liquid courage." },
  { id: "ipa",     name: "Hazy IPA",       emoji: "🍺", kind: "drink", price: 1500,  luckPct: 4,  durationSec: 180, fx: 0.26, desc: "Hoppy and strong — the room starts to glow." },
  { id: "stout",   name: "Midnight Stout", emoji: "🍺", kind: "drink", price: 3000,  luckPct: 6,  durationSec: 180, fx: 0.36, desc: "Dark, heavy, and lucky." },
  { id: "martini", name: "Dirty Martini",  emoji: "🍸", kind: "drink", price: 6000,  luckPct: 8,  durationSec: 150, fx: 0.46, desc: "Shaken. The high-roller's pour." },
  { id: "house",   name: "House Special",  emoji: "🍹", kind: "drink", price: 10000, luckPct: 10, durationSec: 150, fx: 0.55, desc: "Nobody knows what's in it. You'll feel it." },
];

export const DRUGS: ViceItem[] = [
  { id: "joint",   name: "Joint",        emoji: "🚬", kind: "drug", price: 2000,  luckPct: 3,  durationSec: 210, fx: 0.30, desc: "Mellow. Takes the edge off a losing streak." },
  { id: "shrooms", name: "Magic Shrooms",emoji: "🍄", kind: "drug", price: 7000,  luckPct: 7,  durationSec: 180, fx: 0.62, desc: "The carpet is breathing. So are your odds." },
  { id: "powder",  name: "White Powder", emoji: "❄️", kind: "drug", price: 14000, luckPct: 10, durationSec: 120, fx: 0.72, desc: "Fast, sharp, short. Go big." },
  { id: "tab",     name: "Acid Tab",     emoji: "🌈", kind: "drug", price: 22000, luckPct: 12, durationSec: 150, fx: 0.95, desc: "Full kaleidoscope. Good luck reading the cards." },
];

export const VICE_BY_ID: Record<string, ViceItem> = Object.fromEntries(
  [...DRINKS, ...DRUGS].map((v) => [v.id, v]),
);
