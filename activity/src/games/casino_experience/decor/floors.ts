import * as THREE from "three";
import { makeStaticSign } from "../building";
import { floorBaseY } from "../layout";
import { GLOSS_TOP, WOOD, emissive } from "./materials";
import { makeLoungeTable } from "./pit";
import { makeCoffeeTable, makeCouch, makeFountain, makePlant, makeSlotCabinet, makeStool, makeWallArt } from "./props";
import { AddCollider } from "./types";
import { makeBackBar, makeWallTV } from "./wing";

// ── Floor-3 (penthouse) dressing: rooftop bar, dim lounges with couches, plants ──
export function buildTopFloor(scene: THREE.Scene, addCollider: AddCollider): void {
  const g = new THREE.Group();
  const y = floorBaseY(2);

  // Plants in the corners of every floor-3 room.
  const plantSpots: [number, number][] = [
    [31, -4], [42, -3], [42, 14],               // sky deck
    [-26, -20], [26, -20], [-26, 20], [26, 20], // penthouse corners
    [-26, 24],                                  // rooftop bar
    [30, -34], [42, -10],                       // cigar lounge
    [-42, 0], [-42, 34],                        // high-limit sky
    [-26, -34],                                 // VIP lounge
  ];
  for (const [x, z] of plantSpots) { const p = makePlant(x, z); p.position.y += y; g.add(p); }

  // Rooftop Bar counter against the north wall of skybar3.
  const cx = -8, cz = 34.6, len = 10;
  const front = new THREE.Mesh(new THREE.BoxGeometry(len, 1.1, 1.4), WOOD);
  front.position.set(cx, y + 0.55, cz);
  const top = new THREE.Mesh(new THREE.BoxGeometry(len + 0.4, 0.12, 1.7), GLOSS_TOP);
  top.position.set(cx, y + 1.16, cz);
  g.add(front, top);
  g.add(makeBackBar(cx, y, len, 36));
  g.add(makeWallTV(cx - 3, y + 5.0, 35.7, Math.PI), makeWallTV(cx + 3, y + 5.0, 35.7, Math.PI));
  for (let i = 0; i < 4; i++) { const s = makeStool(); s.position.set(cx - 4 + i * 2.6, y, 33.2); g.add(s); }
  g.add((() => { const s = makeStaticSign("🍸 PENTHOUSE BAR", "#ff4fa3", true, true, 0.9); s.position.set(cx, y + 6.2, 35.55); return s; })());
  addCollider(cx - len / 2 - 0.2, cx + len / 2 + 0.2, 33.8, 35.6, 2);

  // Rooftop bar lounge cluster (open seating in the room).
  g.add(makeCoffeeTable(8, 28, y));
  g.add(makeCouch(8, 26.6, 0, y), makeCouch(8, 29.4, Math.PI, y));
  addCollider(6.5, 9.5, 25.8, 30.2, 2);

  // ── Cigar Lounge (dim): leather couch clusters + coffee tables + warm fill ──
  const leather = new THREE.MeshStandardMaterial({ color: 0x4a2c22, roughness: 0.85 });
  for (const [tx, tz] of [[36, -14], [36, -26]] as const) {
    g.add(makeCoffeeTable(tx, tz, y));
    g.add(makeCouch(tx - 1.7, tz, Math.PI / 2, y, leather), makeCouch(tx + 1.7, tz, -Math.PI / 2, y, leather));
    addCollider(tx - 2.4, tx + 2.4, tz - 1.0, tz + 1.0, 2);
  }
  g.add(makeWallArt(43.6, y + 3.4, -12, -Math.PI / 2, 28)); // z=-12 clears the club door z[-23,-18]
  const cigarFill = new THREE.PointLight(0xffb060, 0.5, 16, 2.0);
  cigarFill.position.set(36, y + 3.6, -20);
  g.add(cigarFill);

  // ── VIP Lounge (dim): plush couches around a low table + accent light ──
  for (const [tx, tz] of [[-12, -29], [12, -29]] as const) {
    g.add(makeCoffeeTable(tx, tz, y));
    g.add(makeCouch(tx, tz - 1.3, 0, y), makeCouch(tx, tz + 1.3, Math.PI, y));
    addCollider(tx - 1.2, tx + 1.2, tz - 1.7, tz + 1.7, 2);
  }
  g.add(makeWallArt(0, y + 3.4, -35.6, 0, 280));
  const vipFill = new THREE.PointLight(0xb060ff, 0.5, 18, 2.0);
  vipFill.position.set(0, y + 3.6, -29);
  g.add(vipFill);

  // Wall art on the Sky Deck + penthouse perimeter.
  g.add(makeWallArt(43.6, y + 3.4, 20, -Math.PI / 2, 200));
  g.add(makeWallArt(-43.6, y + 3.4, 12, Math.PI / 2, 48));

  scene.add(g);
}

