// Data-driven casino building floor plan. This module is PURE DATA (no THREE
// import) so it is trivially reviewable and is the single source of truth shared
// by building.ts (meshes + colliders), the NPC room-aware pathing, and — in
// Phase 2 — surfaces.ts (height regions). Walls are axis-aligned segments only
// (constant-x OR constant-z), which keeps AABB collider generation trivial.
//
// Layout (floor 0) — a Vegas-style maze: a central gaming HALL ringed by rooms.
//
//                      ┌─────────────── BAR & LOUNGE ───────────────┐ ATRIUM
//   RESTROOMS ┐        │                  (north)                   │ (stairs/
//   (NW, door)│        │                                            │  lift —
//             ├────────┤                                            │  Phase 2)
//   HIGH-LIMIT│        │              MAIN GAMING HALL              ├── ARCADE
//   SALON (dim│        │           poker · roulette · craps ·       │  (keno/
//   blackjack)│        │           slots · plinko · xtreme ·        │  scratch)
//             ├────────┤           pokertourney                     ├── SPORTS-
//   DINER ────┤        │                                            │  BOOK
//   + KITCHEN │        └──────────── ENTRANCE VESTIBULE ────────────┘ (quick
//   (SW)      │                    (exterior doors out)               games)

export const BUILD_H = 9; // wall / ceiling height (matches the old single hall)
export const WALL_T = 0.5; // default interior wall thickness
export const PERIM_T = 0.7; // perimeter wall thickness
export const FLOOR_RISE = 9; // vertical gap between stacked floors (Phase 2)
export const DOOR_TOP = 7.0; // height of a doorway opening (~78% of wall; lintel above)
export const HALF_WALL_H = 1.3; // waist-high partition for open-concept dividers

/** Y of the walking surface for a given floor index (0 = ground). */
export function floorBaseY(floor = 0): number {
  return floor * FLOOR_RISE;
}

export interface RoomSpec {
  id: string;
  name: string;
  floor: number;
  minX: number; maxX: number; minZ: number; maxZ: number;
  /** Absolute ceiling height (defaults to floor base + BUILD_H). */
  ceilingY?: number;
  /** Darker carpet + moodier light (high-limit salon). */
  dim?: boolean;
  /** Tile-style back-of-house floor (kitchen). */
  service?: boolean;
  /** Warm room light color/intensity overrides. */
  light?: { color: number; intensity: number };
  /** Skip any auto ceiling fixture whose centre falls in this rect (e.g. over a
   *  disco floor that has its own lighting). */
  noFixtureZone?: { minX: number; maxX: number; minZ: number; maxZ: number };
  /** Open-air (rooftop deck) — gets no ceiling/roof slab and no ceiling fixtures.
   *  STRUCTURAL: it drives geometry. For "is the player under the night sky",
   *  use `outdoor` — the two don't coincide (the courtyard is open-air but still
   *  gets a slab; obsdeck reads like a deck but is enclosed). */
  open?: boolean;
  /** Under the open night sky, for lighting/reflection purposes. Distinct from
   *  `open`, which is about geometry. Read by the scene to pick which environment
   *  map to reflect — warm interior vs cool night. Areas OUTSIDE the room grid
   *  (the street, the strip) are outdoor unless they're a venue interior. */
  outdoor?: boolean;
  /** Dance-club annex room — excluded from the main floor/ceiling slab builder
   *  (its dark slabs + neon are built custom in decor.ts) but still a real room
   *  for camera framing, height, and NPCs. */
  annex?: boolean;
}

// ── Vertical circulation (Phase 2) ───────────────────────────────────────────
/** A straight stair ramp: the walkable height interpolates linearly along
 *  `axis` from y at `lowAt` (=yLow) to y at `highAt` (=yHigh). Visible steps are
 *  cosmetic; this ramp is what the player's height samples, so climbing is smooth. */
export interface StairSpec {
  minX: number; maxX: number; minZ: number; maxZ: number;
  axis: "x" | "z";
  lowAt: number; highAt: number;
  yLow: number; yHigh: number;
  /** Neon glowing steps (the nightclub stairwell) instead of stone steps. */
  neon?: boolean;
}

/** A moving elevator platform travelling between yLow and yHigh in its footprint. */
export interface ElevatorSpec {
  minX: number; maxX: number; minZ: number; maxZ: number;
  yLow: number; yHigh: number;
}

