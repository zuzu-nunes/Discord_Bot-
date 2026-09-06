import * as THREE from "three";
import { floorBaseY } from "../layout";
import { markShared } from "../sharedResources";
import { NUGGET_Y1 } from "../stations";
import { setAniso } from "../textureQuality";
import { emissive } from "./materials";
import { AlarmHandles } from "./types";

// ── Strobe light cones ───────────────────────────────────────────────────────
// A translucent additive cone of light bursting out of each strobe lens while the
// alarm flashes. Tagged userData.alarmLens so the scene's updateAlarm() toggles it
// with the same ~2 Hz on/off + per-zone gating as the lens overlays — no extra
// per-frame logic, and fully hidden (zero cost) while no alarm is live. One shared
// unit geometry + material across every appliance (transparent → skipped by the
// static merge; userData.shared → skipped by disposeGroup).
export const STROBE_CONE_GEO = new THREE.ConeGeometry(1, 1, 12, 1, true); // unit cone, apex at +y
STROBE_CONE_GEO.userData.shared = true;

export const STROBE_CONE_MAT = new THREE.MeshBasicMaterial({
  color: 0xfff2e0, transparent: true, opacity: 0.18, blending: THREE.AdditiveBlending,
  depthWrite: false, side: THREE.DoubleSide,
});
STROBE_CONE_MAT.userData.shared = true;
/** Downward wall-throw tilt of a wall/outdoor strobe's cone (radians). */

/** Downward wall-throw tilt of a wall/outdoor strobe's cone (radians). */
export const STROBE_CONE_TILT = 0.35;

export function makeStrobeCone(len: number, r: number): THREE.Mesh {
  const cone = new THREE.Mesh(STROBE_CONE_GEO, STROBE_CONE_MAT);
  cone.scale.set(r, len, r);
  cone.visible = false;            // hidden until the alarm flashes
  cone.userData.alarmLens = true;  // flashed by the scene with the lens overlays
  cone.userData.strobeCone = true; // suppressed entirely by the "Reduce strobing" setting
  return cone;
}
/** Wall-mounted variant: apex parked AT the lens point (lx, ly, lz on the device's
 *  local +z face), opening outward (+z) and tilted down like a real strobe's throw. */

/** Wall-mounted variant: apex parked AT the lens point (lx, ly, lz on the device's
 *  local +z face), opening outward (+z) and tilted down like a real strobe's throw. */
export function wallStrobeCone(lx: number, ly: number, lz: number, len = 2.4, r = 1.0): THREE.Mesh {
  const cone = makeStrobeCone(len, r);
  cone.rotation.x = STROBE_CONE_TILT - Math.PI / 2; // apex points back at the lens
  cone.position.set(lx, ly - Math.sin(STROBE_CONE_TILT) * len / 2, lz + Math.cos(STROBE_CONE_TILT) * len / 2);
  return cone;
}

// Real CSM appliance/sign textures (System Sensor / Wheelock / Fire-Lite / Polara /
// MUTCD signs), served from /textures/csm/. Cached + sRGB.
export const _csmTexCache = new Map<string, THREE.Texture>();

export function csmTex(file: string): THREE.Texture {
  let t = _csmTexCache.get(file);
  if (!t) {
    t = new THREE.TextureLoader().load(`/textures/csm/${file}`);
    t.colorSpace = THREE.SRGBColorSpace; setAniso(t);
    _csmTexCache.set(file, t);
  }
  return t;
}

// Shared faceplate material per CSM texture (so all faces using it merge into one
// draw). alphaTest (no `transparent`) keeps it opaque + gives sign cutouts.
export const _csmMatCache = new Map<string, THREE.MeshStandardMaterial>();

export function csmFaceMat(file: string): THREE.MeshStandardMaterial {
  let m = _csmMatCache.get(file);
  if (!m) { m = new THREE.MeshStandardMaterial({ map: csmTex(file), roughness: 0.5, metalness: 0.0, alphaTest: 0.5 }); m.userData.shared = true; _csmMatCache.set(file, m); }
  return m;
}

// Like csmFaceMat but CROPPED to a UV sub-rect (MC px 0..16, v top-down) — for device
// fronts whose model UV excludes a surrounding texture margin, so the face fills with
// no border. Cached per (file, uv).
export function csmCroppedMat(file: string, uv: [number, number, number, number]): THREE.MeshStandardMaterial {
  const key = `${file}|${uv.join(",")}`;
  let m = _csmMatCache.get(key);
  if (!m) {
    const t = csmTex(file).clone();
    t.offset.set(uv[0] / 16, 1 - uv[3] / 16);
    t.repeat.set((uv[2] - uv[0]) / 16, (uv[3] - uv[1]) / 16);
    t.needsUpdate = true;
    m = new THREE.MeshStandardMaterial({ map: t, roughness: 0.5, metalness: 0.0, alphaTest: 0.5 });
    m.userData.shared = true; // module-cached shared faceplate — never dispose (skips its cloned map too)
    _csmMatCache.set(key, m);
  }
  return m;
}

