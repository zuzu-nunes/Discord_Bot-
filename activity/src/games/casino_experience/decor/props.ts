import * as THREE from "three";
import { DOOR_TOP } from "../layout";
import { isAnime } from "../worldStyle";
import { TIMBER, makePottedSakura, makeZabuton } from "./anime";
import { CHAIR_MAT, CHROME, DARK_WOOD, FLOWERS, FOLIAGE, FOLIAGE_DARK, FOLIAGE_LIGHT, FROND, GLOSS_TOP, GOLD, POT, STONE_POT, TERRACOTTA, VELVET, emissive } from "./materials";
import { AddCollider } from "./types";

// ── Reusable prop builders ──────────────────────────────────────────────────
export function makeStool(): THREE.Group {
  const g = new THREE.Group();
  if (isAnime()) {
    // A timber stool with a zabuton on it. The stack has to FINISH at the same
    // 1.1 the velvet pad finished at — every bar counter height and every seated
    // pose in the building is measured against that surface, so the cushion
    // replaces the pad rather than sitting on top of it. (First cut put the
    // zabuton at the pad's own height and every drinker sat a hand's width high.)
    const seat = new THREE.Mesh(new THREE.BoxGeometry(0.62, 0.09, 0.62), TIMBER);
    seat.position.y = 0.945;                    // top at 0.99
    seat.castShadow = true;
    g.add(seat, makeZabuton(0, 0.99, 0, 0.58)); // cushion 0.99 → ~1.10
    for (const [sx, sz] of [[-1, -1], [1, -1], [-1, 1], [1, 1]] as const) {
      const leg = new THREE.Mesh(new THREE.BoxGeometry(0.07, 0.95, 0.07), TIMBER);
      leg.position.set(sx * 0.23, 0.475, sz * 0.23);
      g.add(leg);
    }
    // Stretcher rails, which is what stops four sticks reading as a stepladder.
    for (const [ax, az, w, d] of [[0, -0.23, 0.46, 0.05], [0, 0.23, 0.46, 0.05], [-0.23, 0, 0.05, 0.46], [0.23, 0, 0.05, 0.46]] as const) {
      const rail = new THREE.Mesh(new THREE.BoxGeometry(w, 0.05, d), TIMBER);
      rail.position.set(ax, 0.3, az);
      g.add(rail);
    }
    return g;
  }
  const seat = new THREE.Mesh(new THREE.CylinderGeometry(0.28, 0.28, 0.1, 16), VELVET);
  seat.position.y = 1.05;
  seat.castShadow = true;
  const post = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.06, 1.0, 12), GOLD);
  post.position.y = 0.55;
  const foot = new THREE.Mesh(new THREE.CylinderGeometry(0.3, 0.3, 0.05, 16), GOLD);
  foot.position.y = 0.05;
  g.add(seat, post, foot);
  return g;
}

export function makeChair(): THREE.Group {
  const g = new THREE.Group();
  const seat = new THREE.Mesh(new THREE.BoxGeometry(0.5, 0.1, 0.5), CHAIR_MAT);
  seat.position.y = 0.55;
  seat.castShadow = true;
  const back = new THREE.Mesh(new THREE.BoxGeometry(0.5, 0.6, 0.08), CHAIR_MAT);
  back.position.set(0, 0.85, -0.21);
  g.add(seat, back);
  for (const [lx, lz] of [[-0.2, -0.2], [0.2, -0.2], [-0.2, 0.2], [0.2, 0.2]] as const) {
    const leg = new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.04, 0.55, 8), DARK_WOOD);
    leg.position.set(lx, 0.27, lz);
    g.add(leg);
  }
  return g;
}

/** A backed, armless bench. The seat top is matched to the couch cushion (~0.47) so a
 *  COUCH-lift sitter rests on it — used as a lap-dance seat on the sidewalks. */

/** A backed, armless bench. The seat top is matched to the couch cushion (~0.47) so a
 *  COUCH-lift sitter rests on it — used as a lap-dance seat on the sidewalks. */
