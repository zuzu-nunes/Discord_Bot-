import * as THREE from "three";
import { BUILD_H, floorBaseY } from "../layout";
import { markShared } from "../sharedResources";
import { setAniso } from "../textureQuality";
import { CERAMIC, CHROME, emissive } from "./materials";
import { csmTex } from "./safety";
import { AddCollider } from "./types";

// 4. RESTROOMS — two separate enclosed rooms (women's z∈[14,25], men's z∈[25,36]),
//    each x∈[-44,-28]. Walls + auto-swing doors + 🚹/🚺 signs come from layout.ts;
//    this builds the interior fixtures (stalls with real toilets + sinks).
export const STALL_MAT = new THREE.MeshStandardMaterial({ color: 0x3a4763, roughness: 0.65, metalness: 0.1 });

export const STALL_DOOR_MAT = new THREE.MeshStandardMaterial({ color: 0x515f86, roughness: 0.45, metalness: 0.12 });

export const WATER_MAT = new THREE.MeshStandardMaterial({ color: 0x9fd2ff, roughness: 0.1, metalness: 0, transparent: true, opacity: 0.55, emissive: 0x244a66, emissiveIntensity: 0.3 });

// Matte dark quartz countertop — reads as stone, not a shiny mirror.
export const COUNTER_STONE = new THREE.MeshStandardMaterial({ color: 0x262a31, roughness: 0.92, metalness: 0.0, envMapIntensity: 0.1 });

export const SOAP_BOTTLE = new THREE.MeshStandardMaterial({ color: 0x223150, roughness: 0.4, metalness: 0.1 });

export const PAPER_MAT = new THREE.MeshStandardMaterial({ color: 0xf4f1ea, roughness: 0.95 });
markShared(STALL_MAT, STALL_DOOR_MAT, WATER_MAT, COUNTER_STONE, SOAP_BOTTLE, PAPER_MAT);

/** A tiled surface texture: coloured tiles on grout lines, repeated to a grid.
 *  Built lazily at runtime (canvas — browser only), one per surface so each can
 *  carry its own repeat. */

/** A tiled surface texture: coloured tiles on grout lines, repeated to a grid.
 *  Built lazily at runtime (canvas — browser only), one per surface so each can
 *  carry its own repeat. */
export function tilePattern(tile: string, grout: string, repeatX: number, repeatY: number): THREE.CanvasTexture {
  const cell = 64, line = 5;
  const c = document.createElement("canvas"); c.width = c.height = cell;
  const x = c.getContext("2d")!;
  x.fillStyle = grout; x.fillRect(0, 0, cell, cell);
  x.fillStyle = tile; x.fillRect(line, line, cell - line * 2, cell - line * 2);
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.repeat.set(Math.max(1, Math.round(repeatX)), Math.max(1, Math.round(repeatY)));
  setAniso(t);
  return t;
}

/** Runtime handles the scene needs to make the bathrooms interactive. Stall doors
 *  swing on `pivot`; sinks expose their faucet stream mesh (toggled on while you
 *  wash); dryers/towel dispensers/trash bins carry the world spot to interact at. */

/** Runtime handles the scene needs to make the bathrooms interactive. Stall doors
 *  swing on `pivot`; sinks expose their faucet stream mesh (toggled on while you
 *  wash); dryers/towel dispensers/trash bins carry the world spot to interact at. */
export interface BathroomStall {
  pivot: THREE.Group;   // door hinge group (rotation.y animates open↔shut)
  openAngle: number;    // rotation.y when the door stands open (stall is free)
  shutAngle: number;    // rotation.y when latched shut (occupied)
  standX: number; standZ: number; standRy: number; // where/which way the avatar stands inside
  bowlX: number; bowlZ: number; // world position of the toilet bowl (for pee/sit placement)
  floor: number;
  occupied: boolean;
}

export interface BathroomSink { x: number; z: number; ry: number; floor: number; stream: THREE.Mesh; }

export interface BathroomFixture { x: number; z: number; ry: number; floor: number; }

export interface BathroomTrash { x: number; z: number; rimY: number; floor: number; }
/** A strip-building restroom's interior box + ceiling, so the scene can clamp the
 *  third-person camera INSIDE the small room when you enter (these aren't global
 *  ROOMS, so without this the camera floats out in the building looking in). */