// Strobe-lens flash overlay placement, computed from each CSM model's strobe-lens
// FRONT-FACE UV (MC px, 0..16, V top-down) mapped onto the square device-front plane
// (side STROBE_FACE). x = (u/16-0.5)·S, y = (0.5-v/16)·S, w/h = (Δu|Δv)/16·S.
export const STROBE_FACE = 0.66; // square plane (texture is 16×16)

export function lensFromUV(u1: number, v1: number, u2: number, v2: number): { x: number; y: number; w: number; h: number } {
  const cu = (u1 + u2) / 2, cv = (v1 + v2) / 2;
  return { x: (cu / 16 - 0.5) * STROBE_FACE, y: (0.5 - cv / 16) * STROBE_FACE, w: ((u2 - u1) / 16) * STROBE_FACE, h: ((v2 - v1) / 16) * STROBE_FACE };
}

export const STROBE_LENS: Record<string, { x: number; y: number; w: number; h: number }> = {
  "spectralert_horn_strobe_red.png": lensFromUV(6.0, 6.75, 10.27, 11.28),    // SpectrAlert: round-ish, lower-centre
  "wheelock_et70_red.png": lensFromUV(6.0, 1.625, 9.125, 14.375),            // ET70: tall narrow vertical
  "wheelock_et70wp_red.png": lensFromUV(2.75, 4.375, 13.02, 7.16),           // ET70WP: wide horizontal, upper
  default: lensFromUV(6.0, 6.75, 10.27, 11.28),
};

// Device-front body UV per texture (MC px) — crop the face to the appliance so the
// surrounding texture margin doesn't show as a border. Only textures whose model body
// UV isn't the full 0..16 need an entry (ET70/ceiling textures are full → omitted).
export const STROBE_BODY_UV: Record<string, [number, number, number, number]> = {
  "spectralert_horn_strobe_red.png": [1.75, 1.375, 14.32344, 14.56719],
};

/** A wall horn/strobe high on a wall — a CSM appliance texture (default: System
 *  Sensor SpectrAlert Advance) on a thin red backing, with a strobe-lens flash
 *  overlay sized/placed per STROBE_LENS that's hidden until the alarm sounds. */

/** A wall horn/strobe high on a wall — a CSM appliance texture (default: System
 *  Sensor SpectrAlert Advance) on a thin red backing, with a strobe-lens flash
 *  overlay sized/placed per STROBE_LENS that's hidden until the alarm sounds. */
export function makeStrobe(x: number, z: number, rotY: number, floor = 0, appY = 6.6, faceTex = "spectralert_horn_strobe_red.png"): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, floorBaseY(floor), z);
  g.rotation.y = rotY;
  const baseY = appY; // appliance height up the wall (override for multi-floor strip buildings)
  const S = STROBE_FACE;
  const housing = new THREE.Mesh(new THREE.BoxGeometry(S, S, 0.1), ALARM_RED);
  housing.position.set(0, baseY, 0.05);
  g.add(housing);
  const bodyUV = STROBE_BODY_UV[faceTex];
  const face = new THREE.Mesh(new THREE.PlaneGeometry(S, S), bodyUV ? csmCroppedMat(faceTex, bodyUV) : csmFaceMat(faceTex));
  face.position.set(0, baseY, 0.101);
  g.add(face);
  // Strobe-lens flash overlay sized + placed from the model's lens UV; flashes on alarm.
  const L = STROBE_LENS[faceTex] ?? STROBE_LENS.default;
  const lens = new THREE.Mesh(new THREE.PlaneGeometry(L.w, L.h), alarmLensMat());
  lens.position.set(L.x, baseY + L.y, 0.104);
  lens.visible = false; // hidden until the alarm flashes
  lens.userData.alarmLens = true; // collected by the scene so it can flash on alarm
  g.add(lens);
  g.add(wallStrobeCone(L.x, baseY + L.y, 0.11)); // light cone bursting from the lens
  return g;
}

/** Wheelock ET70WP weatherproof speaker-strobe — modeled per the CSM block: a 12×12×4
 *  red body (back AGAINST the wall, protruding forward) + a LARGE protruding strobe bar
 *  on the upper front, textured from the strobe UV region of the same texture. The flash
 *  lens sits on the bar. Mount at the wall surface (local z=0 is the back). */

/** Wheelock ET70WP weatherproof speaker-strobe — modeled per the CSM block: a 12×12×4
 *  red body (back AGAINST the wall, protruding forward) + a LARGE protruding strobe bar
 *  on the upper front, textured from the strobe UV region of the same texture. The flash
 *  lens sits on the bar. Mount at the wall surface (local z=0 is the back). */
