import * as THREE from "three";
import { makeStaticSign } from "../building";
import { buildMallPaving, buildStream } from "./mall";
import {
  CEIL_PLANK_TILE, ENGAWA_TILE, STONE_TILE, TATAMI_TILE,
  ceilingPlankMaterial, darkBoardMaterial, engawaMaterial, stoneMaterial, surfacePlane, tatamiMaterial,
} from "../animeInteriors";
import { markShared } from "../sharedResources";
import { isAnime, tintable } from "../worldStyle";
import { makeBlossomGarland, makeChochin, makeHipRoof, makeKawaraEaves, makeNoren, makeSakuraTree, makeShopfront, makeStoneLantern, makeTorii } from "./anime";
import { cityTowerMat } from "./floors";
import { GOLD, emissive, neonMat } from "./materials";
import { makePlant, stripDoorOpenH } from "./props";
import { csmFaceMat, csmTex } from "./safety";
import { AddCollider } from "./types";

// ── Las Vegas Blvd: an open street the plaza opens onto (Phase 1 foundation) ──
// Plaza (z[-60,-36]) gets a short perimeter wall + a south gate; beyond it run a
// north sidewalk, the E-W boulevard, and a south sidewalk. Roads/sidewalks extend
// well past the walkable bounds (WORLD) for visual continuity. Intersection,
// traffic signals, crosswalks, cars + the far-side buildings come in later phases.
// ── Tall kerbside palms (real trunks — distinct from the potted planters) ────
export const PALM_TRUNK = new THREE.MeshStandardMaterial({ color: 0x6b4a2c, roughness: 0.9 });
PALM_TRUNK.userData.shared = true; // module-cached — never dispose across re-entries

export const PALM_FROND = new THREE.MeshStandardMaterial({ color: 0x2e7d32, roughness: 0.85, side: THREE.DoubleSide });
PALM_FROND.userData.shared = true;

export const PALM_FROND_DRY = new THREE.MeshStandardMaterial({ color: 0x7a6a34, roughness: 0.95, side: THREE.DoubleSide });
PALM_FROND_DRY.userData.shared = true;

// One shared frond blade: stem at the origin, blade along +Y, tapered toward the
// tip with a gentle arch baked in (so it reads as a frond, not a flat paddle).
export const PALM_FROND_GEO = new THREE.PlaneGeometry(0.55, 3.1, 1, 3);
{
  PALM_FROND_GEO.translate(0, 1.55, 0); // stem at origin
  const pos = PALM_FROND_GEO.attributes.position;
  for (let i = 0; i < pos.count; i++) {
    const t = pos.getY(i) / 3.1; // 0 stem → 1 tip
    pos.setX(i, pos.getX(i) * (1 - t * 0.8));
    pos.setZ(i, Math.sin(t * Math.PI * 0.55) * 0.5);
  }
  PALM_FROND_GEO.computeVertexNormals();
}
PALM_FROND_GEO.userData.shared = true;

/** A tall street fan palm: gently curved trunk (offset-stacked tapered segments),
 *  a crown of arched fronds at three droop angles + a small dry skirt + a coconut
 *  cluster. `seed` varies height/lean/crown yaw so a row never reads as clones.
 *  All shared materials + ONE shared frond geometry → a whole street row merges
 *  into a handful of draws. Callers add a trunk collider. */

/** A tall street fan palm: gently curved trunk (offset-stacked tapered segments),
 *  a crown of arched fronds at three droop angles + a small dry skirt + a coconut
 *  cluster. `seed` varies height/lean/crown yaw so a row never reads as clones.
 *  All shared materials + ONE shared frond geometry → a whole street row merges
 *  into a handful of draws. Callers add a trunk collider. */
export function makeStreetPalm(x: number, z: number, seed: number): THREE.Group {
  // Anime mode swaps the whole kerbside palm row for blossoming cherries. Done
  // HERE rather than at the ~6 call sites so every one of them — boulevard,
  // plaza, side street — converts together and none can be forgotten; the
  // footprint and the caller's trunk collider are unchanged either way.
  if (isAnime()) return makeSakuraTree(x, z, seed);
  const g = new THREE.Group();
  g.position.set(x, 0, z);
  const h = 8.5 + (seed % 3) * 1.2;
  const lean = 0.05 + (seed % 5) * 0.012;
  const leanDir = (seed * 2.4) % (Math.PI * 2);
  const SEGS = 3, segH = h / SEGS;
  let topX = 0, topZ = 0;
  for (let i = 0; i < SEGS; i++) {
    const seg = new THREE.Mesh(new THREE.CylinderGeometry(0.24 - i * 0.05, 0.3 - i * 0.05, segH + 0.15, 8), PALM_TRUNK);
    const off = lean * segH * (i + 0.5);
    seg.position.set(Math.cos(leanDir) * off, segH * (i + 0.5), Math.sin(leanDir) * off);
    seg.castShadow = i === 0;
    g.add(seg);
    topX = Math.cos(leanDir) * off; topZ = Math.sin(leanDir) * off;
  }
  const crown = new THREE.Group();
  crown.position.set(topX, h, topZ);
  crown.rotation.y = seed; // vary crown orientation
  const N = 9;
  for (let i = 0; i < N + 3; i++) {
    const dry = i >= N; // 3 dry skirt fronds drooping under the crown
    const a = dry ? ((i - N) / 3) * Math.PI * 2 + 0.5 : (i / N) * Math.PI * 2;
    const elev = dry ? -1.1 : 0.5 - (i % 3) * 0.45; // three green droop tiers
    const f = new THREE.Mesh(PALM_FROND_GEO, dry ? PALM_FROND_DRY : PALM_FROND);
    f.rotation.order = "YXZ"; // tilt off vertical first, then spread around Y
    f.rotation.x = Math.PI / 2 - elev;
    f.rotation.y = a;
    if (dry) f.scale.setScalar(0.7);
    crown.add(f);
  }
  for (let i = 0; i < 3; i++) { // coconut cluster at the crown base
    const a = (i / 3) * Math.PI * 2 + 0.9;
    const nut = new THREE.Mesh(new THREE.SphereGeometry(0.14, 8, 6), PALM_TRUNK);
    nut.position.set(Math.cos(a) * 0.22, -0.12, Math.sin(a) * 0.22);
    crown.add(nut);
  }
  g.add(crown);
  return g;
}

export const LAMP_POLE = new THREE.MeshStandardMaterial({ color: 0x15171c, roughness: 0.5, metalness: 0.6 });
LAMP_POLE.userData.shared = true; // shared: every lamp pole merges into one draw

export function makeStreetLamp(x: number, z: number, armDir: number): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, 0, z);
  const poleMat = LAMP_POLE;
  // Tall cobra-head luminaire — a touch taller than the signal mast arms.
  const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.12, 0.16, 10.4, 10), poleMat);
  pole.position.y = 5.2; pole.castShadow = true; g.add(pole);
  // Cobra arm reaches OUT over the road (in z; armDir points toward the roadway), so
  // the luminaire head hangs over the lane rather than running parallel to the kerb.
  const arm = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.1, 1.4), poleMat);
  arm.position.set(0, 10.05, armDir * 0.6); g.add(arm);
  const head = new THREE.Mesh(new THREE.BoxGeometry(0.34, 0.22, 0.6), emissive(0xffe6b0, 1.4));
  head.position.set(0, 9.9, armDir * 1.2); g.add(head);
  // Downward-facing emissive lens so the bulb clearly faces the road below.
  const lens = new THREE.Mesh(new THREE.PlaneGeometry(0.28, 0.5), emissive(0xfff2c0, 1.8));
  lens.rotation.x = Math.PI / 2; lens.position.set(0, 9.78, armDir * 1.2); g.add(lens);
  // Anime mode hangs a pair of chōchin off each pole at head-height-plus, which
  // is what turns a cobra-head highway lamp into a festival street. Kept on the
  // POLE (not the cobra arm) so they never end up dangling over the traffic lanes.
  if (isAnime()) {
    // Offset clear of the 0.16-radius pole so the paper never intersects it.
    for (const [side, red] of [[-1, true], [1, false]] as const) {
      g.add(makeChochin(0, 4.4, side * 0.46, 1.15, red));
      const bracket = new THREE.Mesh(new THREE.BoxGeometry(0.05, 0.05, 0.46), LAMP_POLE);
      bracket.position.set(0, 4.4, side * 0.24);
      g.add(bracket);
    }
  }
  return g;
}

// ── Doorway keep-outs for the kerbside greenery ─────────────────────────────
//
// Every street-facing entrance on the boulevard, as [centre x, half-width to
// keep clear, which sidewalk]. A tree standing in a doorway blocks the way in,
// hides the venue's sign and looks like a mistake — and it was previously
// avoided by a single hand-written check for the Starlite, which is why the
// other four doors each ended up with a palm parked in front of them.
//
// The half-widths are doorWidth/2 + 3: enough that a canopy clears the opening
// as well as the trunk. Keep in sync with the `dc` / doorW arguments the venue
// blocks pass to stripShell() in strip.ts — same numbers, listed here because
// the greenery is laid out before any venue exists.
const DOOR_KEEPOUTS: readonly { x: number; half: number; row: "n" | "s" }[] = [
  { x: -61, half: 5.5, row: "n" },  // 🎬 The Starlite  (dc -61, 5 wide, fronts north side)
  { x: -27, half: 5, row: "s" },    // 🍺 The Rusty Anchor (dc -27, 4 wide)
  { x: 27, half: 5, row: "s" },     // 💎 Sapphire (dc 27, 4 wide)
  { x: 65, half: 6, row: "s" },     // ⛏️ The Nugget (dc 65, 6 wide)
  { x: 97, half: 6, row: "s" },     // 🏁 Apex Karting (dc 97, 6 wide)
];