// Tileable lit-window facade tiles for the skyline (a few variants for variety).
export const CITY_TILES = 4;

export const _cityTileTex: (THREE.CanvasTexture | null)[] = [null, null, null, null];

export function cityTile(v: number): THREE.CanvasTexture {
  if (_cityTileTex[v]) return _cityTileTex[v]!;
  const c = document.createElement("canvas");
  c.width = c.height = 64;
  const g = c.getContext("2d")!;
  g.fillStyle = "#090b14"; g.fillRect(0, 0, 64, 64);
  const lit = ["#ffe6a0", "#fff4d0", "#bcd8ff", "#ffd0b0"];
  for (let yy = 0; yy < 4; yy++) {
    for (let xx = 0; xx < 4; xx++) {
      const on = ((xx * 7 + yy * 13 + v * 5 + 1) % 5) > 1; // ~60% windows lit
      g.fillStyle = on ? lit[(xx + yy + v) % lit.length] : "#11131e";
      g.fillRect(3 + xx * 16, 3 + yy * 16, 10, 11);
    }
  }
  const tex = new THREE.CanvasTexture(c);
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.userData.shared = true; // module-cached — never dispose across re-entries
  _cityTileTex[v] = tex;
  return tex;
}
/** Unlit, fog-independent window-facade material tiled to a building's size.
 *  CACHED per (tile, cols, rows): the 40 skyline towers used to mint a unique
 *  material + cloned texture each, which defeated the static merge (buckets are
 *  keyed by material uuid) and left ~80 standalone draws. Same-size towers now
 *  share a material object, so they collapse in mergeSceneStatics. Cached mats/
 *  textures are tagged shared so disposeGroup leaves them alive across re-entries. */

/** Unlit, fog-independent window-facade material tiled to a building's size.
 *  CACHED per (tile, cols, rows): the 40 skyline towers used to mint a unique
 *  material + cloned texture each, which defeated the static merge (buckets are
 *  keyed by material uuid) and left ~80 standalone draws. Same-size towers now
 *  share a material object, so they collapse in mergeSceneStatics. Cached mats/
 *  textures are tagged shared so disposeGroup leaves them alive across re-entries. */
export const _cityMatCache = new Map<string, THREE.MeshBasicMaterial>();

export function cityTowerMat(v: number, cols: number, rows: number): THREE.MeshBasicMaterial {
  const key = `${v}|${cols}|${rows}`;
  let m = _cityMatCache.get(key);
  if (!m) {
    const tex = cityTile(v).clone();
    tex.needsUpdate = true;
    tex.repeat.set(cols, rows);
    tex.userData.shared = true;
    m = new THREE.MeshBasicMaterial({ map: tex, fog: false });
    m.userData.shared = true;
    _cityMatCache.set(key, m);
  }
  return m;
}

// ── Floor-4 OPEN-AIR ROOFTOP: night sky, Vegas skyline, covered bar + garden ──
/** A stone fire-pit bowl with layered flame cones and a warm light. The flames +
 *  light are tagged on `userData.fire` so the scene flickers them each frame. */

// ── Fill the sparse upper floors: fountains, lounge seating, plants, accent light ──
export function buildFloorFill(scene: THREE.Scene, addCollider: AddCollider): void {
  const g = new THREE.Group();
  // [floor, accentColor] — a distinct ceiling-accent hue per floor.
  for (const [F, accent] of [[1, 0x4aa0ff], [2, 0xb060ff]] as const) {
    const y = floorBaseY(F);
    // Centerpiece fountain in the open mezzanine (well clear of the stair arrival).
    g.add(makeFountain(-16, 0, y));
    addCollider(-18.5, -13.5, -2.5, 2.5, F);
    // Lounge seating clusters in the mezzanine corners.
    for (const [tx, tz] of [[-22, 17], [22, 17], [-22, -16], [22, -16]] as const) {
      g.add(makeCoffeeTable(tx, tz, y));
      g.add(makeCouch(tx - 1.3, tz, Math.PI / 2, y), makeCouch(tx + 1.3, tz, -Math.PI / 2, y));
      addCollider(tx - 2.3, tx + 2.3, tz - 1.0, tz + 1.0, F);
    }
    // Extra plants in the dead space.
    for (const [px, pz] of [[34, 20], [34, -2], [-26, 0], [26, 0], [0, -18], [0, 18]] as const) {
      const p = makePlant(px, pz); p.position.y += y; g.add(p);
    }
    // Per-floor accent ceiling fixtures (a different glow colour each storey).
    // No centre fixture: (0,0) is the open double-height atrium void, so a disc
    // there has no ceiling to hang from and just floats in the shaft.
    const mat = emissive(accent, 0.5);
    for (const [fx, fz] of [[-16, 12], [16, 12], [-16, -12], [16, -12]] as const) {
      const disc = new THREE.Mesh(new THREE.CylinderGeometry(0.6, 0.6, 0.16, 18), mat);
      disc.position.set(fx, y + 8.2, fz);
      g.add(disc);
    }
  }
  scene.add(g);
}