export function makeET70WP(x: number, z: number, rotY: number, floor = 0, appY = 6.6): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, floorBaseY(floor), z);
  g.rotation.y = rotY;
  const tex = "wheelock_et70wp_red.png";
  const S = STROBE_FACE; // body front 0.66 (12 MC units)
  const D = 0.22;        // body depth (4 MC); back at local z=0 (against the wall), protrudes to +z
  const body = new THREE.Mesh(new THREE.BoxGeometry(S, S, D), ALARM_RED);
  body.position.set(0, appY, D / 2); g.add(body);
  // Body front textured from the model's body UV [1.125,1.625,14.57,14.69] (cropped to
  // the appliance, no surrounding margin) so it fills the face — no border.
  const bodyTex = csmTex(tex).clone();
  bodyTex.offset.set(1.125 / 16, 1 - 14.69219 / 16);
  bodyTex.repeat.set((14.57344 - 1.125) / 16, (14.69219 - 1.625) / 16);
  bodyTex.needsUpdate = true;
  const face = new THREE.Mesh(new THREE.PlaneGeometry(S, S), new THREE.MeshStandardMaterial({ map: bodyTex, roughness: 0.5, alphaTest: 0.5 }));
  face.position.set(0, appY, D + 0.004); g.add(face);
  // Protruding strobe bar (upper-front), textured from the strobe UV region [2.75,4.375,13.02,7.16].
  const sTex = csmTex(tex).clone();
  sTex.offset.set(2.75 / 16, 1 - 7.16016 / 16);
  sTex.repeat.set((13.02344 - 2.75) / 16, (7.16016 - 4.375) / 16);
  sTex.needsUpdate = true;
  const barMat = new THREE.MeshStandardMaterial({ map: sTex, roughness: 0.35, metalness: 0.0 });
  const barW = 0.55, barH = 0.165, barD = 0.22, barY = appY + 0.12; // upper (MC Y centre 12.2 vs body 10)
  const bar = new THREE.Mesh(new THREE.BoxGeometry(barW, barH, barD), barMat);
  bar.position.set(0, barY, D + barD / 2); g.add(bar);
  // Strobe-bar flash lenses on EVERY outward-facing side of the protruding bar
  // (front + top + bottom + both ends) so it flashes from any viewing angle, not
  // just head-on. All tagged so the scene flashes them together on alarm.
  const cz = D + barD / 2; // bar centre Z
  const addLens = (w: number, h: number, px: number, py: number, pz: number, rx: number, ry: number) => {
    const l = new THREE.Mesh(new THREE.PlaneGeometry(w, h), alarmLensMat());
    l.position.set(px, py, pz); l.rotation.set(rx, ry, 0);
    l.visible = false; l.userData.alarmLens = true; g.add(l);
  };
  addLens(barW - 0.04, barH - 0.03, 0, barY, D + barD + 0.004, 0, 0);                 // front (+z)
  addLens(barW - 0.04, barD - 0.03, 0, barY + barH / 2 + 0.004, cz, -Math.PI / 2, 0); // top (+y)
  addLens(barW - 0.04, barD - 0.03, 0, barY - barH / 2 - 0.004, cz, Math.PI / 2, 0);  // bottom (-y)
  addLens(barD - 0.03, barH - 0.03, -barW / 2 - 0.004, barY, cz, 0, -Math.PI / 2);    // left end (-x)
  addLens(barD - 0.03, barH - 0.03, barW / 2 + 0.004, barY, cz, 0, Math.PI / 2);      // right end (+x)
  g.add(wallStrobeCone(0, barY, D + barD, 2.8, 1.2)); // light cone off the strobe bar (bigger outdoor throw)
  return g;
}

/** A ceiling-mounted horn/strobe for open areas — red base under the ceiling,
 *  clear strobe lens facing down. */

/** A ceiling-mounted horn/strobe for open areas — red base under the ceiling,
 *  clear strobe lens facing down. */
export function makeCeilingStrobe(x: number, z: number, floor = 0, ceilY = 8.55, faceTex = "ceiling_horn_strobe_red.png"): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, floorBaseY(floor), z);
  const y = ceilY;
  // Shallow red puck body between the slab and the face texture. The face used to
  // float 0.01 under the ceiling as a bare quad (CSM appliances are depthless in
  // MC) — but GTAO reads a depthless quad hovering against a parallel surface as
  // a floating rectangle and paints a boxy dark halo on the slab around it ("black
  // rectangle behind the alarm", extra blocky at half-res AO). A real body turns
  // that into a round contact shadow hugging a mounted device.
  const puck = new THREE.Mesh(new THREE.CylinderGeometry(0.3, 0.33, 0.07, 18), ALARM_RED);
  puck.position.y = y - 0.035;
  g.add(puck);
  // Down-facing device face (circular via alpha cutout) on the puck's underside.
  const disc = new THREE.Mesh(new THREE.PlaneGeometry(0.72, 0.72), csmFaceMat(faceTex));
  disc.rotation.x = Math.PI / 2; // face down
  disc.position.y = y - 0.075;
  // Centered strobe-lens flash overlay (flat, just below the face).
  const lens = new THREE.Mesh(new THREE.PlaneGeometry(0.2, 0.2), alarmLensMat());
  lens.rotation.x = Math.PI / 2; // face down
  lens.position.set(0, y - 0.09, 0);
  lens.visible = false; // hidden until the alarm flashes
  lens.userData.alarmLens = true; // collected by the scene so it can flash on alarm
  g.add(disc, lens);
  // Light cone straight down from the ceiling lens (apex at the face).
  const cone = makeStrobeCone(2.8, 1.3);
  cone.position.set(0, y - 0.095 - 1.4, 0); // unit cone's apex (+y, half-height up) lands at the face
  g.add(cone);
  return g;
}