/** A strip-building restroom's interior box + ceiling, so the scene can clamp the
 *  third-person camera INSIDE the small room when you enter (these aren't global
 *  ROOMS, so without this the camera floats out in the building looking in). */
export interface BathroomCamRoom { minX: number; maxX: number; minZ: number; maxZ: number; ceil: number; floor: number; }

export interface BathroomHandles {
  stalls: BathroomStall[];
  sinks: BathroomSink[];
  dryers: BathroomFixture[];
  towels: BathroomFixture[];
  trash: BathroomTrash[];
  stripRooms: BathroomCamRoom[];
}

/** A full-size toilet (bowl + seat + tank + flush lever), origin at base, bowl
 *  opening facing +X. */

/** A full-size toilet (bowl + seat + tank + flush lever), origin at base, bowl
 *  opening facing +X. */
export function makeToilet(): THREE.Group {
  const g = new THREE.Group();
  const base = new THREE.Mesh(new THREE.CylinderGeometry(0.24, 0.3, 0.28, 16), CERAMIC);
  base.position.set(0.02, 0.14, 0);
  const bowl = new THREE.Mesh(new THREE.CylinderGeometry(0.36, 0.27, 0.26, 20), CERAMIC);
  bowl.position.set(0.05, 0.42, 0);
  bowl.castShadow = true;
  const seat = new THREE.Mesh(new THREE.TorusGeometry(0.33, 0.07, 10, 22), CERAMIC);
  seat.rotation.x = Math.PI / 2;
  seat.position.set(0.06, 0.56, 0);
  const lid = new THREE.Mesh(new THREE.BoxGeometry(0.5, 0.05, 0.62), CERAMIC);
  lid.position.set(-0.2, 0.62, 0); // raised lid against the tank
  lid.rotation.z = -0.55;
  const tank = new THREE.Mesh(new THREE.BoxGeometry(0.26, 0.72, 0.62), CERAMIC);
  tank.position.set(-0.34, 0.7, 0); // behind the bowl (−X)
  const lever = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.03, 0.03), CHROME);
  lever.position.set(-0.24, 1.0, 0.26);
  g.add(base, bowl, seat, lid, tank, lever);
  return g;
}

/** An enclosed toilet cubicle facing +X: back + two side partitions, a toilet,
 *  and a swinging door hinged at one jamb. `width` is its Z extent. Returns the
 *  door pivot + the inside stand spot (local to the stall group) so the scene can
 *  open/close it and pose the avatar. Doors start open to read as "vacant". */

/** An enclosed toilet cubicle facing +X: back + two side partitions, a toilet,
 *  and a swinging door hinged at one jamb. `width` is its Z extent. Returns the
 *  door pivot + the inside stand spot (local to the stall group) so the scene can
 *  open/close it and pose the avatar. Doors start open to read as "vacant". */
export function makeStall(width: number, depth: number): { group: THREE.Group; pivot: THREE.Group; openAngle: number; standX: number; standZ: number; toilet: THREE.Group } {
  const g = new THREE.Group();
  // Tall partitions (2.5) on short legs (raised ~0.2 off the floor) like real
  // floor-mounted stalls — comfortably taller than a standing avatar.
  const h = 2.5, lift = 0.2;
  const back = new THREE.Mesh(new THREE.BoxGeometry(0.08, h, width), STALL_MAT);
  back.position.set(-depth / 2, lift + h / 2, 0);
  g.add(back);
  for (const sz of [-width / 2, width / 2]) {
    const part = new THREE.Mesh(new THREE.BoxGeometry(depth, h, 0.08), STALL_MAT);
    part.position.set(0, lift + h / 2, sz);
    g.add(part);
  }
  const t = makeToilet();
  t.position.set(-depth / 2 + 0.55, 0, 0); // tucked against the back wall
  g.add(t);
  // Toilet-paper holder on the side partition next to the bowl.
  const tpBar = new THREE.Mesh(new THREE.CylinderGeometry(0.014, 0.014, 0.16, 8), CHROME);
  tpBar.rotation.x = Math.PI / 2;
  tpBar.position.set(-depth / 2 + 0.55, lift + 0.55, -width / 2 + 0.14);
  const tpRoll = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.06, 0.11, 14), PAPER_MAT);
  tpRoll.rotation.x = Math.PI / 2;
  tpRoll.position.copy(tpBar.position);
  g.add(tpBar, tpRoll);
  // Swinging door hinged at the +Z jamb on the open (+X) face (with a kick gap).
  // Swings OUTWARD into the room (not inward over the toilet) — opens ~50° when
  // vacant, latches flush (0) when in use.
  const pivot = new THREE.Group();
  pivot.position.set(depth / 2, 0, width / 2);
  const doorH = h - 0.4;
  const door = new THREE.Mesh(new THREE.BoxGeometry(0.05, doorH, width - 0.06), STALL_DOOR_MAT);
  door.position.set(0, lift + 0.25 + doorH / 2, -(width - 0.06) / 2);
  // Latch + occupied/vacant indicator nub.
  const latch = new THREE.Mesh(new THREE.BoxGeometry(0.07, 0.1, 0.04), CHROME);
  latch.position.set(0.06, lift + 1.0, -0.12);
  pivot.add(door, latch);
  const openAngle = -0.85; // negative = swing outward into the room
  pivot.rotation.y = openAngle; // start open (vacant)
  g.add(pivot);
  // Stand spot: centred over the bowl, facing the door (+X).
  return { group: g, pivot, openAngle, standX: -depth / 2 + 0.62, standZ: 0, toilet: t };
}