/** Would greenery at world-x `wx` on the given sidewalk stand in a doorway?
 *  (The plaza gate needs no entry: it sits inside the cross-street mouth, which
 *  the row loop already skips wholesale.) */
export function blocksDoor(wx: number, row: "n" | "s"): boolean {
  return DOOR_KEEPOUTS.some((d) => d.row === row && Math.abs(wx - d.x) < d.half);
}

/** The pedestrian signal heads at the intersection, which sit on the mast arms
 *  at x=±12.9 (see the makePedSignal calls below). A full-size street TREE goes
 *  in the row at x=∓11 and 15 — three to four units away, well inside a spread
 *  canopy — so its crown grows straight over the signal a pedestrian at the
 *  kerb is trying to read. Planters are fine there; only the trees have to go. */
export function blocksSignal(wx: number): boolean {
  return Math.abs(wx - 12.9) < 5 || Math.abs(wx + 12.9) < 5;
}

export function buildStreet(scene: THREE.Scene, addCollider: AddCollider): void {
  const g = new THREE.Group();
  const ASPHALT = new THREE.MeshStandardMaterial({ color: 0x15171c, roughness: 0.93 });
  const WALK = new THREE.MeshStandardMaterial({ color: 0x4c505a, roughness: 0.92 });
  const CURB = new THREE.MeshStandardMaterial({ color: 0x6a6d75, roughness: 0.85 });
  const YEL = emissive(0xe2c544, 0.22);
  const WHT = new THREE.MeshStandardMaterial({ color: 0xc9c9c9, roughness: 0.7 });
  const RX = 10, RLEN = 340, ROAD_Z = -78, ROAD_HALF = 9;
  const IX = 0, CHALF = 9;                                       // cross-street centre x + half-width
  const NWALK = ROAD_Z + ROAD_HALF + 4.5, SWALK = ROAD_Z - ROAD_HALF - 6; // wider sidewalk centres
  const CN = ROAD_Z + ROAD_HALF, CS = ROAD_Z - ROAD_HALF;       // boulevard north/south curb lines
  const CZ_S = ROAD_Z - 62;                                      // cross-street south end (runs back between the dive bar + strip club, fading into the distance)

  const slab = (mat: THREE.Material, w: number, d: number, x: number, z: number, y = 0.03) => {
    if (w < 0.05 || d < 0.05) return;
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, d), mat);
    m.rotation.x = -Math.PI / 2; m.position.set(x, y, z); m.receiveShadow = true; g.add(m);
  };
  const RW = RX - RLEN / 2, RE = RX + RLEN / 2;  // boulevard west/east ends
  const anime = isAnime();
  if (anime) {
    // ── Pedestrian mall ──────────────────────────────────────────────────────
    // No asphalt, no lane markings, no kerb line: road and both pavements become
    // ONE stone plaza with a stream down the old centreline. The cars are gone
    // (traffic.setupCars skips anime) and so are the signals and road signs, so
    // every marking left behind would be describing traffic that can't arrive.
    //
    // Paved as far as the plaza wall at z=-60 in the north and the far edge of
    // the south pavement at z=-99, which is exactly the ground the road plus its
    // two pavements used to cover — the mall is not bigger than the street was,
    // it just stopped being divided into three.
    buildMallPaving(g, RW, RE, SWALK - 6, NWALK + 4.5);
    // The side street picks up where the boulevard plaza's south edge stops
    // (z = SWALK-6 = -99) rather than running all the way up to the kerb line.
    // Overlapping the two at the SAME y=0.03 z-fought across the whole mouth —
    // which is precisely where everyone walks in from the strip.
    buildMallPaving(g, IX - CHALF - 2, IX + CHALF + 2, CZ_S, SWALK - 6);
    buildStream(g, addCollider, RW, RE);
  } else {
  // Boulevard + wider sidewalks. The cross street is a T — it meets the boulevard
  // from the SOUTH only and stops at the boulevard's far edge, never reaching north
  // toward the casino courtyard.
  slab(ASPHALT, RLEN, ROAD_HALF * 2, RX, ROAD_Z, 0.02);
  slab(WALK, RLEN, 9, RX, NWALK);
  // South sidewalk is split at the cross-street mouth so the side road isn't paved over.
  slab(WALK, (IX - CHALF) - (RX - RLEN / 2), 12, ((RX - RLEN / 2) + (IX - CHALF)) / 2, SWALK);
  slab(WALK, (RX + RLEN / 2) - (IX + CHALF), 12, ((IX + CHALF) + (RX + RLEN / 2)) / 2, SWALK);
  slab(ASPHALT, CHALF * 2, CN - CZ_S, IX, (CZ_S + CN) / 2, 0.022);
  // Boulevard centre double-yellow + lane dashes. They stop just OUTSIDE the
  // crosswalk bands (x=±XW) — not at the intersection box — so they don't bleed
  // across the zebra; the intersection interior stays bare pavement.
  const XW = 12.8;                               // outer edge of the boulevard crosswalks (x=±11 zebra)
  for (const dz of [-0.25, 0.25]) {
    slab(YEL, -XW - RW, 0.18, (RW - XW) / 2, ROAD_Z + dz, 0.045); // west: road end → west crosswalk
    slab(YEL, RE - XW, 0.18, (XW + RE) / 2, ROAD_Z + dz, 0.045);  // east: east crosswalk → road end
  }
  for (const lz of [ROAD_Z - 4.5, ROAD_Z + 4.5]) for (let x = -160; x < 180; x += 7) {
    if (RX + x > -XW && RX + x < XW) continue; // skip dashes through the crosswalks + intersection
    slab(WHT, 2.6, 0.16, RX + x, lz, 0.04);
  }
  // Cross-street centre DOUBLE-yellow (south of the boulevard only) + narrow
  // sidewalks running back alongside the dive-bar / strip-club walls.
  // Three EQUAL 6u lanes: inbound right-turn (x=-6) + left-turn (x=0), then the
  // OUTBOUND lane (x=+6). Double-yellow splits the opposing flows (x=+3); a dashed
  // line splits the two inbound lanes (x=-3).
  const CMS = ROAD_Z - 13.5; // -91.5: just SOUTH of the cross-street crosswalk (z=-89) — markings start here so they don't bleed across the zebra
  for (const dx of [2.75, 3.25]) slab(YEL, 0.18, CMS - CZ_S, IX + dx, (CZ_S + CMS) / 2, 0.045);
  for (const sx of [IX - CHALF - 1, IX + CHALF + 1]) slab(WALK, 1.8, CS - CZ_S, sx, (CZ_S + CS) / 2, 0.03);
  for (let z = CMS; z > CZ_S; z -= 4) slab(WHT, 0.16, 2.2, IX - 3, z - 1.1, 0.04);
  // Curbs: the boulevard NORTH curb is continuous (the top of the T); the SOUTH
  // curb is broken at the cross-street mouth; the cross-street curbs run south.
  { const c = new THREE.Mesh(new THREE.BoxGeometry(RLEN, 0.22, 0.4), CURB); c.position.set(RX, 0.11, CN); g.add(c); }
  for (const [sx, ex] of [[RX - RLEN / 2, IX - CHALF], [IX + CHALF, RX + RLEN / 2]] as const) {
    const c = new THREE.Mesh(new THREE.BoxGeometry(ex - sx, 0.22, 0.4), CURB); c.position.set((sx + ex) / 2, 0.11, CS); g.add(c);
  }
  for (const cx of [IX - CHALF, IX + CHALF]) {
    const c = new THREE.Mesh(new THREE.BoxGeometry(0.4, 0.22, CS - CZ_S), CURB); c.position.set(cx, 0.11, (CZ_S + CS) / 2); g.add(c);
  }
  }
  // Greenery lining BOTH sidewalks for the full walkable run (west past the
  // theater/bank to the clamp edge, east past the karting hall): TALL street
  // trees alternating with the potted planters (staggered between the rows so
  // the crowns zig-zag down the boulevard). Both kinds get trunk/pot colliders
  // so players can't ghost through them.
  //
  // The rows sit on the KERB side of each sidewalk, not the building side. They
  // used to hug the buildings (NWALK+2 / SWALK-3), which put the south row three
  // units off a wall of shopfronts — fine for a palm, whose canopy is a narrow
  // crown eight metres up, and wrong for anything with a real spread. The anime
  // cherries made that obvious by growing straight through the facades, but the
  // rows were always on the wrong side of the pavement: street trees line the
  // kerb, and the walking room belongs against the shops. So both styles move.
  const NROW = CN + 3;   // north row: 3 units in from the north kerb
  const SROW = CS - 4;   // south row: 4 in from the south kerb (wider sidewalk)
  // Anime plants roughly twice as densely. It can afford to: the signal heads
  // whose sight lines `blocksSignal` was protecting no longer exist, and a mall
  // wants to read as an avenue of cherries rather than as a street with trees
  // parked along it. Doors are still kept clear — those are still doors.
  const STEP = anime ? 7 : 13;
  for (let x = -86; x <= 96; x += STEP) {
    const wx = RX + x;
    if (Math.abs(wx - IX) < CHALF + 1.5) continue;
    const idx = Math.round((x + 86) / STEP);
    const seed = idx * 7 + 3;
    // Rows alternate tree / planter and are staggered against each other, so the
    // crowns zig-zag down the boulevard. Near the intersection signals a tree
    // DEMOTES to a planter rather than disappearing — the corner keeps its
    // greenery, the signal keeps its sight line.
    const canopy = anime || !blocksSignal(wx);
    if (!blocksDoor(wx, "n")) {
      g.add(idx % 2 === 0 && canopy ? makeStreetPalm(wx, NROW, seed) : makePlant(wx, NROW));
      addCollider(wx - 0.42, wx + 0.42, NROW - 0.42, NROW + 0.42);
    }
    if (!blocksDoor(wx, "s")) {
      g.add(idx % 2 === 1 && canopy ? makeStreetPalm(wx, SROW, seed + 5) : makePlant(wx, SROW));
      addCollider(wx - 0.42, wx + 0.42, SROW - 0.42, SROW + 0.42);
    }
  }
  // Street lamps down both sidewalks (emissive heads; a couple of fill lights),
  // extended over the full walkable run like the palms.
  // The south lamp is skipped at the cross-street mouth so it isn't on the pavement.
  for (let x = -86; x <= 94; x += 18) {
    // Skip BOTH the north and south lamp at the cross-street mouth so neither sits in
    // the intersection fighting the side-street signals/mast arm (the flanking lamps cover).
    if (Math.abs(RX + x - IX) <= CHALF + 4) continue;
    g.add(makeStreetLamp(RX + x, ROAD_Z + ROAD_HALF + 1.4, -1));
    addCollider(RX + x - 0.25, RX + x + 0.25, ROAD_Z + ROAD_HALF + 1.15, ROAD_Z + ROAD_HALF + 1.65);
    if (Math.abs(RX + x - IX) > CHALF + 2) {
      g.add(makeStreetLamp(RX + x, ROAD_Z - ROAD_HALF - 1.4, 1));
      addCollider(RX + x - 0.25, RX + x + 0.25, ROAD_Z - ROAD_HALF - 1.65, ROAD_Z - ROAD_HALF - 1.15);
    }
  }
  for (const lx of [-10, 30]) { const l = new THREE.PointLight(0xffe0b0, 0.5, 30, 2); l.position.set(lx, 6, ROAD_Z); g.add(l); }

  // ── Plaza perimeter wall (short) with a south gate at x[-6,6] ──
  const PWH = 1.3, T = 0.5;
  const WALLMAT = new THREE.MeshStandardMaterial({ color: 0x2a2e38, roughness: 0.8, metalness: 0.1 });
  const pwall = (ax: number, az: number, bx: number, bz: number) => {
    const w = Math.max(T, Math.abs(bx - ax)), d = Math.max(T, Math.abs(bz - az));
    const mx = (ax + bx) / 2, mz = (az + bz) / 2;
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, PWH, d), WALLMAT);
    m.position.set(mx, PWH / 2, mz); m.castShadow = true; g.add(m);
    const cap = new THREE.Mesh(new THREE.BoxGeometry(w + 0.1, 0.12, d + 0.1), GOLD);
    cap.position.set(mx, PWH + 0.02, mz); g.add(cap);
    addCollider(mx - w / 2, mx + w / 2, mz - d / 2, mz + d / 2);
  };
  pwall(-44, -60, -6, -60);   // south wall, west of the gate
  pwall(6, -60, 44, -60);     // south wall, east of the gate
  pwall(44, -60, 44, -36);    // east wall (west side is the bank + perimeter wall)
  for (const gx of [-6, 6]) { // gate pillars
    const p = new THREE.Mesh(new THREE.CylinderGeometry(0.3, 0.35, 2.4, 12), WALLMAT);
    p.position.set(gx, 1.2, -60); p.castShadow = true; g.add(p);
    const lamp = new THREE.Mesh(new THREE.SphereGeometry(0.18, 12, 8), emissive(0xffe6a0, 1.2));
    lamp.position.set(gx, 2.5, -60); g.add(lamp);
  }

  // ── Anime mode: a torii over the plaza approach ──
  // Deliberately NO collider. Anime mode is a re-skin, and adding solid geometry
  // to the gate mouth would make the two styles walk differently — the pillars
  // stand a comfortable 11 units apart inside a 12-unit gate, so nobody is
  // squeezing past them anyway. Same reasoning for the stone lanterns: they sit
  // on the wall side of the sidewalk, out of the walking line.
  if (isAnime()) {
    g.add(makeTorii(0, -61.2, 0, 11, 6.8));
    for (const lx of [-8.5, 8.5]) g.add(makeStoneLantern(lx, -60.8, 1.1));
    // Blossom strung along the inside face of the south wall, either side of the
    // gate — the hanami-awning look, and it dresses an otherwise blank run.
    g.add(makeBlossomGarland(-40, -59.2, -8, -59.2, 2.6, 0.55));
    g.add(makeBlossomGarland(8, -59.2, 40, -59.2, 2.6, 0.55));
  }

  scene.add(g);
}