/** A manual pull station at reachable height: a Fire-Lite BG-6 (CSM texture). */

/** A manual pull station at reachable height: a Fire-Lite BG-6 (CSM texture). */
export function makeFireAlarmPull(x: number, z: number, rotY: number, floor = 0, yOff = 0): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, floorBaseY(floor) + yOff, z);
  g.rotation.y = rotY;
  const baseY = 1.4;
  const W = 0.36, H = 0.42;
  // Fire-Lite BG-6 single-action pull station (CSM texture on a thin red backing).
  const body = new THREE.Mesh(new THREE.BoxGeometry(W, H, 0.08), ALARM_RED);
  body.position.set(0, baseY, 0.04);
  g.add(body);
  const face = new THREE.Mesh(new THREE.PlaneGeometry(W, H), csmFaceMat("firelite_bg6_pull.png"));
  face.position.set(0, baseY, 0.081);
  g.add(face);
  return g;
}

// 8. AMBIANCE — hanging ceiling fixtures + a couple extra warm point fills.
export function buildAmbiance(scene: THREE.Scene): void {
  const g = new THREE.Group();
  const fixtureMat = emissive(0xfff2d0, 0.45);

  // A spread of glowing ceiling discs across the hall and rooms (y≈8).
  const fixtures: [number, number][] = [
    [-14, 8], [14, 8], [-14, -8], [14, -8], [0, 8], [0, -8], [-22, 0], [22, 0], // hall
    [0, -29],                     // entrance (bar lounge is lit by its chandelier)
    [-36, 25], [-36, 4], [-36, -15], // restroom / salon / diner
    [36, 26], [36, 4], [36, -20], // atrium / arcade / sportsbook
  ];
  for (const [x, z] of fixtures) {
    const disc = new THREE.Mesh(new THREE.CylinderGeometry(0.7, 0.7, 0.18, 20), fixtureMat);
    disc.position.set(x, 8.0, z);
    g.add(disc);
    const bulb = new THREE.Mesh(new THREE.SphereGeometry(0.22, 12, 10), fixtureMat);
    bulb.position.set(x, 7.78, z);
    g.add(bulb);
  }

  // Extra warm fills in the hall (rooms carry their own light from building.ts).
  const l1 = new THREE.PointLight(0xffd0a0, 0.5, 30, 1.8);
  l1.position.set(-12, 6.5, 0);
  const l2 = new THREE.PointLight(0xffd0a0, 0.5, 30, 1.8);
  l2.position.set(12, 6.5, 0);
  g.add(l1, l2);

  scene.add(g);
}

// Dev: this module is a live-instance engine — a hot patch can't swap code
// inside the already-running scene, which leaves MIXED module versions
// (stale loops/sockets/ghost cars). Force a clean full reload instead.
if (import.meta.hot) import.meta.hot.accept(() => { window.location.reload(); });

// 7. SAFETY GEAR — wall-mounted fire extinguishers + fire-alarm strobe/speakers.
/** Wall-mounted appliance rotations, shared by the tables below. */
export const FACE_E = -Math.PI / 2, FACE_W = Math.PI / 2, FACE_S = 0, FACE_N = Math.PI;

/** Wall horn/speaker-strobes, high on a FULL wall in every room.
 *  [x, z, faceRotY, floor]. Exported so safety.test.ts can audit spacing and
 *  pull/strobe pairing across the whole map instead of it being eyeballed. */