export function makeBench(x: number, z: number, rotY: number, baseY = 0): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, baseY, z);
  g.rotation.y = rotY;
  const seat = new THREE.Mesh(new THREE.BoxGeometry(2.6, 0.12, 0.62), DARK_WOOD);
  seat.position.set(0, 0.41, -0.03); seat.castShadow = true; // top ≈0.47, matches makeCouch
  const back = new THREE.Mesh(new THREE.BoxGeometry(2.6, 0.5, 0.12), DARK_WOOD);
  back.position.set(0, 0.66, -0.3);
  g.add(seat, back);
  for (const lx of [-1.15, 1.15]) {
    const leg = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.41, 0.58), DARK_WOOD);
    leg.position.set(lx, 0.205, -0.03);
    g.add(leg);
  }
  return g;
}

/** Furniture for the roaming strippers' lap dances: sidewalk benches (kept clear of the
 *  building doors at z=-99, the plaza gate x∈[-6,6], and the crosswalk corridors x=±11 /
 *  z=-89) + one lap-dance seat near each casino-floor roamer, plus the floor-2 Penthouse
 *  VIP couch (also the full-sex act anchor). Positions MUST match the SeatPoints in
 *  scene.ts SEATS so the "Sit down" prompt + act anchoring line up. */

/** Furniture for the roaming strippers' lap dances: sidewalk benches (kept clear of the
 *  building doors at z=-99, the plaza gate x∈[-6,6], and the crosswalk corridors x=±11 /
 *  z=-89) + one lap-dance seat near each casino-floor roamer, plus the floor-2 Penthouse
 *  VIP couch (also the full-sex act anchor). Positions MUST match the SeatPoints in
 *  scene.ts SEATS so the "Sit down" prompt + act anchoring line up. */
export function buildRoamerSeats(scene: THREE.Scene, addCollider: AddCollider): void {
  // North-sidewalk benches (z≈-64, no doors) face the street (-z); a south bench (z≈-92)
  // clear of the dive-bar door faces +z. Collidered (players sit via the prompt,
  // same as the collidered strip-room couches — the anchor isn't blocked).
  for (const [bx, bz, ry] of [[-22, -64, Math.PI], [22, -64, Math.PI], [40, -64, Math.PI], [-38, -92, 0]] as const) {
    scene.add(makeBench(bx, bz, ry));
    addCollider(bx - 1.35, bx + 1.35, bz - 0.42, bz + 0.42);
  }
  // One chair per casino floor inside that floor's roamer box. Floor 0's sits by
  // the entrance EAST wall facing into the room — the box centre (0,-29) put a
  // lone chair dead in the walkway between the front doors and the hall.
  const c0 = makeChair(); c0.position.set(20, 0, -26); c0.rotation.y = -Math.PI / 2; scene.add(c0); // floor 0
  const c1 = makeChair(); c1.position.set(0, 9, -29); scene.add(c1);   // floor 1
  const c3 = makeChair(); c3.position.set(0, 27, 0); scene.add(c3);    // floor 3
  // Floor-2 (Penthouse) VIP couch — lap dance AND the full-sex experience.
  scene.add(makeCouch(0, -29, Math.PI, 18));
}

// Shared planter-palm materials (PERF: per-call materials defeated the merge).
export const PLANT_TRUNK = new THREE.MeshStandardMaterial({ color: 0x7a5a32, roughness: 0.85 });
PLANT_TRUNK.userData.shared = true;

export const PLANT_NUT = new THREE.MeshStandardMaterial({ color: 0x4a3018, roughness: 0.8 });
PLANT_NUT.userData.shared = true;

export const GAZEBO_RIM = new THREE.MeshStandardMaterial({ color: 0x2a1c12, roughness: 0.85 });
GAZEBO_RIM.userData.shared = true;

export const GAZEBO_ROOF = new THREE.MeshStandardMaterial({ color: 0x3a2516, roughness: 0.85 });
GAZEBO_ROOF.userData.shared = true;

export const PLANT_KINDS = ["bush", "palm", "fern", "snake", "topiary", "flower"] as const;

export type PlantKind = (typeof PLANT_KINDS)[number];

/** A potted plant. With no `kind` the type + pot finish are chosen
 *  deterministically from (x,z), so every call site gets a varied mix of
 *  ficus bushes, palms, ferns, snake plants, topiary balls and flowering pots. */