// ── Intersection traffic signals (animated by the scene's stepTraffic) ────────
export const SIG_METAL = new THREE.MeshStandardMaterial({ color: 0x191c21, roughness: 0.6, metalness: 0.5 });
SIG_METAL.userData.shared = true; // module-cached — never dispose across re-entries

export const SIG_HOUSING = new THREE.MeshStandardMaterial({ color: 0x0a0c0e, roughness: 0.8 });
SIG_HOUSING.userData.shared = true;

// Visor hood — DoubleSide so the INSIDE of the tunnel reads as solid metal instead of
// vanishing (backface-culled) when you look into the opening from the street.
export const SIG_VISOR = new THREE.MeshStandardMaterial({ color: 0x0a0c0e, roughness: 0.85, side: THREE.DoubleSide });
SIG_VISOR.userData.shared = true;

// Retroreflective backplate border — slight emissive so it glows at night.
//
// US signals use a fluorescent-yellow border; Japanese ones use white, so the
// anime style swaps both the base colour and the glow. tintable() owns the swap
// (and the restore), which is why this is registered rather than branched at the
// two dozen places the material is used.
export const SIG_BACKPLATE_Y = tintable(
  new THREE.MeshStandardMaterial({ color: 0xffe000, emissive: 0xf0cc00, emissiveIntensity: 0.28, roughness: 0.45, metalness: 0.1 }),
  0xf4f4ee, 0xdcdcd2, 0.3,
);

// Tunnel visor: deep tapered hood wrapping ~270° around the lens (open at the bottom
// so the lamp stays visible from street level below). Shared across every lamp.
export const SIG_VISOR_GEO = new THREE.CylinderGeometry(0.165, 0.19, 0.34, 18, 1, true, Math.PI / 4, Math.PI * 1.5);
SIG_VISOR_GEO.userData.shared = true;

// Dark round module the arrow glyphs sit inside (balls already ARE a round lens).
export const SIG_LENS_BACK = new THREE.MeshStandardMaterial({ color: 0x121216, roughness: 0.35 });
SIG_LENS_BACK.userData.shared = true;

export const SIG_GLOW_GEO = new THREE.PlaneGeometry(0.42, 0.42);
SIG_GLOW_GEO.userData.shared = true;

// Soft radial corona sprite shared by every signal lamp glow quad — hot core,
// quick falloff (it hugs the bulb inside the visor, it's not a lens flare).
export let _sigGlowTex: THREE.CanvasTexture | null = null;

export function sigGlowTex(): THREE.CanvasTexture {
  if (_sigGlowTex) return _sigGlowTex;
  const cv = document.createElement("canvas"); cv.width = cv.height = 64;
  const x = cv.getContext("2d")!;
  const grd = x.createRadialGradient(32, 32, 2, 32, 32, 32);
  grd.addColorStop(0, "rgba(255,255,255,1)"); grd.addColorStop(0.25, "rgba(255,255,255,0.55)"); grd.addColorStop(1, "rgba(255,255,255,0)");
  x.fillStyle = grd; x.fillRect(0, 0, 64, 64);
  _sigGlowTex = new THREE.CanvasTexture(cv);
  _sigGlowTex.userData.shared = true; // module-cached — never dispose across re-entries
  return _sigGlowTex;
}

export function trafficLens(color: number): THREE.MeshStandardMaterial {
  // Unlit lens = neutral near-black GLASS (no colour tint) so an OFF aspect clearly
  // reads as dead. The bright lamp colour lives entirely in `emissive`, which the
  // scene ramps up (~2) on the active aspect and to 0 on the others — so only the
  // lit lamp shows its colour. NOTE the composer's OutputPass ACES-maps the whole
  // frame (material toneMapped flags are ignored when rendering to a target), so
  // saturation is controlled by keeping the RED/YEL/GRN hues PURE — any white mix
  // in the low channels gets amplified into pastel wash by the curve.
  return new THREE.MeshStandardMaterial({ color: 0x0b0b0d, emissive: color, emissiveIntensity: 0, roughness: 0.4 });
}
/** Signal group ids the scene's phase machine drives independently. */

/** Signal group ids the scene's phase machine drives independently. */
export type SignalGroup = "ebThru" | "ebLeft" | "wbThru" | "ssLeft" | "ssRight";

export type LampShape = "ball" | "left" | "right";

export interface Aspect { key: string; color: number; shape: LampShape; } // key = the state name that lights it

export interface HeadSpec { x: number; z: number; group: SignalGroup; aspects: Aspect[]; }

// PURE hues (no white mix) — post-ACES these come out vivid; the old 0xff2424-
// style values (14% white in the low channels) tone-mapped to washed-out pink.
export const RED = 0xff1400, YEL = 0xffa300, GRN = 0x00e650;
/** Standard 3-section ball head (red/yellow/green over green). */

/** Standard 3-section ball head (red/yellow/green over green). */
export const ballHead = (): Aspect[] => [
  { key: "red", color: RED, shape: "ball" }, { key: "yellow", color: YEL, shape: "ball" }, { key: "green", color: GRN, shape: "ball" },
];
/** 3-section turn head for the side street: red ball + a steady yellow arrow
 *  (clearance) + a yellow arrow in the GREEN position that the scene FLASHES at 1 Hz
 *  for the permissive go (flashing-yellow-arrow style). */