export const STAIRS: StairSpec[] = [
  // In the NE atrium, against the east wall: ascends south (z 32 → 18). Two
  // stacked flights — ground → floor 1 → floor 2 — sharing the same footprint
  // (the upper flight rides directly above the lower one; you re-board at the
  // landing). Height sampling disambiguates by the player's floor + foot height.
  // Wide grand run on the SOUTH-EAST of the atrium (x[36,44]); ascends north→south
  // (z 28 bottom → 16 top). Separated from the lift (which sits to the north).
  { minX: 36, maxX: 44, minZ: 16, maxZ: 28, axis: "z", lowAt: 28, highAt: 16, yLow: 0, yHigh: FLOOR_RISE },
  { minX: 36, maxX: 44, minZ: 16, maxZ: 28, axis: "z", lowAt: 28, highAt: 16, yLow: FLOOR_RISE, yHigh: 2 * FLOOR_RISE },
  { minX: 36, maxX: 44, minZ: 16, maxZ: 28, axis: "z", lowAt: 28, highAt: 16, yLow: 2 * FLOOR_RISE, yHigh: 3 * FLOOR_RISE },
];

export const ELEVATORS: ElevatorSpec[] = [
  // Roomy glass scenic lift in the NORTH of the atrium (the stairs sit to the
  // south), serving every floor incl. the rooftop. Doors face south; back/sides glazed.
  { minX: 29, maxX: 35, minZ: 30, maxZ: 35.6, yLow: 0, yHigh: 3 * FLOOR_RISE },
  // Nightclub's OWN glass lift (NW of the dance floor, x[45,51] z[-8,-2]),
  // serving all four club levels; doors face south toward the floor.
  { minX: 45, maxX: 51, minZ: -8, maxZ: -2, yLow: 0, yHigh: 3 * FLOOR_RISE },
];

/** A gap punched into a wall span (world coords along the wall's varying axis). */
export interface DoorGap {
  start: number;
  end: number;
  exitSign?: boolean; // hang a lit EXIT sign over the opening
  // Which way the EXIT sign faces (the side people read it from, i.e. the side
  // AWAY from the exit). Defaults to facing the building interior. Set explicitly
  // when the egress direction isn't "toward centre" (e.g. the wing).
  exitFace?: "pos" | "neg";
  exterior?: boolean; // walking through returns the player to the main menu
  /** Render a door leaf in the gap (skip for wide archways). */
  leaf?: boolean;
  /** Auto-swing: starts closed, opens when a player approaches (bathrooms). */
  auto?: boolean;
  /** A small static sign mounted above the opening, e.g. "🚹"/"🚺". */
  sign?: string;
  /** Render the leaf in a glass material (front entrance doors). */
  glass?: boolean;
}

export interface WallSpec {
  x1: number; z1: number; x2: number; z2: number; // axis-aligned: x1==x2 OR z1==z2
  floor?: number;
  thickness?: number;
  height?: number;
  doors?: DoorGap[];
  /** Neon top-trim (the building's signature perimeter glow). */
  trim?: boolean;
  /** Open-concept: render a waist-high partition (still a full collider). */
  half?: boolean;
}

// ── Building footprint (floor 0) ────────────────────────────────────────────
// Outer shell spans X[-44,44] Z[-36,36]. The server clamp (FLOOR_HALF) and the
// scene world-bounds must cover this.
// Full walkable bounds (incl. the south outdoor courtyard z[-60,-36] and the
// east DANCE CLUB annex x[44,60]).
export const WORLD = {
  minX: -76, maxX: 160, minZ: -270, maxZ: 56, // minZ reaches the Apex hall's back wall (z=-268, v4 deepening); maxX clears its east wall (x=156); minX clears the Starlite theater's west wall (x=-74)
};
// The big 4-storey dance-club annex attached to the east side (x[44,64] z[-36,8]),
// one level per casino floor (entered from each). Built with its own dark slabs +
// neon lighting; dark side alcoves + roaming patrons.
export const CLUB = { minX: 44, maxX: 64, minZ: -36, maxZ: 8 };
// The ROOFED building (gets carpet + ceilings); the courtyard is open-air.
export const BUILDING = { minX: -44, maxX: 44, minZ: -36, maxZ: 56 };
export const COURTYARD = { minX: -44, maxX: 44, minZ: -60, maxZ: -36 };

// Central double-height atrium void: a hole through the mezzanine floor (and the
// hall ceiling below it) so floor 2 overlooks the hall. Railed on floor 2.
export const ATRIUM_VOID = { minX: -8, maxX: 8, minZ: -5, maxZ: 5 };