// Cache of UV-cropped clones of a CSM texture, keyed by file + MC px rect, so
// repeated fixtures (e.g. every restroom's hand dryer) share one GPU texture per
// region. MC UV v is top-down, Three.js v is bottom-up → flip via (1 - v2/16).
export const _csmSubTexCache = new Map<string, THREE.Texture>();

export function csmSubTex(file: string, u1: number, v1: number, u2: number, v2: number): THREE.Texture {
  const key = `${file}|${u1},${v1},${u2},${v2}`;
  let t = _csmSubTexCache.get(key);
  if (!t) {
    t = csmTex(file).clone();
    t.offset.set(u1 / 16, 1 - v2 / 16);
    t.repeat.set((u2 - u1) / 16, (v2 - v1) / 16);
    t.needsUpdate = true;
    t.userData.shared = true; // module-cached crop + reused by fresh per-prop materials — never dispose
    _csmSubTexCache.set(key, t);
  }
  return t;
}

/** Wall-mounted hand dryer, textured from the CSM `hand_dryer.png` block. Per the
 *  handdryer.json model the housing is 16×8×8 MC units (wide, short): front/back
 *  faces use the light-grey panel UV [8,8,16,16], the sides use the vented UV
 *  [0,0,8,16]. A dark nozzle slot protrudes from the front-bottom (where the air
 *  blows). Front face points +z, so the same wall placements/rotations still aim it
 *  into the room. */

/** Wall-mounted hand dryer, textured from the CSM `hand_dryer.png` block. Per the
 *  handdryer.json model the housing is 16×8×8 MC units (wide, short): front/back
 *  faces use the light-grey panel UV [8,8,16,16], the sides use the vented UV
 *  [0,0,8,16]. A dark nozzle slot protrudes from the front-bottom (where the air
 *  blows). Front face points +z, so the same wall placements/rotations still aim it
 *  into the room. */
export function makeHandDryer(): THREE.Group {
  const g = new THREE.Group();
  const tex = "hand_dryer.png";
  const W = 0.36, Hh = 0.18, D = 0.18; // 16:8:8 housing, scaled to fit the wall
  const faceMat = new THREE.MeshStandardMaterial({ map: csmSubTex(tex, 8, 8, 16, 16), roughness: 0.5, metalness: 0.05 });
  const sideMat = new THREE.MeshStandardMaterial({ map: csmSubTex(tex, 0, 0, 8, 16), roughness: 0.5, metalness: 0.05 });
  // BoxGeometry face order: +X, -X, +Y, -Y, +Z, -Z. Front (+z) is the grey panel.
  const body = new THREE.Mesh(new THREE.BoxGeometry(W, Hh, D), [sideMat, sideMat, faceMat, faceMat, faceMat, faceMat]);
  g.add(body);
  const nozzle = new THREE.Mesh(new THREE.BoxGeometry(W * 0.6, 0.04, 0.1), new THREE.MeshStandardMaterial({ color: 0x1a1d22, roughness: 0.6 }));
  nozzle.position.set(0, -Hh / 2 - 0.01, D / 2 - 0.02);
  g.add(nozzle);
  return g;
}

/** Wall-mounted paper-towel dispenser: a brushed-steel cabinet with a dark face
 *  plate and a clear stack of towels poking out the bottom slot. */

