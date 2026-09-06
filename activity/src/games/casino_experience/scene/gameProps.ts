// In-world gambling-machine visuals: the canvas textures and 3D props for the
// playing cards, plinko board, slot reels, mines grid, dice, coin and roulette
// wheel. Pure factories — they build and return, and never touch scene state.
// Extracted from CasinoScene so the class is about running the world, not
// painting props.

import * as THREE from "three";
import { setAniso } from "../textureQuality";

/** Canvas texture of a playing-card face from {rank, suit}. */
export function cardTexture(rank: string, suit: string): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = 200; c.height = 280;
  const g = c.getContext("2d")!;
  // Muted card stock (kept well under the UnrealBloom threshold so the face
  // doesn't glow / wash out — the cards are unlit so this value renders as-is).
  g.fillStyle = "#b7b4aa";
  g.fillRect(0, 0, 200, 280);
  g.strokeStyle = "#8f8d84"; g.lineWidth = 6; g.strokeRect(3, 3, 194, 274);
  const red = suit === "♥" || suit === "♦";
  g.fillStyle = red ? "#c81e1e" : "#16161a";
  g.textAlign = "left"; g.textBaseline = "top";
  g.font = "700 52px Georgia, serif";
  g.fillText(rank, 14, 12);
  g.font = "700 44px Georgia, serif";
  g.fillText(suit, 16, 64);
  g.textAlign = "center"; g.textBaseline = "middle";
  g.font = "700 130px Georgia, serif";
  g.fillText(suit, 100, 150);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

/** A flat face-up playing card (or face-down back) lying on a table. Unlit so its
 *  brightness is fully controlled by the (deliberately muted) texture — it won't
 *  pick up the bright pink room lighting and stays under the bloom threshold. */
export function makeCard3D(card: { rank: string; suit: string } | null, scale = 1): THREE.Mesh {
  const mat = card
    ? new THREE.MeshBasicMaterial({ map: cardTexture(card.rank, card.suit), side: THREE.DoubleSide })
    : new THREE.MeshBasicMaterial({ color: 0x5a1024, side: THREE.DoubleSide });
  const m = new THREE.Mesh(new THREE.PlaneGeometry(0.62 * scale, 0.88 * scale), mat);
  m.rotation.x = -Math.PI / 2; // lay flat, face up
  return m;
}

// The slot reel strip — must match utils/slots_game.py SYMBOLS order.
export const SLOT_SYMBOLS = ["🍒", "🍋", "🔔", "⭐", "💎", "7️⃣"];

// In-world Plinko board geometry — shared by the station prop (pegs/buckets) and
// the drop rig (ball waypoints), so the animated ball rides the drawn pegs exactly.
// Ball x after k rights of r rows = (k − r/2)·PITCH; row r's pegs sit at those hit
// points, giving the classic 36-peg triangle over 9 buckets.
export const PLINKO_PITCH = 0.17; // horizontal peg/bucket pitch
export const PLINKO_TOP = 2.0;    // row-0 peg height
export const PLINKO_DY = 0.15;    // vertical gap between peg rows
export const PLINKO_ROWS = 8;

/** Canvas strip of the 9 bucket multipliers for the chosen risk level. */
export function plinkoMultTexture(mults: number[]): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = 576; c.height = 64;
  const g = c.getContext("2d")!;
  g.fillStyle = "#15121c"; g.fillRect(0, 0, 576, 64);
  const w = 576 / 9;
  g.textAlign = "center"; g.textBaseline = "middle";
  for (let i = 0; i < 9; i++) {
    g.strokeStyle = "#3a3450"; g.lineWidth = 2;
    g.strokeRect(i * w + 1, 1, w - 2, 62);
    // Hot edges gold, the low middle muted.
    const m = mults[i] ?? 0;
    g.fillStyle = m >= 4 ? "#ffd24a" : m >= 1.2 ? "#c8c2d8" : "#8a8498";
    g.font = `700 ${m >= 10 ? 24 : 27}px system-ui, sans-serif`;
    g.fillText(`${m}x`, i * w + w / 2, 34);
  }
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

/** Canvas texture of one slot reel facet (a big emoji symbol on muted stock). */
export function slotSymbolTexture(sym: string): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d")!;
  g.fillStyle = "#e6e2d4"; g.fillRect(0, 0, 128, 128);
  g.strokeStyle = "#b9b5a6"; g.lineWidth = 5; g.strokeRect(2, 2, 124, 124);
  g.textAlign = "center"; g.textBaseline = "middle";
  g.font = "84px serif"; // emoji glyphs render in color
  g.fillText(sym, 64, 70);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