export const ROOMS: RoomSpec[] = [
  // Center column.
  { id: "hall", name: "Gaming Floor", floor: 0, minX: -28, maxX: 28, minZ: -22, maxZ: 22 },
  { id: "bar", name: "Sky Bar & Lounge", floor: 0, minX: -28, maxX: 28, minZ: 22, maxZ: 36, light: { color: 0xffcaa0, intensity: 0.7 } },
  { id: "entrance", name: "Entrance", floor: 0, minX: -28, maxX: 28, minZ: -36, maxZ: -22, light: { color: 0xbfd0ff, intensity: 0.5 } },
  { id: "backoffice", name: "Back Office", floor: 0, minX: -28, maxX: -14, minZ: -36, maxZ: -28, service: true, light: { color: 0xff8a8a, intensity: 0.5 } },
  { id: "courtyard", name: "Courtyard", floor: 0, minX: -44, maxX: 44, minZ: -60, maxZ: -36, outdoor: true }, // open-air (no ceiling fixtures)
  // West wing.
  { id: "restroom_w", name: "Women's Room", floor: 0, minX: -44, maxX: -28, minZ: 14, maxZ: 25, light: { color: 0xffd6ef, intensity: 0.55 } },
  { id: "restroom_m", name: "Men's Room", floor: 0, minX: -44, maxX: -28, minZ: 25, maxZ: 36, light: { color: 0xcfe3ff, intensity: 0.55 } },
  { id: "salon", name: "High-Limit Salon", floor: 0, minX: -44, maxX: -28, minZ: -6, maxZ: 14, dim: true, light: { color: 0xb88828, intensity: 0.5 } },
  { id: "diner", name: "Lucky Diner", floor: 0, minX: -44, maxX: -28, minZ: -30, maxZ: -6, light: { color: 0xffd9a0, intensity: 0.7 } },
  { id: "kitchen", name: "Kitchen", floor: 0, minX: -44, maxX: -28, minZ: -36, maxZ: -30, service: true, light: { color: 0xdfe6ee, intensity: 0.7 } },
  // East wing.
  { id: "atrium", name: "Atrium", floor: 0, minX: 28, maxX: 44, minZ: 16, maxZ: 36, light: { color: 0xc0e0ff, intensity: 0.55 } },
  // ── North Entertainment Wing (single-height special rooms) ──
  { id: "nightclub", name: "The Arena", floor: 0, minX: -14, maxX: 14, minZ: 36, maxZ: 56, // wrestling ring room (id kept — wired into UI)
    dim: true, light: { color: 0x6600ff, intensity: 0.4 },
    noFixtureZone: { minX: -12, maxX: 12, minZ: 37, maxZ: 55 } },
  { id: "golf", name: "Orbital Golf", floor: 0, minX: 14, maxX: 44, minZ: 36, maxZ: 56, light: { color: 0x8fe0ff, intensity: 0.7 } },
  { id: "petlounge", name: "Pet Lounge", floor: 0, minX: -44, maxX: -14, minZ: 36, maxZ: 56, light: { color: 0xffd6a0, intensity: 0.7 } },
  { id: "arcade", name: "Arcade", floor: 0, minX: 28, maxX: 44, minZ: -6, maxZ: 16, light: { color: 0xa0d0ff, intensity: 0.6 } },
  { id: "sportsbook", name: "Quick Play", floor: 0, minX: 28, maxX: 44, minZ: -36, maxZ: -6, light: { color: 0xffc070, intensity: 0.6 } },

  // ── Floor 2 (reached by the atrium stairs / elevator) ──
  // Floor 2 — a full second storey matching floor 1's footprint. The NE atrium
  // is kept as a GAME-FREE arrival landing so the stairs/elevator rise into open
  // space (never under a room).
  // Big OPEN gaming floor right at the top of the stairs (skyfloor + mezzanine +
  // sky lounge all flow together via half-walls); private rooms are at the back.
  { id: "skyfloor", name: "Sky Floor", floor: 1, minX: 28, maxX: 44, minZ: -6, maxZ: 36, ceilingY: 2 * FLOOR_RISE, light: { color: 0xc0e0ff, intensity: 0.65 } },
  { id: "mezz2", name: "Game Mezzanine", floor: 1, minX: -28, maxX: 28, minZ: -22, maxZ: 22, ceilingY: 2 * FLOOR_RISE, light: { color: 0xb9c2dd, intensity: 0.6 } },
  { id: "bar2", name: "Sky Lounge", floor: 1, minX: -28, maxX: 28, minZ: 22, maxZ: 36, ceilingY: 2 * FLOOR_RISE, light: { color: 0xffcaa0, intensity: 0.7 }, noFixtureZone: { minX: 12, maxX: 28, minZ: 22, maxZ: 36 } },
  // Private / quieter rooms toward the back.
  { id: "arcade2", name: "Arcade Loft", floor: 1, minX: 28, maxX: 44, minZ: -36, maxZ: -6, ceilingY: 2 * FLOOR_RISE, light: { color: 0xa0d0ff, intensity: 0.6 } },
  { id: "lounge2", name: "Quiz Lounge", floor: 1, minX: -28, maxX: 28, minZ: -36, maxZ: -22, ceilingY: 2 * FLOOR_RISE, light: { color: 0xc9a9ff, intensity: 0.55 } },
  { id: "west2", name: "High-Limit Rooms", floor: 1, minX: -44, maxX: -28, minZ: -22, maxZ: 36, ceilingY: 2 * FLOOR_RISE, dim: true, light: { color: 0xb88828, intensity: 0.5 } },
  { id: "restroom2", name: "Restroom", floor: 1, minX: -44, maxX: -28, minZ: -36, maxZ: -22, ceilingY: 2 * FLOOR_RISE, light: { color: 0xcfe3ff, intensity: 0.55 } },

  // ── Floor 3 (index 2) — the rooftop / penthouse level (stairs + lift) ──
  // Top storey: an open Sky Deck at the stairs arrival, a rooftop bar, an open
  // penthouse mezzanine, plus quieter DIM lounges with closable doors and a
  // restroom toward the back.
  { id: "obsdeck", name: "Sky Deck", floor: 2, minX: 28, maxX: 44, minZ: -6, maxZ: 36, ceilingY: 3 * FLOOR_RISE, light: { color: 0xbfe6ff, intensity: 0.68 } },
  { id: "mezz3", name: "Penthouse Floor", floor: 2, minX: -28, maxX: 28, minZ: -22, maxZ: 22, ceilingY: 3 * FLOOR_RISE, light: { color: 0xc6cdE8, intensity: 0.62 } },
  { id: "skybar3", name: "Penthouse Bar", floor: 2, minX: -28, maxX: 28, minZ: 22, maxZ: 36, ceilingY: 3 * FLOOR_RISE, light: { color: 0xffcaa0, intensity: 0.7 }, noFixtureZone: { minX: 12, maxX: 28, minZ: 22, maxZ: 36 } },
  { id: "cigarlounge", name: "Cigar Lounge", floor: 2, minX: 28, maxX: 44, minZ: -36, maxZ: -6, ceilingY: 3 * FLOOR_RISE, dim: true, light: { color: 0xc89a3a, intensity: 0.42 } },
  { id: "vipsuite", name: "VIP Lounge", floor: 2, minX: -28, maxX: 28, minZ: -36, maxZ: -22, ceilingY: 3 * FLOOR_RISE, dim: true, light: { color: 0xb060ff, intensity: 0.42 } },
  { id: "highsky", name: "High-Limit Sky", floor: 2, minX: -44, maxX: -28, minZ: -22, maxZ: 36, ceilingY: 3 * FLOOR_RISE, dim: true, light: { color: 0xb88828, intensity: 0.46 } },
  { id: "restroom3", name: "Restroom", floor: 2, minX: -44, maxX: -28, minZ: -36, maxZ: -22, ceilingY: 3 * FLOOR_RISE, light: { color: 0xffd6ef, intensity: 0.55 } },

  // ── Floor 4 (index 3) — the open-air ROOFTOP (stairs + lift arrive here) ──
  // The enclosed restroom is listed FIRST so roomAt prioritises it over the
  // open deck that otherwise spans the whole roof.
  { id: "roofrest", name: "Rooftop Restroom", floor: 3, minX: -44, maxX: -28, minZ: 24, maxZ: 36, ceilingY: 4 * FLOOR_RISE, light: { color: 0xcfe3ff, intensity: 0.5 } },
  { id: "roofdeck", name: "Sky Garden Rooftop", floor: 3, minX: -44, maxX: 44, minZ: -36, maxZ: 36, open: true, outdoor: true, light: { color: 0x9fb6ff, intensity: 0.3 } },

  // ── East DANCE CLUB annex (one level per casino floor; dark + neon) ──
  { id: "club0", name: "Neon Underground", floor: 0, minX: 44, maxX: 64, minZ: -36, maxZ: 8, ceilingY: 1 * FLOOR_RISE, annex: true },
  { id: "club1", name: "Pulse Nightclub", floor: 1, minX: 44, maxX: 64, minZ: -36, maxZ: 8, ceilingY: 2 * FLOOR_RISE, annex: true },
  { id: "club2", name: "Skybox Club", floor: 2, minX: 44, maxX: 64, minZ: -36, maxZ: 8, ceilingY: 3 * FLOOR_RISE, annex: true },
  { id: "club3", name: "Cloud Nine Club", floor: 3, minX: 44, maxX: 64, minZ: -36, maxZ: 8, ceilingY: 4 * FLOOR_RISE, annex: true },
];