export const WALL_STROBES: [number, number, number, number][] = [
    // ── Floor 0 ──
    [-27.75, 0, FACE_W, 0],                      // hall (west wall)
    [8, -35.65, FACE_S, 0], [-8, -35.65, FACE_S, 0],  // entrance (south perimeter, flanking exit)
    [-18, 35.65, FACE_N, 0],                     // bar (north wing divider)
    [-21, -35.65, FACE_S, 0],                    // back office (south perimeter)
    [-28.35, 20, FACE_E, 0],                     // women's room (east wall, beside the door — above the pull)
    [-28.35, 32, FACE_E, 0],                     // men's room (east wall, beside the door — above the pull)
    [-43.65, 8, FACE_W, 0],                      // high-limit salon
    [-43.65, -12, FACE_W, 0],                    // diner
    [-43.65, -33, FACE_W, 0],                    // kitchen
    [43.65, 33, FACE_E, 0],                      // atrium — above the pull at the stair base (was z=22, stranded partway up the run)
    [-8, 55.65, FACE_N, 0],                      // wrestling arena (north perimeter)
    [30, 55.65, FACE_N, 0],                      // orbital golf
    [-30, 55.65, FACE_N, 0],                     // pet lounge
    [43.65, 10, FACE_E, 0],                      // arcade
    [43.65, -10, FACE_E, 0],                     // quick play / sportsbook (clear of the club door z[-23,-18])
    // ── Floor 1 ──
    [43.65, 14, FACE_E, 1],                      // sky floor (east perimeter)
    [-27.75, -18, FACE_W, 1],                    // game mezzanine (west divider)
    [-18, 35.65, FACE_N, 1],                     // sky lounge (north perimeter)
    [43.65, -10, FACE_E, 1],                     // arcade loft (clear of the club door z[-23,-18])
    [-18, -35.65, FACE_S, 1],                    // quiz lounge (south perimeter)
    [-43.65, 6, FACE_W, 1],                      // high-limit rooms (west perimeter)
    [-43.65, -29, FACE_W, 1],                    // restroom (west perimeter)
    // ── Floor 2 (mirrors the floor-1 walls) ──
    [43.65, 14, FACE_E, 2],                      // sky deck (east perimeter)
    [-27.75, -18, FACE_W, 2],                    // penthouse floor (west divider)
    [-18, 35.65, FACE_N, 2],                     // penthouse bar (north perimeter)
    [43.65, -10, FACE_E, 2],                     // cigar lounge (clear of the club door z[-23,-18])
    [-18, -35.65, FACE_S, 2],                    // VIP lounge (south perimeter)
    [-43.65, 6, FACE_W, 2],                      // high-limit sky (west perimeter)
    [-43.65, -29, FACE_W, 2],                    // restroom (west perimeter)
    // ── Floor 3 rooftop ── The open deck is EXPOSED, so its appliances are ET70WP
    //    weatherproof units (added in the ET70WP block below), NOT indoor ET70s.
    //    Only the enclosed restroom INTERIOR keeps a normal indoor speaker-strobe.
    [-43.65, 30, FACE_W, 3],                     // rooftop restroom (interior, west wall — covered)
    // ── Dance-club annex (full-height N wall, west of the bar). Floors 0-2 are
    //    indoors; the floor-3 unit is open-air, so it's an ET70WP below. ──
    [52, 7.65, FACE_N, 0], [52, 7.65, FACE_N, 1], [52, 7.65, FACE_N, 2],
      // ── Paired with a pull directly below (added after a map-wide audit found
    //    these stations with no notification appliance within 12u). Each sits at
    //    its pull's exact x/z/facing, so it inherits a wall placement already
    //    known to be clear of doors, glazing and signage. ──
    [-43.65, 40, FACE_W, 0],                // pet lounge
    [43.65, -32, FACE_E, 0],                // quick play / sportsbook
    [63.65, 4, FACE_E, 0],                  // dance-club annex (east wall)
    [-27.75, 10, FACE_W, 1],                // game mezzanine
    [43.65, -32, FACE_E, 1],                // arcade loft
    [10, -35.65, FACE_S, 1],                // quiz lounge
    [63.65, 4, FACE_E, 1],                  // dance-club annex
    [-27.75, 10, FACE_W, 2],                // penthouse floor
    [43.65, -32, FACE_E, 2],                // cigar lounge
    [10, -35.65, FACE_S, 2],                // VIP lounge
    [63.65, 4, FACE_E, 2],                  // dance-club annex
  // (Vegas Blvd strip buildings get ceiling-mounted strobe COVERAGE instead — see
    //  stripCeil below. The Nugget has its own dedicated 2-floor set further down.)
];

/** Manual pull stations, at reach height on a full wall in every room.
 *  [x, z, faceRotY, floor]. */
