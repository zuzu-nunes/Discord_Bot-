import * as THREE from "three";
import { buildAvatar } from "../avatars";
import { makeStaticSign } from "../building";
import { KART_DESK, buildKartTrack } from "../karting";
import { floorBaseY } from "../layout";
import { markShared } from "../sharedResources";
import { NUGGET_STATIONS } from "../stations";
import { ENGAWA_TILE, PLASTER_ASH, PLASTER_DARK, PLASTER_WARM, engawaMaterial, surfacePlane } from "../animeInteriors";
import { isAnime } from "../worldStyle";
import { NOREN_BAND, VERMILION, makeByobu, makeChochin, makeKakejiku, makeNoren, makeStoneLantern, makeTorii } from "./anime";
import { buildApexVenue } from "./apexVenue";
import { BathroomHandles, COUNTER_STONE, WATER_MAT, makeHandDryer, makePaperTowelDispenser, makeSoapPump, makeStall, makeTrashBin, tilePattern } from "./bathrooms";
import { cityTowerMat } from "./floors";
import { CERAMIC, CHROME, DARK_WOOD, GLOSS_TOP, GOLD, VELVET, emissive, neonMat } from "./materials";
import { makeChandelier } from "./pit";
import { makeChair, makeCoffeeTable, makeCouch, makePlant, makeSlotCabinet, makeStool, stripDoorOpenH } from "./props";
import { makeFireAlarmPull, makeStrobe } from "./safety";
import { setKartWorld } from "./signage";
import { FILLER_AWNING, STRIP_FIX_MAT, STRIP_ROOF, frontSign, stripLight, stripShell, stripWallSeg } from "./street";
import { AddCollider, AddPlatform } from "./types";

// ── Street-facing facade dressing for the REAL venues ────────────────────────
// The filler blocks glow with cityTowerMat window grids; without matching
// dressing the enterable buildings read as flat black boxes between them. All
// window panes / posters / tubes share module-cached materials (merge-friendly).
export const _shopWinMats: (THREE.MeshBasicMaterial | null)[] = [null, null];

export function shopWinMat(v: 0 | 1): THREE.MeshBasicMaterial { // 0 = warm interior glow, 1 = cool
  const hit = _shopWinMats[v]; if (hit) return hit;
  const cv = document.createElement("canvas"); cv.width = 64; cv.height = 48;
  const x = cv.getContext("2d")!;
  x.fillStyle = "#0c0e13"; x.fillRect(0, 0, 64, 48); // frame
  const grd = x.createLinearGradient(0, 4, 0, 44);
  if (v === 0) { grd.addColorStop(0, "#ffe2a6"); grd.addColorStop(1, "#a86a2c"); }
  else { grd.addColorStop(0, "#d8ecff"); grd.addColorStop(1, "#4c6e92"); }
  x.fillStyle = grd; x.fillRect(3, 3, 58, 42);
  x.fillStyle = "#0c0e13"; // mullions
  x.fillRect(20, 3, 3, 42); x.fillRect(41, 3, 3, 42); x.fillRect(3, 26, 58, 3);
  const tex = new THREE.CanvasTexture(cv); tex.colorSpace = THREE.SRGBColorSpace;
  tex.userData.shared = true; // module-cached — never dispose across re-entries
  const m = new THREE.MeshBasicMaterial({ map: tex }); m.userData.shared = true;
  _shopWinMats[v] = m; return m;
}

export function facadeWindow(g: THREE.Group, x: number, y: number, z: number, w: number, h: number, v: 0 | 1, ry = 0): void {
  const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), shopWinMat(v));
  m.position.set(x, y, z); m.rotation.y = ry; g.add(m);
}

export function neonTube(g: THREE.Group, x: number, y: number, z: number, w: number, h: number, d: number, color: number): void {
  const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), neonMat(color));
  m.position.set(x, y, z); g.add(m);
}

// Backlit one-sheet posters for the theater's display cases (3 cached variants —
// gradient art + a pale "star" figure + a credits block; reads right at distance).
export const _posterMats: (THREE.MeshBasicMaterial | null)[] = [null, null, null];

export function posterMat(v: number): THREE.MeshBasicMaterial {
  const i = v % 3; const hit = _posterMats[i]; if (hit) return hit;
  const cv = document.createElement("canvas"); cv.width = 40; cv.height = 56;
  const x = cv.getContext("2d")!;
  const hues = [["#301a4a", "#ff7a3b"], ["#0e2f4a", "#2bd0ff"], ["#4a0e1e", "#ffd23b"]][i];
  const grd = x.createLinearGradient(0, 0, 0, 56);
  grd.addColorStop(0, hues[1]); grd.addColorStop(1, hues[0]);
  x.fillStyle = grd; x.fillRect(0, 0, 40, 56);
  x.fillStyle = "rgba(255,255,255,0.85)"; // hero silhouette
  x.beginPath(); x.arc(20, 20, 6, 0, Math.PI * 2); x.fill();
  x.fillRect(12, 27, 16, 12);
  x.fillStyle = "rgba(10,10,16,0.9)"; x.fillRect(0, 42, 40, 14); // credits block
  x.fillStyle = "#f0e8d8"; x.fillRect(4, 46, 32, 3); x.fillRect(8, 51, 24, 2);
  const tex = new THREE.CanvasTexture(cv); tex.colorSpace = THREE.SRGBColorSpace;
  tex.userData.shared = true;
  const m = new THREE.MeshBasicMaterial({ map: tex }); m.userData.shared = true;
  _posterMats[i] = m; return m;
}

export function stripPatron(g: THREE.Group, look: Partial<Parameters<typeof buildAvatar>[0]>, x: number, z: number, ry: number): void {
  const a = buildAvatar(look, { shadows: false });
  a.position.set(x, 0, z); a.rotation.y = ry; g.add(a);
}

export function stripExitSign(g: THREE.Group, x: number, zf: number, h: number, front: 1 | -1 = 1): void {
  const s = makeStaticSign("EXIT", "#33ff66", true, front === 1, 0.42); // horizontal, faces INTO the room over the front door
  s.position.set(x, h - 0.7, zf - 0.35 * front); g.add(s);
}
/** A real (if small) restroom — a tiled room with enclosed stalls (toilets you can
 *  sit on), a vanity run of sinks + mirror, a hand dryer, and a sign, with its own
 *  walls + a centred north doorway. Registers its stalls/sinks into the shared
 *  BathroomHandles so they're USABLE exactly like the main casino's restrooms.
 *  Finished like the main casino's rooms (tiled wainscot + painted upper, a proper
 *  framed doorway with a header, a clean ceiling light, and code fire-safety:
 *  strobe + pull + an interior EXIT sign) so it reads as a real restroom rather
 *  than a bare grey box dropped in the corner.
 *  Footprint [x0,x1]x[z0,z1] (≈7-8 wide × 5-6 deep fits 2 stalls + 2 sinks). */

/** A real (if small) restroom — a tiled room with enclosed stalls (toilets you can
 *  sit on), a vanity run of sinks + mirror, a hand dryer, and a sign, with its own
 *  walls + a centred north doorway. Registers its stalls/sinks into the shared
 *  BathroomHandles so they're USABLE exactly like the main casino's restrooms.
 *  Finished like the main casino's rooms (tiled wainscot + painted upper, a proper
 *  framed doorway with a header, a clean ceiling light, and code fire-safety:
 *  strobe + pull + an interior EXIT sign) so it reads as a real restroom rather
 *  than a bare grey box dropped in the corner.
 *  Footprint [x0,x1]x[z0,z1] (≈7-8 wide × 5-6 deep fits 2 stalls + 2 sinks). */
