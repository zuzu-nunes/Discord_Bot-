/**
 * Board layout for Apologies.
 *
 * The server owns the RULES (utils/apologies_game.py); this file owns only
 * where a square is drawn. The two agree on one thing: track indices 0..59,
 * split into four 15-square quadrants, one per colour.
 *
 * A 16x16 grid has exactly 4*16 - 4 = 60 perimeter cells, and walking that
 * perimeter clockwise from the top-left puts each colour's 15-square quadrant
 * on its own side of the board:
 *
 *     0..14   top edge,    left to right   (colour 0)
 *     15..29  right edge,  top to bottom   (colour 1)
 *     30..44  bottom edge, right to left   (colour 2)
 *     45..59  left edge,   bottom to top   (colour 3)
 *
 * Everything inside the ring — safety lane, Home, Start pen — is defined once
 * for colour 0 and rotated. A quarter turn of the grid is exactly
 * (r, c) -> (c, GRID-1-r), and because the track walk above is itself
 * rotationally symmetric, rotating colour 0's furniture k times lands it
 * against colour k's quadrant with no special cases.
 */

export const GRID = 16;
export const TRACK = 60;
export const SAFETY = 5;
export const CELL = 10;

export interface Cell {
  r: number;
  c: number;
}

export interface Pos {
  zone: "start" | "track" | "safety" | "home";
  idx: number;
}

/** Track index -> grid cell, walking the perimeter clockwise from (0,0). */
export function trackCell(index: number): Cell {
  const i = ((index % TRACK) + TRACK) % TRACK;
  if (i < 15) return { r: 0, c: i };
  if (i < 30) return { r: i - 15, c: GRID - 1 };
  if (i < 45) return { r: GRID - 1, c: 45 - i };
  return { r: 60 - i, c: 0 };
}

/** One quarter turn clockwise, applied `times` times. */
export function rotate(cell: Cell, times: number): Cell {
  let { r, c } = cell;
  for (let k = 0; k < ((times % 4) + 4) % 4; k++) {
    const nr = c;
    const nc = GRID - 1 - r;
    r = nr;
    c = nc;
  }
  return { r, c };
}

// Colour 0's furniture. Its safety lane hangs off HOME_ENTRY[0] = track 2 at
// (0,2) and runs inward; its Start pen sits beside START_EXIT[0] = track 4.
const SAFETY_BASE: Cell[] = [
  { r: 1, c: 2 },
  { r: 2, c: 2 },
  { r: 3, c: 2 },
  { r: 4, c: 2 },
  { r: 5, c: 2 },
];
const HOME_BASE: Cell = { r: 6, c: 2 };
const START_BASE: Cell[] = [
  { r: 2, c: 4 },
  { r: 2, c: 5 },
  { r: 3, c: 4 },
  { r: 3, c: 5 },
];

export function safetyCell(colour: number, index: number): Cell {
  const clamped = Math.max(0, Math.min(SAFETY - 1, index));
  return rotate(SAFETY_BASE[clamped], colour);
}

export function homeCell(colour: number): Cell {
  return rotate(HOME_BASE, colour);
}

export function startCell(colour: number, slot: number): Cell {
  return rotate(START_BASE[((slot % 4) + 4) % 4], colour);
}

/** Where a pawn is drawn. `slot` disambiguates pawns sharing Start or Home. */
export function pawnCell(colour: number, pos: Pos, slot: number): Cell {
  switch (pos.zone) {
    case "track":
      return trackCell(pos.idx);
    case "safety":
      return safetyCell(colour, pos.idx);
    case "home":
      return homeCell(colour);
    default:
      return startCell(colour, slot);
  }
}

/** Pixel centre of a cell, in the board's 0..160 SVG space. */
export function centre(cell: Cell): { x: number; y: number } {
  return { x: cell.c * CELL + CELL / 2, y: cell.r * CELL + CELL / 2 };
}

/**
 * Pawns sharing a cell (Start pen slots aside, that means Home) are nudged
 * onto a 2x2 micro-grid so four pawns stay individually visible.
 */
export function stackOffset(slot: number): { dx: number; dy: number } {
  const i = ((slot % 4) + 4) % 4;
  return { dx: i % 2 === 0 ? -1.9 : 1.9, dy: i < 2 ? -1.9 : 1.9 };
}

/** Which colour's quadrant a track square belongs to. */
export function quadrantOf(index: number): number {
  return Math.floor((((index % TRACK) + TRACK) % TRACK) / 15);
}

export const COLOUR_HEX = ["#e2483f", "#3d7fe0", "#e0b93d", "#35a862"];
export const COLOUR_SOFT = ["#f3d5d3", "#d3e0f6", "#f6ecd0", "#d1ecdd"];

export function posKey(pos: Pos): string {
  return `${pos.zone}:${pos.idx}`;
}
