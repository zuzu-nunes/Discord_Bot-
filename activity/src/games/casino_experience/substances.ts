// Full catalog of "Bad Decisions" — the fictional substance system.
// ALL economy state (addiction, tolerance, intox load, OD) is server-authoritative.
// Everything here is client-side metadata for rendering menus and driving visual FX.

export type VisionEffect =
  | "saturate_bloom"
  | "blackout"
  | "double_vision"
  | "slow_mo"
  | "static_glitch"
  | "golden_drain"
  | "phantom_overlay"
  | "lucky_sevens_flash"
  | "chrome_tells"
  | "ascendant_all"
  | "greyscale_tilt"
  | "washed";

export type InputEffect = "normal" | "sludgy" | "drift" | "snap";

export interface SubstanceEffect {
  oddsModifier?: number;
  payoutMultiplier?: number;
  visionEffect?: VisionEffect;
  timeScale?: number;
  inputEffect?: InputEffect;
  economyDrain?: number;       // Bucks/min passive drain
  npcPerception?: "ghost" | "vip" | "normal";
  revealSymbol?: boolean;      // Mirrorshine: show next slot symbol
  bailWindow?: boolean;        // Gravity Syrup: allow mid-bet bail
  chaosRoll?: boolean;
}

export interface Substance {
  id: string;
  name: string;
  emoji: string;
  kind: "substance";
  subkind: "dealer";
  price: number;
  rarity: "common" | "uncommon" | "rare" | "legendary";
  onsetSec: number;
  durationSec: number;
  comedownSec: number;
  toleranceGain: number;  // how fast tolerance builds per dose (0–1)
  addictionRate: number;  // addiction points gained per dose
  odLoad: number;         // contribution to intoxicationLoad per dose
  heat: number;           // heat added to heat_meter per purchase
  effects: SubstanceEffect;
  comedownEffects?: SubstanceEffect;
  desc: string;
  shortDesc: string;
  chipClass: string;      // CSS class for this substance's HUD chip color
}