/** A potted plant. With no `kind` the type + pot finish are chosen
 *  deterministically from (x,z), so every call site gets a varied mix of
 *  ficus bushes, palms, ferns, snake plants, topiary balls and flowering pots. */
export function makePlant(x: number, z: number, kind?: PlantKind): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, 0, z);
  // Deterministic per-position seed → stable variety + intra-plant jitter.
  let seed = (Math.abs(Math.round(x * 73.1 + z * 131.7)) % 100000) + 1;
  const rnd = () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296; };
  const k = kind ?? PLANT_KINDS[Math.abs(Math.round(x * 7.3 + z * 13.1)) % PLANT_KINDS.length];

  const potMat = [POT, TERRACOTTA, STONE_POT][Math.abs(Math.round(x * 3.1 + z * 5.7)) % 3];
  // Snake plants/ferns sit in a low wide planter; the rest in a tapered pot.
  const lowPot = k === "snake" || k === "fern" || k === "flower";
  const pot = new THREE.Mesh(
    lowPot ? new THREE.CylinderGeometry(0.5, 0.42, 0.5, 16) : new THREE.CylinderGeometry(0.45, 0.35, 0.7, 16),
    potMat);
  pot.position.y = lowPot ? 0.25 : 0.35;
  pot.castShadow = true;
  g.add(pot);

  if (k === "bush") {
    const trunk = new THREE.Mesh(new THREE.CylinderGeometry(0.07, 0.09, 0.8, 8), DARK_WOOD);
    trunk.position.y = 0.9; g.add(trunk);
    for (const [fx, fy, fz, r] of [
      [0, 1.55, 0, 0.6], [0.4, 1.3, 0.2, 0.45], [-0.35, 1.35, -0.25, 0.42], [0.1, 1.85, -0.1, 0.4],
    ] as const) {
      const blob = new THREE.Mesh(new THREE.SphereGeometry(r, 10, 8), FOLIAGE);
      blob.position.set(fx, fy, fz); blob.castShadow = true; g.add(blob);
    }
    const top = new THREE.Mesh(new THREE.ConeGeometry(0.45, 0.7, 10), FOLIAGE);
    top.position.y = 2.15; g.add(top);
  } else if (k === "palm" && isAnime()) {
    // The planter-scale counterpart of the street swap: every potted palm in the
    // world — lobbies, plaza, sidewalk row — becomes a potted cherry.
    g.add(makePottedSakura(rnd));
  } else if (k === "palm") {
    const th = 2.2 + rnd() * 0.6;
    // PERF: shared trunk/nut materials — a fresh material per planter gave every
    // sidewalk palm a unique mat.uuid, so none of them merged (one draw each).
    const trunk = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.13, th, 8), PLANT_TRUNK);
    trunk.position.y = 0.6 + th / 2; trunk.castShadow = true; g.add(trunk);
    const crownY = 0.6 + th;
    const frondGeo = new THREE.ConeGeometry(0.16, 1.5, 6); frondGeo.translate(0, 0.75, 0);
    for (let i = 0; i < 7; i++) {
      const fr = new THREE.Mesh(frondGeo, FROND);
      fr.position.y = crownY;
      fr.rotation.z = -1.15; fr.rotation.y = (i / 7) * Math.PI * 2 + rnd() * 0.2;
      fr.castShadow = true; g.add(fr);
    }
    for (let i = 0; i < 3; i++) {
      const nut = new THREE.Mesh(new THREE.SphereGeometry(0.1, 8, 6), PLANT_NUT);
      nut.position.set(Math.cos(i * 2.1) * 0.18, crownY - 0.1, Math.sin(i * 2.1) * 0.18); g.add(nut);
    }
  } else if (k === "fern") {
    const bladeGeo = new THREE.ConeGeometry(0.07, 1.1, 5); bladeGeo.translate(0, 0.55, 0);
    for (let i = 0; i < 11; i++) {
      const bl = new THREE.Mesh(bladeGeo, i % 2 ? FOLIAGE_LIGHT : FOLIAGE);
      bl.position.y = 0.5;
      bl.rotation.z = -0.5 - rnd() * 0.5; bl.rotation.y = (i / 11) * Math.PI * 2 + rnd() * 0.4;
      bl.castShadow = true; g.add(bl);
    }
  } else if (k === "snake") {
    for (let i = 0; i < 7; i++) {
      const h = 1.2 + rnd() * 0.8;
      const bl = new THREE.Mesh(new THREE.BoxGeometry(0.16, h, 0.05), i % 3 === 0 ? FOLIAGE_LIGHT : FOLIAGE_DARK);
      bl.position.set((rnd() - 0.5) * 0.5, 0.45 + h / 2, (rnd() - 0.5) * 0.5);
      bl.rotation.set((rnd() - 0.5) * 0.3, rnd() * Math.PI, (rnd() - 0.5) * 0.3);
      bl.castShadow = true; g.add(bl);
    }
  } else if (k === "topiary") {
    const trunk = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.1, 0.7, 8), DARK_WOOD);
    trunk.position.y = 0.85; g.add(trunk);
    for (const [yy, r] of [[1.25, 0.46], [1.85, 0.38], [2.32, 0.28]] as const) {
      const ball = new THREE.Mesh(new THREE.SphereGeometry(r, 12, 10), FOLIAGE_DARK);
      ball.position.y = yy; ball.castShadow = true; g.add(ball);
    }
  } else { // flower — low foliage mound dotted with blooms
    const mound = new THREE.Mesh(new THREE.SphereGeometry(0.55, 12, 9), FOLIAGE);
    mound.scale.y = 0.6; mound.position.y = 0.7; mound.castShadow = true; g.add(mound);
    for (let i = 0; i < 9; i++) {
      const a = rnd() * Math.PI * 2, r = rnd() * 0.45;
      const fl = new THREE.Mesh(new THREE.SphereGeometry(0.09, 7, 6), FLOWERS[Math.floor(rnd() * FLOWERS.length)]);
      fl.position.set(Math.cos(a) * r, 0.82 + rnd() * 0.12, Math.sin(a) * r); g.add(fl);
    }
  }
  return g;
}