/** 3-section turn head for the side street: red ball + a steady yellow arrow
 *  (clearance) + a yellow arrow in the GREEN position that the scene FLASHES at 1 Hz
 *  for the permissive go (flashing-yellow-arrow style). */
export const arrowHead = (dir: "left" | "right"): Aspect[] => [
  { key: "red", color: RED, shape: "ball" }, { key: "yellow", color: YEL, shape: dir }, { key: "green", color: YEL, shape: dir },
];
/** 4-section protected/permissive LEFT: red / yellow / green ball / BIMODAL arrow.
 *  The bottom arrow is one lens that shows GREEN (protected) or YELLOW (clearing), so
 *  its unlit base is neutral GRAY (key "arrow" → the scene tints its emissive). The
 *  green ball above stays green through the protected + permissive movement. */

/** 4-section protected/permissive LEFT: red / yellow / green ball / BIMODAL arrow.
 *  The bottom arrow is one lens that shows GREEN (protected) or YELLOW (clearing), so
 *  its unlit base is neutral GRAY (key "arrow" → the scene tints its emissive). The
 *  green ball above stays green through the protected + permissive movement. */
export const leftDoghouse = (): Aspect[] => [
  { key: "red", color: RED, shape: "ball" }, { key: "yellow", color: YEL, shape: "ball" },
  { key: "green", color: GRN, shape: "ball" }, { key: "arrow", color: 0x2a2a2a, shape: "left" },
];

/** A flat ARROW lens that, as seen by the approaching driver, points to their LEFT
 *  ("left") or RIGHT ("right"). The head faces the driver (rotated 180° from world),
 *  which mirrors local X — so a driver-left arrow is built pointing local +x. */

/** A flat ARROW lens that, as seen by the approaching driver, points to their LEFT
 *  ("left") or RIGHT ("right"). The head faces the driver (rotated 180° from world),
 *  which mirrors local X — so a driver-left arrow is built pointing local +x. */
export function arrowLensGeo(side: "left" | "right"): THREE.ShapeGeometry {
  const dir = side === "left" ? -1 : 1; // "left" points to the driver's left (local -x = front-view left)
  const s = new THREE.Shape();
  // Slender shaft + a compact chevron head, proportioned like a real incandescent
  // arrow module: the shaft is most of the length, the head barbs stay narrow so the
  // whole glyph fits inside the round lens instead of reading as a fat blob.
  const w = 0.028, hh = 0.085, hb = 0.025, tip = 0.14; // shaft half-width, head half-height, head base x, tip x
  s.moveTo(-0.13 * dir, w); s.lineTo(hb * dir, w); s.lineTo(hb * dir, hh);
  s.lineTo(tip * dir, 0); s.lineTo(hb * dir, -hh); s.lineTo(hb * dir, -w); s.lineTo(-0.13 * dir, -w);
  s.closePath();
  return new THREE.ShapeGeometry(s);
}

/** A signal whose POLE sits at the far-side corner and whose mast arm reaches over
 *  the approach with one head per lane, each facing the approaching traffic (headYaw).
 *  Each head carries its own SignalGroup + a stack of named aspects (lamps keyed by the
 *  scene-state that lights them) so the scene can run protected-left / overlap phasing. */

/** A signal whose POLE sits at the far-side corner and whose mast arm reaches over
 *  the approach with one head per lane, each facing the approaching traffic (headYaw).
 *  Each head carries its own SignalGroup + a stack of named aspects (lamps keyed by the
 *  scene-state that lights them) so the scene can run protected-left / overlap phasing. */
export function makeTrafficSignal(poleX: number, poleZ: number, heads: HeadSpec[], headYaw: number, mastY = 8.7, poleMount = false): THREE.Group {
  const g = new THREE.Group(); g.position.set(poleX, 0, poleZ);
  const poleH = mastY + 0.7;
  const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.2, poleH, 10), SIG_METAL);
  pole.position.y = poleH / 2; pole.castShadow = true; g.add(pole);
  const distOf = (h: HeadSpec) => Math.hypot(h.x - poleX, h.z - poleZ);
  const far = heads.reduce((a, b) => (distOf(b) > distOf(a) ? b : a), heads[0]);
  const dxF = far.x - poleX, dzF = far.z - poleZ, L = Math.hypot(dxF, dzF);
  const arm = new THREE.Mesh(new THREE.BoxGeometry(L, 0.18, 0.18), SIG_METAL);
  arm.position.set(dxF / 2, mastY, dzF / 2); arm.rotation.y = Math.atan2(-dzF, dxF); g.add(arm);
  const alen2 = L * L || 1;
  const headSigs: { group: SignalGroup; lamps: Record<string, THREE.Mesh> }[] = [];
  for (const h of heads) {
    const head = new THREE.Group();
    const n = h.aspects.length, plateH = n * 0.5 + 0.44;
    const headY = mastY - 0.12 - plateH / 2; // hang the head just UNDER the mast arm, not floating off it
    // Project the head onto the arm beam so EVERY head (not just the far one) hangs
    // directly beneath the arm instead of floating off to the side of it.
    const t = Math.max(0, Math.min(1, ((h.x - poleX) * dxF + (h.z - poleZ) * dzF) / alen2));
    const ax = dxF * t, az = dzF * t;
    head.position.set(ax, headY, az); head.rotation.y = headYaw;
    if (poleMount) {
      // Pole-mounted supplemental: short horizontal mounting arms from the pole
      // to BOTH the top and bottom of the head HOUSING (the deep body spans
      // plateH-0.39 — arms pinned to the plate edge floated past it).
      const reach = Math.max(0.35, Math.hypot(h.x - poleX, h.z - poleZ));
      const bodyHalf = (plateH - 0.39) / 2;
      for (const yy of [headY + bodyHalf - 0.06, headY - bodyHalf + 0.06]) {
        const stub = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.1, reach), SIG_METAL);
        stub.position.set(ax / 2, yy, az / 2);
        stub.rotation.y = Math.atan2(ax, az);
        g.add(stub);
      }
    } else {
      // Hanger bracket linking the head's top to the arm directly above it.
      const hang = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.34, 0.12), SIG_METAL);
      hang.position.set(ax, headY + plateH / 2 + 0.1, az); g.add(hang);
    }
    const yp = new THREE.Mesh(new THREE.BoxGeometry(0.84, plateH, 0.04),
      [SIG_HOUSING, SIG_HOUSING, SIG_HOUSING, SIG_HOUSING, SIG_BACKPLATE_Y, SIG_HOUSING]);
    yp.position.set(0, 0, 0.12); head.add(yp);
    const bp = new THREE.Mesh(new THREE.BoxGeometry(0.72, plateH - 0.12, 0.04), SIG_HOUSING); bp.position.set(0, 0, 0.13); head.add(bp);
    head.add(new THREE.Mesh(new THREE.BoxGeometry(0.52, plateH - 0.39, 0.34), SIG_HOUSING));
    const lamps: Record<string, THREE.Mesh> = {};
    for (let i = 0; i < n; i++) {
      const a = h.aspects[i];
      const cy = ((n - 1) / 2 - i) * 0.5;
      const geo = a.shape === "ball" ? new THREE.CircleGeometry(0.15, 16) : arrowLensGeo(a.shape);
      // The bimodal "arrow" lamp is tinted live by the scene (green↔yellow), so it
      // starts as neutral gray glass; every other lamp uses its fixed-colour lens.
      const mat = a.key === "arrow"
        ? new THREE.MeshStandardMaterial({ color: 0x0b0b0d, emissive: 0x000000, emissiveIntensity: 0, roughness: 0.4 })
        : trafficLens(a.color);
      const m = new THREE.Mesh(geo, mat);
      m.position.set(0, cy, 0.18); head.add(m); lamps[a.key] = m;
      // The scene drives this lamp through its MATERIAL every frame, so it must
      // stay out of the static merge. Merging both destroys the mesh identity
      // and — via the merge's material dedupe — hands every same-coloured lamp
      // in the world one shared material, so the whole intersection shows
      // whichever state was written last.
      m.userData.noMerge = true;
      if (a.shape !== "ball") { // arrow glyph sits inside a round dark lens module
        const back = new THREE.Mesh(new THREE.CircleGeometry(0.15, 16), SIG_LENS_BACK);
        back.position.set(0, cy, 0.172); head.add(back);
      }
      // Corona quad INSIDE the visor, hugging the lens — the scene fades it in with
      // the lamp (m.userData.glow) so a lit bulb burns hot instead of reading as a
      // coloured decal. Sitting inside the hood gives it real depth: the visor
      // occludes it from the side exactly like a real signal's halo.
      const glow = new THREE.Mesh(SIG_GLOW_GEO, new THREE.MeshBasicMaterial({
        map: sigGlowTex(), color: a.color, transparent: true, opacity: 0,
        blending: THREE.AdditiveBlending, depthWrite: false, fog: false,
      }));
      glow.position.set(0, cy, 0.215); head.add(glow);
      glow.userData.noMerge = true; // faded with the lamp — same hazard
      m.userData.glow = glow.material;
      // Deep tapered tunnel visor, tilted a touch downward like a field install.
      const visor = new THREE.Mesh(SIG_VISOR_GEO, SIG_VISOR);
      visor.rotation.x = Math.PI / 2 + 0.09; visor.position.set(0, cy + 0.01, 0.33); head.add(visor);
    }
    headSigs.push({ group: h.group, lamps });
    g.add(head);
  }
  g.userData.trafficSignal = { heads: headSigs };
  return g;
}