// MAINTENANCE: keep EXIT signs in sync when changing walls/rooms. Signs (doors
// with `exitSign`) should mark the egress path to the front doors: floor 1 →
// hall → entrance → exterior; floor 2 → Sky Floor stairs/elevator → down. Set
// `exitFace` so each faces the side people read it from (away from the exit).
export const WALLS: WallSpec[] = [
  // ── Outer perimeter ──
  { x1: -44, z1: 56, x2: 44, z2: 56, thickness: PERIM_T, trim: true }, // north (wing)
  // Building facade — front doors now lead OUT to the courtyard (not the menu). No
  // trim band here: it ran the full facade and poked out behind the wide neon
  // marquee (the marquee is the front's neon feature instead).
  { x1: -44, z1: -36, x2: 44, z2: -36, thickness: PERIM_T,
    doors: [{ start: -3, end: 3 }] }, // opening + lintel/jambs only; sliding glass autodoor added in decor
  // (The old full-height courtyard "street wall" + activity-exit gate at z=-60 is
  //  gone — the plaza now opens onto the Vegas Blvd street via a SHORT plaza wall
  //  with a gate, built in decor's buildStreet(). Exit the experience via the
  //  on-screen Lobby button.)
  { x1: -44, z1: -60, x2: -44, z2: 56, thickness: PERIM_T, trim: true }, // west
  { x1: 44, z1: -60, x2: 44, z2: 56, thickness: PERIM_T, trim: true,    // east (club entrance gap)
    doors: [{ start: -23, end: -18, leaf: true, sign: "🪩 NIGHTCLUB" }] },
  // Main building ↔ Entertainment Wing divider (old north wall, now internal).
  { x1: -44, z1: 36, x2: 44, z2: 36, doors: [
    // EXIT faces the wing (egress is OUT of the wing, back toward the front doors).
    { start: 9, end: 13, leaf: true, exitSign: true, exitFace: "pos", sign: "🎟️ ENTERTAINMENT" },
  ] },
  // Wing internal dividers: pet lounge | arena | golf.
  { x1: -14, z1: 36, x2: -14, z2: 56, doors: [{ start: 44, end: 48, leaf: true, sign: "🐾 PET LOUNGE" }] },
  { x1: 14, z1: 36, x2: 14, z2: 56, doors: [{ start: 44, end: 48, leaf: true, sign: "⛳ ORBITAL GOLF" }] },

  // ── Center | West-wing divider (x = -28) ──
  { x1: -28, z1: -36, x2: -28, z2: 36, doors: [
    { start: 16, end: 19, leaf: true, auto: true, sign: "🚺", exitSign: true, exitFace: "neg" }, // → women's room
    { start: 28, end: 31, leaf: true, auto: true, sign: "🚹", exitSign: true, exitFace: "neg" }, // → men's room
    { start: 2, end: 5, leaf: true, sign: "HIGH LIMIT", exitSign: true, exitFace: "neg" },   // → high-limit salon
    { start: -16, end: -13, leaf: true, sign: "DINER", exitSign: true, exitFace: "neg" },    // → diner
  ] },
  // Women's | Men's divider (solid).
  { x1: -44, z1: 25, x2: -28, z2: 25 },

  // ── Back office (carved from the SW corner of the entrance) ──
  { x1: -28, z1: -28, x2: -14, z2: -28 },                 // north wall
  { x1: -14, z1: -36, x2: -14, z2: -28, doors: [
    { start: -33, end: -30, leaf: true, sign: "🔒 STAFF", exitSign: true, exitFace: "neg" },     // STAFF ONLY door
  ] },
  // ── Center | East-wing divider (x = 28) ──
  // Arcade + quick-play are open-concept: a waist-high partition to the hall.
  { x1: 28, z1: -36, x2: 28, z2: 16, half: true, doors: [
    { start: 1, end: 6 },                               // → arcade (wide opening)
    { start: -17, end: -12 },                           // → quick play
  ] },
  // (Atrium is OPEN-CONCEPT to the hall/bar on floor 0 — the old x=28 wall + STAIRS
  //  door that boxed in the stairs/elevator were removed.)

  // ── West-wing horizontal dividers (x in [-44,-28]) ──
  { x1: -44, z1: 14, x2: -28, z2: 14 },                 // restrooms | salon
  { x1: -44, z1: -6, x2: -28, z2: -6 },                 // salon | diner
  { x1: -44, z1: -24, x2: -28, z2: -24, doors: [
    { start: -40, end: -37, leaf: true, sign: "🍳 KITCHEN", exitSign: true, exitFace: "neg" }, // diner → kitchen
  ] },

  // ── East-wing horizontal dividers (x in [28,44]) ──
  // (Atrium ↔ arcade is fully open now — the old z=16 divider, which left a tiny
  //  dangling half-wall stub once the x=28 wall was removed, is gone.)
  { x1: 28, z1: -6, x2: 44, z2: -6, half: true, doors: [{ start: 34, end: 40 }] }, // arcade | quick play (open)

  // ── Center horizontal dividers (open-concept waist-high partitions) ──
  // Hall ↔ bar lounge: only the WEST segment remains; the whole east side is open
  // to the atrium so the path to the stairs/lift is clear. (Ending the wall at
  // x=-8 instead of carving a door to x=26 drops the orphaned 2-unit half-wall
  // stub that the old door gap left dangling by the elevator.)
  { x1: -28, z1: 22, x2: -8, z2: 22, half: true },
  { x1: -28, z1: -22, x2: 28, z2: -22, half: true, doors: [
    { start: -8, end: 8, exitSign: true },              // hall ↔ entrance (egress route)
  ] },

  // ── Floor 2 walls — full second storey (base y = FLOOR_RISE) ──
  // Perimeter (stacks on the floor-1 perimeter for a full-height exterior).
  { x1: -44, z1: 36, x2: 44, z2: 36, floor: 1, trim: true },     // north
  { x1: -44, z1: -36, x2: 44, z2: -36, floor: 1, trim: true },   // south
  { x1: -44, z1: -36, x2: -44, z2: 36, floor: 1, trim: true },   // west
  { x1: 44, z1: -36, x2: 44, z2: 36, floor: 1, trim: true, doors: [{ start: -23, end: -18, leaf: true, sign: "🪩 CLUB" }] }, // east (club entrance)
  // East-wing | center divider. Sky Floor (z>-6) is OPEN to the mezzanine/lounge
  // (waist-high partition); the back arcade loft (z<-6) stays a full room.
  // EXIT here points east, toward the stairs/elevator in the Sky Floor.
  { x1: 28, z1: -6, x2: 28, z2: 36, floor: 1, half: true, doors: [{ start: 0, end: 32, exitSign: true, exitFace: "neg" }] },
  { x1: 28, z1: -36, x2: 28, z2: -6, floor: 1, doors: [{ start: -30, end: -27, leaf: true, sign: "🕹️ ARCADE" }] }, // arcade loft ↔ quiz lounge
  // West-wing | center divider (private high-limit rooms — full walls + doors).
  { x1: -28, z1: -36, x2: -28, z2: 36, floor: 1, doors: [
    { start: -30, end: -27, leaf: true, auto: true, sign: "🚻", exitSign: true, exitFace: "neg" }, // quiz lounge ↔ restroom
    { start: 0, end: 3, leaf: true, sign: "HIGH LIMIT", exitSign: true, exitFace: "neg" }, // mezzanine ↔ high-limit
    { start: 26, end: 29, leaf: true },                  // sky lounge ↔ high-limit
  ] },
  // Floor-2 west wing: high-limit rooms | restroom divider.
  { x1: -44, z1: -22, x2: -28, z2: -22, floor: 1 },
  // Sky Floor | back Arcade Loft (full divider with a door).
  { x1: 28, z1: -6, x2: 44, z2: -6, floor: 1, doors: [{ start: 34, end: 38, leaf: true, sign: "🕹️ ARCADE", exitSign: true, exitFace: "neg" }] },
  // Center horizontal dividers — mezzanine open to the sky lounge; quiz lounge private.
  { x1: -28, z1: 22, x2: 28, z2: 22, floor: 1, half: true, doors: [{ start: -8, end: 8 }] },   // mezzanine ↔ sky lounge
  { x1: -28, z1: -22, x2: 28, z2: -22, floor: 1, doors: [{ start: -4, end: 4, leaf: true, sign: "QUIZ LOUNGE", exitSign: true, exitFace: "neg" }] }, // mezzanine ↔ quiz lounge

  // ── Floor 3 walls — top storey (base y = 2 * FLOOR_RISE) ──
  // Perimeter (stacks on the floors below for a full-height exterior).
  { x1: -44, z1: 36, x2: 44, z2: 36, floor: 2, trim: true },     // north
  { x1: -44, z1: -36, x2: 44, z2: -36, floor: 2, trim: true },   // south
  { x1: -44, z1: -36, x2: -44, z2: 36, floor: 2, trim: true },   // west
  { x1: 44, z1: -36, x2: 44, z2: 36, floor: 2, trim: true, doors: [{ start: -23, end: -18, leaf: true, sign: "🪩 CLUB" }] }, // east (club entrance)
  // East-wing | center divider. Sky Deck (z>-6) opens to the penthouse/rooftop
  // bar (waist-high partition); the back Cigar Lounge (z<-6) is a full room.
  // EXIT points east, toward the stairs/elevator on the Sky Deck.
  { x1: 28, z1: -6, x2: 28, z2: 36, floor: 2, half: true, doors: [{ start: 0, end: 32, exitSign: true, exitFace: "neg" }] },
  { x1: 28, z1: -36, x2: 28, z2: -6, floor: 2, doors: [{ start: -30, end: -27, leaf: true, sign: "🚬 CIGAR LOUNGE" }] }, // cigar lounge ↔ VIP lounge
  // Sky Deck | back Cigar Lounge (full divider with a closable door).
  { x1: 28, z1: -6, x2: 44, z2: -6, floor: 2, doors: [{ start: 34, end: 38, leaf: true, sign: "🚬 CIGAR LOUNGE", exitSign: true, exitFace: "neg" }] },
  // West-wing | center divider (high-limit sky + restroom — full walls + doors).
  { x1: -28, z1: -36, x2: -28, z2: 36, floor: 2, doors: [
    { start: -30, end: -27, leaf: true, auto: true, sign: "🚻", exitSign: true, exitFace: "neg" }, // VIP lounge ↔ restroom
    { start: 0, end: 3, leaf: true, sign: "HIGH LIMIT", exitSign: true, exitFace: "neg" },          // penthouse ↔ high-limit
    { start: 26, end: 29, leaf: true },                                                              // rooftop bar ↔ high-limit
  ] },
  // West-wing: high-limit sky | restroom divider.
  { x1: -44, z1: -22, x2: -28, z2: -22, floor: 2 },
  // Center horizontal dividers — penthouse open to the rooftop bar; VIP private.
  { x1: -28, z1: 22, x2: 28, z2: 22, floor: 2, half: true, doors: [{ start: -8, end: 8 }] },   // penthouse ↔ rooftop bar
  { x1: -28, z1: -22, x2: 28, z2: -22, floor: 2, doors: [{ start: -4, end: 4, leaf: true, sign: "🛋️ VIP LOUNGE", exitSign: true, exitFace: "neg" }] }, // penthouse ↔ VIP lounge

  // ── Floor 4 (index 3) — open-air ROOFTOP. Low PARAPET walls (height 1.3)
  //    around the open deck; the NW restroom is a full-height enclosed box. ──
  // Enclosed rooftop restroom (NW corner, x[-44,-28] z[24,36]).
  { x1: -44, z1: 24, x2: -44, z2: 36, floor: 3 },                       // restroom west (building edge)
  { x1: -44, z1: 36, x2: -28, z2: 36, floor: 3 },                       // restroom north (building edge)
  { x1: -28, z1: 24, x2: -28, z2: 36, floor: 3, doors: [{ start: 28, end: 31, leaf: true, auto: true, sign: "🚻" }] }, // restroom door (east, onto the deck)
  { x1: -44, z1: 24, x2: -28, z2: 24, floor: 3 },                       // restroom south (solid; sink runs along it)
  // Deck parapet (low) around the open-air edges.
  { x1: -44, z1: -36, x2: 44, z2: -36, floor: 3, height: 1.3 },         // south
  { x1: 44, z1: -36, x2: 44, z2: 36, floor: 3, height: 1.3, doors: [{ start: -23, end: -18 }] }, // east (rooftop → club entrance)
  { x1: -44, z1: -36, x2: -44, z2: 24, floor: 3, height: 1.3 },         // west (up to the restroom)
  { x1: -28, z1: 36, x2: 44, z2: 36, floor: 3, height: 1.3 },           // north (east of the restroom)
];