/** A plush lounge sofa (3-seat) facing +Z, origin at its centre on the floor.
 *  `mat` lets a room theme the upholstery (defaults to deep velvet). */

/** A plush lounge sofa (3-seat) facing +Z, origin at its centre on the floor.
 *  `mat` lets a room theme the upholstery (defaults to deep velvet). */
export function makeCouch(x: number, z: number, rotY: number, baseY = 0, mat: THREE.Material = VELVET): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, baseY, z);
  g.rotation.y = rotY;
  // Seat surface tuned to a REALISTIC ~0.47 cushion top so a sitter (whose pelvis the
  // COUCH sit-anchor parks at ~0.44) rests ON the cushion instead of sinking through it
  // — the old 0.78 cushion top buried the lower body (very visible on a nude avatar).
  // Seat depth shallow (≈0.6) and set BACK toward the backrest so a sitter's shins hang
  // off the FRONT edge instead of clipping down into a too-deep cushion (the sit-anchor
  // sits the pelvis at z≈0; knees reach ~0.3 forward, just past the ≈0.27 front edge).
  const seat = new THREE.Mesh(new THREE.BoxGeometry(2.2, 0.32, 0.6), mat);
  seat.position.set(0, 0.21, -0.03); seat.castShadow = true;
  const back = new THREE.Mesh(new THREE.BoxGeometry(2.2, 0.7, 0.25), mat);
  back.position.set(0, 0.62, -0.33);
  g.add(seat, back);
  for (const ax of [-1.0, 1.0]) {
    const arm = new THREE.Mesh(new THREE.BoxGeometry(0.25, 0.5, 0.6), mat);
    arm.position.set(ax, 0.34, -0.03);
    g.add(arm);
  }
  // Three seat cushions for a little plushness (top ≈0.47).
  for (const cx of [-0.72, 0, 0.72]) {
    const cush = new THREE.Mesh(new THREE.BoxGeometry(0.66, 0.14, 0.5), mat);
    cush.position.set(cx, 0.4, -0.03);
    g.add(cush);
  }
  for (const [lx, lz] of [[-1.0, -0.35], [1.0, -0.35], [-1.0, 0.35], [1.0, 0.35]] as const) {
    const leg = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.05, 0.25, 8), DARK_WOOD);
    leg.position.set(lx, 0.12, lz);
    g.add(leg);
  }
  return g;
}