export function buildIntersectionSignals(scene: THREE.Scene): void {
  // No signals on a pedestrian mall. stepTraffic early-returns on an empty
  // signalHeads list, so this costs nothing at runtime; the SERVER keeps
  // running its phase machine either way (it has no idea what style a client
  // is in, and two clients can differ), which is fine — nothing reads it here.
  if (isAnime()) return;
  const g = new THREE.Group();
  // Boulevard z=-78: EASTBOUND on the NORTH lanes (z=-71.25/-75.75), WESTBOUND on
  // the SOUTH lanes (z=-84.75 through + z=-80.25 LEFT-turn pocket). The cross street
  // approaches from the south with two inbound lanes: a LEFT-turn lane (x=-6.5 → onto
  // westbound) and a RIGHT-turn lane (x=-2.5 → onto eastbound), plus an outbound lane
  // (x=+4.5). Poles sit just outside the crosswalk bands; arms angle the heads over
  // their lanes facing the driver.
  // EASTBOUND (north lanes, faces west): a through head over z=-71.25 and a 4-section
  // protected/permissive LEFT doghouse over the z=-75.75 turn pocket — the eastbound
  // left heads SOUTH onto the side street.
  g.add(makeTrafficSignal(12.9, -68, [
    { x: 11, z: -71.25, group: "ebThru", aspects: ballHead() },
    { x: 11, z: -75.75, group: "ebLeft", aspects: leftDoghouse() },
  ], -Math.PI / 2));
  // WESTBOUND (south lanes, faces east): two through heads.
  g.add(makeTrafficSignal(-12.9, -88, [
    { x: -11, z: -80.25, group: "wbThru", aspects: ballHead() },
    { x: -11, z: -84.75, group: "wbThru", aspects: ballHead() },
  ], Math.PI / 2));
  // SIDE STREET northbound (faces south): RIGHT-turn lane x=-6 (→ westbound) + LEFT-
  // turn lane x=0 (→ eastbound), each a dedicated ARROW head over its lane.
  g.add(makeTrafficSignal(-12.9, -67, [
    { x: -6, z: -67, group: "ssRight", aspects: arrowHead("right") },
    { x: 0, z: -67, group: "ssLeft", aspects: arrowHead("left") },
  ], Math.PI));
  // FAR-SIDE SUPPLEMENTAL for EASTBOUND on the strip-club (SE) corner: rides the
  // same pole spot as the standalone ped signal at (12.9,-88) — the signal mast
  // is taller, so it reads as that pole upgraded. Mirrors the primary EB heads
  // (through ball + 4-section left doghouse), pole-mounted (no arm reach) and
  // yawed from due-west toward the EB lanes across the intersection (NW of it).
  // Supplementals are pole-mounted at corner-pole height (mast 7.2 → the
  // 4-aspect plate bottoms out ~4.6, clear of the ped head top ~4.2 but still
  // well under the 8.7 mast-arm primaries). Each head sits ~0.45 out from the
  // pole ALONG ITS FACING (against the pole, not inside it) on top+bottom
  // mounting arms.
  g.add(makeTrafficSignal(12.9, -88, [
    { x: 12.47, z: -87.86, group: "ebLeft", aspects: leftDoghouse() },
  ], -Math.PI / 2 + 0.32, 7.2, true));
  // ...and on the other side of the same pole, a WESTBOUND supplemental ball —
  // faces EAST toward oncoming wb drivers, tilted toward their (south) lanes.
  g.add(makeTrafficSignal(12.9, -88, [
    { x: 13.33, z: -87.88, group: "wbThru", aspects: ballHead() },
  ], Math.PI / 2 - 0.28, 7.2, true));
  scene.add(g);
}

// ── Pedestrian signals (WALK / DON'T WALK) + crosswalk paint + push buttons ──
export const XWALK_WHITE = new THREE.MeshStandardMaterial({ color: 0xe9e9e9, roughness: 0.7 });
markShared(XWALK_WHITE);
/** Pedestrian-signal display states the scene drives each head with. */

/** Pedestrian-signal display states the scene drives each head with. */
export type PedDisplay = "walk" | "flash" | "dont";

export interface PedSignalHandle {
  crossing: "blvd" | "cross"; x: number; z: number; walking: boolean;
  apply: (state: PedDisplay, count: number, flashOn: boolean) => void;
}

// 7-segment digit map [a,b,c,d,e,f,g].
export const SEG7: Record<number, number[]> = {
  0: [1, 1, 1, 1, 1, 1, 0], 1: [0, 1, 1, 0, 0, 0, 0], 2: [1, 1, 0, 1, 1, 0, 1], 3: [1, 1, 1, 1, 0, 0, 1],
  4: [0, 1, 1, 0, 0, 1, 1], 5: [1, 0, 1, 1, 0, 1, 1], 6: [1, 0, 1, 1, 1, 1, 1], 7: [1, 1, 1, 0, 0, 0, 0],
  8: [1, 1, 1, 1, 1, 1, 1], 9: [1, 1, 1, 1, 0, 1, 1],
};

export function drawSevenSeg(ctx: CanvasRenderingContext2D, cx: number, cy: number, w: number, h: number, t: number, segs: number[], color: string) {
  ctx.fillStyle = color;
  const m = cx + w, b = cy + h, mid = cy + h / 2, r = (x1: number, y1: number, x2: number, y2: number) => ctx.fillRect(x1, y1, x2 - x1, y2 - y1);
  if (segs[0]) r(cx + t, cy, m - t, cy + t);                 // a top
  if (segs[1]) r(m - t, cy + t, m, mid);                     // b upper-right
  if (segs[2]) r(m - t, mid, m, b - t);                      // c lower-right
  if (segs[3]) r(cx + t, b - t, m - t, b);                   // d bottom
  if (segs[4]) r(cx, mid, cx + t, b - t);                    // e lower-left
  if (segs[5]) r(cx, cy + t, cx + t, mid);                   // f upper-left
  if (segs[6]) r(cx + t, mid - t / 2, m - t, mid + t / 2);   // g middle
}
/** Right-aligned 2-digit amber countdown on a TRANSPARENT canvas, so it overlays the
 *  full-face hand/man texture beneath it (as CSM does — face texture spans the whole
 *  face, digits laid on top). */

/** Right-aligned 2-digit amber countdown on a TRANSPARENT canvas, so it overlays the
 *  full-face hand/man texture beneath it (as CSM does — face texture spans the whole
 *  face, digits laid on top). */
export function drawPedCountdown(ctx: CanvasRenderingContext2D, w: number, h: number, n: number) {
  ctx.clearRect(0, 0, w, h);
  const dw = w * 0.4, dh = h * 0.78, t = dw * 0.2, gap = w * 0.05, y = (h - dh) / 2, x2 = w - dw - 4, x1 = x2 - dw - gap;
  // Dim ghost "88" — always on (mimics unlit LED segments), so the display reads the
  // same in every state. Bright amber digits only during the clearance countdown.
  drawSevenSeg(ctx, x1, y, dw, dh, t, SEG7[8], "#121212");
  drawSevenSeg(ctx, x2, y, dw, dh, t, SEG7[8], "#121212");
  if (n >= 0) {
    const tens = Math.floor(n / 10) % 10;
    if (tens > 0) drawSevenSeg(ctx, x1, y, dw, dh, t, SEG7[tens], "#ff8a00");
    drawSevenSeg(ctx, x2, y, dw, dh, t, SEG7[n % 10], "#ff8a00");
  }
}

/** A pedestrian crosswalk signal head — a hooded housing showing the CSM orange
 *  raised HAND / white walking MAN LED symbols plus a 7-segment countdown, with the
 *  Polara APS button below. The scene drives it via `apply(state, count, flashOn)`. */

/** A pedestrian crosswalk signal head — a hooded housing showing the CSM orange
 *  raised HAND / white walking MAN LED symbols plus a 7-segment countdown, with the
 *  Polara APS button below. The scene drives it via `apply(state, count, flashOn)`. */