export const WALL_PULLS: [number, number, number, number][] = [
    // ── Floor 0 ──
    [5, -35.65, FACE_S, 0],                      // entrance (beside exterior doors)
    [-27.75, 11, FACE_W, 0],                     // hall (west wall)
    [-27.75, 34, FACE_W, 0],                     // bar
    [-27.75, -31, FACE_W, 0],                    // back office
    // Courtyard facade — one each side of the entrance, with a speaker-strobe
    // directly above each (see the ET70WP block). The east side had a pull and
    // the west side did not, so the facade only read as covered from one side.
    [-15, -36.35, FACE_N, 0], [15, -36.35, FACE_N, 0],
    [-28.35, 20, FACE_E, 0],                     // women's room (east wall by the door — clear of the stalls)
    [-28.35, 32, FACE_E, 0],                     // men's room (east wall by the door — clear of the stalls)
    [-43.65, 0, FACE_W, 0],                      // salon
    [-43.65, -26, FACE_W, 0],                    // diner
    [-38, -35.65, FACE_S, 0],                    // kitchen
    [43.65, 33, FACE_E, 0],                      // atrium
    [-13.75, 39, FACE_W, 0],                     // arena (west divider)
    [43.65, 40, FACE_E, 0],                      // golf
    [-43.65, 40, FACE_W, 0],                     // pet lounge
    [43.65, 0, FACE_E, 0],                       // arcade
    [43.65, -32, FACE_E, 0],                     // quick play
    // ── Floor 1 ──
    [43.65, 0, FACE_E, 1],                       // sky floor
    [-27.75, 10, FACE_W, 1],                     // game mezzanine
    [-27.75, 34, FACE_W, 1],                     // sky lounge
    [43.65, -32, FACE_E, 1],                     // arcade loft
    [10, -35.65, FACE_S, 1],                     // quiz lounge
    [-43.65, -20, FACE_W, 1],                    // high-limit rooms
    [-43.65, -29, FACE_W, 1],                    // restroom — under its own strobe (was -24, only 4u from the high-limit pull)
    // ── Floor 2 (mirrors the floor-1 walls) ──
    [43.65, 0, FACE_E, 2],                       // sky deck
    [-27.75, 10, FACE_W, 2],                     // penthouse floor
    [-27.75, 34, FACE_W, 2],                     // penthouse bar
    [43.65, -32, FACE_E, 2],                     // cigar lounge
    [10, -35.65, FACE_S, 2],                     // VIP lounge
    [-43.65, -20, FACE_W, 2],                    // high-limit sky
    [-43.65, -29, FACE_W, 2],                    // restroom — under its own strobe (was -24, only 4u from the high-limit pull)
    // ── Floor 3 rooftop ──
    [-36, 24.35, FACE_S, 3],                     // rooftop restroom (interior, south wall)
    [-27.65, 25.5, FACE_W, 3],                   // rooftop deck — restroom deck-facing wall (clear of door z[28,31])
    // ── Dance-club annex (full-height E wall, north of the stage; all four levels) ──
    [63.65, 4, FACE_E, 0], [63.65, 4, FACE_E, 1], [63.65, 4, FACE_E, 2], [63.65, 4, FACE_E, 3],
    // ── Vegas Blvd strip buildings — back wall + near each FRONT-DOOR exit (code
    //    requires a pull within reach of every exit, not just one at the back). ──
    [-35, -145.8, FACE_S, 0], [-22, -99.2, FACE_N, 0],                     // dive bar: back + front exit
    [20, -145.8, FACE_S, 0], [22, -99.2, FACE_N, 0], [33, -99.2, FACE_N, 0],    // strip club: back + both sides of the front exit
    [18, -126.6, FACE_S, 0], [37, -126.6, FACE_S, 0],                      // strip club: west + east back private rooms (on each room's north wall)
    [95, -267.8, FACE_S, 0], [145, -267.8, FACE_S, 0], [103, -99.2, FACE_N, 0], // apex karting: back wall (both ends of the 72u span) + front exit
    [-54, -59.6, FACE_S, 0],                                          // starlite theater lobby: front exit (clear of the door panels)
    [-67, -10.4, FACE_N, 0], [-65, -37.5, FACE_S, 0],                      // starlite auditorium: back wall + beside the lobby doorway exit
    [-60, -118.8, FACE_S, 0], [-50, -99.2, FACE_N, 0], // corner bank: back + front exit — the Nugget has its own 2-floor set below
];

/** Ceiling speaker/horn-strobes in the Vegas Blvd venues, which have no tall
 *  full walls to hang wall units on. [x, z, ceilingY]. */
export const CEILING_STROBES: [number, number, number][] = [
    [-33, -134, 6.3], [-22, -134, 6.3], [-27, -123, 6.3], [-33, -112, 6.3], [-22, -112, 6.3], // dive bar (h=6.5)
    [20, -134, 7.8], [35, -134, 7.8], [27, -123, 7.8], [20, -112, 7.8], [35, -112, 7.8],       // strip club (h=8)
    [16, -121, 7.6], [39, -121, 7.6],                                                          // strip club back private rooms
    [95, -262, 17.8], [120, -262, 17.8], [145, -262, 17.8],                                    // apex karting back wall (v4: h=18, 169 deep)
    [95, -224, 17.8], [120, -224, 17.8], [145, -224, 17.8],                                    // apex karting south loop
    [95, -186, 17.8], [120, -186, 17.8], [145, -186, 17.8],                                    // apex karting mid-south
    [95, -148, 17.8], [120, -148, 17.8], [145, -148, 17.8],                                    // apex karting mid-north
    [95, -110, 17.8], [120, -110, 17.8], [145, -110, 17.8],                                    // apex karting front
    [-58, -112, 6.8], [-50, -112, 6.8], [-58, -104, 6.8], [-50, -104, 6.8],                    // corner bank (h=7)
    [-68, -48, 8.8], [-53, -48, 8.8],                                                          // starlite theater lobby (h=9)
    [-69, -25, 8.8], [-53, -25, 8.8], [-61, -14, 8.8],                                         // starlite theater auditorium
  [-22, -105, 6.3],                                                                          // dive bar: over the front-door pull
  [27, -105, 7.8],                                                                           // strip club: over the front-door pulls
  [103, -105, 17.8],                                                                         // apex karting: over the front-door pull
];