/** Canvas texture of a Mines tile top: hidden brass plate, revealed gem, or bomb. */
export function minesTileTexture(kind: "hidden" | "safe" | "mine"): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d")!;
  g.fillStyle = kind === "hidden" ? "#6e5a30" : kind === "safe" ? "#2c6e46" : "#71241e";
  g.fillRect(0, 0, 128, 128);
  g.strokeStyle = kind === "hidden" ? "#4a3c1e" : kind === "safe" ? "#1c4a2e" : "#4a1712";
  g.lineWidth = 8; g.strokeRect(4, 4, 120, 120);
  if (kind === "hidden") {
    // Rivets on the corners so the plate reads as a cover, not a blank.
    g.fillStyle = "#4a3c1e";
    for (const [px, py] of [[22, 22], [106, 22], [22, 106], [106, 106]] as const) {
      g.beginPath(); g.arc(px, py, 6, 0, Math.PI * 2); g.fill();
    }
  } else {
    g.textAlign = "center"; g.textBaseline = "middle";
    g.font = "64px serif";
    g.fillText(kind === "safe" ? "💎" : "💣", 64, 68);
  }
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

/** Transparent gold frame — the Mines keyboard cursor. */
export function minesCursorTexture(): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d")!;
  g.strokeStyle = "#ffd24a"; g.lineWidth = 12;
  g.strokeRect(6, 6, 116, 116);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

/** Canvas texture of one die face (1–6 pips) on muted ivory stock. */
export function dieFaceTexture(v: number): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d")!;
  g.fillStyle = "#dcd9cd"; g.fillRect(0, 0, 128, 128);
  g.strokeStyle = "#b9b5a6"; g.lineWidth = 6; g.strokeRect(3, 3, 122, 122);
  g.fillStyle = "#1c1c22";
  const P: Record<number, [number, number][]> = {
    1: [[64, 64]],
    2: [[40, 40], [88, 88]],
    3: [[36, 36], [64, 64], [92, 92]],
    4: [[40, 40], [88, 40], [40, 88], [88, 88]],
    5: [[38, 38], [90, 38], [64, 64], [38, 90], [90, 90]],
    6: [[40, 34], [88, 34], [40, 64], [88, 64], [40, 94], [88, 94]],
  };
  for (const [px, py] of P[v]) { g.beginPath(); g.arc(px, py, 11, 0, Math.PI * 2); g.fill(); }
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

/** Canvas face for the flip coin (H/HEADS or T/TAILS on muted gold). */
export function coinFaceTexture(side: "heads" | "tails"): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = c.height = 256;
  const g = c.getContext("2d")!;
  g.fillStyle = "#b08a2e"; g.beginPath(); g.arc(128, 128, 128, 0, Math.PI * 2); g.fill();
  g.strokeStyle = "#8a691c"; g.lineWidth = 8;
  g.beginPath(); g.arc(128, 128, 110, 0, Math.PI * 2); g.stroke();
  // Beaded rim.
  g.fillStyle = "#8a691c";
  for (let i = 0; i < 24; i++) {
    const a = (i / 24) * Math.PI * 2;
    g.beginPath(); g.arc(128 + Math.cos(a) * 121, 128 + Math.sin(a) * 121, 5, 0, Math.PI * 2); g.fill();
  }
  g.fillStyle = "#6e5316"; g.textAlign = "center"; g.textBaseline = "middle";
  g.font = "700 112px Georgia, serif";
  g.fillText(side === "heads" ? "H" : "T", 128, 112);
  g.font = "700 28px Georgia, serif";
  g.fillText(side === "heads" ? "HEADS" : "TAILS", 128, 190);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

// European single-zero wheel (clockwise pocket order) — shared with the 2D roulette.
export const ROUL_ORDER = [0, 32, 15, 19, 4, 21, 2, 25, 17, 34, 6, 27, 13, 36, 11, 30, 8, 23, 10, 5, 24, 16, 33, 1, 20, 14, 31, 9, 22, 18, 29, 7, 28, 12, 35, 3, 26];
export const ROUL_RED = new Set([1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36]);

/** The wheel's numbered top face: 37 colored sectors with their numerals, drawn on
 *  one canvas (crisper + far cheaper than 37 labeled meshes). Canvas mapping for a
 *  face lying flat via rotation.x = -π/2: world angle a (0 at +z, growing toward +x)
 *  lands at canvas point (C + sin(a)·R, C + cos(a)·R). Colors are muted because the
 *  face is unlit (MeshBasic) so it stays crisp and under the bloom threshold. */