export function makePedSignal(px: number, pz: number, faceYaw: number, crossing: "blvd" | "cross", withPole = true, poleR?: number): THREE.Group {
  const g = new THREE.Group(); g.position.set(px, 0, pz);
  if (withPole) {
    const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.1, 0.12, 4.3, 8), SIG_METAL);
    pole.position.y = 2.15; pole.castShadow = true; g.add(pole);
  }
  // Head sub-group — local +z faces the pedestrian; mounted flush on the pole face
  // (offset by the pole surface radius so it doesn't float off a thin standalone pole).
  // poleR overrides the mount radius when the head rides a thicker shared pole
  // (e.g. the strip-club corner's supplemental-signal mast).
  const r = poleR ?? (withPole ? 0.11 : 0.2), headY = 3.9, D = 0.3, W = 0.92, H = 0.66;
  const head = new THREE.Group();
  head.position.set(Math.sin(faceYaw) * r, headY, Math.cos(faceYaw) * r); head.rotation.y = faceYaw; g.add(head);
  const box = new THREE.Mesh(new THREE.BoxGeometry(W, H, D), SIG_HOUSING); box.position.z = D / 2; box.castShadow = true; head.add(box);
  // Hood visor: top + two side panels (open bottom), protruding forward.
  { const top = new THREE.Mesh(new THREE.BoxGeometry(W, 0.06, 0.24), SIG_HOUSING); top.position.set(0, H / 2 - 0.03, D + 0.1); head.add(top); }
  for (const sx of [-W / 2 + 0.03, W / 2 - 0.03]) { const s = new THREE.Mesh(new THREE.BoxGeometry(0.06, H, 0.24), SIG_HOUSING); s.position.set(sx, 0, D + 0.1); head.add(s); }
  // Dark display panel + the lit elements just in front of it.
  const faceZ = D + 0.004;
  const panel = new THREE.Mesh(new THREE.PlaneGeometry(W - 0.08, H - 0.08), new THREE.MeshStandardMaterial({ color: 0x070707, roughness: 0.5 }));
  panel.position.z = faceZ; head.add(panel);
  // Hand/man LED textures STRETCH across the whole face (CSM-style); the countdown is
  // laid on top. Both span the full panel; only one is visible at a time.
  const led = (file: string) => { const t = csmTex(file); return new THREE.MeshStandardMaterial({ map: t, emissive: 0xffffff, emissiveMap: t, emissiveIntensity: 1.35, roughness: 0.5 }); };
  const fw = W - 0.08, fh = H - 0.08;
  // WALK man and DON'T-WALK hand are swapped by toggling .visible, and they sit
  // at the SAME z. Both must stay out of the static merge: merged, they render
  // permanently AND coplanar, so the hand simply wins the depth test and the
  // signal shows a frozen hand forever. (The countdown escaped this only because
  // its material is transparent, which the merge already skips.)
  const manMesh = new THREE.Mesh(new THREE.PlaneGeometry(fw, fh), led("crosswalk_man_lit.png")); manMesh.position.set(0, 0, faceZ + 0.003); manMesh.visible = false; manMesh.userData.noMerge = true; head.add(manMesh);
  const handMesh = new THREE.Mesh(new THREE.PlaneGeometry(fw, fh), led("crosswalk_hand_lit.png")); handMesh.position.set(0, 0, faceZ + 0.003); handMesh.userData.noMerge = true; head.add(handMesh);
  // Countdown overlay (right portion) on a TRANSPARENT canvas so the face texture shows
  // through; the dim ghost "88" is always on (over the face), bright digits during the
  // clearance. Drawn just in front of the symbols.
  const cdC = document.createElement("canvas"); cdC.width = 100; cdC.height = 120;
  const cdCtx = cdC.getContext("2d")!;
  const cdTex = new THREE.CanvasTexture(cdC); cdTex.colorSpace = THREE.SRGBColorSpace;
  drawPedCountdown(cdCtx, cdC.width, cdC.height, -1); // ghost only to start
  const cdMesh = new THREE.Mesh(new THREE.PlaneGeometry(0.3, 0.46), new THREE.MeshStandardMaterial({ map: cdTex, emissive: 0xffffff, emissiveMap: cdTex, emissiveIntensity: 1.35, roughness: 0.5, transparent: true }));
  cdMesh.position.set(0.23, 0, faceZ + 0.006); head.add(cdMesh);
  // Polara APS unit + blank (no-arrow) button below the head, on the pole face.
  const apsY = 1.65, apsW = 0.42, apsH = 0.9, fx = Math.sin(faceYaw), fz = Math.cos(faceYaw);
  const unit = new THREE.Mesh(new THREE.PlaneGeometry(apsW, apsH), csmFaceMat("aps_polara_yellow.png"));
  unit.position.set(fx * (r + 0.02), apsY, fz * (r + 0.02)); unit.rotation.y = faceYaw; g.add(unit);
  const noArrow = new THREE.Mesh(new THREE.PlaneGeometry(apsW * 0.42, apsH * 0.15), csmFaceMat("aps_button_none_dark.png"));
  noArrow.position.set(fx * (r + 0.03), apsY - apsH * 0.25, fz * (r + 0.03)); noArrow.rotation.y = faceYaw; g.add(noArrow);
  let lastN = -99;
  const ped: PedSignalHandle = {
    crossing, x: px, z: pz, walking: false,
    apply: (state, count, flashOn) => {
      manMesh.visible = state === "walk";
      handMesh.visible = state === "dont" || (state === "flash" && flashOn);
      // Countdown digits during the clearance; ghost-only (-1) the rest of the time.
      const n = state === "flash" && count >= 0 ? count : -1;
      if (n !== lastN) { drawPedCountdown(cdCtx, cdC.width, cdC.height, n); cdTex.needsUpdate = true; lastN = n; }
      ped.walking = state === "walk";
    },
  };
  g.userData.pedSignal = ped;
  return g;
}
/** A regulatory/warning road sign (CSM MUTCD texture) on a galvanized post, facing
 *  rotY. Double-sided so it reads from both the sidewalk and the road. */

/** A regulatory/warning road sign (CSM MUTCD texture) on a galvanized post, facing
 *  rotY. Double-sided so it reads from both the sidewalk and the road. */
export const SIGN_BACK_MAT = new THREE.MeshStandardMaterial({ color: 0xc9cdd2, roughness: 0.4, metalness: 0.85 }); // silver blade back
markShared(SIGN_BACK_MAT);

export function makeRoadSign(scene: THREE.Scene, addCollider: AddCollider, x: number, z: number, rotY: number, file: string, w: number, h: number): void {
  const g = new THREE.Group(); g.position.set(x, 0, z); g.rotation.y = rotY;
  const postH = 2.9;
  const post = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.05, postH, 8), SIG_METAL);
  post.position.y = postH / 2; g.add(post);
  // Thin blade: the sign graphic on the FRONT face (+z), silver metal on the back +
  // edges (so the back doesn't show a mirrored sign). Box face order [+x,-x,+y,-y,+z,-z].
  const signMat = new THREE.MeshStandardMaterial({ map: csmTex(file), roughness: 0.5 });
  const blade = new THREE.Mesh(new THREE.BoxGeometry(w, h, 0.04),
    [SIGN_BACK_MAT, SIGN_BACK_MAT, SIGN_BACK_MAT, SIGN_BACK_MAT, signMat, SIGN_BACK_MAT]);
  blade.position.set(0, 2.4, 0.04); g.add(blade);
  scene.add(g);
  addCollider(x - 0.2, x + 0.2, z - 0.2, z + 0.2);
}
/** MUTCD road signs along the boulevard frontage. The FRONT (+z local) faces rotY;
 *  driver signs face oncoming traffic (perpendicular to the road), pedestrian signs
 *  face the curb. [x, z, rotY, texture, w, h]. */

/** MUTCD road signs along the boulevard frontage. The FRONT (+z local) faces rotY;
 *  driver signs face oncoming traffic (perpendicular to the road), pedestrian signs
 *  face the curb. [x, z, rotY, texture, w, h]. */
export function buildRoadSigns(scene: THREE.Scene, addCollider: AddCollider): void {
  // NO PARKING / CROSS ONLY AT CROSSWALKS / speed limits — every one of these
  // regulates a road. Skipping them also removes their post colliders, which is
  // the collider divergence documented in decor/mall.ts.
  if (isAnime()) return;
  const W = Math.PI / 2;  // face +x (east) → toward the near (westbound) lane's drivers
  const E = -Math.PI / 2; // face -x (west) → toward the far (eastbound) lane's drivers
  const P = Math.PI;      // face -z → toward pedestrians at the south curb
  const N = 0;            // face +z → toward pedestrians at the north curb
  const signs: [number, number, number, string, number, number][] = [
    // ── South sidewalk (westbound drivers + south-curb peds) ──
    // Arrow chirality: these face −z, so the reader (looking +z) has world +x
    // on their LEFT — the x=-11 crossing is left of the x=-15 sign, etc.
    [-15, -90, P, "use_crosswalk_left_arrow.png", 0.95, 0.7],    // pedestrian: toward the x=-11 crosswalk
    [15, -90, P, "use_crosswalk_right_arrow.png", 0.95, 0.7],    // pedestrian: toward the x=11 crosswalk
    [-50, -90, P, "cross_only_at_crosswalks.png", 0.74, 0.74],   // pedestrian
    [-38, -90, W, "no_parking.png", 0.72, 0.72],
    [44, -90, W, "no_parking.png", 0.72, 0.72],
    [80, -90, W, "no_parking.png", 0.72, 0.72],
    [-66, -90, W, "speed_limit_25.png", 0.66, 0.86],
    [56, -90, W, "speed_limit_25.png", 0.66, 0.86],
    // ── North sidewalk (eastbound drivers + north-curb peds) — mirrors the south
    //    side, which previously had all the signage while this side had none ──
    [-15, -66, N, "use_crosswalk_right_arrow.png", 0.95, 0.7],   // pedestrian: toward the x=-11 crosswalk (reader faces −z: +x on their RIGHT)
    [15, -66, N, "use_crosswalk_left_arrow.png", 0.95, 0.7],     // pedestrian: toward the x=11 crosswalk
    [50, -66, N, "cross_only_at_crosswalks.png", 0.74, 0.74],    // pedestrian
    [-30, -66, E, "no_parking.png", 0.72, 0.72],
    [60, -66, E, "no_parking.png", 0.72, 0.72],
    [96, -66, E, "no_parking.png", 0.72, 0.72],
    [-70, -66, E, "speed_limit_25.png", 0.66, 0.86],
    [30, -66, E, "speed_limit_25.png", 0.66, 0.86],
  ];
  for (const [x, z, r, f, w, h] of signs) makeRoadSign(scene, addCollider, x, z, r, f, w, h);
}