export function stripBathroom(scene: THREE.Scene, addCollider: AddCollider, out: BathroomHandles, x0: number, x1: number, z0: number, z1: number, ceilH: number, floor = 0, ceil = 3.6): void {
  const g = new THREE.Group();
  const base = floorBaseY(floor);
  // Walls run the FULL height of the floor they're on (up to the building roof /
  // upper-floor slab that already caps the space) so the room reads as a real
  // partitioned restroom, not a short capped hut with a gap above it. No separate
  // low ceiling — the building structure overhead is the ceiling.
  const H = ceilH;
  // A real SUSPENDED ceiling so the restroom isn't a tall void with everything pooled
  // near the floor — fixtures + light then read at correct heights under it. `ceil`
  // raises the suspension height for airier host buildings (e.g. the theater).
  const CEIL = Math.min(H, ceil);
  const wallMat = new THREE.MeshStandardMaterial({ color: 0x3a3d44, roughness: 0.85 });
  const wseg = (ax: number, az: number, bx: number, bz: number) => stripWallSeg(g, addCollider, ax, az, bx, bz, H, wallMat);
  wseg(x0, z0, x1, z0); wseg(x0, z0, x0, z1); wseg(x1, z0, x1, z1);  // back / west / east
  const dc = (x0 + x1) / 2;
  wseg(x0, z1, dc - 0.85, z1); wseg(dc + 0.85, z1, x1, z1);          // front wall + centred doorway
  // Register the interior box so the scene clamps the camera INSIDE the room when
  // you walk in (these aren't global ROOMS). Lets the third-person view enter.
  out.stripRooms.push({ minX: x0, maxX: x1, minZ: z0, maxZ: z1, ceil: CEIL, floor });
  // Tiled wainscot + painted upper on the interior wall faces (matches the main
  // casino restrooms). West wall is hidden behind the stalls, so skip it.
  const wainH = 1.25;
  const paintMat = new THREE.MeshStandardMaterial({ color: 0x39414e, roughness: 0.9 });
  const finishWall = (cx: number, cz: number, len: number, along: "x" | "z", faceInto: number) => {
    if (len < 0.6) return;
    const wain = new THREE.Mesh(new THREE.PlaneGeometry(len, wainH),
      new THREE.MeshStandardMaterial({ map: tilePattern("#d4dadf", "#aab1b8", Math.max(2, len / 0.3), wainH / 0.3), roughness: 0.6, metalness: 0.05 }));
    const paint = new THREE.Mesh(new THREE.PlaneGeometry(len, H - wainH), paintMat);
    const eps = 0.24 * faceInto; // just proud of the 0.45-thick wall's INNER face (±0.225) — closer and the finish is buried inside the wall box
    if (along === "x") {
      wain.position.set(cx, base + wainH / 2, cz + eps);
      paint.position.set(cx, base + wainH + (H - wainH) / 2, cz + eps);
      if (faceInto < 0) { wain.rotation.y = Math.PI; paint.rotation.y = Math.PI; }
    } else {
      wain.rotation.y = paint.rotation.y = faceInto * Math.PI / 2;
      wain.position.set(cx + eps, base + wainH / 2, cz);
      paint.position.set(cx + eps, base + wainH + (H - wainH) / 2, cz);
    }
    g.add(wain, paint);
  };
  finishWall((x0 + x1) / 2, z0, x1 - x0, "x", 1);                       // south (vanity wall)
  finishWall(x1, (z0 + z1) / 2, z1 - z0, "z", -1);                      // east (dryer wall)
  finishWall((x0 + dc - 0.85) / 2, z1, dc - 0.85 - x0, "x", -1);        // north, left of door
  finishWall((dc + 0.85 + x1) / 2, z1, x1 - (dc + 0.85), "x", -1);      // north, right of door
  // Framed doorway: a header over the opening + slim jambs, so the gap reads as a
  // real door rather than a hole punched in the wall.
  const doorH = 2.2;
  const frameMat = new THREE.MeshStandardMaterial({ color: 0x20242b, roughness: 0.5, metalness: 0.4 });
  const header = new THREE.Mesh(new THREE.BoxGeometry(2.0, H - doorH, 0.46), wallMat);
  header.position.set(dc, base + (doorH + H) / 2, z1); g.add(header);
  for (const jx of [dc - 0.85, dc + 0.85]) {
    const jamb = new THREE.Mesh(new THREE.BoxGeometry(0.12, doorH, 0.5), frameMat);
    jamb.position.set(jx, base + doorH / 2, z1); g.add(jamb);
  }
  // Tiled floor.
  const span = z1 - z0, wide = x1 - x0;
  const tile = new THREE.Mesh(new THREE.PlaneGeometry(wide - 0.1, span - 0.1),
    new THREE.MeshStandardMaterial({ map: tilePattern("#888f96", "#5c626a", wide / 0.55, span / 0.55), roughness: 0.95, metalness: 0, envMapIntensity: 0.12 }));
  tile.rotation.x = -Math.PI / 2; tile.position.set(dc, base + 0.07, (z0 + z1) / 2); tile.receiveShadow = true; g.add(tile); // sit clearly above the building's concrete floor (top y=0.04) — no z-fighting
  // Enclosed stalls along the WEST wall (toilets facing +x, swinging doors).
  // The row is inset 0.3 from the wall LINES: the 0.45-thick walls' inner faces sit
  // ±0.225 in, so the old 0.1 margin buried the end partitions + door hinge edges
  // inside the walls (visible stall-door-into-wall clipping).
  const STALL_DEPTH = 2.1;
  const n = Math.max(1, Math.floor((span - 0.6) / 1.8)), wStall = (span - 0.6) / n;
  for (let i = 0; i < n; i++) {
    const zc = z0 + 0.3 + wStall * (i + 0.5);
    const sx = x0 + STALL_DEPTH / 2 + 0.3;
    const st = makeStall(wStall - 0.04, STALL_DEPTH);
    st.group.position.set(sx, base, zc); g.add(st.group);
    st.group.updateMatrixWorld(true);
    const bowl = st.toilet.getWorldPosition(new THREE.Vector3());
    out.stalls.push({ pivot: st.pivot, openAngle: st.openAngle, shutAngle: 0, standX: sx + st.standX, standZ: zc + st.standZ, standRy: Math.PI / 2, bowlX: bowl.x, bowlZ: bowl.z, floor, occupied: false });
  }
  addCollider(x0, x0 + STALL_DEPTH - 0.5, z0, z1, floor);
  // Vanity (sinks + mirror) along the SOUTH wall, facing +z.
  const vx0 = x0 + STALL_DEPTH + 0.3, vx1 = x1 - 0.4;
  if (vx1 - vx0 > 1.2) {
    const counter = new THREE.Mesh(new THREE.BoxGeometry(vx1 - vx0, 0.18, 0.6), COUNTER_STONE); counter.position.set((vx0 + vx1) / 2, base + 0.85, z0 + 0.45); counter.castShadow = true; g.add(counter);
    const apron = new THREE.Mesh(new THREE.BoxGeometry(vx1 - vx0, 0.78, 0.1), COUNTER_STONE); apron.position.set((vx0 + vx1) / 2, base + 0.45, z0 + 0.72); g.add(apron);
    const mirror = new THREE.Mesh(new THREE.BoxGeometry(vx1 - vx0 - 0.3, 1.2, 0.04), new THREE.MeshStandardMaterial({ color: 0x141b24, roughness: 0.12, metalness: 0.85, envMapIntensity: 0.6 })); mirror.position.set((vx0 + vx1) / 2, base + 1.8, z0 + 0.26); g.add(mirror); // proud of the wall's inner face (was buried in the 0.45-thick wall)
    for (let bx = vx0 + 0.8; bx < vx1; bx += 1.5) {
      const basin = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.16, 0.14, 16), CERAMIC); basin.position.set(bx, base + 0.9, z0 + 0.45); g.add(basin);
      const faucet = new THREE.Mesh(new THREE.CylinderGeometry(0.02, 0.02, 0.22, 8), CHROME); faucet.position.set(bx, base + 1.02, z0 + 0.3); g.add(faucet);
      const soap = makeSoapPump(); soap.position.set(bx + 0.42, base + 0.94, z0 + 0.5); g.add(soap);
      const stream = new THREE.Mesh(new THREE.CylinderGeometry(0.011, 0.011, 0.2, 6), WATER_MAT); stream.position.set(bx, base + 0.92, z0 + 0.4); stream.visible = false; g.add(stream);
      out.sinks.push({ x: bx, z: z0 + 0.95, ry: -Math.PI, floor, stream });
    }
    addCollider(vx0, vx1, z0, z0 + 0.8, floor);
  }
  // Hand dryer + paper-towel dispenser on the east wall, a trash bin in the corner.
  const dryer = makeHandDryer(); dryer.position.set(x1 - 0.3, base + 1.2, z0 + 1.4); dryer.rotation.y = -Math.PI / 2; g.add(dryer);
  out.dryers.push({ x: x1 - 0.3, z: z0 + 1.4, ry: -Math.PI / 2, floor });
  const towel = makePaperTowelDispenser(); towel.position.set(x1 - 0.25, base + 1.35, z0 + 2.7); towel.rotation.y = -Math.PI / 2; g.add(towel);
  const bin = makeTrashBin(); bin.position.set(x1 - 0.45, base, z1 - 0.75); g.add(bin);
  // Suspended ceiling slab + a light panel mounted FLUSH to it (not floating in a void).
  const ceilSlab = new THREE.Mesh(new THREE.BoxGeometry(wide, 0.12, span), new THREE.MeshStandardMaterial({ color: 0x2b2e35, roughness: 0.95 }));
  ceilSlab.position.set(dc, base + CEIL, (z0 + z1) / 2); g.add(ceilSlab);
  const panel = new THREE.Mesh(new THREE.BoxGeometry(Math.min(2, wide - 1), 0.08, 0.7), emissive(0xfdfbf2, 0.5));
  panel.position.set(dc, base + CEIL - 0.12, (z0 + z1) / 2); g.add(panel);
  const pl = new THREE.PointLight(0xbfe0ff, 2.4, 14, 2); pl.position.set(dc, base + CEIL - 0.4, (z0 + z1) / 2); pl.userData.roomLight = true; g.add(pl);
  // Wayfinding sign outside over the door + fire-safety inside (strobe + pull station +
  // an interior EXIT sign over the door) so the room follows the building's code
  // convention — every enclosed room carries an alarm appliance + pull.
  const sign = makeStaticSign("🚻 RESTROOM", "#7fd0ff", true, false, 0.32); sign.position.set(dc + 0.95, base + 2.5, z1 + 0.06); g.add(sign);
  stripExitSign(g, dc, z1, 3.4);
  g.add(makeStrobe(dc - 1.05, z1 - 0.2, Math.PI, floor, 2.7));
  g.add(makeFireAlarmPull(dc + 1.05, z1 - 0.2, Math.PI, floor));
  scene.add(g);
}

// ── Automatic sliding glass storefront doors ────────────────────────────────
export const STRIP_DOOR_GLASS = new THREE.MeshStandardMaterial({ color: 0xaee4ff, roughness: 0.08, metalness: 0.2, transparent: true, opacity: 0.34, side: THREE.DoubleSide });

export const STRIP_DOOR_FRAME = new THREE.MeshStandardMaterial({ color: 0xcfd6e0, roughness: 0.3, metalness: 0.85 });
markShared(STRIP_DOOR_GLASS, STRIP_DOOR_FRAME);

/** Handle for one pair of sliding glass doors. The scene animates `open` (0→1)
 *  by player proximity and shifts the two panels apart. */

/** Handle for one pair of sliding glass doors. The scene animates `open` (0→1)
 *  by player proximity and shifts the two panels apart. */
export interface StripDoorHandle {
  left: THREE.Mesh; right: THREE.Mesh;
  cx: number; cz: number; floor: number;
  lx: number; rx: number;   // closed centre-X of each panel
  shift: number;            // slide distance when fully open (= half the opening)
  open: number;             // current animated state 0..1
}

/** Doorway opening height for a strip building of total height `h`: as tall as the
 *  casino's doors (DOOR_TOP), but capped so a short building keeps a header above the
 *  opening and clears the front sign (which sits at h-1.1). */


/** Build automatic sliding glass doors filling a strip building's front opening
 *  (centre `doorC`, width `doorW`, on the front wall at z = `z1`, opening as tall as
 *  the building `h` allows). Two glass panels meet in the middle and slide apart on
 *  approach. No collider — the doorway stays walkable and the doors open before you
 *  reach them, just like the casino's. Registers a handle for scene.stepStripDoors(). */

/** Build automatic sliding glass doors filling a strip building's front opening
 *  (centre `doorC`, width `doorW`, on the front wall at z = `z1`, opening as tall as
 *  the building `h` allows). Two glass panels meet in the middle and slide apart on
 *  approach. No collider — the doorway stays walkable and the doors open before you
 *  reach them, just like the casino's. Registers a handle for scene.stepStripDoors(). */
export function stripAutoDoor(g: THREE.Group, doors: StripDoorHandle[], doorC: number, doorW: number, z1: number, h: number, floor = 0, faceZ: 1 | -1 = 1, frame = true): void {
  const PH = stripDoorOpenH(h) - 0.12; // panel fills the opening (small reveal under the head rail)
  const half = doorW / 2;
  const panelW = half - 0.05;     // each panel covers half the opening (small mid gap)
  const z = z1 + 0.06 * faceZ;    // just proud of the facade (faceZ = which side faces out)
  const mk = (cx: number) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(panelW, PH, 0.07), STRIP_DOOR_GLASS);
    m.position.set(cx, PH / 2, z);
    m.userData.noMerge = true;    // slides at runtime — keep out of the static merge/freeze
    g.add(m);
    return m;
  };
  const lx = doorC - half / 2, rx = doorC + half / 2;
  const left = mk(lx), right = mk(rx);
  // Slim brushed-metal frame: jambs at the opening edges + a head rail + a sill track.
  // (Skipped when the host wall already provides a frame, e.g. the casino entrance.)
  if (frame) {
    for (const jx of [doorC - half, doorC + half]) {
      const j = new THREE.Mesh(new THREE.BoxGeometry(0.12, PH + 0.12, 0.2), STRIP_DOOR_FRAME);
      j.position.set(jx, (PH + 0.12) / 2, z); g.add(j);
    }
    const head = new THREE.Mesh(new THREE.BoxGeometry(doorW + 0.24, 0.16, 0.22), STRIP_DOOR_FRAME);
    head.position.set(doorC, PH + 0.1, z); g.add(head);
    const sill = new THREE.Mesh(new THREE.BoxGeometry(doorW + 0.24, 0.05, 0.22), STRIP_DOOR_FRAME);
    sill.position.set(doorC, 0.025, z); g.add(sill);
  }
  doors.push({ left, right, cx: doorC, cz: z1, floor, lx, rx, shift: half, open: 0 });
}

// ── Starlite movie screen: one cinematic "feature film" frame (16:9, matching the
// auditorium's 12.8×7.2 screen so it shows undistorted). Module-cached like tvTexture.
export let _movieTex: THREE.CanvasTexture | null = null;