/** A low coffee table (for lounge clusters). */

/** A low coffee table (for lounge clusters). */
export function makeCoffeeTable(x: number, z: number, baseY = 0): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, baseY, z);
  const top = new THREE.Mesh(new THREE.BoxGeometry(1.1, 0.08, 0.7), GLOSS_TOP);
  top.position.y = 0.42; top.castShadow = true;
  g.add(top);
  for (const [lx, lz] of [[-0.45, -0.25], [0.45, -0.25], [-0.45, 0.25], [0.45, 0.25]] as const) {
    const leg = new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.04, 0.42, 8), GOLD);
    leg.position.set(lx, 0.21, lz);
    g.add(leg);
  }
  return g;
}

// Framed wall-art canvas (abstract neon panels), generated once per accent color.
export const _artTexCache = new Map<number, THREE.CanvasTexture>();

export function artTexture(hue: number): THREE.CanvasTexture {
  let t = _artTexCache.get(hue);
  if (t) return t;
  const c = document.createElement("canvas");
  c.width = 96; c.height = 128;
  const g = c.getContext("2d")!;
  g.fillStyle = "#0c0e16"; g.fillRect(0, 0, 96, 128);
  const cols = [`hsl(${hue},85%,60%)`, `hsl(${(hue + 40) % 360},85%,62%)`, `hsl(${(hue + 200) % 360},80%,58%)`];
  for (let i = 0; i < 7; i++) {
    g.fillStyle = cols[i % cols.length];
    g.globalAlpha = 0.5 + 0.4 * Math.abs(Math.sin(i * 1.3));
    g.fillRect(10 + (i % 3) * 26, 12 + i * 14, 22, 12 + (i % 2) * 18);
  }
  g.globalAlpha = 1;
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.userData.shared = true; // module-cached by hue + reused across re-entries — never dispose
  _artTexCache.set(hue, tex);
  return tex;
}

/** A framed picture mounted flat on a wall, centred at (x,y,z) facing rotY. */

/** A framed picture mounted flat on a wall, centred at (x,y,z) facing rotY. */
export function makeWallArt(x: number, y: number, z: number, rotY: number, hue = 320): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, y, z);
  g.rotation.y = rotY;
  const frame = new THREE.Mesh(new THREE.BoxGeometry(1.2, 1.6, 0.08), GOLD);
  const art = new THREE.Mesh(new THREE.PlaneGeometry(1.0, 1.4),
    new THREE.MeshBasicMaterial({ map: artTexture(hue) }));
  art.position.z = 0.05;
  g.add(frame, art);
  return g;
}

export const SLOT_COLORS = [0xff3b8b, 0x3bd0ff, 0xffd23b, 0x8b5bff, 0x2bff8b, 0xff7b3b];

export let slotColorTick = 0;

/** A decorative non-interactive slot cabinet at (x,z) facing +rotY (radians). */