export function buildCrosswalks(scene: THREE.Scene): void {
  // Zebras and WALK/DON'T-WALK heads mark where it's safe to cross traffic.
  // With no traffic they mark nothing — the mall's bridges carry the same
  // desire lines (BRIDGE_XS includes the old x = +/-11 crossings).
  if (isAnime()) return;
  const g = new THREE.Group();
  // Continental zebra bars (parallel to traffic). Crossing the boulevard at x=±11
  // (bars long in x, stacked in z); crossing the cross street at z=-89 (bars long
  // in z, stacked in x).
  const barBlvd = (cx: number) => { for (let z = -85; z <= -71; z += 2.0) { const b = new THREE.Mesh(new THREE.PlaneGeometry(3.4, 0.55), XWALK_WHITE); b.rotation.x = -Math.PI / 2; b.position.set(cx, 0.05, z); g.add(b); } };
  const barCross = (cz: number) => { for (let x = -8; x <= 8; x += 2.0) { const b = new THREE.Mesh(new THREE.PlaneGeometry(0.55, 3.4), XWALK_WHITE); b.rotation.x = -Math.PI / 2; b.position.set(x, 0.05, cz); g.add(b); } };
  barBlvd(-11); barBlvd(11); barCross(-89);
  // Ped signals at the crosswalk ends, facing the waiting pedestrians (WALK when the
  // PARALLEL road has green). Crossing the boulevard → "blvd"; the cross street → "cross".
  // Boulevard ped signals MOUNTED on the mast-arm poles (withPole=false → no separate
  // pole), so the corners aren't cluttered with two poles. The x=11 south corner has no
  // mast, so it keeps its own pole.
  g.add(makePedSignal(12.9, -68, Math.PI, "blvd", false));    // x=11 crosswalk N — on the eastbound mast
  g.add(makePedSignal(-12.9, -67, Math.PI, "blvd", false));   // x=-11 crosswalk N — on the cross mast
  g.add(makePedSignal(-12.9, -88, 0, "blvd", false));         // x=-11 crosswalk S — on the westbound mast
  g.add(makePedSignal(12.9, -88, 0, "blvd", true, 0.22));     // x=11 crosswalk S — shares the (thicker) supplemental-signal mast
  g.add(makePedSignal(-10.5, -90.5, Math.PI / 2, "cross")); g.add(makePedSignal(10.5, -90.5, -Math.PI / 2, "cross"));
  scene.add(g);
}

// ── Filler city facades ──────────────────────────────────────────────────────
// Storefront rows that fill the bare street frontage: a WALKABLE parade on the
// north side east of the plaza (players stroll right past it → doors/awnings/
// signs + a collider), and pure-backdrop rows beyond the world clamp at both
// ends of the boulevard. FPS-aware by construction: every wall shares one of a
// few module materials and every window grid shares a cached cityTowerMat, so
// the whole set collapses to a handful of draws in mergeSceneStatics; no
// lights, no shadow casters.
export const FILLER_WALLS = [
  new THREE.MeshStandardMaterial({ color: 0x6e5a40, roughness: 0.9 }),  // desert stucco
  new THREE.MeshStandardMaterial({ color: 0x33383f, roughness: 0.85 }), // slate
  new THREE.MeshStandardMaterial({ color: 0x452a20, roughness: 0.95 }), // brick
];

export const FILLER_DOOR = new THREE.MeshStandardMaterial({ color: 0x0b0d12, roughness: 0.6 });

export const FILLER_AWNING = [
  new THREE.MeshStandardMaterial({ color: 0x7a1f2b, roughness: 0.8 }),
  new THREE.MeshStandardMaterial({ color: 0x1f4a6a, roughness: 0.8 }),
];
markShared(...FILLER_WALLS, FILLER_DOOR, ...FILLER_AWNING);

export function buildFillerFacades(scene: THREE.Scene, addCollider: AddCollider): void {
  const g = new THREE.Group();
  const lotMat = new THREE.MeshStandardMaterial({ color: 0x1a1a20, roughness: 0.95 });
  const lot = (cx: number, cz: number, w: number, d: number) => {
    const p = new THREE.Mesh(new THREE.PlaneGeometry(w, d), lotMat);
    p.rotation.x = -Math.PI / 2; p.position.set(cx, 0.011, cz); p.receiveShadow = true; g.add(p);
  };
  // ── Walkable NE parade: contiguous storefronts fronting the north sidewalk at
  //    z=-60, from beside the plaza's east wall to the world clamp (x 45..112),
  //    over their own pavement lot. Solid block (no interiors) → one collider. ──
  lot(79, -51, 70, 26);
  const NE: [number, number, number, number, string, string][] = [
    [45, 58, 8, 0, "🏨 DESERT ROSE MOTEL", "#ffb46a"],
    [58, 71, 7, 1, "🥩 GOLDEN STEAKHOUSE", "#ffd23b"],
    [71, 84, 6.5, 2, "💍 LUCKY PAWN", "#2bd0ff"],
    [84, 97, 9.5, 3, "🍸 VELVET LOUNGE", "#ff4fd0"],
    [97, 112, 7, 0, "🛒 STRIP MART", "#2bff7a"],
  ];
  NE.forEach(([x0, x1, h, tile, name, col], i) => {
    const w = x1 - x0, cx = (x0 + x1) / 2;
    const body = new THREE.Mesh(new THREE.BoxGeometry(w, h, 18), FILLER_WALLS[i % FILLER_WALLS.length]);
    body.position.set(cx, h / 2, -51); g.add(body);
    const win = new THREE.Mesh(new THREE.PlaneGeometry(w - 2, h - 3),
      cityTowerMat(tile, Math.max(2, Math.round(w / 3)), Math.max(2, Math.round(h / 2.6))));
    win.rotation.y = Math.PI; win.position.set(cx, h / 2 + 1, -60.06); g.add(win); // lit windows on the street face
    const door = new THREE.Mesh(new THREE.BoxGeometry(2.2, 2.8, 0.16), FILLER_DOOR);
    door.position.set(cx, 1.4, -60.1); g.add(door);
    const awn = new THREE.Mesh(new THREE.BoxGeometry(3.4, 0.16, 1.1), FILLER_AWNING[i % FILLER_AWNING.length]);
    awn.position.set(cx, 3.1, -60.6); g.add(awn);
    const sign = makeStaticSign(name, col, true, true, 0.55); sign.position.set(cx, h - 0.8, -60.35); g.add(sign);
  });
  addCollider(45, 112, -60, -42);
  // ── Backdrop rows beyond the walkable clamp (no colliders; whole-box window
  //    mats + neon roof crowns shared with the skyline). West of the theater,
  //    and east past both ends of the built frontage. ──
  const CROWNS = [0xff2bd0, 0x2bd0ff, 0xffd23b, 0x2bff7a];
  lot(-108, -50, 60, 24);   // NW lot (west of the theater's back-lot fence)
  lot(147, -50, 66, 24);    // NE lot beyond the clamp
  lot(188, -109, 56, 24);   // SE lot beyond the clamp (east of the expanded Apex)
  const rows: [number, number, number, number, number][] = [
    [-136, -114, 16, 1, -60], [-112, -96, 10, 2, -60], [-94, -80, 13, 3, -60],                    // NW
    [116, 134, 9, 2, -60], [136, 152, 12, 0, -60], [154, 166, 8, 3, -60], [168, 178, 14, 1, -60], // NE beyond the clamp
    [158, 174, 10, 3, -99], [176, 192, 7, 1, -99], [194, 210, 12, 0, -99],                        // SE beyond the expanded Apex (x<=156)
  ];
  rows.forEach(([x0, x1, h, tile, fz], i) => {
    const w = x1 - x0, cx = (x0 + x1) / 2, cz = fz + (fz === -60 ? 10 : -10); // extend away from the road
    const b = new THREE.Mesh(new THREE.BoxGeometry(w, h, 20),
      cityTowerMat(tile, Math.max(3, Math.round(w / 3)), Math.max(3, Math.round(h / 3))));
    b.position.set(cx, h / 2, cz); g.add(b);
    const crown = new THREE.Mesh(new THREE.BoxGeometry(w + 0.4, 0.9, 20.4), neonMat(CROWNS[i % CROWNS.length]));
    crown.position.set(cx, h, cz); g.add(crown);
  });
  scene.add(g);
}

// ════════════════════════════════════════════════════════════════════════════
// VEGAS BLVD STRIP — walkable themed buildings lining the south side of the road
// (all front onto the south sidewalk at z=-99, facing north toward the boulevard).
// ════════════════════════════════════════════════════════════════════════════
export const STRIP_CONCRETE = new THREE.MeshStandardMaterial({ color: 0x26262c, roughness: 0.92 });

export const STRIP_ROOF = new THREE.MeshStandardMaterial({ color: 0x14141a, roughness: 0.9 });

export const STRIP_FIX_MAT = new THREE.MeshStandardMaterial({ color: 0x2b2620, roughness: 0.5, metalness: 0.6 }); // dark bronze fixture
markShared(STRIP_CONCRETE, STRIP_ROOF, STRIP_FIX_MAT);

export function stripLight(g: THREE.Group, x: number, y: number, z: number, color: number, intensity: number, range: number, ceilY?: number): void {
  const l = new THREE.PointLight(color, intensity, range, 2);
  l.position.set(x, y, z); l.userData.roomLight = true; g.add(l); // floor-0 (culled off other floors)
  // Visible ceiling fixture so the light reads as coming from a real lamp: a glowing
  // globe in a downward shade on a stem + canopy that MEET the ceiling. When ceilY is
  // given the stem extends so the canopy mounts flush to the ceiling (a pendant) rather
  // than floating in mid-air; otherwise it falls back to a short fixed stem.
  const fix = new THREE.Group(); fix.position.set(x, y, z);
  const top = ceilY != null ? ceilY - y : 0.8;        // canopy height above the globe
  const stemBot = 0.3, stemH = Math.max(0.12, top - stemBot);
  const globe = new THREE.Mesh(new THREE.SphereGeometry(0.28, 16, 12), emissive(color, 0.85));
  const shade = new THREE.Mesh(new THREE.CylinderGeometry(0.42, 0.24, 0.28, 18, 1, true), STRIP_FIX_MAT); shade.position.y = 0.16;
  const stem = new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.03, stemH, 6), STRIP_FIX_MAT); stem.position.y = stemBot + stemH / 2;
  const canopy = new THREE.Mesh(new THREE.CylinderGeometry(0.14, 0.14, 0.06, 12), STRIP_FIX_MAT); canopy.position.y = top;
  fix.add(globe, shade, stem, canopy); g.add(fix);
}