export function movieTexture(): THREE.CanvasTexture {
  if (_movieTex) return _movieTex;
  const c = document.createElement("canvas");
  c.width = 1024; c.height = 576;
  const x = c.getContext("2d")!;
  // Desert-heist frame: sunset sky → sun → mesas → highway → getaway car + subtitle.
  const sky = x.createLinearGradient(0, 0, 0, 380);
  sky.addColorStop(0, "#2a1140"); sky.addColorStop(0.55, "#c2452e"); sky.addColorStop(1, "#f8a53b");
  x.fillStyle = sky; x.fillRect(0, 0, 1024, 380);
  x.fillStyle = "#ffd98c"; x.beginPath(); x.arc(512, 376, 62, Math.PI, 0); x.fill();   // setting sun
  x.fillStyle = "#3a1830";                                                             // far mesas
  x.beginPath(); x.moveTo(0, 380); x.lineTo(150, 264); x.lineTo(320, 380); x.closePath(); x.fill();
  x.beginPath(); x.moveTo(700, 380); x.lineTo(880, 244); x.lineTo(1024, 380); x.closePath(); x.fill();
  x.fillStyle = "#1c1016"; x.fillRect(0, 372, 1024, 204);                              // desert floor
  x.fillStyle = "#2e2028";                                                             // highway toward the sun
  x.beginPath(); x.moveTo(452, 380); x.lineTo(572, 380); x.lineTo(800, 576); x.lineTo(224, 576); x.closePath(); x.fill();
  x.strokeStyle = "#f8d23b"; x.lineWidth = 6; x.setLineDash([22, 26]);                 // centre line
  x.beginPath(); x.moveTo(512, 380); x.lineTo(512, 576); x.stroke(); x.setLineDash([]);
  x.fillStyle = "#0c0c12";                                                             // getaway car silhouette
  x.fillRect(452, 432, 120, 36); x.fillRect(476, 412, 72, 24);
  x.fillStyle = "#ffe9a0"; x.fillRect(458, 444, 12, 9); x.fillRect(554, 444, 12, 9);   // taillight glow
  x.fillStyle = "#e8e2d0"; x.font = "italic 30px Georgia"; x.textAlign = "center";     // subtitle
  x.fillText("“Never bet what you can't steal.”", 512, 540);
  _movieTex = new THREE.CanvasTexture(c);
  _movieTex.colorSpace = THREE.SRGBColorSpace;
  _movieTex.userData.shared = true; // module-cached singleton + reused across re-entries — never dispose
  return _movieTex;
}