export const SUBSTANCES: Substance[] = [
  {
    id: "neon_dust", name: "Neon Dust", emoji: "✨",
    kind: "substance", subkind: "dealer",
    price: 8_000, rarity: "common",
    onsetSec: 5, durationSec: 180, comedownSec: 60,
    toleranceGain: 0.12, addictionRate: 18, odLoad: 0.18, heat: 0.06,
    effects: { oddsModifier: 0.05, visionEffect: "saturate_bloom" },
    comedownEffects: { visionEffect: "greyscale_tilt", oddsModifier: -0.03 },
    desc: "Shimmering luck booster. World goes saturated and neon-bloomy with comet-trails on motion. Highly addictive. Comedown hits grey and tilted.",
    shortDesc: "+Luck · neon bloom",
    chipClass: "sub-neon",
  },
  {
    id: "voidcap", name: "Voidcap", emoji: "🖤",
    kind: "substance", subkind: "dealer",
    price: 18_000, rarity: "uncommon",
    onsetSec: 8, durationSec: 150, comedownSec: 30,
    toleranceGain: 0.08, addictionRate: 10, odLoad: 0.35, heat: 0.10,
    effects: { payoutMultiplier: 1.6, visionEffect: "blackout", chaosRoll: true },
    desc: "A black pill bending payouts. Huge multiplier, but random blackout windows auto-skip a turn. High stakes gamble on itself.",
    shortDesc: "×1.6 payout · blackouts",
    chipClass: "sub-void",
  },
  {
    id: "mirrorshine", name: "Mirrorshine", emoji: "🪞",
    kind: "substance", subkind: "dealer",
    price: 12_000, rarity: "uncommon",
    onsetSec: 4, durationSec: 120, comedownSec: 45,
    toleranceGain: 0.15, addictionRate: 22, odLoad: 0.22, heat: 0.07,
    effects: { visionEffect: "double_vision", revealSymbol: true, oddsModifier: 0.03 },
    desc: "Splits vision into a double image; one-time peek at the next slot symbol or hidden card per spin. Disorienting and addictive.",
    shortDesc: "Double vision · peek",
    chipClass: "sub-mirror",
  },
  {
    id: "gravity_syrup", name: "Gravity Syrup", emoji: "🫙",
    kind: "substance", subkind: "dealer",
    price: 10_000, rarity: "common",
    onsetSec: 6, durationSec: 200, comedownSec: 40,
    toleranceGain: 0.09, addictionRate: 12, odLoad: 0.20, heat: 0.06,
    effects: { timeScale: 0.55, visionEffect: "slow_mo", inputEffect: "sludgy", bailWindow: true },
    desc: "Everything slows to a crawl. Feel a bad outcome coming and bail on a bet mid-way — but controls go full sludge lag.",
    shortDesc: "Slow-mo · bail window",
    chipClass: "sub-syrup",
  },
  {
    id: "static", name: "Static", emoji: "⚡",
    kind: "substance", subkind: "dealer",
    price: 15_000, rarity: "uncommon",
    onsetSec: 2, durationSec: 90, comedownSec: 20,
    toleranceGain: 0.20, addictionRate: 28, odLoad: 0.45, heat: 0.12,
    effects: { timeScale: 1.6, visionEffect: "static_glitch", inputEffect: "snap", oddsModifier: 0.04 },
    desc: "Jittery overclock — screen-tear glitch, faster animations, twitchy snap inputs. Highest OD risk in the game. Easy to push too far.",
    shortDesc: "Overclock · glitch",
    chipClass: "sub-static",
  },
  {
    id: "honeyrot", name: "Honeyrot", emoji: "🍯",
    kind: "substance", subkind: "dealer",
    price: 9_000, rarity: "common",
    onsetSec: 10, durationSec: 240, comedownSec: 90,
    toleranceGain: 0.06, addictionRate: 14, odLoad: 0.15, heat: 0.04,
    effects: { visionEffect: "golden_drain", economyDrain: 200, oddsModifier: 0.02 },
    desc: "Pure euphoria. Removes tilt entirely — losses don't shake you — warm golden grade. But you're cheerfully hemorrhaging chips.",
    shortDesc: "No tilt · chip drain",
    chipClass: "sub-honey",
  },
  {
    id: "phantom", name: "Phantom", emoji: "👻",
    kind: "substance", subkind: "dealer",
    price: 22_000, rarity: "rare",
    onsetSec: 8, durationSec: 160, comedownSec: 30,
    toleranceGain: 0.10, addictionRate: 16, odLoad: 0.28, heat: 0.14,
    effects: { visionEffect: "phantom_overlay", npcPerception: "ghost", oddsModifier: 0.06 },
    desc: "Go translucent to NPCs — skip dealer rake and walk past security. Side effect: hallucinated phantom NPCs you can't tell from real ones.",
    shortDesc: "Ghost mode · phantom NPCs",
    chipClass: "sub-phantom",
  },
  {
    id: "lucky_sevens", name: "Lucky Sevens", emoji: "🎲",
    kind: "substance", subkind: "dealer",
    price: 6_000, rarity: "common",
    onsetSec: 1, durationSec: 60, comedownSec: 90,
    toleranceGain: 0.25, addictionRate: 8, odLoad: 0.12, heat: 0.04,
    effects: { oddsModifier: 0.15, visionEffect: "lucky_sevens_flash" },
    comedownEffects: { oddsModifier: -0.20, visionEffect: "washed" },
    desc: "Dice-shaped consumable. Forces next 3 outcomes toward lucky symbols — then a brutal comedown rigs the NEXT outcome against you. Risk/reward bait.",
    shortDesc: "+Luck × 3 · then cursed",
    chipClass: "sub-sevens",
  },
  {
    id: "chrome_mist", name: "Chrome Mist", emoji: "💨",
    kind: "substance", subkind: "dealer",
    price: 14_000, rarity: "uncommon",
    onsetSec: 3, durationSec: 130, comedownSec: 25,
    toleranceGain: 0.30, addictionRate: 9, odLoad: 0.20, heat: 0.08,
    effects: { visionEffect: "chrome_tells", oddsModifier: 0.07, npcPerception: "vip" },
    desc: "Inhaler. Slows the house-edge tick and reveals UI hints (\"tells\") on rigged machines. Builds tolerance almost instantly.",
    shortDesc: "Tells + VIP · fast tolerance",
    chipClass: "sub-chrome",
  },
  {
    id: "ascendant", name: "Ascendant (The Whale)", emoji: "🐋",
    kind: "substance", subkind: "dealer",
    price: 100_000, rarity: "legendary",
    onsetSec: 15, durationSec: 90, comedownSec: 120,
    toleranceGain: 0.05, addictionRate: 35, odLoad: 0.90, heat: 0.30,
    effects: {
      oddsModifier: 0.15, payoutMultiplier: 2.0, visionEffect: "ascendant_all",
      npcPerception: "vip", timeScale: 1.2,
    },
    desc: "The legendary one. Stacks absurd buffs across the board for a short window — then near-certain OD unless you've pre-loaded an Antidote. Mythic. Rare.",
    shortDesc: "ALL BUFFS · near-OD",
    chipClass: "sub-ascendant",
  },
];