/** Weatherproof ET70WP speaker-strobes on exposed exterior/rooftop surfaces.
 *  [x, z, faceRotY, floor, appliedY]. */
export const EXTERIOR_STROBES: [number, number, number, number, number][] = [
    // Front courtyard wall (back to wall, faces -z). Sited directly ABOVE the
    // two entrance pull stations at x=±15 rather than tucked in at ±8 either
    // side of the doors: the pair read as one cluster crowding the canopy, and
    // a horn/strobe over its own pull is how the pairing is actually built.
    [-15, -36.35, FACE_N, 0, 5.5], [15, -36.35, FACE_N, 0, 5.5],
    [-27.65, 33, FACE_W, 3, 6.5],                          // rooftop, high on the deck wall outside the restroom
    [55, 7.65, FACE_N, 3, 6.5],                            // open-air dance-club rooftop — N wall, high
    [55, -35.65, FACE_S, 3, 6.5],                          // open-air dance-club rooftop — S wall (OPPOSITE side, covers the dance floor)
];

export function buildSafety(scene: THREE.Scene): AlarmHandles {
  const g = new THREE.Group();

  // [x, z, faceRotY] — flush against a FULL-HEIGHT wall (the unit protrudes
  // along its local +Z; faceRotY points it into the room). Mounted ONLY to full
  // walls — the west hall wall (x=-28), the perimeter (x=±44 / z=±36), the
  // atrium wall (x=28, z>16) — never the waist-high half-walls or a doorway gap.
  const E = FACE_E, W = FACE_W, S = FACE_S, N = FACE_N;
  const strobes = WALL_STROBES;
  const pulls = WALL_PULLS;
  const extinguishers: [number, number, number][] = [
    [-27.75, 8, W], [-27.75, -8, W],        // west hall wall
    [43.65, 12, E], [43.65, -24, E],        // east perimeter
    [-43.65, -16, W], [-43.65, 28, W],      // west perimeter (diner / restroom)
  ];
  for (const [x, z, r] of extinguishers) g.add(makeFireExtinguisher(x, z, r));

  // Wall horn/strobes high on a FULL wall in EVERY room ([x, z, faceRotY, floor]).
  // The main casino runs a Wheelock-based speaker-strobe voice-evac system (ET70
  // indoors); the strip buildings keep horn/strobes (SpectrAlert, the makeStrobe default).
  const CASINO_FACE = "wheelock_et70_red.png";
  for (const [x, z, r, f] of strobes) g.add(makeStrobe(x, z, r, f, 6.6, CASINO_FACE));

  // Ceiling-mounted strobes over the open gaming floor (NOT over the atrium void,
  // and offset from the hall's ceiling light discs at (±14,±8)/(0,±8)/(±22,0) so
  // the devices don't crowd the fixtures). Positions sit at coffer CELL CENTERS
  // (the beam lattice is multiples of 4.5 → centers at 4.5k+2.25): a device ON a
  // beam line forces the keep-clear carve, which read as a black hole punched in
  // the ceiling grid around the alarm.
  // NOTE: mirrored as CEIL_ALARM_CLEAR in building.ts — the coffer beams carve a
  // clearance around each device. If you move/add these, update BOTH.
  const ceilingStrobes: [number, number][] = [[-20.25, -11.25], [20.25, -11.25], [-20.25, 11.25], [20.25, 11.25]];
  for (const [x, z] of ceilingStrobes) g.add(makeCeilingStrobe(x, z, 0, 8.55, "lseries_ceiling_speaker_strobe_red.png")); // L-series ceiling speaker strobe

  // Strip buildings: full-room ceiling-mounted horn/strobe coverage (4-5 each, under
  // each roofline) — [x, z, ceilY]. Replaces the single back-wall unit they had.
  const stripCeil = CEILING_STROBES;
  for (const [x, z, cy] of stripCeil) g.add(makeCeilingStrobe(x, z, 0, cy));

  // Manual pull stations on a full wall in EVERY room ([x, z, faceRotY, floor]).
  for (const [x, z, r, f] of pulls) g.add(makeFireAlarmPull(x, z, r, f));

  // ── The Nugget: a deep 2-floor casino. Strobes + pulls on BOTH levels at explicit
  //    heights — ground appliances LOW enough to clear the 6.8 upper-floor slab,
  //    upper appliances high on the second level. ──
  for (const [x, z, r] of [
    [58, -173.8, S], [72, -173.8, S],       // back (south) wall
    [48.2, -118, W], [48.2, -150, W],       // west wall (atrium + back)
    [81.8, -118, E], [81.8, -150, E],       // east wall (atrium + back)
  ] as [number, number, number][]) {
    g.add(makeStrobe(x, z, r, 0, 3.9));     // ground floor (under the slab)
    g.add(makeStrobe(x, z, r, 0, 10.6));    // upper floor (high on the 2nd level)
  }
  const nugPulls: { x: number; z: number; r: number; y?: number }[] = [
    { x: 58, z: -173.8, r: S }, { x: 81.8, z: -110, r: E },                   // ground
    { x: 58, z: -173.8, r: S, y: NUGGET_Y1 }, { x: 81.8, z: -135, r: E, y: NUGGET_Y1 }, // upper
  ];
  for (const p of nugPulls) g.add(makeFireAlarmPull(p.x, p.z, p.r, 0, p.y ?? 0));

  // Exterior horn/strobes mounted on each building's facade above the FRONT DOOR,
  // facing the public approaching from the street. Each sits in its building's alarm
  // zone (tagged by position), so it flashes with that building's system. Heights
  // tuned under each roofline. The main casino faces the courtyard (-z → N).
  // Mounted on SOLID wall beside each door (clear of the sliding-glass panels' fully-
  // open span), facing the public approaching from the street.
  for (const [x, z, r, ay] of [
    [-21, -98.8, S, 4.6], [33, -98.8, S, 6.0], [73, -98.8, S, 7.0], [106, -98.8, S, 6.0], // dive / sapphire / nugget / apex (beside each door)
    [-53, -60.4, N, 7.0],                                                                   // starlite theater (north side — faces the boulevard, beside the door)
    [-49, -98.8, S, 5.2],                                                                   // corner bank
  ] as [number, number, number, number][]) g.add(makeStrobe(x, z, r, 0, ay));
  // Main casino exterior: Wheelock ET70WP weatherproof speaker-strobes — across the
  // courtyard facade and around the rooftop deck (all face OUT).
  for (const [x, z, r, f, ay] of EXTERIOR_STROBES) {
    const s = makeET70WP(x, z, r, f, ay);
    s.userData.noMerge = true; // protruding bar uses a cloned texture (per-instance) — keep out of the merge
    g.add(s);
  }

  scene.add(g);

  // Hand the scene every strobe lens (to flash) and every pull-station floor
  // position (to detect a player walking up and yanking it).
  const lenses: THREE.Mesh[] = [];
  g.traverse((o) => { if ((o as THREE.Mesh).isMesh && o.userData.alarmLens) lenses.push(o as THREE.Mesh); });
  return {
    lenses,
    pulls: [
      ...pulls.map(([x, z, , f]) => ({ x, z, floor: f })),
      ...nugPulls.map((p) => ({ x: p.x, z: p.z, floor: 0, y: p.y })), // upper pulls carry y for height-gating
    ],
  };
}