// ── Wall lookup helpers ─────────────────────────────────────────────────────

/** Clearance a doorway needs either side of its opening: the head casing runs
 *  gap + 0.56 and the cornice gap + 0.9 (see buildDoor), so the trim overhangs
 *  each jamb by 0.45. */
export const DOOR_CASING_CLEAR = 0.45;

/** Would a wall-hung piece centred at (x, y, z) and facing `ry` (its front
 *  normal, as passed to the decor builders) span a doorway opening — or its
 *  casing — instead of solid wall? `halfWidth` is half the piece's width along
 *  the wall it hangs on.
 *
 *  Wall art / TVs / signage are placed by hand-typed coordinates, and a doorway
 *  is just a gap in a wall list several hundred lines away, so a piece can end
 *  up floating in a portal with nothing behind it. Callers use this to catch
 *  that at build time rather than in a screenshot. */
export function hangsOverDoorway(x: number, y: number, z: number, ry: number, halfWidth: number): boolean {
  const floor = Math.max(0, Math.floor((y + 0.01) / FLOOR_RISE));
  const alongZ = Math.abs(Math.sin(ry)) > 0.5; // ry = ±90° → the wall runs along Z
  for (const w of WALLS) {
    if ((w.floor ?? 0) !== floor || !w.doors?.length) continue;
    const horizontal = w.z1 === w.z2; // wall runs along X
    if (horizontal === alongZ) continue; // not this piece's orientation
    const plane = horizontal ? w.z1 : w.x1;
    if (Math.abs(plane - (horizontal ? z : x)) > 1) continue; // hung on a different wall
    const axis = horizontal ? x : z;
    for (const d of w.doors) {
      if (axis + halfWidth > d.start - DOOR_CASING_CLEAR && axis - halfWidth < d.end + DOOR_CASING_CLEAR) return true;
    }
  }
  return false;
}