/** Wall-mounted paper-towel dispenser: a brushed-steel cabinet with a dark face
 *  plate and a clear stack of towels poking out the bottom slot. */
export function makePaperTowelDispenser(): THREE.Group {
  const g = new THREE.Group();
  const body = new THREE.Mesh(new THREE.BoxGeometry(0.36, 0.52, 0.2), CHROME);
  const face = new THREE.Mesh(new THREE.BoxGeometry(0.3, 0.44, 0.02), new THREE.MeshStandardMaterial({ color: 0x2a2e34, roughness: 0.6 }));
  face.position.set(0, 0.02, 0.11);
  const slot = new THREE.Mesh(new THREE.BoxGeometry(0.26, 0.025, 0.05), new THREE.MeshStandardMaterial({ color: 0x111316 }));
  slot.position.set(0, -0.24, 0.11);
  const paper = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.1, 0.05), PAPER_MAT);
  paper.position.set(0, -0.3, 0.11);
  g.add(body, face, slot, paper);
  return g;
}

/** A crumpled paper-towel ball — the projectile for the trash toss. Lumpy via a
 *  jittered icosahedron so it reads as scrunched paper, not a smooth ball. */

/** A crumpled paper-towel ball — the projectile for the trash toss. Lumpy via a
 *  jittered icosahedron so it reads as scrunched paper, not a smooth ball. */
export function makeCrumpledTowel(): THREE.Group {
  const g = new THREE.Group();
  const geo = new THREE.IcosahedronGeometry(0.08, 1);
  const p = geo.attributes.position as THREE.BufferAttribute;
  for (let i = 0; i < p.count; i++) {
    p.setXYZ(i, p.getX(i) * (0.8 + Math.random() * 0.4), p.getY(i) * (0.8 + Math.random() * 0.4), p.getZ(i) * (0.8 + Math.random() * 0.4));
  }
  geo.computeVertexNormals();
  const ball = new THREE.Mesh(geo, PAPER_MAT);
  ball.castShadow = true;
  g.add(ball);
  return g;
}

/** A small counter-top soap pump bottle. */

/** A small counter-top soap pump bottle. */
export function makeSoapPump(): THREE.Group {
  const g = new THREE.Group();
  const bottle = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.16, 0.08), SOAP_BOTTLE);
  bottle.position.y = 0.08;
  const pump = new THREE.Mesh(new THREE.CylinderGeometry(0.011, 0.011, 0.1, 8), CHROME);
  pump.position.y = 0.21;
  const spout = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.02, 0.02), CHROME);
  spout.position.set(0.03, 0.25, 0);
  g.add(bottle, pump, spout);
  return g;
}

/** Free-standing chrome trash bin with a dark liner mouth (Office-Jerk target). */

/** Free-standing chrome trash bin with a dark liner mouth (Office-Jerk target). */
export function makeTrashBin(): THREE.Group {
  const g = new THREE.Group();
  const body = new THREE.Mesh(new THREE.CylinderGeometry(0.26, 0.22, 0.7, 20, 1, true), CHROME);
  body.position.y = 0.35;
  const liner = new THREE.Mesh(new THREE.CircleGeometry(0.24, 20), new THREE.MeshStandardMaterial({ color: 0x0c0d10, roughness: 1, side: THREE.DoubleSide }));
  liner.rotation.x = -Math.PI / 2;
  liner.position.y = 0.66; // the rim plane the toss must clear
  const rim = new THREE.Mesh(new THREE.TorusGeometry(0.25, 0.022, 8, 22), CHROME);
  rim.rotation.x = Math.PI / 2;
  rim.position.y = 0.7;
  g.add(body, liner, rim);
  return g;
}

export function buildRestrooms(scene: THREE.Scene, addCollider: AddCollider): BathroomHandles {
  const h: BathroomHandles = { stalls: [], sinks: [], dryers: [], towels: [], trash: [], stripRooms: [] };
  buildBathroom(scene, addCollider, h, 14, 25);        // ground women's
  buildBathroom(scene, addCollider, h, 25, 36);        // ground men's
  buildBathroom(scene, addCollider, h, -36, -22, 1);   // floor-2 restroom (west wing)
  buildBathroom(scene, addCollider, h, -36, -22, 2);   // floor-3 restroom (west wing)
  buildBathroom(scene, addCollider, h, 24, 36, 3);     // rooftop restroom (NW corner)
  return h;
}