// Tiered alcohol — drives the buzz meter instead of individual luck effects
export interface BuzzDrink {
  id: string;
  name: string;
  emoji: string;
  kind: "alcohol";
  price: number;
  buzzAdd: number;   // how much buzz meter fills (0–1)
  luckBoost: number; // small luck% during moderate buzz
  desc: string;
}

export const BUZZ_DRINKS: BuzzDrink[] = [
  { id: "buzz_beer",     name: "Draft Beer",              emoji: "🍺", kind: "alcohol", price: 500,    buzzAdd: 0.12, luckBoost: 1,  desc: "Cold and easy. A little liquid courage." },
  { id: "buzz_cocktail", name: "House Cocktail",          emoji: "🍸", kind: "alcohol", price: 3_000,  buzzAdd: 0.22, luckBoost: 3,  desc: "Something fruity with a kick — room starts to glow." },
  { id: "buzz_topshelf", name: "Top-Shelf Pour",          emoji: "🥃", kind: "alcohol", price: 8_000,  buzzAdd: 0.35, luckBoost: 6,  desc: "The good stuff. Camera sway kicks in." },
  { id: "buzz_revenge",  name: "The Bartender's Revenge", emoji: "💀", kind: "alcohol", price: 20_000, buzzAdd: 0.60, luckBoost: 10, desc: "Nobody orders this twice. Or remembers it." },
];

// Safety items — counters for the substance system
export interface SafetyItem {
  id: string;
  name: string;
  emoji: string;
  price: number;
  desc: string;
  action: "detox" | "antidote" | "buzz_clear";
}

export const SAFETY_ITEMS: SafetyItem[] = [
  { id: "detox_pack", name: "Detox Pack",         emoji: "💊", price: 50_000, action: "detox",     desc: "Clears all active substance effects and drops each addiction meter by 10 points. Expensive." },
  { id: "antidote",   name: "Antidote",            emoji: "🧪", price: 25_000, action: "antidote",  desc: "Shields you from the NEXT OD event. Consumed on use. Required to survive Ascendant." },
  { id: "diner_food", name: "Greasy Diner Food",   emoji: "🍔", price: 2_000,  action: "buzz_clear", desc: "Soaks up 50% of the buzz meter and softens any hangover debuff." },
];

// Chaos roll flavor text — random wildcard effects shown as toast messages
export const CHAOS_EFFECTS = [
  "Screen flips upside-down for 5 seconds 🙃",
  "All colors invert for 8 seconds 🌈",
  "The dealer starts speaking in emoji 🃏💬",
  "Slots pay in reverse symbols for one spin ↩️",
  "Your bet is auto-doubled for the next hand 💸",
  "A phantom jackpot appears — it's not real ⚠️",
  "The casino floor goes neon green 🟩",
  "All NPCs freeze in place for 3 seconds 🧊",
  "Everyone's chip counts are briefly visible 👀",
  "Gravity reverses — the camera flips 🌀",
  "Time warps — the clock runs backwards ⏰",
  "The dealer winks at you. They never wink. 👁️",
];

// Server-side substance state returned from GET /api/casino/substance/state
export interface SubstanceState {
  active: Record<string, { expires_at: number; comedown_until: number; dose_count: number }>;
  addiction: Record<string, number>;   // 0–100 per substance
  tolerance: Record<string, number>;   // 0–100 per substance
  intox_load: number;                  // 0–1; OD triggers at >= 1.0
  heat: number;                        // 0–1; security escalates above 0.8
  antidote_charges: number;
  buzz: number;                        // 0–1 alcohol buzz meter
  in_medbay_until: number;             // unix timestamp; 0 = not in medbay
  withdrawal: Record<string, boolean>; // per substance withdrawal active
  chaos_effect: string | null;         // pending chaos roll text to show
}

export const SUBSTANCE_BY_ID: Record<string, Substance> = Object.fromEntries(
  SUBSTANCES.map((s) => [s.id, s]),
);

export const BUZZ_BY_ID: Record<string, BuzzDrink> = Object.fromEntries(
  BUZZ_DRINKS.map((d) => [d.id, d]),
);