export function rouletteFaceTexture(): THREE.CanvasTexture {
  const S = 1024, C = S / 2, px = C / 1.41; // canvas px per world unit (face radius 1.41)
  const c = document.createElement("canvas");
  c.width = c.height = S;
  const g = c.getContext("2d")!;
  g.fillStyle = "#101218"; g.fillRect(0, 0, S, S); // hub / backing
  const N = ROUL_ORDER.length, STEP = (Math.PI * 2) / N;
  const rOut = 1.38 * px, rIn = 0.72 * px;
  // Colored pocket sectors. Canvas angle φ = π/2 − a (canvas y points down).
  // Pocket i sits at world angle −i·STEP so the ROUL_ORDER sequence runs
  // CLOCKWISE when viewed from above, like a real European wheel.
  for (let i = 0; i < N; i++) {
    const n = ROUL_ORDER[i], a = -i * STEP;
    const p0 = Math.PI / 2 - (a + STEP / 2), p1 = Math.PI / 2 - (a - STEP / 2);
    g.beginPath();
    g.arc(C, C, rOut, p0, p1);
    g.arc(C, C, rIn, p1, p0, true);
    g.closePath();
    g.fillStyle = n === 0 ? "#1c5e33" : ROUL_RED.has(n) ? "#96271e" : "#181a21";
    g.fill();
  }
  // Numerals near the outer edge, upright when read from the centre outward.
  g.fillStyle = "#ded9cc"; g.textAlign = "center"; g.textBaseline = "middle";
  g.font = "700 54px Georgia, serif";
  for (let i = 0; i < N; i++) {
    const a = -i * STEP, R = 1.22 * px;
    g.save();
    g.translate(C + Math.sin(a) * R, C + Math.cos(a) * R);
    g.rotate(Math.PI - a);
    g.fillText(String(ROUL_ORDER[i]), 0, 0);
    g.restore();
  }
  // Gold trim: the outer rim line + the ring around the hub.
  g.strokeStyle = "#8a6d2f"; g.lineWidth = 8;
  g.beginPath(); g.arc(C, C, rOut + 5, 0, Math.PI * 2); g.stroke();
  g.beginPath(); g.arc(C, C, rIn, 0, Math.PI * 2); g.stroke();
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  setAniso(tex);
  return tex;
}

/** Build a 3D roulette wheel: a static rim + a spinning numbered disc (37 colored
 *  sectors with numerals, chrome frets between pockets) + a ball on its own pivot +
 *  a fixed pointer at +z. The disc and ball rotate so the winning pocket AND the
 *  ball both settle at +z. */
export function makeRouletteWheel(): { group: THREE.Group; disc: THREE.Group; ballPivot: THREE.Object3D; dispose: () => void } {
  const group = new THREE.Group();
  const junk: { dispose: () => void }[] = [];
  const push = <T extends { dispose: () => void }>(x: T): T => { junk.push(x); return x; };

  const rim = new THREE.Mesh(push(new THREE.CylinderGeometry(1.6, 1.72, 0.16, 40)), push(new THREE.MeshStandardMaterial({ color: 0x2a1a10, roughness: 0.6, metalness: 0.3 })));
  group.add(rim);

  const disc = new THREE.Group();
  disc.position.y = 0.09;
  disc.add(new THREE.Mesh(push(new THREE.CylinderGeometry(1.42, 1.42, 0.06, 40)), push(new THREE.MeshStandardMaterial({ color: 0x0c0e14, roughness: 0.5, metalness: 0.4 }))));
  // Numbered wheel face (sectors + numerals in wheel order) on top of the disc.
  const face = new THREE.Mesh(push(new THREE.CircleGeometry(1.41, 74)), push(new THREE.MeshBasicMaterial({ map: push(rouletteFaceTexture()) })));
  face.rotation.x = -Math.PI / 2;
  face.position.y = 0.033;
  disc.add(face);
  // Chrome frets on the pocket boundaries — the ball settles between two of them.
  const fretGeo = push(new THREE.BoxGeometry(0.03, 0.045, 0.46));
  const fretMat = push(new THREE.MeshStandardMaterial({ color: 0xb9bcc4, roughness: 0.3, metalness: 0.85 }));
  const N = ROUL_ORDER.length, r = 1.15;
  for (let i = 0; i < N; i++) {
    const a = -((i + 0.5) / N) * Math.PI * 2; // pocket boundaries (clockwise layout)
    const f = new THREE.Mesh(fretGeo, fretMat);
    f.position.set(Math.sin(a) * 0.95, 0.05, Math.cos(a) * 0.95);
    f.rotation.y = a;
    disc.add(f);
  }
  const turret = new THREE.Mesh(push(new THREE.ConeGeometry(0.22, 0.5, 16)), push(new THREE.MeshStandardMaterial({ color: 0xcaa24a, roughness: 0.3, metalness: 0.7 })));
  turret.position.y = 0.3;
  disc.add(turret);
  group.add(disc);

  const ballPivot = new THREE.Object3D();
  ballPivot.position.y = 0.15;
  const ball = new THREE.Mesh(push(new THREE.SphereGeometry(0.07, 12, 12)), push(new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.2, emissive: 0x2a2a2a })));
  ball.position.set(0, 0, r);
  ballPivot.add(ball);
  group.add(ballPivot);

  const ptr = new THREE.Mesh(push(new THREE.ConeGeometry(0.1, 0.24, 4)), push(new THREE.MeshStandardMaterial({ color: 0xffd24a, emissive: 0x664400 })));
  ptr.position.set(0, 0.28, r + 0.26); ptr.rotation.x = Math.PI; // points down/in at the winning pocket
  group.add(ptr);

  return { group, disc, ballPivot, dispose: () => junk.forEach((d) => d.dispose()) };
}

/** The mug (drink) or lit cigarette (smoke) held in the avatar's right hand. */
/** Selectable ~6-second avatar emotes (broadcast so others see them). */