// ── Extra wall decor across the lower floors (framed art) + lounge couches ──
export function buildWallDecor(scene: THREE.Scene, addCollider: AddCollider): void {
  const g = new THREE.Group();
  // Framed art on solid full-height walls, [x, y, z, rotY, hue, floor].
  const art: [number, number, number, number, number, number][] = [
    // Ground floor — hall west wall (flanking the leaderboard), entrance, atrium.
    [-27.7, 3.3, 8, Math.PI / 2, 320, 0], [-27.7, 3.3, -20, Math.PI / 2, 200, 0], // (z=8 clears the salon door z[2,5])
    [43.6, 3.3, 4, -Math.PI / 2, 48, 0],
    // Salon (dim) — adds warmth.
    [-43.6, 3.3, 4, Math.PI / 2, 36, 0],
    // Floor 2 — high-limit + mezzanine perimeter.
    [-43.6, floorBaseY(1) + 3.3, 8, Math.PI / 2, 280, 1],
    [43.6, floorBaseY(1) + 3.3, -10, -Math.PI / 2, 200, 1], // (z=-10 clears the club door z[-23,-18])
  ];
  for (const [x, yy, z, ry, hue] of art) g.add(makeWallArt(x, yy, z, ry, hue));

  // Lounge couches in the ground-floor High-Limit Salon (dim) corner.
  g.add(makeCouch(-41, 11, -Math.PI / 2, 0), makeCoffeeTable(-39.3, 11, 0));
  addCollider(-42.2, -40.2, 9.8, 12.2, 0);
  // Lounge couches in the floor-2 High-Limit Rooms (west2).
  const y1 = floorBaseY(1);
  g.add(makeCouch(-41, 30, -Math.PI / 2, y1), makeCoffeeTable(-39.3, 30, y1));
  addCollider(-42.2, -40.2, 28.8, 31.2, 1);

  scene.add(g);
}

// ── Floor-2 dressing: plants, lounge seating, and filler slots in dead space ──
export function buildUpperDecor(scene: THREE.Scene, addCollider: AddCollider): void {
  const g = new THREE.Group();
  const yF = floorBaseY(1);
  const lift = <T extends THREE.Object3D>(o: T): T => { o.position.y += yF; return o; };

  // Plants in the corners of every floor-2 room.
  const plantSpots: [number, number][] = [
    [31, -4], [42, -3], [42, 14],          // sky floor
    [-26, -20], [26, -20], [-26, 20], [26, 20], // game mezzanine corners
    [-26, 24],                             // sky lounge
    [-26, -34], [26, -34],                 // quiz lounge
    [30, -34], [42, -34],                  // arcade loft
    [-42, 0], [-42, -34], [-42, 34],       // high-limit rooms
  ];
  for (const [x, z] of plantSpots) g.add(lift(makePlant(x, z)));

  // Lounge seating clusters in the open Sky Floor. makeLoungeTable already
  // brings its own ring of chairs — don't add a second (near-coincident) set.
  for (const [tx, tz] of [[33, -2], [33, 12]] as const) {
    g.add(lift(makeLoungeTable(tx, tz)));
    addCollider(tx - 0.8, tx + 0.8, tz - 0.8, tz + 0.8, 1);
  }

  // Filler slot cabinets along the Sky Floor east wall (clear of the stairs/lift).
  for (const sz of [-3, 6, 12]) {
    g.add(lift(makeSlotCabinet(42.5, sz, -Math.PI / 2)));
    addCollider(41.8, 43.2, sz - 0.6, sz + 0.6, 1);
  }

  scene.add(g);
}