export function buildBathroom(scene: THREE.Scene, addCollider: AddCollider, out: BathroomHandles, minZ: number, maxZ: number, floor = 0): void {
  const g = new THREE.Group();
  const base = floorBaseY(floor);
  const span = maxZ - minZ;
  const STALL_DEPTH = 2.3; // deeper cubicles — room to step in behind the door

  // Tiled floor — matte (real tile is ~flat: kill the specular + env reflection
  // so it doesn't blow out into a glare under the lights).
  const floorTex = tilePattern("#888f96", "#5c626a", 15.6 / 0.55, (span - 0.2) / 0.55);
  const tile = new THREE.Mesh(new THREE.PlaneGeometry(15.6, span - 0.2),
    new THREE.MeshStandardMaterial({ map: floorTex, roughness: 0.95, metalness: 0.0, envMapIntensity: 0.12 }));
  tile.rotation.x = -Math.PI / 2;
  tile.position.set(-36.1, base + 0.02, (minZ + maxZ) / 2);
  tile.receiveShadow = true;
  g.add(tile);

  // Tiled wainscoting on the south wall (the vanity feature wall), painted above.
  const wainH = 1.6;
  const wallTex = tilePattern("#d4dadf", "#aab1b8", 16 / 0.3, wainH / 0.3);
  const wain = new THREE.Mesh(new THREE.PlaneGeometry(16, wainH),
    new THREE.MeshStandardMaterial({ map: wallTex, roughness: 0.6, metalness: 0.05 }));
  wain.position.set(-36, base + wainH / 2, minZ + 0.06); // faces +Z into the room
  g.add(wain);
  const paint = new THREE.Mesh(new THREE.PlaneGeometry(16, 2.4),
    new THREE.MeshStandardMaterial({ color: 0x3b4350, roughness: 0.9 }));
  paint.position.set(-36, base + wainH + 1.2, minZ + 0.05);
  g.add(paint);
  // Soft clean ceiling light panels (gentle — they shouldn't glare off the floor).
  const lightMat = emissive(0xfdfbf2, 0.4);
  for (const lz of [minZ + span * 0.33, minZ + span * 0.67]) {
    const panel = new THREE.Mesh(new THREE.BoxGeometry(2.0, 0.08, 0.7), lightMat);
    panel.position.set(-36, base + BUILD_H - 0.35, lz);
    g.add(panel);
  }

  // ── Enclosed stalls along the WEST wall (toilets facing +X), swinging doors ──
  const nW = Math.max(2, Math.floor(span / 1.7));
  const wW = span / nW;
  for (let i = 0; i < nW; i++) {
    const zc = minZ + wW * (i + 0.5);
    const sx = -44 + STALL_DEPTH / 2 + 0.1; // back flush to x=-44
    const st = makeStall(wW - 0.04, STALL_DEPTH);
    st.group.position.set(sx, base, zc);
    g.add(st.group);
    st.group.updateMatrixWorld(true);
    const bowl = st.toilet.getWorldPosition(new THREE.Vector3());
    out.stalls.push({
      pivot: st.pivot, openAngle: st.openAngle, shutAngle: 0,
      standX: sx + st.standX, standZ: zc + st.standZ, standRy: Math.PI / 2, // face +X (the door)
      bowlX: bowl.x, bowlZ: bowl.z,
      floor, occupied: false,
    });
  }
  addCollider(-44, -44 + STALL_DEPTH - 0.5, minZ, maxZ, floor);

  // ── A second bank of stalls along the NORTH wall (facing -Z), filling the back ──
  const nx0 = -41, nx1 = -29.5, nN = Math.max(2, Math.floor((nx1 - nx0) / 2.2));
  const wN = (nx1 - nx0) / nN;
  for (let i = 0; i < nN; i++) {
    const xc = nx0 + wN * (i + 0.5);
    const sz = maxZ - STALL_DEPTH / 2 - 0.1;
    const st = makeStall(wN - 0.04, STALL_DEPTH);
    st.group.rotation.y = Math.PI / 2; // face -Z (back flush to the north wall)
    st.group.position.set(xc, base, sz);
    g.add(st.group);
    st.group.updateMatrixWorld(true);
    const bowl = st.toilet.getWorldPosition(new THREE.Vector3());
    out.stalls.push({
      pivot: st.pivot, openAngle: st.openAngle, shutAngle: 0,
      standX: xc, standZ: sz + st.standX, standRy: Math.PI, // face -Z (the door)
      bowlX: bowl.x, bowlZ: bowl.z,
      floor, occupied: false,
    });
  }
  addCollider(nx0 - 0.2, nx1 + 0.2, maxZ - STALL_DEPTH + 0.5, maxZ, floor);

  // ── Vanity (run of sinks + mirror) along the SOUTH wall, facing +Z ──
  const vx0 = -42, vx1 = -33.5; // shortened to leave the SE corner for dryer/towels/bin
  const counter = new THREE.Mesh(new THREE.BoxGeometry(vx1 - vx0, 0.18, 0.62), COUNTER_STONE);
  counter.position.set((vx0 + vx1) / 2, base + 0.85, minZ + 0.46); // slab top
  counter.castShadow = true;
  g.add(counter);
  // Counter apron + support panel down to the floor.
  const apron = new THREE.Mesh(new THREE.BoxGeometry(vx1 - vx0, 0.78, 0.1), COUNTER_STONE);
  apron.position.set((vx0 + vx1) / 2, base + 0.45, minZ + 0.74);
  g.add(apron);
  // Mirror in a chrome frame (dark, faintly reflective glass — no blinding glow).
  const frame = new THREE.Mesh(new THREE.BoxGeometry(vx1 - vx0 - 0.2, 1.5, 0.04), CHROME);
  frame.position.set((vx0 + vx1) / 2, base + 1.8, minZ + 0.085);
  const mirror = new THREE.Mesh(new THREE.BoxGeometry(vx1 - vx0 - 0.4, 1.3, 0.04),
    new THREE.MeshStandardMaterial({ color: 0x141b24, roughness: 0.12, metalness: 0.85, envMapIntensity: 0.6 }));
  mirror.position.set((vx0 + vx1) / 2, base + 1.8, minZ + 0.1);
  g.add(frame, mirror);
  for (let bx = vx0 + 1; bx < vx1; bx += 1.6) {
    const basin = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.16, 0.14, 18), CERAMIC);
    basin.position.set(bx, base + 0.9, minZ + 0.46);
    g.add(basin);
    const faucet = new THREE.Mesh(new THREE.CylinderGeometry(0.02, 0.02, 0.22, 8), CHROME);
    faucet.position.set(bx, base + 1.02, minZ + 0.3);
    g.add(faucet);
    const spout = new THREE.Mesh(new THREE.BoxGeometry(0.02, 0.02, 0.12), CHROME);
    spout.position.set(bx, base + 1.12, minZ + 0.38);
    g.add(spout);
    const soap = makeSoapPump();
    soap.position.set(bx + 0.45, base + 0.94, minZ + 0.5);
    g.add(soap);
    // Water stream (hidden until you wash) hanging from the spout into the basin.
    const stream = new THREE.Mesh(new THREE.CylinderGeometry(0.011, 0.011, 0.2, 6), WATER_MAT);
    stream.position.set(bx, base + 0.92, minZ + 0.4);
    stream.visible = false;
    g.add(stream);
    out.sinks.push({ x: bx, z: minZ + 0.95, ry: -Math.PI, floor, stream }); // stand south of basin, face +Z
  }
  addCollider(vx0, vx1, minZ, minZ + 0.85, floor);

  // ── Hand dryer + paper-towel dispenser on the SOUTH wall (east of the vanity),
  //    mounted well proud of the wall so they're clearly visible. ──
  const dryer = makeHandDryer();
  dryer.position.set(-32.6, base + 1.2, minZ + 0.32);
  g.add(dryer);
  out.dryers.push({ x: -32.6, z: minZ + 1.2, ry: -Math.PI, floor });
  const towels = makePaperTowelDispenser();
  towels.position.set(-31.0, base + 1.25, minZ + 0.34);
  g.add(towels);
  out.towels.push({ x: -31.0, z: minZ + 1.2, ry: -Math.PI, floor });
  // Trash bin against the south wall, a couple metres east of the dispenser — out
  // of the walkway/doorway, but a real arc away for the Office-Jerk toss (you grab
  // a towel at the wall, then aim across at it).
  const bin = makeTrashBin();
  bin.position.set(-28.9, base, minZ + 0.55);
  g.add(bin);
  out.trash.push({ x: -28.9, z: minZ + 0.55, rimY: base + 0.7, floor });

  scene.add(g);
}

/** A round pedestal cocktail/dining table with 3 chairs. */