/** Does wall `w`'s own end (at `axis` along its long axis, `horizontal` = the
 *  wall runs along X) die into another wall on the same floor — a corner or
 *  T-junction — or is the end EXPOSED (a partition that just stops at a
 *  walkway)? Walls meet at centrelines, so a junction end is buried inside the
 *  wall it meets and proud trim can run right out to it; an exposed end has
 *  open floor around it and anything wider than the wall hangs over it. */
export function wallEndMeetsAnother(w: WallSpec, axis: number, horizontal: boolean): boolean {
  const floor = w.floor ?? 0;
  const fixed = horizontal ? w.z1 : w.x1;
  for (const o of WALLS) {
    if (o === w || (o.floor ?? 0) !== floor) continue;
    const oHoriz = o.z1 === o.z2;
    const oFixed = oHoriz ? o.z1 : o.x1;
    const oLo = Math.min(oHoriz ? o.x1 : o.z1, oHoriz ? o.x2 : o.z2);
    const oHi = Math.max(oHoriz ? o.x1 : o.z1, oHoriz ? o.x2 : o.z2);
    if (oHoriz === horizontal) {
      // Parallel: only counts if it's the same run continuing through this point.
      if (Math.abs(oFixed - fixed) > 0.05) continue;
      if (axis > oLo - 0.05 && axis < oHi + 0.05) return true;
    } else {
      // Perpendicular: the end dies inside its body.
      if (Math.abs(oFixed - axis) > (o.thickness ?? WALL_T) / 2 + 0.05) continue;
      if (fixed > oLo - 0.05 && fixed < oHi + 0.05) return true;
    }
  }
  return false;
}

// ── Room lookup helpers (room-aware NPC pathing + collision filtering) ───────
export function roomAt(x: number, z: number, floor = 0): RoomSpec | null {
  for (const r of ROOMS) {
    if (r.floor === floor && x >= r.minX && x <= r.maxX && z >= r.minZ && z <= r.maxZ) return r;
  }
  return null;
}

export function roomsOnFloor(floor = 0): RoomSpec[] {
  return ROOMS.filter((r) => r.floor === floor);
}