/** A decorative non-interactive slot cabinet at (x,z) facing +rotY (radians). */
export function makeSlotCabinet(x: number, z: number, rotY: number): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, 0, z);
  g.rotation.y = rotY;
  const accent = SLOT_COLORS[slotColorTick++ % SLOT_COLORS.length];
  const neon = emissive(accent, 0.5);
  const cab = new THREE.Mesh(new THREE.BoxGeometry(1.2, 2.0, 0.9), DARK_WOOD);
  cab.position.y = 1.0;
  cab.castShadow = true;
  // Reel screen, raised, with two dark separators splitting it into three reels.
  const screen = new THREE.Mesh(new THREE.BoxGeometry(0.9, 0.78, 0.06), neon);
  screen.position.set(0, 1.46, 0.46);
  const sep = new THREE.BoxGeometry(0.035, 0.76, 0.04);
  for (const sx of [-0.16, 0.16]) {
    const s = new THREE.Mesh(sep, GLOSS_TOP);
    s.position.set(sx, 1.46, 0.49);
    g.add(s);
  }
  // Slanted button deck below the screen + three lit play buttons.
  const deck = new THREE.Mesh(new THREE.BoxGeometry(1.12, 0.5, 0.46), GLOSS_TOP);
  deck.position.set(0, 0.92, 0.52);
  deck.rotation.x = -0.62;
  deck.castShadow = true;
  g.add(deck);
  const btnGeo = new THREE.CylinderGeometry(0.05, 0.05, 0.04, 12);
  for (let i = 0; i < 3; i++) {
    const btn = new THREE.Mesh(btnGeo, emissive([0x35ff6a, 0xffd23b, 0xff3b5b][i], 0.9));
    btn.rotation.x = -0.62 + Math.PI / 2;
    btn.position.set(-0.28 + i * 0.28, 0.86, 0.74);
    g.add(btn);
  }
  // Chrome coin tray + a little payout mouth.
  const tray = new THREE.Mesh(new THREE.BoxGeometry(0.66, 0.12, 0.16), CHROME);
  tray.position.set(0, 0.62, 0.5);
  g.add(tray);
  // Vertical accent light strips down the cabinet front edges.
  const strip = new THREE.BoxGeometry(0.05, 1.5, 0.05);
  for (const sx of [-0.58, 0.58]) {
    const ls = new THREE.Mesh(strip, neon);
    ls.position.set(sx, 1.35, 0.44);
    g.add(ls);
  }
  const topper = new THREE.Mesh(new THREE.BoxGeometry(1.25, 0.3, 0.95), neon);
  topper.position.y = 2.25;
  const base = new THREE.Mesh(new THREE.BoxGeometry(1.25, 0.6, 0.95), GLOSS_TOP);
  base.position.y = 0.3;
  // A stool so the bank reads as a playable seat, not just a wall of cabinets.
  const stool = makeStool();
  stool.position.set(0, 0, 1.15);
  g.add(base, cab, screen, topper, stool);
  return g;
}

// ── Main entry point ────────────────────────────────────────────────────────

/** Handles the scene needs to run the fire-alarm system: every strobe lens mesh
 *  (flashed while the alarm sounds) and the floor position of every pull station
 *  (so the player can walk up and trigger it). */

export const FOUNTAIN_STONE = new THREE.MeshStandardMaterial({ color: 0x3a3f4a, roughness: 0.7, metalness: 0.15 });
FOUNTAIN_STONE.userData.shared = true;

// Lives here rather than in rooftop.ts: it's a reusable prop used by the upper
// floors too, and keeping it in rooftop put those two modules in an import cycle.
/** A two-tier decorative water fountain, origin at base centre. */
export function makeFountain(x: number, z: number, baseY: number): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, baseY, z);
  const stone = FOUNTAIN_STONE; // shared — the floor-1/2 fountains merge their stonework
  const waterMat = emissive(0x2b8bff, 0.4);
  const basin = new THREE.Mesh(new THREE.CylinderGeometry(2.2, 2.4, 0.6, 28), stone);
  basin.position.y = 0.3;
  const water = new THREE.Mesh(new THREE.CylinderGeometry(2.0, 2.0, 0.5, 28), waterMat);
  water.position.y = 0.46;
  const ped = new THREE.Mesh(new THREE.CylinderGeometry(0.4, 0.6, 1.0, 16), stone);
  ped.position.y = 1.0;
  const bowl2 = new THREE.Mesh(new THREE.CylinderGeometry(1.0, 0.7, 0.3, 20), stone);
  bowl2.position.y = 1.5;
  const water2 = new THREE.Mesh(new THREE.CylinderGeometry(0.85, 0.85, 0.2, 20), waterMat);
  water2.position.y = 1.62;
  const jet = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.14, 1.2, 10), emissive(0x6fc8ff, 0.4));
  jet.position.y = 2.2;
  const pl = new THREE.PointLight(0x4aa0ff, 0.5, 14, 2);
  pl.position.y = 2.0;
  g.add(basin, water, ped, bowl2, water2, jet, pl);
  return g;
}

// Shared by strip.ts (which builds the doors) and street.ts (which sizes the
// facade opening) — kept here so those two don't have to import each other.
/** Doorway opening height for a strip building of total height `h`: as tall as the
 *  casino's doors (DOOR_TOP), but capped so a short building keeps a header above the
 *  opening and clears the front sign (which sits at h-1.1). */
export function stripDoorOpenH(h: number): number { return Math.min(DOOR_TOP, h - 1.6); }
