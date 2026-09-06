// Option tables for the in-world (at-the-felt) games. Shared by the handlers
// in hooks/useInWorldGames.ts and the HUD in ui/FeltHud.tsx that renders them,
// so they live in neither.

export const VP_VARIANTS: { key: string; label: string }[] = [
  { key: "jacks", label: "Jacks+" },
  { key: "deuces", label: "Deuces" },
  { key: "bonus", label: "Bonus" },
];

export const MINES_COUNTS = [3, 5, 10];

// In-world Plinko risk levels (must match utils/plinko_game.py RISK_LEVELS keys).
export const PLINKO_RISKS: { key: string; label: string }[] = [
  { key: "low", label: "Low" },
  { key: "medium", label: "Medium" },
  { key: "high", label: "High" },
];

// In-world Craps bet spots. Unlike the !craps command (one bet per roll), the
// in-world table is a real layout: chip up as many spots as you like and settle
// them all against a single roll. Keys/payouts match utils/craps_game.py, which
// has always resolved a whole bets dict — only the client was limiting it.
//
// `color` is the chip colour, shared by the HUD swatch and the 3D stack on the
// felt so a glance at either tells you the same thing.
export interface CrapsSpot {
  key: string;    // server bet key (craps_game.BET_DEFS)
  label: string;  // HUD label
  hotkey: string; // keyboard key that chips this spot
  color: number;  // chip colour
}

export const CRAPS_SPOTS: CrapsSpot[] = [
  { key: "under", label: "Under 7 · 2×", hotkey: "U", color: 0x3d7fd6 },
  { key: "over", label: "Over 7 · 2×", hotkey: "O", color: 0x36a35d },
  { key: "seven", label: "Lucky 7 · 5×", hotkey: "S", color: 0xd6a33d },
  { key: "field", label: "Field · 2-3×", hotkey: "F", color: 0x8a6fd6 },
  { key: "anycraps", label: "Any Craps · 8×", hotkey: "A", color: 0xd6603d },
  { key: "yo", label: "Yo 11 · 16×", hotkey: "Y", color: 0xd63d7f },
  { key: "snake", label: "Snake Eyes · 30×", hotkey: "N", color: 0xb0b6c2 },
  { key: "boxcars", label: "Boxcars · 30×", hotkey: "X", color: 0xc2352b },
];