export function buildStrip(scene: THREE.Scene, addCollider: AddCollider, addPlatform: AddPlatform, bathrooms: BathroomHandles, doors: StripDoorHandle[]): void {
  const g = new THREE.Group();
  // Pavement under the whole strip block (deep enough to cover the expanded Nugget,
  // z to -180) so there's no void south of the sidewalk / behind the buildings.
  const pave = new THREE.Mesh(new THREE.PlaneGeometry(184, 81), new THREE.MeshStandardMaterial({ color: 0x1c1c22, roughness: 0.95 }));
  pave.rotation.x = -Math.PI / 2; pave.position.set(22, 0.015, -139.5); pave.receiveShadow = true; g.add(pave);

  // ── DIVE BAR: "The Rusty Anchor" (big neighbourhood bar) ─────────────────
  {
    const x0 = -44, x1 = -11, z0 = -146, z1 = -99, h = 6.5, dc = -27;
    // Sooty brick, or earth-sand plaster (jurakukabe) in anime — the venue wall
    // material is also its street facade, and both want the same swap.
    const brick = new THREE.MeshStandardMaterial({ color: isAnime() ? PLASTER_WARM : 0x3a241c, roughness: 0.95 });
    stripShell(g, addCollider, x0, x1, z0, z1, h, brick, dc, 4, 1, { floor: "boards" });
    frontSign(g, "🍺 THE RUSTY ANCHOR", "#ff9a2e", dc, h, z1);
    stripExitSign(g, dc, z1, h);
    stripAutoDoor(g, doors, dc, 4, z1, h);
    // Street facade: warm pub windows under maroon awnings + entry lanterns, plus
    // two windows on the east wall facing the cross street — the brick front
    // glows like its filler neighbours instead of reading as a flat dark box.
    for (const wx of [-37, -17]) {
      facadeWindow(g, wx, 2.7, -98.74, 6.5, 2.4, 0);
      const awn = new THREE.Mesh(new THREE.BoxGeometry(7.3, 0.16, 1.2), FILLER_AWNING[0]);
      awn.position.set(wx, 4.35, -98.35); g.add(awn);
    }
    for (const lx of [dc - 2.6, dc + 2.6]) {
      const arm = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.08, 0.5), STRIP_FIX_MAT);
      arm.position.set(lx, 3.6, -98.55); g.add(arm);
      const globe = new THREE.Mesh(new THREE.SphereGeometry(0.16, 10, 8), emissive(0xffc46a, 1.1));
      globe.position.set(lx, 3.6, -98.28); g.add(globe);
    }
    for (const wz of [-108, -116]) facadeWindow(g, -10.74, 2.6, wz, 4.5, 2.0, 0, Math.PI / 2);
    // L-bar down the WEST wall: counter + bottle shelf + bartender + stools + patrons.
    const bar = new THREE.Mesh(new THREE.BoxGeometry(1.0, 1.1, 22), DARK_WOOD); bar.position.set(-41.5, 0.55, -124); g.add(bar); addCollider(-42.1, -40.9, -135, -113);
    const top = new THREE.Mesh(new THREE.BoxGeometry(1.0, 0.12, 22), GLOSS_TOP); top.position.set(-41.5, 1.16, -124); g.add(top);
    const shelf = new THREE.Mesh(new THREE.BoxGeometry(0.4, 2.4, 22), DARK_WOOD); shelf.position.set(-43.4, 2.3, -124); g.add(shelf);
    for (let i = 0; i < 16; i++) { const b = new THREE.Mesh(new THREE.CylinderGeometry(0.12, 0.12, 0.7, 6), emissive([0x6fae4f, 0xb5863a, 0x8a3b2a][i % 3], 0.25)); b.position.set(-43.3, 2.0, -134 + i * 1.35); g.add(b); }
    for (let i = 0; i < 7; i++) { const s = makeStool(); s.position.set(-40, 0, -134 + i * 3.3); g.add(s); }
    for (const [pz, sk] of [[-131, 2], [-124, 5], [-117, 1]] as const) stripPatron(g, { skin: sk, hair: (Math.abs(pz) + 1) % 8, shirt: (Math.abs(pz) + 5) % 8, pants: 2 }, -39.6, pz, -Math.PI / 2);
    // Two pool tables down the centre + a jukebox + neon beer signs.
    for (const pz of [-128, -114]) { const felt = new THREE.Mesh(new THREE.BoxGeometry(3.4, 0.5, 6.0), new THREE.MeshStandardMaterial({ color: 0x176b3a, roughness: 0.9 })); felt.position.set(-28, 1.0, pz); g.add(felt); const rail = new THREE.Mesh(new THREE.BoxGeometry(3.8, 0.4, 6.4), DARK_WOOD); rail.position.set(-28, 0.85, pz); g.add(rail); addCollider(-30, -26, pz - 3.2, pz + 3.2); }
    const juke = new THREE.Mesh(new THREE.BoxGeometry(1.6, 2.2, 0.8), emissive(0xff5bd0, 0.4)); juke.position.set(-22, 1.1, -144.6); g.add(juke); addCollider(-22.8, -21.2, -145, -144.2); // against the back wall, clear of the doorway
    for (const [sx, col] of [[-43.6, 0xff3b6a], [-11.4, 0x2bd0ff]] as const) { const n = new THREE.Mesh(new THREE.BoxGeometry(0.2, 1.5, 2.6), emissive(col, 1.3)); n.position.set(sx, 4, -106); g.add(n); }
    // Booths along the EAST wall (with a patron).
    for (const bz of [-136, -120, -104]) { const t = new THREE.Mesh(new THREE.CylinderGeometry(0.7, 0.7, 0.9, 10), DARK_WOOD); t.position.set(-14, 0.9, bz); g.add(t); for (const dx of [-1.4, 1.4]) { const bench = new THREE.Mesh(new THREE.BoxGeometry(0.7, 0.8, 2.4), VELVET); bench.position.set(-14 + dx, 0.4, bz); g.add(bench); } }
    stripPatron(g, { skin: 4, hair: 5, shirt: 1 }, -15.4, -120, Math.PI / 2);
    stripBathroom(scene, addCollider, bathrooms, -19, -11.5, -145.5, -140, h); // walls to the dive-bar roof
    stripLight(g, -28, 5.2, -126, 0xff9a44, 6, 48); stripLight(g, -28, 5.2, -106, 0xffb05a, 5, 42);
    // ── Anime: the neighbourhood bar becomes a neighbourhood izakaya ──
    // A run of chōchin over the counter, a noren dividing the back of house, and
    // a folding screen in the far corner. Nothing structural — the counter, the
    // stools, the pool tables and every collider stay exactly where they are.
    if (isAnime()) {
      // Lantern row just in front of the bar, at 3.4 — well above head height
      // and clear of the 6.5 ceiling.
      for (let lz = -133; lz <= -115; lz += 2.6) g.add(makeChochin(-40.4, 3.4, lz, 1.2, lz % 2 === 1));
      // Noren across the back-of-house opening beside the restrooms.
      g.add(makeNoren(-24, 2.9, -144.4, 3.4, 1.0, 0, 4));
      g.add(makeByobu(-13.5, -145.4, Math.PI * 0.1, 4, 2.3));
      // A hanging scroll over each booth on the east wall, at seated eye level.
      for (let i = 0; i < 3; i++) {
        // x clears the nageshi rail (which stands 0.07 proud of the wall face).
        const k = makeKakejiku(i); k.position.set(-11.5, 3.5, [-136, -120, -104][i]);
        k.rotation.y = -Math.PI / 2; g.add(k);
      }
      // Sake bottles replacing a few of the backlit spirits on the shelf.
      for (let i = 0; i < 5; i++) {
        const tokkuri = new THREE.Mesh(new THREE.CylinderGeometry(0.11, 0.15, 0.34, 8), NOREN_BAND);
        tokkuri.position.set(-43.3, 3.35, -131 + i * 3.1); g.add(tokkuri);
        const neck = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.07, 0.16, 6), NOREN_BAND);
        neck.position.set(-43.3, 3.58, -131 + i * 3.1); g.add(neck);
      }
    }
  }

  // ── STRIP CLUB: "Sapphire" (big neon club) ───────────────────────────────
  {
    const x0 = 11, x1 = 44, z0 = -146, z1 = -99, h = 8, dc = 27;
    // Anime keeps this room dark — a night club stays a night club — but swaps
    // the cold purple-black for a warm-tinted dark plaster so the lanterns and
    // the timber read against it instead of vanishing into it.
    const wall = new THREE.MeshStandardMaterial({ color: isAnime() ? PLASTER_DARK : 0x16121f, roughness: 0.85 });
    stripShell(g, addCollider, x0, x1, z0, z1, h, wall, dc, 4, 1, { floor: "boards" });
    frontSign(g, "💎 SAPPHIRE", "#ff4fd0", dc, h, z1);
    stripExitSign(g, dc, z1, h);
    stripAutoDoor(g, doors, dc, 4, z1, h);
    // Street facade: windowless (it's a strip club) but LOUD — stacked neon bands
    // split around the blade sign, vertical tubes flanking the entrance, a lit
    // entry canopy, and wall tubes on the west face over the cross street.
    for (const [bx0, bx1] of [[12.5, 19.5], [34.5, 43.5]] as const) {
      neonTube(g, (bx0 + bx1) / 2, 7.0, -98.68, bx1 - bx0, 0.14, 0.12, 0xff4fd0);
      neonTube(g, (bx0 + bx1) / 2, 7.45, -98.68, bx1 - bx0, 0.14, 0.12, 0x8b5cf6);
    }
    for (const nx of [24.2, 29.8]) neonTube(g, nx, 3.0, -98.68, 0.14, 4.4, 0.12, 0xff4fd0);
    const canopy = new THREE.Mesh(new THREE.BoxGeometry(7, 0.3, 2.4), STRIP_ROOF);
    canopy.position.set(dc, 5.1, -97.7); g.add(canopy);
    const canGlow = new THREE.Mesh(new THREE.BoxGeometry(6.6, 0.08, 2.0), neonMat(0xb28cff));
    canGlow.position.set(dc, 4.93, -97.7); g.add(canGlow);
    for (const wz of [-108, -118, -128]) neonTube(g, 10.7, 4.2, wz, 0.12, 3.4, 0.14, wz === -118 ? 0x8b5cf6 : 0xff4fd0);
    // Main round stage + pole + dancer + footlights, with a runway toward the door.
    const stage = new THREE.Mesh(new THREE.CylinderGeometry(5.5, 5.5, 0.8, 32), new THREE.MeshStandardMaterial({ color: 0x201526, roughness: 0.5, metalness: 0.3 })); stage.position.set(27, 0.4, -134); g.add(stage); addCollider(21.5, 32.5, -139.5, -128.5);
    const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.12, 0.12, h - 0.8, 12), CHROME); pole.position.set(27, (h - 0.8) / 2 + 0.8, -134); g.add(pole);
    // (The pole dancer is now a realistic GLB model — see scene.spawnStripperDancers.)
    for (let i = 0; i < 10; i++) { const a = (i / 10) * Math.PI * 2; const fl = new THREE.Mesh(new THREE.SphereGeometry(0.18, 8, 8), emissive(0xff3bc0, 1.4)); fl.position.set(27 + Math.cos(a) * 5.1, 0.85, -134 + Math.sin(a) * 5.1); g.add(fl); }
    const runway = new THREE.Mesh(new THREE.BoxGeometry(3, 0.6, 12), new THREE.MeshStandardMaterial({ color: 0x201526, roughness: 0.5, metalness: 0.3 })); runway.position.set(27, 0.3, -122); g.add(runway); addCollider(25.5, 28.5, -128, -116);
    // VIP velvet booths along both side walls.
    // Seat block at a realistic couch height (top ≈0.46) so a sitter rests ON it instead
    // of sinking through — the COUCH sit-anchor parks the pelvis at ~0.44. Depth (the X
    // span) cut to ≈0.7 and shifted toward the WALL so the sitter's shins hang off the
    // stage-facing front edge rather than clipping into a 1.6-deep cushion. Backrest base
    // raised to the seat.
    for (const [bx, bz] of [[13.4, -132], [13.4, -118], [13.4, -104], [41.6, -120], [41.6, -106]] as const) { const c = new THREE.Mesh(new THREE.BoxGeometry(0.7, 0.46, 4), VELVET); c.position.set(bx + (bx < 27 ? -0.15 : 0.15), 0.23, bz); g.add(c); const back = new THREE.Mesh(new THREE.BoxGeometry(0.4, 1.2, 4), VELVET); back.position.set(bx + (bx < 27 ? -0.5 : 0.5), 1.05, bz); g.add(back); }
    // Bar + bartender (east): counter + glossy top + a lit back-bar bottle shelf, with
    // stools out front. DJ booth (front corner), bouncer (by the door), patrons watching.
    // Counter pulled WEST (front) to open a ~2u walkable strip behind it (counter back
    // ≈41.3 → back-bar front ≈43.4) so the bartender's whole body is visible to patrons
    // and he has room to roam/dance back there (see scene.stepBartender).
    const cbar = new THREE.Mesh(new THREE.BoxGeometry(0.9, 1.1, 10), DARK_WOOD); cbar.position.set(40.9, 0.55, -140); g.add(cbar); addCollider(40.45, 41.35, -145, -135);
    const cbarTop = new THREE.Mesh(new THREE.BoxGeometry(0.9, 0.12, 10), GLOSS_TOP); cbarTop.position.set(40.9, 1.16, -140); g.add(cbarTop);
    const backbar = new THREE.Mesh(new THREE.BoxGeometry(0.4, 2.4, 9), DARK_WOOD); backbar.position.set(43.6, 1.5, -140); g.add(backbar); // against the east wall (behind the open strip)
    for (let i = 0; i < 8; i++) { const b = new THREE.Mesh(new THREE.CylinderGeometry(0.1, 0.1, 0.6, 6), emissive([0xff3bc0, 0xc23bff, 0x6a4bff][i % 3], 0.3)); b.position.set(43.4, 2.0, -143.7 + i * 1.05); g.add(b); }
    for (let i = 0; i < 3; i++) { const s = makeStool(); s.position.set(39.6, 0, -143 + i * 3); g.add(s); } // bar stools (low → no collider)
    // (Bartender is the nude male stripper, placed behind this counter in scene.spawnStripperDancers.)
    const dj = new THREE.Mesh(new THREE.BoxGeometry(3, 1.2, 1.6), GLOSS_TOP); dj.position.set(15, 0.6, -101.5); g.add(dj); addCollider(13.5, 16.5, -102.3, -100.7);
    stripPatron(g, { skin: 2, hair: 0, hat: 5 }, 15, -103, 0);
    stripPatron(g, { skin: 6, hair: 0, shirt: 0 }, 33, -101.5, Math.PI); // bouncer
    for (const [px, pz, ry] of [[22, -126, 0], [32, -126, 0], [27, -113, 0], [20, -110, Math.PI / 5]] as const) stripPatron(g, { skin: px % 7, hair: (Math.abs(pz) + 5) % 8, shirt: px % 8, pants: 1 }, px, pz, ry); // (27,-113) watcher kept OFF the raised runway (z>-116) so he doesn't clip through it
    // Lounge furniture — a velvet couch + low table on each side and two cocktail
    // tables with chairs mid-floor, all clear of the stage/runway and the central
    // entrance walkway, so the club reads as a real venue with somewhere to sit.
    g.add(makeCouch(17, -110, Math.PI / 2)); addCollider(16.3, 17.7, -111.2, -108.8);   // west lounge, facing the stage
    g.add(makeCoffeeTable(18.8, -110)); addCollider(18.2, 19.4, -110.5, -109.5);
    g.add(makeCouch(38, -110, -Math.PI / 2)); addCollider(37.3, 38.7, -111.2, -108.8);  // east lounge, facing the stage
    g.add(makeCoffeeTable(36.2, -110)); addCollider(35.6, 36.8, -110.5, -109.5);
    for (const [tx, tz] of [[23, -112], [31, -112]] as const) { // cocktail tables flanking the runway (clear of the side private rooms)
      g.add(makeCoffeeTable(tx, tz)); addCollider(tx - 0.6, tx + 0.6, tz - 0.5, tz + 0.5);
      const cA = makeChair(); cA.position.set(tx - 1.1, 0, tz); cA.rotation.y = Math.PI / 2; g.add(cA);
      const cB = makeChair(); cB.position.set(tx + 1.1, 0, tz); cB.rotation.y = -Math.PI / 2; g.add(cB);
    }
    g.add(makePlant(20, -101)); g.add(makePlant(34, -101)); // flank the entrance, against the front wall
    // ── Two PRIVATE ROOMS at the back sides (the "follow me to the back" lap-dance
    //    destinations). Each is an enclosed alcove off the floor with one doorway, a
    //    velvet booth + low table + plant + moody light, and full code fire-safety
    //    (ceiling strobe + pull in buildSafety, interior EXIT sign + wayfinding here).
    {
      const HDR = 7;            // doorway opening height (lintel above to the roof)
      const SY = (HDR + h) / 2; // sign height, centred on the door header (≈7.5)
      // A flush sign on a side (x-facing) wall over the door. horizontal=false → the sign
      // faces ±x; faceNeg picks -x vs +x. Mounted just off the header face so it's flat
      // and readable, not rotated into the room.
      const sideSign = (text: string, color: string, sx: number, faceNeg: boolean, hgt: number) => {
        const s = makeStaticSign(text, color, false, faceNeg, hgt); s.position.set(sx, SY, -121.5); g.add(s);
      };
      // A passable bead/fabric curtain hanging in a doorway (no collider) — the
      // "door". In anime it becomes a noren, which is the same object doing the
      // same job: a soft hanging that marks a threshold without closing it. Hung
      // in the x-facing doorway plane (ry = ±90°), so it needs the wall's normal.
      const curtain = (cx: number) => {
        // Hung IN the doorway plane (the wall is 0.45 thick, so it sits in the
        // reveal), with its hem at ~2 m — a noren you duck under, not a banner
        // stranded at the top of a 7 m opening the way the bead strands were.
        if (isAnime()) { g.add(makeNoren(cx, 3.3, -121.5, 2.9, 1.3, Math.PI / 2, 4)); return; }
        const mat = new THREE.MeshStandardMaterial({ color: 0x6a1330, roughness: 0.9, metalness: 0.05, side: THREE.DoubleSide });
        for (let i = 0; i < 7; i++) { const strand = new THREE.Mesh(new THREE.BoxGeometry(0.05, 6.2, 0.2), mat); strand.position.set(cx, 3.3, -121.5 + (i - 3) * 0.42); g.add(strand); }
      };
      // Room 1 (WEST): x[11,21] z[-127,-116], door in the EAST wall (faces the floor).
      stripWallSeg(g, addCollider, 11, -127, 21, -127, h, wall);   // north
      stripWallSeg(g, addCollider, 11, -116, 21, -116, h, wall);   // south
      stripWallSeg(g, addCollider, 21, -127, 21, -123, h, wall);   // east, north of door
      stripWallSeg(g, addCollider, 21, -120, 21, -116, h, wall);   // east, south of door
      const hdr1 = new THREE.Mesh(new THREE.BoxGeometry(0.45, h - HDR, 3), wall); hdr1.position.set(21, SY, -121.5); g.add(hdr1); // door header
      bathrooms.stripRooms.push({ minX: 11, maxX: 21, minZ: -127, maxZ: -116, ceil: h, floor: 0 });
      g.add(makeCouch(14.5, -121.5, Math.PI / 2)); addCollider(14.1, 14.9, -122.7, -120.3); // patron couch (faces the door) — STRIP_ROOM_SEATS[0]
      g.add(makeCouch(18, -117.3, Math.PI)); addCollider(16.8, 19.2, -117.7, -116.9);       // spectator couch (faces -z toward the act) — STRIP_ROOM_SPECTATE_SEATS[0]
      g.add(makePlant(18.5, -125.5));
      curtain(21);
      sideSign("EXIT", "#33ff66", 20.72, true, 0.4);               // interior EXIT, faces -x into the room
      sideSign("🔒 PRIVATE", "#ff6fae", 21.28, false, 0.34);       // exterior label, faces +x toward the floor
      stripLight(g, 16, 5.5, -121, 0xff3bc0, 4, 22, h);
      // Room 2 (EAST): x[34,44] z[-127,-116], door in the WEST wall.
      stripWallSeg(g, addCollider, 34, -127, 44, -127, h, wall);   // north
      stripWallSeg(g, addCollider, 34, -116, 44, -116, h, wall);   // south
      stripWallSeg(g, addCollider, 34, -127, 34, -123, h, wall);   // west, north of door
      stripWallSeg(g, addCollider, 34, -120, 34, -116, h, wall);   // west, south of door
      const hdr2 = new THREE.Mesh(new THREE.BoxGeometry(0.45, h - HDR, 3), wall); hdr2.position.set(34, SY, -121.5); g.add(hdr2);
      bathrooms.stripRooms.push({ minX: 34, maxX: 44, minZ: -127, maxZ: -116, ceil: h, floor: 0 });
      g.add(makeCouch(40.5, -121.5, -Math.PI / 2)); addCollider(40.1, 40.9, -122.7, -120.3); // patron couch (faces the door) — STRIP_ROOM_SEATS[1]
      g.add(makeCouch(37, -117.3, Math.PI)); addCollider(35.8, 38.2, -117.7, -116.9);        // spectator couch (faces -z toward the act) — STRIP_ROOM_SPECTATE_SEATS[1]
      g.add(makePlant(36, -125.5));
      curtain(34);
      sideSign("EXIT", "#33ff66", 34.28, false, 0.4);              // interior EXIT, faces +x into the room
      sideSign("🔒 PRIVATE", "#ff6fae", 33.72, true, 0.34);        // exterior label, faces -x toward the floor
      stripLight(g, 39, 5.5, -121, 0xc23bff, 4, 22, h);
    }
    // Pink/purple neon wall strips + moody lights.
    // Pink/purple neon wall strips. The side strips are SHORTENED + recentred so they
    // sit inside the back private rooms (x[11,21]/[34,44] z[-127,-116]) without poking
    // THROUGH the new partition walls; the back strip stays on the rear wall. [x,z,len,vert,col]
    for (const [nx, nz, len, vert, col] of [[11.3, -121.5, 9, true, 0xc23bff], [43.7, -121.5, 9, true, 0xff3bc0], [27, -145.6, 12, false, 0x6a4bff]] as const) {
      const n = new THREE.Mesh(new THREE.BoxGeometry(vert ? 0.2 : len, 0.3, vert ? len : 0.2), emissive(col, 1.4)); n.position.set(nx, 6, nz); g.add(n);
    }
    // Replacement neon on the OPEN floor's front wall (the side strips moved into the
    // rooms), so the club floor keeps its glow. Flanks the entrance, clear of the door.
    for (const [nx, col] of [[16, 0xc23bff], [38, 0xff3bc0]] as const) { const n = new THREE.Mesh(new THREE.BoxGeometry(0.2, 0.3, 8), emissive(col, 1.4)); n.position.set(nx, 6, -101.5); n.rotation.y = Math.PI / 2; g.add(n); }
    stripBathroom(scene, addCollider, bathrooms, 11.5, 19, -145.5, -140, h); // walls to the club roof
    stripLight(g, 27, 6.5, -132, 0xc23bff, 6, 46, h); stripLight(g, 27, 6, -114, 0xff3bc0, 5, 40, h); stripLight(g, 28, 5, -104, 0x6a4bff, 4, 32, h);
    // Anime: red lanterns down both flanks of the room. The club keeps its neon —
    // a Japanese nightclub is not a temple, and stripping the colour out would
    // make this the one venue that got duller in anime mode.
    if (isAnime()) {
      for (let lz = -140; lz <= -104; lz += 4.5) {
        for (const lx of [13.5, 41.5]) g.add(makeChochin(lx, 5.6, lz, 1.4, true));
      }
      // Folding screens standing behind the round stage, so the act has a
      // backdrop rather than a bare wall — the club's one piece of set dressing.
      g.add(makeByobu(23.5, -140.5, Math.PI * 0.18, 3, 2.6));
      g.add(makeByobu(30.5, -140.5, -Math.PI * 0.18, 3, 2.6));
    }
  }

  // ── SECOND CASINO: "The Nugget" — a grand gold-rush casino, expanded deep with a
  //    full upper gambling floor over a double-height entrance atrium. Expanded
  //    backward (z0 -150 → -174) since it has neighbours on both sides. ──────────
  {
    const x0 = 48, x1 = 82, z0 = -174, z1 = -99, h = 14, dc = 65;
    const y1 = 6.8;     // upper gambling floor height
    const ATR = -120;   // upper floor covers z < ATR; the front (z > ATR) is a double-height atrium
    const anime = isAnime();
    const wall = new THREE.MeshStandardMaterial({ color: anime ? PLASTER_WARM : 0x241a10, roughness: 0.6, metalness: anime ? 0 : 0.2 });
    const FELT = new THREE.MeshStandardMaterial({ color: 0x1c4a2c, roughness: 0.9 });
    // Boards, not tatami: this is a 34 x 75 gambling hall with dealers standing
    // at it, and matting on that scale reads as a gymnasium. No nageshi either —
    // at h = 14 a lintel-height rail is lost, and the hall gets its horizontals
    // from the upper floor's edge instead.
    stripShell(g, addCollider, x0, x1, z0, z1, h, wall, dc, 6, 1, { floor: "engawa", rail: false });
    frontSign(g, "⛏️ THE NUGGET", "#ffcf3a", dc, h, z1);
    stripExitSign(g, dc, z1, h);
    stripAutoDoor(g, doors, dc, 6, z1, h);
    // Street facade: a lit hotel-tower window grid over the atrium, a gold-trimmed
    // entrance canopy, and a rooftop gold band — the flagship of the south side
    // should out-glow the filler blocks, not vanish between them.
    const nugWin = new THREE.Mesh(new THREE.PlaneGeometry(30, 5.2), cityTowerMat(0, 10, 2));
    nugWin.position.set(65, 9.5, -98.74); g.add(nugWin);
    neonTube(g, 65, 13.5, -98.66, 33.5, 0.2, 0.14, 0xffcf3a);
    const nugCan = new THREE.Mesh(new THREE.BoxGeometry(12, 0.35, 2.6), STRIP_ROOF);
    nugCan.position.set(dc, 5.8, -97.6); g.add(nugCan);
    const nugFascia = new THREE.Mesh(new THREE.BoxGeometry(12.4, 0.55, 2.9), GOLD);
    nugFascia.position.set(dc, 5.8, -97.6); g.add(nugFascia);
    const nugGlow = new THREE.Mesh(new THREE.BoxGeometry(11.4, 0.08, 2.1), neonMat(0xffd98a));
    nugGlow.position.set(dc, 5.48, -97.6); g.add(nugGlow);

    // ── DJ corner against the EAST atrium wall (moved from the wrestling-ring
    //    room; the "nightclub_dj" music-picker station in stations.ts stands in
    //    front of it). Faces WEST into the atrium. NB: the west aisle is the
    //    grand staircase (x 48.2..53, z -108..-120) — keep this side. Clear of
    //    the (79,-112) column, the x=75 card table, and the x=82 east wall. ──
    {
      const plat = new THREE.Mesh(new THREE.BoxGeometry(2.6, 0.7, 7),
        new THREE.MeshStandardMaterial({ color: 0x0a0a14, roughness: 0.3, metalness: 0.8, emissive: 0x220044, emissiveIntensity: 0.4 }));
      plat.position.set(80.4, 0.35, -116.5); plat.castShadow = true; g.add(plat);
      addCollider(79.1, 81.7, -120, -113);
      const desk = new THREE.Mesh(new THREE.BoxGeometry(1.2, 0.15, 5),
        new THREE.MeshStandardMaterial({ color: 0x111120, roughness: 0.2, metalness: 0.9, emissive: 0x8800ff, emissiveIntensity: 0.6 }));
      desk.position.set(80.0, 0.775, -116.5); g.add(desk);
      const discMat = new THREE.MeshStandardMaterial({ color: 0x111111, roughness: 0.15, metalness: 0.95, emissive: 0x3300aa, emissiveIntensity: 0.5 });
      for (const dz of [-1.2, 1.2]) {
        const disc = new THREE.Mesh(new THREE.CylinderGeometry(0.45, 0.45, 0.06, 16), discMat);
        disc.position.set(80.0, 0.88, -116.5 + dz); g.add(disc);
      }
      const neonStrip = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.08, 7), emissive(0xff00ff, 2.0));
      neonStrip.position.set(79.15, 0.72, -116.5); g.add(neonStrip);
      const djNpc = buildAvatar({ skin: 5, shirt: 0, hat: 5 }, { shadows: false });
      djNpc.position.set(80.9, 0.7, -116.5); djNpc.rotation.y = -Math.PI / 2; g.add(djNpc); // behind the decks, facing the floor
    }

    // Faceted gold-nugget centrepiece on a plinth in the entrance atrium.
    const plinth = new THREE.Mesh(new THREE.CylinderGeometry(2.8, 3.2, 1.2, 20), GLOSS_TOP); plinth.position.set(65, 0.6, -107); g.add(plinth); addCollider(62, 68, -110, -104);
    const nugget = new THREE.Mesh(new THREE.DodecahedronGeometry(2.6, 0), GOLD); nugget.position.set(65, 3.4, -107); nugget.scale.set(1.2, 0.85, 1); nugget.rotation.set(0.4, 0.6, 0.2); g.add(nugget);
    stripLight(g, 65, 6, -107, 0xffd86a, 6, 28);
    // Grand gold chandeliers: one over the double-height entrance atrium, one high
    // over the upper gaming floor (the gold-rush centrepieces of the hall).
    g.add(makeChandelier(65, -110, h - 0.2)); g.add(makeChandelier(65, -146, h - 0.2));
    // Two-storey gold columns (full height through the atrium + carry the upper
    // floor). Anime turns the shafts vermilion and keeps gold at the collars —
    // the same move the main casino's atrium colonnade makes, so the two
    // buildings read as one architecture rather than two themes.
    for (const cx of [54, 79]) for (const cz of [-112, -132, -150, -168]) {
      const col = new THREE.Mesh(new THREE.CylinderGeometry(0.8, 0.9, h, 16), anime ? VERMILION : GOLD);
      col.position.set(cx, h / 2, cz); g.add(col); addCollider(cx - 0.9, cx + 0.9, cz - 0.9, cz + 0.9);
      if (anime) for (const by of [0.5, h - 0.5]) {
        const band = new THREE.Mesh(new THREE.CylinderGeometry(0.92, 0.92, 0.4, 16), GOLD);
        band.position.set(cx, by, cz); g.add(band);
      }
    }
    // ── Gold Rush Bar: west wall between the columns (z[-148,-134]), south of
    //    the grand staircase (which ends at z=-120). Counter-only collider so
    //    the bartender NPC paces the open strip behind it (scene BARTENDERS). ──
    {
      const bbar = new THREE.Mesh(new THREE.BoxGeometry(1.0, 1.1, 14), DARK_WOOD); bbar.position.set(51.3, 0.55, -141); g.add(bbar); addCollider(50.7, 51.9, -148, -134);
      const btop = new THREE.Mesh(new THREE.BoxGeometry(1.0, 0.12, 14), GLOSS_TOP); btop.position.set(51.3, 1.16, -141); g.add(btop);
      const shelf = new THREE.Mesh(new THREE.BoxGeometry(0.4, 2.4, 14), DARK_WOOD); shelf.position.set(48.9, 2.3, -141); g.add(shelf);
      for (let i = 0; i < 10; i++) { const b = new THREE.Mesh(new THREE.CylinderGeometry(0.12, 0.12, 0.7, 6), emissive([0xffd86a, 0xb5863a, 0x8a3b2a][i % 3], 0.25)); b.position.set(49.0, 2.0, -147.3 + i * 1.4); g.add(b); }
      for (const sz of [-146, -143, -140, -137]) { const st = makeStool(); st.position.set(52.6, 0, sz); g.add(st); }
      const sign = makeStaticSign("🥃 GOLD RUSH BAR", "#ffd23b", true, true, 0.7); sign.position.set(51.3, 5.4, -141); g.add(sign);
      stripLight(g, 51.5, 6.2, -141, 0xffd86a, 4, 20);
    }

    // Render the cabinet/table prop for EVERY playable Nugget station (both floors)
    // from the shared NUGGET_STATIONS list, so the props line up exactly with the
    // interaction points (those stations are `noProp` — the visuals live here).
    const cardTable = (x: number, z: number, baseY: number, skin: number) => {
      const felt = new THREE.Mesh(new THREE.CylinderGeometry(2.2, 2.2, 0.9, 24, 1, false, 0, Math.PI), FELT);
      felt.position.set(x, baseY + 0.9, z); felt.rotation.y = Math.PI; g.add(felt);
      if (baseY === 0) addCollider(x - 2.2, x + 2.2, z - 0.4, z + 2.2);
      const d = buildAvatar({ skin, hair: 2, shirt: 6, hat: 2 }, { shadows: false }); d.position.set(x, baseY, z - 1.4); g.add(d);
    };
    for (const m of NUGGET_STATIONS) {
      const my = m.y ?? 0;
      if (m.kind === "slot") {
        const c = makeSlotCabinet(m.x, m.z, m.ry ?? 0); c.position.y = my; g.add(c);
        const ry = m.ry ?? 0;
        const stool = makeStool(); stool.position.set(m.x + Math.sin(ry) * 1.15, my, m.z + Math.cos(ry) * 1.15); g.add(stool); // sittable
        if (my === 0) addCollider(m.x - 0.65, m.x + 0.65, m.z - 0.65, m.z + 0.65);
      } else if (m.kind === "table") {
        cardTable(m.x, m.z, my, Math.abs(m.z) % 7);
      } else if (m.kind === "wheel") {
        const tub = new THREE.Mesh(new THREE.CylinderGeometry(1.7, 1.8, 0.7, 28), new THREE.MeshStandardMaterial({ color: 0x2a1c10, roughness: 0.5, metalness: 0.4 })); tub.position.set(m.x, my + 0.7, m.z); g.add(tub);
        const whl = new THREE.Mesh(new THREE.CylinderGeometry(1.25, 1.25, 0.16, 28), GOLD); whl.position.set(m.x, my + 1.06, m.z); g.add(whl);
        if (my === 0) addCollider(m.x - 2, m.x + 2, m.z - 2, m.z + 2);
      }
    }
    // Ground-floor patrons milling the hall.
    for (const [px, pz, ry] of [[60, -112, 0], [62, -144, Math.PI], [56, -162, Math.PI / 2], [69, -134, 0], [60, -172, 0], [70, -154, -Math.PI / 2]] as const)
      stripPatron(g, { skin: px % 7, hair: Math.abs(pz) % 8, shirt: px % 8, pants: px % 5 }, px, pz, ry);

    // ── UPPER GAMBLING FLOOR (over the back; the front stays a double-height atrium) ──
    const slab = new THREE.Mesh(new THREE.BoxGeometry(x1 - x0 - 1, 0.5, ATR - (z0 + 0.5)), wall);
    slab.position.set(65, y1 - 0.25, (ATR + z0 + 0.5) / 2); slab.receiveShadow = true; g.add(slab);
    addPlatform(48.5, 81.5, z0 + 0.5, ATR, y1, y1, "flat");
    // The slab IS the upper gambling floor's walking surface, and it's made of
    // the wall material — so without this the whole upper storey stayed plaster
    // underfoot while the ground floor got boards.
    if (anime) {
      const upper = surfacePlane(x1 - x0 - 1, ATR - (z0 + 0.5), ENGAWA_TILE, engawaMaterial());
      upper.position.set(65, y1 + 0.02, (ATR + z0 + 0.5) / 2); g.add(upper);
    }
    // Front railing along the atrium edge (east of the stair landing). Bottom-clipped:
    // blocks the upstairs walker from the atrium, not the ground floor underneath.
    const rail = new THREE.Mesh(new THREE.BoxGeometry(28, 1.0, 0.2), GOLD); rail.position.set(67.5, y1 + 0.7, ATR); g.add(rail);
    addCollider(53.5, 81.5, ATR - 0.2, ATR + 0.2, 0, y1 + 2, y1);
    // Grand staircase up the west aisle (rises 0 → y1 over z[-108,ATR], landing at the floor edge).
    addPlatform(48.2, 53, ATR, -108, y1, 0, "z");
    for (let i = 0; i < 12; i++) { const ty = (y1 * (i + 1)) / 12; const st = new THREE.Mesh(new THREE.BoxGeometry(4.8, ty, 1.0), VELVET); st.position.set(50.6, ty / 2, -108 - i - 0.5); st.castShadow = true; g.add(st); }
    addCollider(53.0, 53.4, ATR - 0.2, -107.6, 0, y1 + 2, 0);            // east balustrade keeps you on the steps
    // Angled handrail that FOLLOWS the stair incline (rises 0→y1 over z[-108,-120])
    // — a thin top rail on posts, not a flat horizontal bar.
    const stairAng = Math.atan2(y1, 12); // slope of the 12-deep, y1-tall run
    const stRail = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.12, Math.hypot(12, y1) + 0.4), GOLD);
    stRail.position.set(53.2, 4.4, -114); stRail.rotation.x = stairAng; g.add(stRail);
    for (let i = 0; i < 5; i++) { const pz = -109.5 - i * 2.6; const py = (y1 * (-pz - 108) / 12); const post = new THREE.Mesh(new THREE.BoxGeometry(0.1, 1.0, 0.1), GOLD); post.position.set(53.2, py + 0.5, pz); g.add(post); }
    const stSign = makeStaticSign("⬆ UPPER FLOOR", "#ffcf3a", true, false, 0.5); stSign.position.set(50.6, 5.6, -106); g.add(stSign);
    // Upper-floor patrons (the slot/table props are rendered by the shared loop above).
    for (const [px, pz] of [[60, -130], [76, -146], [64, -162], [58, -150], [70, -135]] as const) { const a = buildAvatar({ skin: px % 7, hair: 3, shirt: 5 }, { shadows: false }); a.position.set(px, y1, pz); g.add(a); }
    const vipSign = makeStaticSign("✨ HIGH-LIMIT SALON", "#ffcf3a", true, false, 0.5); vipSign.position.set(65, y1 + 2.0, ATR + 0.25); g.add(vipSign);

    // Gold ceiling accent strips spanning the deep hall + restroom + spread lighting
    // (stripLights are pooled, so the player's nearest few light each area).
    for (const sx of [48.3, 81.7]) { const strip = new THREE.Mesh(new THREE.BoxGeometry(0.15, 0.3, 74), emissive(0xffcf3a, 1.1)); strip.position.set(sx, h - 1.5, -136); g.add(strip); }
    // Restroom tucked into the back-west pocket (between the west wall and the
    // x=54 column line, behind the z=-168 column), under the upper floor — out of
    // the main sightlines, clear of the columns/roulette/slot+table banks.
    stripBathroom(scene, addCollider, bathrooms, 48.6, 52.7, -173.5, -167.5, 6.3); // walls up to the upper-floor slab
    stripLight(g, 60, 6, -122, 0xffd070, 6, 40); stripLight(g, 72, 6, -136, 0xffd070, 6, 40);
    stripLight(g, 60, 6, -152, 0xffd070, 6, 40); stripLight(g, 70, 6, -168, 0xffd070, 6, 40);
    stripLight(g, 65, y1 + 5, -132, 0xffe0a0, 6, 40); stripLight(g, 65, y1 + 5, -158, 0xffe0a0, 6, 40);
    // Anime: two lantern runs down the double-height entrance atrium, hung at
    // 8.2 — above the y1 = 6.8 upper-floor slab level so they read from BOTH the
    // ground atrium and the gambling floor looking over the rail.
    if (anime) {
      for (let lz = -117; lz <= -101; lz += 4) {
        for (const lx of [55, 75]) g.add(makeChochin(lx, 8.2, lz, 2.0, lz % 8 === 1));
      }
      g.add(makeByobu(50.5, -104, Math.PI * 0.25, 4, 2.6));
      g.add(makeByobu(79.5, -104, -Math.PI * 0.25, 4, 2.6));
      // A torii standing INSIDE the entrance atrium, straddling the walk from
      // the door to the gold-nugget plinth. This is the piece that decides what
      // the room is the moment you step through the door — the lanterns and the
      // screens are dressing on a hall that already announced itself.
      g.add(makeTorii(65, -114, 0, 11, 8.5));
      // Stone lanterns flanking the plinth, and a pair at the stair foot.
      for (const [lx, lz] of [[60, -107], [70, -107], [56, -106], [56, -122]] as const) {
        g.add(makeStoneLantern(lx, lz, 1.15));
      }
      // Scrolls on the two atrium side walls, hung above the byōbu.
      for (const [kx, kz, kry] of [[48.9, -110, Math.PI / 2], [81.1, -110, -Math.PI / 2]] as const) {
        const k = makeKakejiku(Math.abs(kz) % 4); k.position.set(kx, 5.2, kz); k.rotation.y = kry; g.add(k);
      }
    }
  }

  // ── GO-KART VENUE: "Apex Indoor Karting" (immersive multi-level track) ────
  // Real-world scale: multi-level indoor facilities run 40-90k sq ft with
  // 9-14m clear heights (RPM Raceway / Andretti class) — this barn is
  // 72 x 169 x 18 (~131k sq ft), v4: deepened again and raised a storey so a
  // THREE-level track fits (ground / deck y6 / top deck y11) with real
  // clearance over the lower passes. The 18u ceiling is what makes the top
  // deck legal — at 15 the upper ribbon had no headroom under the trusses.
  {
    const x0 = 84, x1 = 156, z0 = -268, z1 = -99, h = 18, dc = 97;
    const wall = new THREE.MeshStandardMaterial({ color: isAnime() ? PLASTER_ASH : 0x1f2228, roughness: 0.85, metalness: isAnime() ? 0.05 : 0.25 });
    // No floor, no plank ceiling, no rail. This is a working facility with a
    // drivable ribbon laid over its slab and an 18 m truss roof — timber boards
    // and a lintel rail would be a stage set pretending to be a kart barn, and
    // the floor overlay would fight the track surface for depth. The anime pass
    // dresses it as a Japanese circuit instead (below), which is what it is.
    stripShell(g, addCollider, x0, x1, z0, z1, h, wall, dc, 6, 1, { floor: "none", ceiling: false, rail: false });
    frontSign(g, "🏁 APEX KARTING", "#2bffd0", dc, h, z1);
    stripExitSign(g, dc, z1, h);
    stripAutoDoor(g, doors, dc, 6, z1, h);
    // Street facade: cool clerestory windows + a teal roofline tube tying into
    // the side-edge strips, so the kart barn reads lit from the boulevard.
    for (const wx of [90, 106, 122, 136, 150]) facadeWindow(g, wx, 6.1, -98.74, 7, 1.6, 1);
    neonTube(g, 120, 7.7, -98.66, 70, 0.16, 0.12, 0x2bffd0);
    // Reception desk + staff just inside the entrance, sited clear of the
    // doorway (x[94,100]) — centred at 102 it overhung the opening you walk
    // through. KART_DESK carries the position; keep the two in step.
    const dx = KART_DESK.x;
    const desk = new THREE.Mesh(new THREE.BoxGeometry(5, 1.1, 1.2), GLOSS_TOP); desk.position.set(dx, 0.55, -101.6); g.add(desk); addCollider(dx - KART_DESK.halfW, dx + KART_DESK.halfW, -102.2, -101); stripPatron(g, { skin: 4, hair: 4, shirt: 6, hat: 2 }, dx, -100.6, Math.PI);
    // Reception rents karts (see KART_DESK) — the pit lane is right across the
    // hall now, so the desk needs to advertise that you can start from here.
    const rentSign = makeStaticSign("🏁 RENT A KART", "#2bffd0", true, true, 0.5);
    rentSign.position.set(dx, 3.2, -101.0); g.add(rentSign);
    // Multi-level DRIVABLE track (ground oval + elevated inner deck with an
    // over/under, neon rail toppers, start gantry, pit karts) — karting.ts.
    // The old flat asphalt loop / infield collider / static karts are gone:
    // the floor stays walkable and the pit karts are mountable (E to drive).
    const kartBuilt = buildKartTrack(g);
    setKartWorld(kartBuilt);
    // Hall dressing (pit garages, jumbotron, banners, gantry, marshals) — takes
    // the built track so every placement is clearance-checked against the ribbon.
    buildApexVenue(g, addCollider, kartBuilt.track);
    // Tiered grandstand along the new back wall (faces the south straight at
    // z≈-260; front row stays clear of the ribbon edge). Five rows now — the
    // deeper hall gives room for a stand that reads as a real venue.
    for (let r = 0; r < 5; r++) { const bench = new THREE.Mesh(new THREE.BoxGeometry(34, 0.5, 1.2), new THREE.MeshStandardMaterial({ color: 0x2b2f36, roughness: 0.8 })); bench.position.set(122, 0.4 + r * 0.7, -265.6 + r * 1.3); g.add(bench); }
    // Spectators on the stands + a mechanic by the tyre wall.
    for (const [sx, r] of [[108, 1], [114, 3], [122, 2], [130, 0], [136, 4], [144, 2]] as const) { const a = buildAvatar({ skin: sx % 7, hair: 3, shirt: sx % 8 }, { shadows: false }); a.position.set(sx, 0.65 + r * 0.7, -265.4 + r * 1.3); g.add(a); }
    stripPatron(g, { skin: 2, hair: 0, shirt: 1, hat: 5 }, 92, -120, Math.PI / 2);
    stripBathroom(scene, addCollider, bathrooms, 84, 90.5, -114, -108.5, h); // walls to the karting roof
    for (const nx of [84.3, 155.7]) { const n = new THREE.Mesh(new THREE.BoxGeometry(0.15, 0.3, 164), emissive(0x2bffd0, 1.2)); n.position.set(nx, 14.5, -183.5); g.add(n); }
    // Anime: a matsuri circuit. Lantern runs down both flanks and over the
    // grandstand, hung at 4.4-4.6 — above a kart, below the y=6 deck, and hard
    // against the walls where no ribbon runs. Deliberately NO torii in here:
    // the only places one would read are over the entrance walk and the pit
    // mouth, and both are places the drivable ribbon can pass, which would put
    // a post in a kart's path. Nothing here has a collider or a waypoint.
    if (isAnime()) {
      for (let lz = -112; lz >= -260; lz -= 6) {
        for (const lx of [85.4, 154.6]) g.add(makeChochin(lx, 4.4, lz, 1.6, lz % 12 === 0));
      }
      for (let lx = 106; lx <= 138; lx += 4) g.add(makeChochin(lx, 4.6, -262, 1.5, true));
      g.add(makeByobu(88, -103, Math.PI * 0.2, 4, 2.6));
    }
    for (const [lx, lz] of [[98, -122], [123, -122], [148, -122], [98, -162], [123, -162], [148, -162], [98, -202], [123, -202], [148, -202], [98, -242], [123, -242], [148, -242]] as const) stripLight(g, lx, h - 1, lz, 0xcfe6ff, 6, 54);
  }

  // ── MOVIE THEATER: "The Starlite" (classic single-screen cinema) — NORTH side of
  //    the boulevard against the casino's west flank, directly across the street
  //    from the bank (a short walk from the courtyard gate, no crossing needed).
  //    Fronts the north sidewalk at z=-60 with the door facing SOUTH (front=-1).
  //    Front of house: box office + concession stand/bar; back of house: one large
  //    auditorium behind a full dividing wall (screen on the north wall). ──
  {
    const x0 = -74, x1 = -48, z0 = -60, z1 = -10, h = 9, dc = -61;
    const AUD = -38;    // lobby (south of) / auditorium (north of) dividing wall
    const wall = new THREE.MeshStandardMaterial({ color: isAnime() ? PLASTER_DARK : 0x2a151b, roughness: 0.85 });
    // The block west of the casino has no ground of its own — pave the whole lot
    // (under the building + the service alley to the casino wall at x=-44), and
    // fence the back-lot flanks so walkers can't stroll off into the empty backdrop.
    const lot = new THREE.Mesh(new THREE.PlaneGeometry(34, 56), new THREE.MeshStandardMaterial({ color: 0x1c1c22, roughness: 0.95 }));
    lot.rotation.x = -Math.PI / 2; lot.position.set(-61, 0.012, -36); lot.receiveShadow = true; g.add(lot);
    for (const [fx0, fx1] of [[-78, -74], [-48, -44]] as const) {
      const f = new THREE.Mesh(new THREE.BoxGeometry(fx1 - fx0, 2.2, 0.4), wall);
      f.position.set((fx0 + fx1) / 2, 1.1, z1); g.add(f); addCollider(fx0, fx1, z1 - 0.2, z1 + 0.2);
    }
    stripShell(g, addCollider, x0, x1, z0, z1, h, wall, dc, 5, -1, { floor: "boards" });
    frontSign(g, "🎬 THE STARLITE", "#ff4f6a", dc, h, z0, -1);
    const nowShowing = makeStaticSign("NOW SHOWING • OCEAN'S 21", "#ffd23b", true, true, 0.45);
    nowShowing.position.set(dc, h - 2.4, z0 - 0.25); g.add(nowShowing); // marquee board under the blade sign
    stripExitSign(g, dc, z0, h, -1);
    stripAutoDoor(g, doors, dc, 5, z0, h, 0, -1);
    // Street facade (faces SOUTH): backlit one-sheet poster cases, warm box-office
    // windows flanking the door, and a bulb-strip glow under the NOW SHOWING board.
    for (const [px, pv] of [[-71.5, 0], [-68.6, 1], [-53.4, 2], [-50.5, 0]] as const) {
      const frame = new THREE.Mesh(new THREE.BoxGeometry(2.0, 2.9, 0.14), STRIP_FIX_MAT);
      frame.position.set(px, 3.1, -60.28); g.add(frame);
      const sheet = new THREE.Mesh(new THREE.PlaneGeometry(1.7, 2.6), posterMat(pv));
      sheet.rotation.y = Math.PI; sheet.position.set(px, 3.1, -60.37); g.add(sheet);
    }
    facadeWindow(g, -65.6, 2.5, -60.29, 3.2, 2.2, 0, Math.PI);
    facadeWindow(g, -56.4, 2.5, -60.29, 3.2, 2.2, 0, Math.PI);
    neonTube(g, dc, 5.6, -60.34, 11, 0.14, 0.12, 0xffd23b);

    // ── LOBBY (z < AUD): red carpet + box office (east wall) + concession (west) ──
    // Raised clear of the anime floor boards laid at 0.05 by stripShell — at the
    // old 0.055 the two planes were 5 mm apart and z-fought across the lobby.
    const carpet = new THREE.Mesh(new THREE.PlaneGeometry(25.4, 21.2), new THREE.MeshStandardMaterial({ color: 0x431019, roughness: 0.95 }));
    carpet.rotation.x = -Math.PI / 2; carpet.position.set(dc, 0.1, -49); carpet.receiveShadow = true; g.add(carpet);
    // Box office: a proper booth against the EAST wall — counter with the attendant
    // behind it and the sign mounted flat on the wall above (readable as you walk
    // in and look right), with a velvet-rope queue lane out front.
    const tdesk = new THREE.Mesh(new THREE.BoxGeometry(1.2, 1.1, 6), DARK_WOOD); tdesk.position.set(-50.8, 0.55, -49); g.add(tdesk); addCollider(-51.4, -50.2, -52, -46);
    const tdeskTop = new THREE.Mesh(new THREE.BoxGeometry(1.5, 0.12, 6.4), GLOSS_TOP); tdeskTop.position.set(-50.8, 1.16, -49); g.add(tdeskTop);
    const boxSign = makeStaticSign("🎟 BOX OFFICE", "#ffd23b", false, true, 0.45); boxSign.position.set(-48.4, 3.6, -49); g.add(boxSign); // flat on the east wall, faces the lobby
    stripPatron(g, { skin: 1, hair: 4, shirt: 3, hat: 2 }, -49.5, -49, -Math.PI / 2); // attendant behind the counter, facing the queue
    for (const pz of [-46.5, -49, -51.5]) { // brass stanchions + velvet ropes (low props — no collider)
      const post = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.05, 1.0, 8), GOLD); post.position.set(-53.4, 0.5, pz); g.add(post);
      const base = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.16, 0.04, 10), GOLD); base.position.set(-53.4, 0.02, pz); g.add(base);
    }
    for (const pz of [-47.75, -50.25]) { const rope = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.06, 2.2), VELVET); rope.position.set(-53.4, 0.92, pz); g.add(rope); }
    // Concession stand + bar down the west wall: counter, stools, back bar with lit
    // bottles, a popcorn machine + soda fountain behind the counter, and a menu board.
    const cess = new THREE.Mesh(new THREE.BoxGeometry(0.9, 1.1, 10), DARK_WOOD); cess.position.set(-69.8, 0.55, -47); g.add(cess); addCollider(-70.25, -69.35, -52, -42);
    const cessTop = new THREE.Mesh(new THREE.BoxGeometry(0.9, 0.12, 10), GLOSS_TOP); cessTop.position.set(-69.8, 1.16, -47); g.add(cessTop);
    const backbar = new THREE.Mesh(new THREE.BoxGeometry(0.4, 2.4, 9), DARK_WOOD); backbar.position.set(-73.35, 1.5, -47); g.add(backbar);
    for (let i = 0; i < 8; i++) { const b = new THREE.Mesh(new THREE.CylinderGeometry(0.1, 0.1, 0.6, 6), emissive([0xffd23b, 0x6fae4f, 0xff4f6a][i % 3], 0.3)); b.position.set(-73.15, 2.0, -50.5 + i * 1.0); g.add(b); }
    { // popcorn machine: red cabinet + warm-lit glass hopper (the lobby's signature glow)
      const pop = new THREE.Mesh(new THREE.BoxGeometry(1.1, 0.9, 1.0), new THREE.MeshStandardMaterial({ color: 0x8a1f1f, roughness: 0.6 })); pop.position.set(-72.3, 0.45, -43.2); g.add(pop);
      const hopper = new THREE.Mesh(new THREE.BoxGeometry(1.0, 0.9, 0.9), emissive(0xffc76a, 0.6)); hopper.position.set(-72.3, 1.35, -43.2); g.add(hopper);
      const lid = new THREE.Mesh(new THREE.BoxGeometry(1.2, 0.15, 1.1), new THREE.MeshStandardMaterial({ color: 0x8a1f1f, roughness: 0.6 })); lid.position.set(-72.3, 1.87, -43.2); g.add(lid);
      const soda = new THREE.Mesh(new THREE.BoxGeometry(1.5, 1.2, 0.7), CHROME); soda.position.set(-72.3, 0.6, -46.2); g.add(soda);
      for (let i = 0; i < 4; i++) { const tap = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.3, 0.1), emissive([0xff4f6a, 0x2bd0ff, 0x6fae4f, 0xffd23b][i], 0.5)); tap.position.set(-71.95, 1.35, -46.68 + i * 0.32); g.add(tap); }
    }
    stripPatron(g, { skin: 5, hair: 2, shirt: 0, hat: 2 }, -71.4, -47, Math.PI / 2); // concession bartender, facing the lobby
    for (const sz of [-44, -47, -50]) { const s = makeStool(); s.position.set(-68.6, 0, sz); g.add(s); }
    const menu = makeStaticSign("🍿 SNACKS • BAR", "#ffd23b", false, false, 0.5); menu.position.set(-73.3, 4.4, -47); g.add(menu);
    // Lit movie posters on the east wall flanking the box office (facing the lobby).
    for (const [pz, title, col] of [[-41.5, "OCEAN'S 21", "#ff4f6a"], [-44.5, "THE HIGH ROLLER", "#2bd0ff"], [-55, "SNAKE EYES 3", "#2bff7a"]] as const) {
      const frame = new THREE.Mesh(new THREE.BoxGeometry(0.08, 2.6, 1.9), new THREE.MeshStandardMaterial({ color: 0x0d0e12, roughness: 0.5, metalness: 0.4 })); frame.position.set(-48.35, 3.0, pz); g.add(frame);
      const ps = makeStaticSign(title, col, false, true, 0.34); ps.position.set(-48.45, 3.4, pz); g.add(ps);
    }
    // Neon accents flanking the entrance (the west one shortened clear of the
    // restroom's full-height wall) + leafy corners, like the other venues.
    for (const [nx, len, col] of [[-65.2, 3, 0xff4f6a], [-55, 7, 0xffd23b]] as const) { const n = new THREE.Mesh(new THREE.BoxGeometry(0.2, 0.3, len), emissive(col, 1.3)); n.position.set(nx, 7, -59.2); n.rotation.y = Math.PI / 2; g.add(n); }
    g.add(makePlant(-66, -58.6)); g.add(makePlant(-56, -58.6));
    stripPatron(g, { skin: 3, hair: 6, shirt: 5, pants: 1 }, -59, -45, 0.3);   // lobby couple chatting
    stripPatron(g, { skin: 0, hair: 1, shirt: 2, pants: 3 }, -57.8, -45, -0.5);
    stripLight(g, dc, 6.8, -56, 0xffd8a0, 6, 40, h); stripLight(g, dc, 6.8, -43, 0xffd8a0, 5, 38, h);
    stripBathroom(scene, addCollider, bathrooms, -73.7, -67.2, -59.5, -54, h, 0, 5.2); // lobby restroom (raised suspended ceiling)

    // ── AUDITORIUM (z > AUD): dividing wall with a centre-aisle doorway ──
    stripWallSeg(g, addCollider, x0, AUD, -64, AUD, h, wall);
    stripWallSeg(g, addCollider, -58, AUD, x1, AUD, h, wall);
    const HDR = 3.4; // doorway opening height
    const hdrA = new THREE.Mesh(new THREE.BoxGeometry(6, h - HDR, 0.45), wall); hdrA.position.set(dc, (HDR + h) / 2, AUD); g.add(hdrA);
    const scrSign = makeStaticSign("🎬 SCREEN 1", "#ffd23b", true, true, 0.5); scrSign.position.set(dc, 4.3, AUD - 0.3); g.add(scrSign);   // lobby side
    const audExit = makeStaticSign("EXIT", "#33ff66", true, false, 0.42); audExit.position.set(dc, 4.0, AUD + 0.3); g.add(audExit);        // auditorium side
    bathrooms.stripRooms.push({ minX: x0, maxX: x1, minZ: AUD, maxZ: z1, ceil: h, floor: 0 }); // clamp the camera inside the hall
    // The big screen on the north wall: bezel + a true 16:9 picture, red velvet
    // curtains + valance, and a low stage lip (collider keeps walkers off it).
    const bezel = new THREE.Mesh(new THREE.BoxGeometry(14.2, 8.2, 0.25), new THREE.MeshStandardMaterial({ color: 0x0a0b10, roughness: 0.6 })); bezel.position.set(dc, 4.3, -10.35); g.add(bezel);
    const movie = new THREE.Mesh(new THREE.PlaneGeometry(12.8, 7.2), new THREE.MeshBasicMaterial({ map: movieTexture() })); movie.position.set(dc, 4.3, -10.49); movie.rotation.y = Math.PI; g.add(movie);
    for (const cx of [-68.8, -53.2]) { const cur = new THREE.Mesh(new THREE.BoxGeometry(2.4, 8.6, 0.7), VELVET); cur.position.set(cx, 4.3, -10.7); g.add(cur); }
    const valance = new THREE.Mesh(new THREE.BoxGeometry(18.4, 1.2, 0.7), VELVET); valance.position.set(dc, 8.35, -10.7); g.add(valance);
    const lip = new THREE.Mesh(new THREE.BoxGeometry(16, 0.5, 2.2), DARK_WOOD); lip.position.set(dc, 0.25, -11.9); g.add(lip); addCollider(-69, -53, -13, -10.8);
    // Projector high on the lobby wall + a soft volumetric beam onto the screen.
    const proj = new THREE.Mesh(new THREE.BoxGeometry(1.3, 0.9, 1.5), new THREE.MeshStandardMaterial({ color: 0x14161c, roughness: 0.5, metalness: 0.4 })); proj.position.set(dc, 7.2, -37.1); g.add(proj);
    const lens = new THREE.Mesh(new THREE.CylinderGeometry(0.14, 0.14, 0.25, 10), emissive(0xcfe0ff, 1.2)); lens.rotation.x = Math.PI / 2; lens.position.set(dc, 7.1, -36.25); g.add(lens);
    const beam = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 3.4, 24.5, 14, 1, true),
      new THREE.MeshBasicMaterial({ color: 0xbfd4ff, transparent: true, opacity: 0.055, blending: THREE.AdditiveBlending, depthWrite: false, side: THREE.DoubleSide }));
    beam.rotation.x = -Math.PI / 2 + 0.1; beam.position.set(dc, 5.7, -23.6); g.add(beam);
    // Seating faces the screen (+z): two flat front rows (sittable — see scene.ts
    // SEATS) + three tiered riser rows behind, split around the centre aisle.
    const CHAIR_XS = [-72, -69.8, -67.6, -65.4, -56.6, -54.4, -52.2, -50];
    for (const rz of [-15, -18]) for (const sx of CHAIR_XS) { const ch = makeChair(); ch.position.set(sx, 0, rz); g.add(ch); }
    const riser = new THREE.MeshStandardMaterial({ color: 0x241318, roughness: 0.9 });
    for (const [rz, ry] of [[-21.5, 0.4], [-25, 0.8], [-28.5, 1.2]] as const) {
      for (const [rx0, rx1] of [[-73.3, -63.2], [-58.8, -48.7]] as const) {
        const t = new THREE.Mesh(new THREE.BoxGeometry(rx1 - rx0, ry, 3.4), riser); t.position.set((rx0 + rx1) / 2, ry / 2, rz); g.add(t);
        addCollider(rx0, rx1, rz - 1.7, rz + 1.7);
      }
      for (const sx of CHAIR_XS) { const ch = makeChair(); ch.position.set(sx, ry, rz); g.add(ch); }
    }
    // Aisle guide lights running down to the front rows.
    for (let az = -35; az <= -15; az += 5) for (const ax of [-62.9, -59.1]) { const gl = new THREE.Mesh(new THREE.BoxGeometry(0.15, 0.05, 0.5), emissive(0xffb46a, 0.9)); gl.position.set(ax, 0.07, az); g.add(gl); }
    // House lighting is deliberately fixture-free (no ceiling pendants in the hall):
    // glowing wall sconces + a bare pooled light by the screen so the picture reads
    // as the light source.
    for (const sx of [-73.5, -48.5]) for (const sz of [-14, -23, -32]) { const sc = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.9, 0.35), emissive(0xff9a5a, 0.7)); sc.position.set(sx, 5, sz); g.add(sc); }
    const glow = new THREE.PointLight(0xbfd8ff, 5, 34, 2); glow.position.set(dc, 5.5, -14); glow.userData.roomLight = true; g.add(glow);
    // A few movie-goers: standing on the risers (facing the screen) + an usher.
    for (const [px, pz, py] of [[-69.8, -25, 0.8], [-52.2, -21.5, 0.4], [-65.4, -28.5, 1.2]] as const) {
      const a = buildAvatar({ skin: Math.floor(-px) % 7, hair: Math.floor(-pz) % 8, shirt: Math.floor(-px) % 8 }, { shadows: false }); a.position.set(px, py, pz); g.add(a);
    }
    stripPatron(g, { skin: 2, hair: 1, shirt: 4, hat: 2 }, -57.5, -36.3, Math.PI); // usher by the aisle mouth
    // Anime: the neighbourhood picture house. A noren over the auditorium
    // doorway, lanterns down the lobby, and scrolls where the one-sheets hang —
    // the lobby is the only part a walker spends time in with the lights up.
    if (isAnime()) {
      g.add(makeNoren(dc, 3.3, AUD - 0.25, 5.4, 1.3, 0, 6));   // lobby side of the auditorium door
      for (const lz of [-44, -48, -52, -56]) {
        for (const lx of [-71.5, -50.5]) g.add(makeChochin(lx, 4.2, lz, 1.5, lz % 8 === 0));
      }
      const k = makeKakejiku(2); k.position.set(-48.6, 3.6, -52); k.rotation.y = -Math.PI / 2; g.add(k);
      g.add(makeByobu(-71.5, -57.5, Math.PI * 0.15, 3, 2.4));
    }
  }

  // A few pedestrians out on the strip sidewalk (kept clear of the cross-street mouth).
  for (const [px, pz, ry] of [[-20, -97, 0], [18, -96, Math.PI], [30, -97, 0], [55, -95, Math.PI], [80, -97, 0], [-55, -63, Math.PI / 2], [-35, -91, Math.PI / 2], [62, -91, -Math.PI / 2]] as const) stripPatron(g, { skin: Math.abs(px) % 7, hair: Math.abs(pz) % 8, shirt: Math.abs(px) % 8, pants: Math.abs(px) % 5 }, px, pz, ry);

  scene.add(g);
}

// Dev: builds the Vegas Blvd venues once at construction — a hot patch can't
// rebuild them, and a partial swap leaves this module bound to stale versions
// of the builders it imports. Force a full reload (see karting.ts).
if (import.meta.hot) import.meta.hot.accept(() => { window.location.reload(); });