export function stripWallSeg(g: THREE.Group, addCollider: AddCollider, ax: number, az: number, bx: number, bz: number, h: number, mat: THREE.Material): void {
  const T = 0.45;
  const w = Math.max(T, Math.abs(bx - ax)), d = Math.max(T, Math.abs(bz - az));
  const mx = (ax + bx) / 2, mz = (az + bz) / 2;
  const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat);
  m.position.set(mx, h / 2, mz); m.castShadow = true; m.receiveShadow = true; g.add(m);
  addCollider(mx - w / 2, mx + w / 2, mz - d / 2, mz + d / 2);
}
/** Floor + 4 walls + flat roof. The doorway (doorC±doorW/2) sits in the z1 (north)
 *  wall for the boulevard's south-side buildings, or in the z0 (south) wall when
 *  `front` is -1 (a north-side building fronting the boulevard from above). */

/** Floor + 4 walls + flat roof. The doorway (doorC±doorW/2) sits in the z1 (north)
 *  wall for the boulevard's south-side buildings, or in the z0 (south) wall when
 *  `front` is -1 (a north-side building fronting the boulevard from above). */
/** Anime-mode interior finish for a street venue.
 *
 *  `floor` picks the surface laid over the shell's bare concrete slab; "none"
 *  leaves the concrete alone, which is right for the kart barn (a working
 *  facility floor, not a room). `ceiling` hangs plank boards under the roof
 *  slab — skip it for anything with a truss roof. `rail` runs a nageshi (the
 *  horizontal timber band at lintel height) around the three non-door walls;
 *  it's the single cheapest thing that makes a plain box read as a Japanese
 *  room, because it gives the wall a horizontal datum the eye reads as joinery.
 *  The FRONT wall is skipped deliberately: the doorway opening crosses it. */
export type AnimeInterior = {
  floor?: "boards" | "engawa" | "stone" | "tatami" | "none";
  ceiling?: boolean;
  rail?: boolean;
};

/** Nageshi rail / interior trim timber. Shared, so every venue's rails merge. */
export const NAGESHI_MAT = new THREE.MeshStandardMaterial({ color: 0x3a2a1e, roughness: 0.82 });
markShared(NAGESHI_MAT);

export function stripShell(g: THREE.Group, addCollider: AddCollider, x0: number, x1: number, z0: number, z1: number, h: number, wallMat: THREE.Material, doorC: number, doorW: number, front: 1 | -1 = 1, interior: AnimeInterior = {}): void {
  const floor = new THREE.Mesh(new THREE.BoxGeometry(x1 - x0, 0.08, z1 - z0), STRIP_CONCRETE);
  floor.position.set((x0 + x1) / 2, 0.0, (z0 + z1) / 2); floor.receiveShadow = true; g.add(floor); // top ~0.04, just proud of the pavement
  const fz = front === 1 ? z1 : z0, bz = front === 1 ? z0 : z1;              // front (door) / back walls
  stripWallSeg(g, addCollider, x0, bz, x1, bz, h, wallMat);                  // back
  stripWallSeg(g, addCollider, x0, z0, x0, z1, h, wallMat);                  // west
  stripWallSeg(g, addCollider, x1, z0, x1, z1, h, wallMat);                  // east
  stripWallSeg(g, addCollider, x0, fz, doorC - doorW / 2, fz, h, wallMat);   // front-left of door
  stripWallSeg(g, addCollider, doorC + doorW / 2, fz, x1, fz, h, wallMat);   // front-right of door
  const openH = stripDoorOpenH(h);                                          // tall doorway (matches the casino), capped by the building
  const hdr = new THREE.Mesh(new THREE.BoxGeometry(doorW, h - openH, 0.45), wallMat);
  hdr.position.set(doorC, openH + (h - openH) / 2, fz); g.add(hdr);         // header over the doorway
  const roof = new THREE.Mesh(new THREE.BoxGeometry(x1 - x0 + 0.5, 0.4, z1 - z0 + 0.5), STRIP_ROOF);
  roof.position.set((x0 + x1) / 2, h, (z0 + z1) / 2); roof.castShadow = true; g.add(roof);

  // ── Anime mode: turn every venue's flat box front into a shopfront ──
  // Done here rather than in each venue block because stripShell is the one
  // choke point EVERY street venue goes through — the dive bar, the club, the
  // Nugget, the kart barn and the Starlite all get the treatment together, and a
  // venue added later gets it for free. A roofline eave, a lower eave over the
  // entrance, a noren across the doorway and a pair of chōchin flanking it: four
  // props, and the building stops reading as a Vegas box.
  if (isAnime()) {
    const cx = (x0 + x1) / 2, fw = x1 - x0 + 0.5;
    const ry = front === 1 ? 0 : Math.PI;   // which way the front faces
    const outer = fz + 0.25 * front;        // outer face of the 0.45-thick front wall
    // A pitched tiled roof over the whole footprint. This is the change that
    // actually re-reads the building as Japanese — the eaves and the shopfront
    // are detail on top of it, but a flat parapet stays a Vegas box no matter
    // how it's dressed. Sits ON the 0.4-thick roof slab (top at h+0.2).
    g.add(makeHipRoof(cx, (z0 + z1) / 2, x1 - x0 + 0.5, z1 - z0 + 0.5, h + 0.2));
    // Roofline eave over the front, overhanging the blade sign (frontSign hangs
    // at h-1.1) — which is exactly where a shopfront sign lives.
    g.add(makeKawaraEaves(cx, h + 0.25, outer, fw, ry, Math.min(2.4, 1.2 + fw * 0.02)));
    // Timber frame, lattice, transom and kanban around the entrance.
    g.add(makeShopfront(x0, x1, outer, front, h, openH, doorC, doorW));
    // Door hood, sitting on the shopfront's head beam. Deliberately modest: it
    // used to be a deep porch mounted a full unit above the door head, which put
    // it straight through the venue's blade sign on every short building. A hood
    // that hugs the lintel clears the sign AND lets the chōchin hang beside it.
    g.add(makeKawaraEaves(doorC, openH + 0.35, outer, doorW + 1.0, ry, 0.95));
    // Noren hangs OUTSIDE the glass — the sliding doors still need their plane.
    g.add(makeNoren(doorC, openH - 0.08, outer + 0.4 * front, doorW - 0.4, 1.05, ry, 4));
    // Lanterns hang clear of the hood's width (doorW/2 + 0.5), out over the
    // lattice bays either side of the entrance.
    for (const s of [-1, 1] as const) {
      g.add(makeChochin(doorC + s * (doorW / 2 + 1.1), openH + 0.55, outer + 0.5 * front, 1.35, true));
    }

    // ── Interior finish ──────────────────────────────────────────────────────
    // Until now the anime pass stopped at the front wall: every venue kept a bare
    // dark concrete slab and the underside of a black roof box, so you walked
    // through a shopfront into a Vegas warehouse. These three surfaces are what
    // the room is actually made of, and they cost one plane, one plane and four
    // sticks — all shared-material, so they merge into the existing draws.
    const iw = x1 - x0 - 0.9, id = z1 - z0 - 0.9;   // inside the 0.45-thick walls
    const cz = (z0 + z1) / 2;
    const kind = interior.floor ?? "boards";
    if (kind !== "none") {
      const [mat, tile] =
        kind === "engawa" ? [engawaMaterial(), ENGAWA_TILE] as const :
        kind === "stone" ? [stoneMaterial(), STONE_TILE] as const :
        kind === "tatami" ? [tatamiMaterial(), TATAMI_TILE] as const :
        [darkBoardMaterial(), ENGAWA_TILE] as const;
      const f = surfacePlane(iw, id, tile, mat);
      f.position.set(cx, 0.05, cz);  // over the 0.08 slab, whose top is at 0.04
      g.add(f);
    }
    if (interior.ceiling ?? true) {
      // The roof slab is 0.4 thick centred on h, so its underside is h-0.2.
      const c = surfacePlane(iw, id, CEIL_PLANK_TILE, ceilingPlankMaterial(), -1);
      c.position.set(cx, h - 0.22, cz);
      g.add(c);
    }
    if (interior.rail ?? true) {
      const RY = 2.15, RH = 0.13, RD = 0.07;        // lintel height, a slim band
      const ix0 = x0 + 0.225, ix1 = x1 - 0.225, iz0 = z0 + 0.225, iz1 = z1 - 0.225;
      const backZ = front === 1 ? iz0 : iz1;
      const bk = new THREE.Mesh(new THREE.BoxGeometry(ix1 - ix0, RH, RD), NAGESHI_MAT);
      bk.position.set(cx, RY, backZ + 0.045 * front); g.add(bk);
      for (const [sx, s] of [[ix0, 1], [ix1, -1]] as const) {
        const side = new THREE.Mesh(new THREE.BoxGeometry(RD, RH, iz1 - iz0), NAGESHI_MAT);
        side.position.set(sx + 0.045 * s, RY, cz); g.add(side);
      }
    }
  }
}

export function frontSign(g: THREE.Group, text: string, color: string, x: number, h: number, zf: number, front: 1 | -1 = 1): void {
  const s = makeStaticSign(text, color, true, front === -1, 0.8); // horizontal, faces the boulevard (+z from the south side, -z from the north side)
  // Anime mode stacks a lot of new geometry onto this facade, and the venue's
  // name has to win over all of it. The vegas position (h-1.1, flat on the wall)
  // sits squarely behind the entrance eave on the shorter venues — a 6.5-tall
  // dive bar has only 1.6 units between its door head and its sign, and a porch
  // roof does not fit in 1.6 units. So the sign moves UP, into the band between
  // the entrance eave and the roofline eave, and stands proud of the wall so
  // nothing in front of it can clip its face.
  const anime = isAnime();
  s.position.set(x, h - (anime ? 0.55 : 1.1), zf + (anime ? 0.55 : 0.25) * front);
  g.add(s);
}