export const ALARM_RED = new THREE.MeshStandardMaterial({ color: 0xc01818, roughness: 0.45, metalness: 0.2 });
markShared(ALARM_RED);

/** A red fire-extinguisher on a wall bracket, centered at (x,z), facing rotY. */

/** A red fire-extinguisher on a wall bracket, centered at (x,z), facing rotY. */
export function makeFireExtinguisher(x: number, z: number, rotY: number, floor = 0): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, floorBaseY(floor), z);
  g.rotation.y = rotY;
  const RED = new THREE.MeshStandardMaterial({ color: 0xc81e1e, roughness: 0.4, metalness: 0.3 });
  const BLACK = new THREE.MeshStandardMaterial({ color: 0x14140f, roughness: 0.6 });
  const body = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.16, 0.62, 14), RED);
  body.position.set(0, 1.15, 0.18);
  const neck = new THREE.Mesh(new THREE.CylinderGeometry(0.07, 0.1, 0.16, 10), BLACK);
  neck.position.set(0, 1.52, 0.18);
  const handle = new THREE.Mesh(new THREE.BoxGeometry(0.22, 0.06, 0.1), BLACK);
  handle.position.set(0, 1.6, 0.18);
  // Mounting bracket / backplate on the wall.
  const plate = new THREE.Mesh(new THREE.BoxGeometry(0.5, 0.7, 0.05), BLACK);
  plate.position.set(0, 1.2, 0.02);
  const sign = new THREE.Mesh(new THREE.PlaneGeometry(0.4, 0.4), emissive(0xc81e1e, 0.5));
  sign.position.set(0, 2.0, 0.03);
  g.add(plate, body, neck, handle, sign);
  return g;
}

export function alarmLensMat(): THREE.MeshStandardMaterial {
  // The strobe FLASH overlay: a bright white burst. The mesh stays hidden
  // (visible=false) until the alarm flashes — the device texture already shows the
  // dim idle lens, so there's no white dot when idle.
  return new THREE.MeshStandardMaterial({
    color: 0xffffff, emissive: 0xffffff, emissiveIntensity: 5,
    roughness: 0.1, metalness: 0.0,
  });
}
