import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import { signTexture } from "./decor";
import { microNormal, applyPbrRelief, marbleMaterial, woodMaterial } from "./pbrTextures";
import { markShared } from "./sharedResources";
import { setAniso } from "./textureQuality";
import { isAnime, tintable } from "./worldStyle";
import {
  CEIL_PLANK_TILE, SHOJI_TILE, TATAMI_TILE,
  ceilingPlankMaterial, darkBoardMaterial, shojiTexture, tatamiMaterial,
} from "./animeInteriors";
import {
  ROOMS, WALLS, BUILDING, COURTYARD, STAIRS, ELEVATORS, ATRIUM_VOID, BUILD_H, WALL_T, DOOR_TOP, HALF_WALL_H,
  FLOOR_RISE, floorBaseY, wallEndMeetsAnother,
  type RoomSpec, type WallSpec, type DoorGap, type StairSpec, type ElevatorSpec,
} from "./layout";

interface Rect { minX: number; maxX: number; minZ: number; maxZ: number; }
const rectOf = (r: { minX: number; maxX: number; minZ: number; maxZ: number }): Rect =>
  ({ minX: r.minX, maxX: r.maxX, minZ: r.minZ, maxZ: r.maxZ });
const overlaps = (a: Rect, b: Rect): boolean =>
  a.minX < b.maxX && a.maxX > b.minX && a.minZ < b.maxZ && a.maxZ > b.minZ;

/** Footprints of every stair/lift shaft that passes through a horizontal slab at
 *  world height Y (so floor/ceiling slabs are punched open exactly where a shaft
 *  travels up through them — the top landing is open, the roof above stays solid). */
function shaftHolesAt(Y: number): Rect[] {
  const holes: Rect[] = [];
  for (const s of [...STAIRS, ...ELEVATORS]) if (s.yLow < Y && Y <= s.yHigh) holes.push(rectOf(s));
  return holes;
}

/** An interactive door leaf the scene animates (auto-swing or grab-to-toggle). */
export interface DoorHandle {
  pivot: THREE.Group;
  cx: number; cz: number; // opening centre (proximity trigger)
  floor: number;
  closed: number; // pivot.rotation.y when shut
  open: number;   // pivot.rotation.y when fully open
  auto: boolean;  // bathrooms auto-open on approach; others are grab-to-toggle
}

/** The animated parts of one elevator the scene drives: the cab (moves in y),
 *  its two sliding car doors (ride with the cab), and the per-floor landing doors
 *  + position indicator (static; the scene slides/lights the one at the cab). */
export interface ElevatorBuild {
  spec: ElevatorSpec;
  platform: THREE.Group;
  carDoorL: THREE.Object3D; carDoorR: THREE.Object3D;
  landings: { floor: number; doorL: THREE.Object3D; doorR: THREE.Object3D; indicator: THREE.Mesh }[];
  leafW: number; // how far each door leaf slides when fully open
}

export interface DiscoTile { mat: THREE.MeshStandardMaterial; col: number; row: number; baseHue: number; }

/** Handles the scene needs back (animated elevators + doors + nightclub geometry). */
export interface BuildResult {
  elevators: ElevatorBuild[];
  doors: DoorHandle[];
  discoTiles: DiscoTile[];
  spotlightCones: THREE.Mesh[];
}

/** PERF: post-build draw-call collapse. Walks the finished scene and bakes every
 *  STATIC, OPAQUE mesh that shares a material into ONE merged mesh per
 *  (floor, material, shadow-flags) bucket — turning the hundreds of repeated decor
 *  primitives (legs, pots, foliage, stools, stair treads, fixtures…) into a
 *  handful of draws. Bucketing by floor keeps per-floor frustum culling intact, so
 *  off-floor geometry is still skipped when it's out of view.
 *
 *  Anything that moves or animates is left untouched and keeps its own draw call:
 *  avatars (userData.parts), fire pits (userData.fire), alarm strobes
 *  (userData.alarmLens), transparent surfaces (glass/water), sprites/points/lights
 *  (not meshes), and anything tagged userData.noMerge (elevator cab + sliding
 *  doors + indicators, swinging door leaves, the live leaderboard screen).
 *
 *  Geometry is cloned before baking, so shared source geometries are never mutated;
 *  originals are removed pre-render (never uploaded to the GPU), so there's no leak. */

/** Windowless strip-venue INTERIORS (rects shrunk ~1u so the shell walls on the
 *  boundary stay out; `ceil` excludes the roof slab, which IS visible from the
 *  casino rooftop). Geometry inside one merges into its own per-region buckets
 *  tagged `userData.cullRect`, so the scene can hide whole merged interiors at
 *  distance — from outside they're never visible anyway. Mirrors the venue
 *  rects in decor.ts / scene.ts STRIP_CAM_ROOMS (keep in sync). */
export interface InteriorRegion { id: string; minX: number; maxX: number; minZ: number; maxZ: number; ceil: number }
const INTERIOR_REGIONS: InteriorRegion[] = [
  { id: "dive",     minX: -43, maxX: -12, minZ: -145, maxZ: -100, ceil: 6.5 },
  { id: "sapphire", minX: 12,  maxX: 43,  minZ: -145, maxZ: -100, ceil: 8 },
  { id: "nugget",   minX: 49,  maxX: 81,  minZ: -173, maxZ: -100, ceil: 14 },
  // minZ tracks the hall's actual back wall (-268). It used to stop at -189
  // while the wall was at -214, which made the whole grandstand end of the
  // building test as OUTDOORS — wrong env map and fog back there.
  { id: "apex",     minX: 85,  maxX: 155, minZ: -267, maxZ: -100, ceil: 18 },
  { id: "starlite", minX: -73, maxX: -49, minZ: -59,  maxZ: -11,  ceil: 9 },
  { id: "bank",     minX: -63, maxX: -47, minZ: -118, maxZ: -100, ceil: 7 },
];
/** True when (x,z,y) is inside one of the windowless strip-venue interiors.
 *  Those sit OUTSIDE the ROOMS grid, so "no room here" alone would wrongly call
 *  them outdoors. */
export function insideVenueInterior(x: number, z: number, y: number): boolean {
  return interiorRegionAt(x, z, y) !== null;
}

function interiorRegionAt(x: number, z: number, y: number): InteriorRegion | null {
  for (const r of INTERIOR_REGIONS) {
    if (x > r.minX && x < r.maxX && z > r.minZ && z < r.maxZ && y < r.ceil - 0.8) return r;
  }
  return null;
}


/** Collapse duplicate materials to one instance per distinct appearance.
 *
 *  Decor mints materials per prop — `new MeshStandardMaterial({ color })` inside
 *  builders and loops — so the scene ends up with hundreds of separate objects
 *  that render identically. Measured: 269 distinct appearances spread across
 *  1743 merge buckets, because the merge keys on material IDENTITY. One colour
 *  (#d700ff) alone had 56 instances; plain white MeshBasic had 100.
 *
 *  Deduplicating before bucketing lets all of those merge together instead of
 *  emitting a draw each.
 *
 *  Safe because it only touches merge-eligible meshes, which are static by the
 *  merge's own contract — anything animated is excluded before we get here. Note
 *  the merge ALREADY destroys per-mesh material identity for these (the source
 *  meshes are removed and replaced by one merged mesh), so nothing that works
 *  today depends on them staying distinct.
 *
 *  The key covers every property that changes how a material draws; if two
 *  materials agree on all of it, swapping one for the other is invisible. */
function dedupeMaterials(meshes: THREE.Mesh[]): number {
  const canon = new Map<string, THREE.Material>();
  let saved = 0;
  const texId = (t: THREE.Texture | null | undefined) => (t ? t.uuid : "-");
  for (const m of meshes) {
    const mat = m.material as THREE.MeshStandardMaterial;
    const key = [
      mat.type,
      mat.color?.getHexString() ?? "-",
      mat.emissive?.getHexString() ?? "-", mat.emissiveIntensity ?? 1,
      mat.roughness ?? -1, mat.metalness ?? -1, mat.envMapIntensity ?? 1,
      mat.side, mat.transparent, mat.opacity, mat.alphaTest,
      mat.depthWrite, mat.depthTest, mat.blending,
      mat.flatShading, mat.vertexColors, mat.fog, mat.toneMapped, mat.wireframe,
      texId(mat.map), texId(mat.normalMap), texId(mat.roughnessMap),
      texId(mat.metalnessMap), texId(mat.emissiveMap), texId(mat.aoMap), texId(mat.alphaMap),
    ].join("|");
    const hit = canon.get(key);
    if (!hit) { canon.set(key, mat); continue; }
    if (hit !== mat) { m.material = hit; saved++; }
  }
  return saved;
}

export function mergeSceneStatics(scene: THREE.Scene): void {
  scene.updateMatrixWorld(true);
  const excluded = (o: THREE.Object3D): boolean => {
    for (let p: THREE.Object3D | null = o; p; p = p.parent) {
      const u = p.userData;
      if (u.noMerge || u.fire || u.parts || u.alarmLens) return true;
    }
    return false;
  };
  const buckets = new Map<string, THREE.Mesh[]>();
  const wp = new THREE.Vector3();
  const eligible: THREE.Mesh[] = [];
  scene.traverse((o) => {
    const m = o as THREE.Mesh;
    if (!m.isMesh || Array.isArray(m.material)) return;
    const mat = m.material as THREE.Material | undefined;
    if (!mat || (mat as { transparent?: boolean }).transparent) return;
    if (!m.geometry || excluded(m)) return;
    eligible.push(m);
  });
  // Collapse identical-looking materials BEFORE bucketing, since the bucket key
  // is material identity.
  //
  // DANGER: any mesh the scene animates through its MATERIAL (a signal lamp, an
  // elevator indicator) must carry userData.noMerge. Those are built from
  // identical descriptions, so dedupe hands them all one shared instance and
  // every one of them then shows whichever state was written last. Toggling
  // .visible is just as unsafe: merged geometry renders unconditionally.
  const deduped = dedupeMaterials(eligible);
  for (const m of eligible) {
    m.getWorldPosition(wp);
    const floor = Math.max(0, Math.min(3, Math.round(wp.y / FLOOR_RISE)));
    // Venue interiors bucket separately (region id in the key) and get tagged
    // with a cull rect, so the scene can hide whole merged interiors at
    // distance — the strip venues are windowless, so their contents are
    // invisible from afar anyway. Shells/roofs stay untagged (region "").
    const region = interiorRegionAt(wp.x, wp.z, wp.y);
    // receiveShadow is normalised to true rather than keyed on. It doubled the
    // bucket count for every material — the same deduped material was emitting
    // up to 16 draws from floor x castShadow x receiveShadow — while costing
    // nothing to enable: receiving is a shader flag on geometry already being
    // drawn, unlike casting, which adds the object to the shadow depth pass and
    // so stays in the key. Static world geometry receiving shadows is also the
    // more correct look; the mixed flags across decor read as oversight.
    m.receiveShadow = true;
    const mat2 = m.material as THREE.Material;
    const key = `${floor}|${region?.id ?? ""}|${mat2.uuid}|${m.castShadow ? 1 : 0}`;
    const arr = buckets.get(key); if (arr) arr.push(m); else buckets.set(key, [m]);
  }
  // DEV: why does one material become many draws? The key below splits on floor,
  // venue region, shadow flags AND (below) geometry attribute signature, so a
  // single shared material like DARK_WOOD can emit a draw per combination.
  // Reported so the split can be attacked by cause instead of by guesswork.
  const splitBy = new Map<string, Set<string>>();
  for (const [key, meshes] of buckets) {
    const [floor, region, uuid, cast] = key.split("|");
    const mat = meshes[0].material as THREE.Material & { color?: THREE.Color };
    const name = `${mat.type}#${mat.color ? mat.color.getHexString() : ""}`;
    const set = splitBy.get(name) ?? new Set<string>();
    set.add(`f${floor}/r${region || "-"}/c${cast}/u${uuid.slice(0, 4)}`);
    splitBy.set(name, set);
  }

  // Why does an ELIGIBLE mesh still end up drawn on its own? The census reports
  // ~186 of these as "other"; they cost a draw each and the reason decides the
  // fix (a lone prop is unfixable, a lone attribute signature is normalisable).
  let loneBucket = 0, loneSig = 0, mergeFailed = 0, mergedAway = 0;
  for (const meshes of buckets.values()) {
    if (meshes.length < 2) { loneBucket += meshes.length; continue; } // nothing to collapse
    // Sub-group by geometry attribute signature: mergeGeometries() requires identical
    // attributes, so one odd geometry (e.g. missing a UV/index) would otherwise fail
    // the WHOLE bucket and leave it all un-merged (e.g. ~110 Nugget cabinets).
    const sub = new Map<string, THREE.Mesh[]>();
    for (const m of meshes) {
      const g = m.geometry;
      const sig = Object.keys(g.attributes).sort().join(",") + (g.index ? "|i" : "");
      const a = sub.get(sig); if (a) a.push(m); else sub.set(sig, [m]);
    }
    for (const group of sub.values()) {
      if (group.length < 2) { loneSig += group.length; continue; }
      const geos = group.map((m) => m.geometry.clone().applyMatrix4(m.matrixWorld));
      let merged: THREE.BufferGeometry | null = null;
      try { merged = mergeGeometries(geos, false); } catch { merged = null; }
      for (const g of geos) g.dispose();
      if (!merged) { mergeFailed += group.length; continue; } // still mismatched → leave as-is
      merged.computeBoundingSphere();
      const first = group[0];
      const mesh = new THREE.Mesh(merged, first.material as THREE.Material);
      mesh.userData.mergedStatic = true; // for the dev draw-call census
      mesh.castShadow = first.castShadow; mesh.receiveShadow = first.receiveShadow;
      first.getWorldPosition(wp);
      const region = interiorRegionAt(wp.x, wp.z, wp.y);
      if (region) mesh.userData.cullRect = region; // scene hides it at distance
      scene.add(mesh);
      mergedAway += group.length;
      for (const m of group) m.parent?.remove(m);
    }
  }

  const worst = [...splitBy.entries()]
    .map(([name, set]) => [name, set.size, [...set].slice(0, 6).join(" ")] as const)
    .filter((r) => r[1] > 1)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 12);
  if (worst.length) {
    console.debug(`[casino] merge: ${buckets.size} buckets from ${splitBy.size} appearances (${deduped} duplicate materials collapsed)`);
    console.debug(`[casino] merge: ${eligible.length} eligible -> ${mergedAway} merged away; still standalone: ${loneBucket} lone-bucket, ${loneSig} lone-attrib-signature, ${mergeFailed} merge-failed`);
    for (const [name, count, sample] of worst) {
      console.debug(`  ${name} -> ${count} buckets  ${sample}`);
    }
  }
}

// PERF: static wall/trim/frame boxes are collected here and merged into ONE mesh
// per material at the end (a few draw calls instead of ~150). `base` = dark-wood
// baseboards, `cove` = warm emissive crown strips at the wall/ceiling junction —
// both auto-generated per wall segment, each one merged draw call total.
interface MeshMerge { wall: THREE.BufferGeometry[]; trim: THREE.BufferGeometry[]; frame: THREE.BufferGeometry[]; base: THREE.BufferGeometry[]; cove: THREE.BufferGeometry[]; wains: THREE.BufferGeometry[]; }
/** Scale a geometry's UVs so a repeating texture tiles in WORLD units instead of
 *  stretching 0..1 across each wall segment (BoxGeometry UVs are per-face 0..1).
 *  End-cap faces get the long-axis scale too — they're a wall-thickness sliver
 *  tucked into junctions, so the stretch is invisible. */
function scaleUvs(geo: THREE.BufferGeometry, uS: number, vS: number): void {
  const uv = geo.getAttribute("uv") as THREE.BufferAttribute;
  for (let i = 0; i < uv.count; i++) uv.setXY(i, uv.getX(i) * uS, uv.getY(i) * vS);
}
function pushBox(arr: THREE.BufferGeometry[], geo: THREE.BufferGeometry, x: number, y: number, z: number): void {
  geo.translate(x, y, z);
  arr.push(geo);
}
function addMerged(scene: THREE.Scene, geos: THREE.BufferGeometry[], mat: THREE.Material, cast: boolean, receive: boolean): void {
  if (!geos.length) return;
  const merged = mergeGeometries(geos, false);
  for (const g of geos) g.dispose();
  if (!merged) return;
  const mesh = new THREE.Mesh(merged, mat);
  mesh.castShadow = cast; mesh.receiveShadow = receive;
  scene.add(mesh);
}

// Turns the pure-data floor plan in layout.ts into real geometry: wall meshes
// with automatic doorway gaps, overhead lintels, ajar door leaves, EXIT signs,
// per-floor carpet + ceiling slabs, dim-room accent floors, and a soft light
// per room. Registers an AABB collider for every solid wall sub-segment via the
// same `addCollider` callback that buildDecor() already uses (doorway gaps get
// no collider, so they're automatically walkable).
//
// `addCollider` gained an optional `floor` arg (the Phase-2 floor-gating seam)
// and an optional `top` (world Y of the collider's top — lets the player jump
// onto low half-walls; omitted = effectively unjumpable).
export type AddCollider = (minX: number, maxX: number, minZ: number, maxZ: number, floor?: number, top?: number) => void;

// ── Shared materials ─────────────────────────────────────────────────────────
// The anime base colour multiplies the shoji texture (see interiorWallSetup):
// the paper is drawn at full value, and this knocks it back so a papered wall
// still sits in a night interior instead of glowing.
const WALL_MAT = tintable(new THREE.MeshStandardMaterial({ color: 0x161a26, roughness: 0.82, metalness: 0.1 }), 0xa89c8a);
const TRIM_MAT = new THREE.MeshStandardMaterial({ color: 0xff3b8b, emissive: 0xff2b7b, emissiveIntensity: 1.6 });
const CEIL_MAT = new THREE.MeshStandardMaterial({ color: 0x0c0e16, roughness: 1 });
const CEIL_T = 0.3; // inter-floor ceiling slab thickness (solid, no see-through)
const DOORFRAME_MAT = tintable(new THREE.MeshStandardMaterial({ color: 0x6b4a1e, roughness: 0.4, metalness: 0.7 }), 0x8a6b3a);
const DOORLEAF_MAT = tintable(new THREE.MeshStandardMaterial({ color: 0x2a1810, roughness: 0.6, metalness: 0.15 }), 0x4a3524);
// Tinted glass door leaf (a touch more opaque/blue than the railing glass).
const DOOR_GLASS_MAT = new THREE.MeshStandardMaterial({ color: 0x9fe0ff, roughness: 0.08, metalness: 0.2, transparent: true, opacity: 0.32 });
// Architectural trim: dark-wood baseboard skirting every wall, and a warm cove
// strip at the wall/ceiling junction that fakes indirect ceiling lighting with
// pure emissive (no lights). Both merge into one draw call each via MeshMerge.
const BASEBOARD_MAT = tintable(new THREE.MeshStandardMaterial({ color: 0x241610, roughness: 0.85 }), 0x3d2a1c);
// The cove is already a paper-lantern glow — anime mode just warms it further.
const COVE_MAT = tintable(new THREE.MeshStandardMaterial({ color: 0x1a1410, emissive: 0xffd9a0, emissiveIntensity: 0.8, roughness: 0.6 }), 0x2a2018, 0xffc27a, 0.95);
markShared(WALL_MAT, TRIM_MAT, CEIL_MAT, DOORFRAME_MAT, DOORLEAF_MAT, DOOR_GLASS_MAT, BASEBOARD_MAT, COVE_MAT);
// Wainscot paneling for the lower wall band (and whole half-walls) — dark walnut
// wood, created lazily (canvas isn't available at import). ONE shared material.
const WAINSCOT_H = 1.15;
// One per style. The wainscot's colour lives in its generated wood MAP, not in
// the material's colour, so tintable() can't reach it — multiplying a near-black
// walnut map by a pale colour only ever gets darker. A Japanese room's timber is
// pale (hinoki), and a near-black dado under a paper wall reads as a Victorian
// dining room with shoji wallpaper, so anime needs a genuinely different map.
const _wainscot: Record<string, THREE.MeshStandardMaterial | undefined> = {};
function wainscotMat(): THREE.MeshStandardMaterial {
  const key = isAnime() ? "anime" : "vegas";
  let m = _wainscot[key];
  if (!m) {
    m = isAnime()
      ? woodMaterial({ base: "#b08a5e", grain: "#8a6840", roughness: 0.78, repeat: 1 })
      : woodMaterial({ base: "#2b1a10", grain: "#180d06", roughness: 0.72, repeat: 1 });
    m.userData.shared = true; // module-cached — never dispose across re-entries
    m.map!.userData.shared = true;
    m.normalMap!.userData.shared = true;
    _wainscot[key] = m;
  }
  return m;
}
// Subtle damask for the upper wall field: drawn in near-white grays so the
// multiply against WALL_MAT's dark navy stays a whisper, not wallpaper shouting.
let _damaskTex: THREE.CanvasTexture | null = null;
function damaskTexture(): THREE.CanvasTexture {
  if (_damaskTex) return _damaskTex;
  const c = document.createElement("canvas");
  const s = 256;
  c.width = c.height = s;
  const g = c.getContext("2d")!;
  g.fillStyle = "#ffffff";
  g.fillRect(0, 0, s, s);
  g.strokeStyle = "#e4e4e4";
  g.lineWidth = 2;
  for (let i = -s; i <= s; i += 128) { // diamond lattice
    g.beginPath(); g.moveTo(i, 0); g.lineTo(i + s, s); g.stroke();
    g.beginPath(); g.moveTo(i + s, 0); g.lineTo(i, s); g.stroke();
  }
  g.fillStyle = "#ececec"; // quatrefoil motif at the diamond centers
  for (const [mx, my] of [[64, 64], [192, 64], [64, 192], [192, 192]] as const) {
    for (let i = 0; i < 4; i++) {
      const a = (i / 4) * Math.PI * 2 + Math.PI / 4;
      g.beginPath(); g.arc(mx + Math.cos(a) * 9, my + Math.sin(a) * 9, 7, 0, Math.PI * 2); g.fill();
    }
  }
  const tex = new THREE.CanvasTexture(c);
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  tex.colorSpace = THREE.SRGBColorSpace;
  setAniso(tex);
  tex.userData.shared = true; // module-cached — never dispose across re-entries
  _damaskTex = tex;
  return tex;
}
const WALL_UV_TILE = 3.0;    // world units per damask tile on the upper field
const WAINS_UV_TILE = 2.2;   // world units per wood tile on the paneling
/** World units per tile on the upper wall field, for the CURRENT style. The two
 *  textures want different real-world scales — a damask motif reads at 3 units,
 *  a pair of shoji panels wants 2 so each screen lands at a believable metre
 *  wide — and getting this wrong is what makes a lattice look like chicken wire. */
const wallUvTile = () => (isAnime() ? SHOJI_TILE : WALL_UV_TILE);
const DIM_CARPET = new THREE.MeshStandardMaterial({ color: 0x1c0a14, roughness: 0.96 });
const TILE_MAT = tintable(new THREE.MeshStandardMaterial({ color: 0x6b7079, roughness: 0.35, metalness: 0.2 }), 0x8a8478);
const STEP_MAT = new THREE.MeshStandardMaterial({ color: 0x20242e, roughness: 0.5, metalness: 0.3 });
// Grand-stair carpet runner (shared across every tread of every flight). Casino
// red becomes the indigo of a shrine approach.
const STAIR_RUNNER = tintable(new THREE.MeshStandardMaterial({ color: 0x5a0e1c, roughness: 0.95 }), 0x21365e);
const STEP_NEON = new THREE.MeshStandardMaterial({ color: 0x16121f, roughness: 0.4, metalness: 0.4, emissive: 0xff2bd0, emissiveIntensity: 0.35 });
const RAIL_MAT = new THREE.MeshStandardMaterial({ color: 0xd9a93b, roughness: 0.3, metalness: 0.9, emissive: 0x3a2806, emissiveIntensity: 0.4 });
const GLASS_MAT = new THREE.MeshStandardMaterial({ color: 0x8fd6ff, roughness: 0.1, metalness: 0.1, transparent: true, opacity: 0.18 });
const LIFT_MAT = new THREE.MeshStandardMaterial({ color: 0x14171f, roughness: 0.4, metalness: 0.6 });
// Outdoor rooftop deck (stone pavers) + a clear walk-on skylight panel.
const DECK_MAT = new THREE.MeshStandardMaterial({ color: 0x2c2f38, roughness: 0.85, metalness: 0.1 });
const SKYLIGHT_MAT = new THREE.MeshStandardMaterial({ color: 0xafe0ff, roughness: 0.05, metalness: 0.1, transparent: true, opacity: 0.16, side: THREE.DoubleSide });
markShared(DIM_CARPET, TILE_MAT, STEP_MAT, STAIR_RUNNER, STEP_NEON, RAIL_MAT, GLASS_MAT, LIFT_MAT, DECK_MAT, SKYLIGHT_MAT);

// Patterned casino carpet — a distinct colourway per floor (cached). Proper
// loud-casino motif: diagonal lattice + corner fans + a center medallion per
// 6.4u tile, with a metallic accent per palette.
const CARPET_TILE = 6.4; // world units per carpet pattern tile (uniform on every floor)
const CARPET_PALETTES = [
  { bg: "#3a0d1e", line: "#5e1730", dot: "#7a204a", accent: "#c9973a" }, // floor 0 — crimson + gold
  { bg: "#0d1f3a", line: "#17405e", dot: "#2a78a0", accent: "#9ab8d8" }, // floor 1 — sapphire + silver-blue
  { bg: "#1f0d36", line: "#3a1758", dot: "#caa23a", accent: "#d8b04a" }, // floor 2 — royal purple + gold
];
const _carpetTex: (THREE.Texture | null)[] = [];
function carpetTexture(floor = 0): THREE.Texture {
  const v = Math.max(0, Math.min(floor, CARPET_PALETTES.length - 1));
  if (_carpetTex[v]) return _carpetTex[v]!;
  const p = CARPET_PALETTES[v];
  const c = document.createElement("canvas");
  const s = 256;
  c.width = c.height = s;
  const g = c.getContext("2d")!;
  g.fillStyle = p.bg;
  g.fillRect(0, 0, s, s);
  // Diagonal lattice (every 64px = 1.6u).
  g.strokeStyle = p.line;
  g.lineWidth = 3;
  for (let i = -s; i < s; i += 64) {
    g.beginPath(); g.moveTo(i, 0); g.lineTo(i + s, s); g.stroke();
    g.beginPath(); g.moveTo(i + s, 0); g.lineTo(i, s); g.stroke();
  }
  // Quarter-fan arc sets radiating from the tile corners (they meet across tile
  // seams — RepeatWrapping keeps them continuous).
  g.strokeStyle = p.accent;
  g.lineWidth = 2.5;
  g.globalAlpha = 0.45;
  for (const [cx, cy] of [[0, 0], [s, 0], [0, s], [s, s]] as const) {
    for (let r = 20; r <= 52; r += 8) { g.beginPath(); g.arc(cx, cy, r, 0, Math.PI * 2); g.stroke(); }
  }
  // Center medallion: two accent rings + a petal ring + a dot core.
  g.globalAlpha = 0.6;
  for (const r of [30, 22]) { g.beginPath(); g.arc(s / 2, s / 2, r, 0, Math.PI * 2); g.stroke(); }
  g.globalAlpha = 1;
  g.fillStyle = p.accent;
  for (let i = 0; i < 8; i++) {
    const a = (i / 8) * Math.PI * 2;
    g.beginPath(); g.arc(s / 2 + Math.cos(a) * 14, s / 2 + Math.sin(a) * 14, 3.5, 0, Math.PI * 2); g.fill();
  }
  g.fillStyle = p.dot;
  g.beginPath(); g.arc(s / 2, s / 2, 5, 0, Math.PI * 2); g.fill();
  // Small dots on the lattice cell centers (skip near the medallion).
  for (let x = 32; x < s; x += 64) for (let y = 32; y < s; y += 64) {
    if (Math.hypot(x - s / 2, y - s / 2) < 56) continue;
    g.beginPath(); g.arc(x, y, 3.5, 0, Math.PI * 2); g.fill();
  }
  const tex = new THREE.CanvasTexture(c);
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(1, 1); // tiling comes from world-space slab UVs (addSlab uvT)
  tex.colorSpace = THREE.SRGBColorSpace;
  setAniso(tex); // carpet is viewed at grazing angles constantly
  // carpetMatFor()'s material is tagged shared, which already shields this map
  // from disposeMaterial — but the texture is cached in its own right here, so
  // tag it directly rather than relying on that indirection holding.
  markShared(tex);
  _carpetTex[v] = tex;
  return tex;
}
const _carpetMat: (THREE.Material | null)[] = [];
function carpetMatFor(floor: number): THREE.Material {
  if (_carpetMat[floor]) return _carpetMat[floor]!;
  // Fine pile relief so carpet catches the AO/lighting instead of reading flat.
  const m = new THREE.MeshStandardMaterial({ map: carpetTexture(floor), normalMap: microNormal(0.5, 256, 16), roughness: 0.95, metalness: 0.0, envMapIntensity: 0.15 });
  m.userData.shared = true; // module-cached per floor + reused across re-entries — protects its map/normalMap from disposal
  _carpetMat[floor] = m;
  return m;
}

// ── Style-aware interior surfaces ───────────────────────────────────────────
//
// Each of these picks a WHOLE MATERIAL per style rather than swapping maps on a
// shared one. The materials are module singletons that outlive the scene, so
// mutating them per style is state that leaks from one scene into the next —
// the tintable() registry exists to make colour swaps safe, and there is no
// equivalent for maps. Two materials, chosen at build time, has no such problem.
//
// Each returns its tile size alongside the material because the two must agree:
// the tile size is what sets the real-world scale of the weave/lattice, and
// passing a carpet's 6.4 to a tatami texture would produce 3.2-metre mats.

function interiorFloor(floor: number): { mat: THREE.Material; tile: number } {
  return isAnime()
    ? { mat: tatamiMaterial(), tile: TATAMI_TILE }
    : { mat: carpetMatFor(floor), tile: CARPET_TILE };
}

function interiorCeiling(): { mat: THREE.Material; tile: number } {
  return isAnime()
    ? { mat: ceilingPlankMaterial(), tile: CEIL_PLANK_TILE }
    : { mat: CEIL_MAT, tile: 0 }; // vegas ceiling has no map — tiling is moot
}

/** Dim salons keep their moodiness: dark polished boards, not pale tatami. */
function dimFloorMat(): THREE.Material {
  return isAnime() ? darkBoardMaterial() : DIM_CARPET;
}

// ── Nightclub geometry ───────────────────────────────────────────────────────
// The DJ booth stays in the back "nightclub" room (it hosts the music-picker
// station), but the ANIMATED RGB dance floor + beat-synced spotlight cones now
// live in the CLUB ANNEX — one kit per level — where the dancing actually
// happens. (The old floor sat in the back room underneath the wrestling ring.)
function buildNightclub(scene: THREE.Scene): { discoTiles: DiscoTile[]; spotlightCones: THREE.Mesh[] } {
  const discoTiles: DiscoTile[] = [];
  const spotlightCones: THREE.Mesh[] = [];

  // ── Animated disco floors: 6×14 tiles per club-annex level, on the dance-floor
  //    rect decor.buildDanceClub leaves clear (x 52..60.4, z -30..-9). PERF: tile
  //    materials are shared ACROSS the four levels by (col,row) — the beat wave
  //    only depends on (col,row), so co-indexed tiles pulse identically. 84
  //    animated materials + DiscoTile entries instead of 336, and stepNightclub's
  //    cost is unchanged from the old single floor.
  const COLS = 6, ROWS = 14, TW = 1.4, TD = 1.5, FX0 = 52, FZ0 = -30;
  const HUES = [0.78, 0.83, 0.55, 0.33, 0.13, 0.04]; // purple,pink,cyan,green,orange,red
  const tileGeo = new THREE.PlaneGeometry(TW - 0.08, TD - 0.08);
  const groutMat = new THREE.MeshStandardMaterial({ color: 0x050508, roughness: 1 });
  const groutGeo = new THREE.PlaneGeometry(COLS * TW + 0.2, ROWS * TD + 0.2);
  const coneGeo = new THREE.ConeGeometry(1.6, 5.5, 12, 1, true);
  const tileMats: THREE.MeshStandardMaterial[] = [];
  for (let col = 0; col < COLS; col++) {
    for (let row = 0; row < ROWS; row++) {
      const hue = HUES[(col + row) % HUES.length];
      const mat = new THREE.MeshStandardMaterial({
        color: new THREE.Color().setHSL(hue, 1.0, 0.5),
        emissive: new THREE.Color().setHSL(hue, 1.0, 0.5),
        emissiveIntensity: 0.1,
        roughness: 0.1,
        metalness: 0.8,
      });
      tileMats[col * ROWS + row] = mat;
      discoTiles.push({ mat, col, row, baseHue: hue });
    }
  }
  for (let F = 0; F <= 3; F++) {
    const by = floorBaseY(F);
    const grout = new THREE.Mesh(groutGeo, groutMat);
    grout.rotation.x = -Math.PI / 2;
    grout.position.set(FX0 + ((COLS - 1) * TW) / 2, by + 0.04, FZ0 + ((ROWS - 1) * TD) / 2);
    scene.add(grout);
    for (let col = 0; col < COLS; col++) {
      for (let row = 0; row < ROWS; row++) {
        const mesh = new THREE.Mesh(tileGeo, tileMats[col * ROWS + row]);
        mesh.rotation.x = -Math.PI / 2;
        mesh.position.set(FX0 + col * TW, by + 0.055, FZ0 + row * TD);
        scene.add(mesh);
      }
    }
    // 4 beat-synced RGB spotlight cones over the floor corners (own material
    // each — stepNightclub tints/spins per cone by index).
    for (const [cx, cz] of [[53, -27], [59, -27], [53, -13], [59, -13]] as const) {
      const coneMat = new THREE.MeshStandardMaterial({
        color: 0xff00ff,
        emissive: 0xff00ff,
        emissiveIntensity: 1.2,
        transparent: true,
        opacity: 0.22,
        side: THREE.DoubleSide,
        depthWrite: false,
      });
      const cone = new THREE.Mesh(coneGeo, coneMat);
      cone.position.set(cx, by + 5.0, cz);
      cone.rotation.z = Math.PI; // point down
      cone.castShadow = false;
      scene.add(cone);
      spotlightCones.push(cone);
    }
  }

  // (The DJ booth moved to The Nugget's atrium — see decor.buildStrip. The back
  //  "nightclub" room is now The Arena, home to the wrestling ring alone.)
  return { discoTiles, spotlightCones };
}

// ── Main entry point ─────────────────────────────────────────────────────────
export function buildBuilding(scene: THREE.Scene, addCollider: AddCollider): BuildResult {
  // Give the painted walls a faint plaster relief so they catch the light/AO
  // instead of reading as flat panels. (Lazy — canvas isn't available at import.)
  const wm = WALL_MAT as THREE.MeshStandardMaterial;
  if (!wm.normalMap) {
    wm.normalMap = microNormal(0.35, 256, 10);
    // Brushed-steel relief on the metalwork (keeps their gold/dark colours).
    applyPbrRelief(RAIL_MAT, "metal", 4);
    applyPbrRelief(LIFT_MAT, "metal", 3);
    applyPbrRelief(STEP_MAT, "metal", 2);
  }
  // The wall albedo is the one map that DOES have to swap on a shared material:
  // WALL_MAT is referenced by identity in the merge pass and by buildWall, so
  // splitting it per style would mean threading a second material through both.
  // Keyed by style rather than by "is it set yet", because the guard above runs
  // once for the life of the PAGE while the style can change under it — a plain
  // set-once check leaves the second scene wearing the first scene's wallpaper.
  // (Vegas: a near-white damask multiplying the dark navy base, so it whispers.
  // Anime: shoji, drawn in full colour with the base knocking it back.)
  const wallStyle = isAnime() ? "anime" : "vegas";
  if (wm.userData.wallStyle !== wallStyle) {
    wm.userData.wallStyle = wallStyle;
    wm.map = isAnime() ? shojiTexture() : damaskTexture();
    wm.needsUpdate = true;
  }
  const wainscot = wainscotMat();
  buildFloorAndCeiling(scene);
  const doors: DoorHandle[] = [];
  const merge: MeshMerge = { wall: [], trim: [], frame: [], base: [], cove: [], wains: [] };
  for (const w of WALLS) buildWall(scene, addCollider, w, doors, merge);
  addMerged(scene, merge.wall, WALL_MAT, true, true);
  addMerged(scene, merge.trim, TRIM_MAT, false, false);
  addMerged(scene, merge.frame, DOORFRAME_MAT, false, false);
  addMerged(scene, merge.base, BASEBOARD_MAT, false, true);
  addMerged(scene, merge.cove, COVE_MAT, false, false);
  addMerged(scene, merge.wains, wainscot, true, true);
  buildAtriumColumns(scene, addCollider);
  buildAtriumRims(scene);
  buildCoffers(scene);
  for (const r of ROOMS) buildRoomLight(scene, r);
  const elevators = buildVerticalCirculation(scene, addCollider);
  // Glass railings around the central atrium void on every storey it passes
  // (floor 1 mezzanine + floor 2 penthouse); the rooftop caps it with glass.
  const v = ATRIUM_VOID;
  for (const vf of [1, 2]) {
    addRail(scene, addCollider, { minX: v.minX, maxX: v.maxX, minZ: v.maxZ - 0.1, maxZ: v.maxZ + 0.1 }, vf);
    addRail(scene, addCollider, { minX: v.minX, maxX: v.maxX, minZ: v.minZ - 0.1, maxZ: v.minZ + 0.1 }, vf);
    addRail(scene, addCollider, { minX: v.maxX - 0.1, maxX: v.maxX + 0.1, minZ: v.minZ, maxZ: v.maxZ }, vf);
    addRail(scene, addCollider, { minX: v.minX - 0.1, maxX: v.minX + 0.1, minZ: v.minZ, maxZ: v.maxZ }, vf);
  }
  const { discoTiles, spotlightCones } = buildNightclub(scene);
  return { elevators, doors, discoTiles, spotlightCones };
}

// Dark navy marble with gold seams for the atrium colonnade (lazy — canvas isn't
// available at import). ONE shared material so all shafts merge per floor bucket.
let COLUMN_MAT: THREE.MeshStandardMaterial | null = null;
// Anime: vermilion lacquered timber posts. A SEPARATE cached material rather
// than a tint of the marble one, for the usual reason — the marble's look is in
// its generated map, and a red-tinted navy marble is red navy marble. Vermilion
// shafts under the existing gold caps and plinths is, almost exactly, a temple
// colonnade; it's the cheapest structural change in the building.
let COLUMN_MAT_ANIME: THREE.MeshStandardMaterial | null = null;

/** Stacked colonnade framing the atrium void's four corners on every storey it
 *  passes (floors 0-2): marble shaft + gold cap/plinth (RAIL_MAT, merges with the
 *  railing gold). Gives the hall the structural rhythm real casinos have. Static,
 *  opaque, two shared materials → a handful of merged draws, zero lights. */
function buildAtriumColumns(scene: THREE.Scene, addCollider: AddCollider): void {
  let shaftMat: THREE.MeshStandardMaterial;
  if (isAnime()) {
    if (!COLUMN_MAT_ANIME) {
      COLUMN_MAT_ANIME = new THREE.MeshStandardMaterial({ color: 0xc0392b, roughness: 0.42, metalness: 0.05, envMapIntensity: 0.4 });
      markShared(COLUMN_MAT_ANIME);
    }
    shaftMat = COLUMN_MAT_ANIME;
  } else {
    if (!COLUMN_MAT) {
      COLUMN_MAT = marbleMaterial({ base: "#262b3a", vein: "#4a5268", roughness: 0.3 });
      COLUMN_MAT.userData.shared = true; // module-cached — never dispose across re-entries
      COLUMN_MAT.map!.userData.shared = true;
      COLUMN_MAT.normalMap!.userData.shared = true;
    }
    shaftMat = COLUMN_MAT;
  }
  const v = ATRIUM_VOID;
  const corners: [number, number][] = [
    [v.minX - 0.9, v.minZ - 0.9], [v.maxX + 0.9, v.minZ - 0.9],
    [v.minX - 0.9, v.maxZ + 0.9], [v.maxX + 0.9, v.maxZ + 0.9],
  ];
  const H = BUILD_H - 0.45; // shaft meets the ceiling slab's visible underside
  for (let f = 0; f <= 2; f++) {
    const baseY = floorBaseY(f);
    for (const [cx, cz] of corners) {
      const plinth = new THREE.Mesh(new THREE.CylinderGeometry(0.56, 0.62, 0.4, 14), RAIL_MAT);
      plinth.position.set(cx, baseY + 0.2, cz); plinth.receiveShadow = true; scene.add(plinth);
      const shaft = new THREE.Mesh(new THREE.CylinderGeometry(0.42, 0.46, H - 0.75, 14), shaftMat);
      shaft.position.set(cx, baseY + 0.4 + (H - 0.75) / 2, cz);
      shaft.castShadow = true; shaft.receiveShadow = true; scene.add(shaft);
      const cap = new THREE.Mesh(new THREE.CylinderGeometry(0.54, 0.42, 0.35, 14), RAIL_MAT);
      cap.position.set(cx, baseY + H - 0.175, cz); scene.add(cap);
      addCollider(cx - 0.55, cx + 0.55, cz - 0.55, cz + 0.55, f);
    }
  }
}

// Ceiling-mounted fire-alarm speaker/strobes in the hall — mirrors the
// `ceilingStrobes` list in decor.ts buildFireAlarms. Keep in sync: coffer
// beams carve a clearance around each so they never overlap an alarm device.
// (The hall devices sit at coffer cell centers — 4.5k+2.25 — so no carve fires
// for them today; the keep-clear stays as the safety net if either list moves.)
const CEIL_ALARM_CLEAR: { x: number; z: number; floor: number }[] = [
  { x: -20.25, z: -11.25, floor: 0 }, { x: 20.25, z: -11.25, floor: 0 },
  { x: -20.25, z: 11.25, floor: 0 }, { x: 20.25, z: 11.25, floor: 0 },
];

/** Subtract cut intervals from a set of 1-D spans (both inclusive ranges). */
function cutSpans(spans: [number, number][], cuts: [number, number][]): [number, number][] {
  let out = spans;
  for (const [c0, c1] of cuts) {
    const next: [number, number][] = [];
    for (const [a, b] of out) {
      if (c1 <= a || c0 >= b) { next.push([a, b]); continue; }
      if (c0 > a) next.push([a, c0]);
      if (c1 < b) next.push([c1, b]);
    }
    out = next;
  }
  return out;
}

/** Gold fascia framing the atrium void openings — the punched slab edges on
 *  floors 1/2 were raw carpet-to-void cuts — plus a low gold curb around the
 *  rooftop skylight (walk-over, no collider). RAIL_MAT → merges with the
 *  railing gold; ties the light well, columns, and chandelier together. */
function buildAtriumRims(scene: THREE.Scene): void {
  const v = ATRIUM_VOID; // centered on (0,0): x[-8,8] z[-5,5]
  const W = v.maxX - v.minX + 0.48, D = v.maxZ - v.minZ + 0.48; // wrap past the corners
  const bands: [number, number, number, number][] = [
    [W, 0.24, 0, v.minZ], [W, 0.24, 0, v.maxZ],   // north/south rims
    [0.24, D, v.minX, 0], [0.24, D, v.maxX, 0],   // west/east rims
  ];
  for (const F of [1, 2]) {
    const y = floorBaseY(F) - 0.25; // spans the slab edge, flush with the floor line
    for (const [bw, bd, bx, bz] of bands) {
      const m = new THREE.Mesh(new THREE.BoxGeometry(bw, 0.5, bd), RAIL_MAT);
      m.position.set(bx, y, bz);
      scene.add(m);
    }
  }
  const curbY = floorBaseY(3) + 0.09; // low lip framing the walk-on skylight
  for (const [bw, bd, bx, bz] of bands) {
    const m = new THREE.Mesh(new THREE.BoxGeometry(bw, 0.18, bd), RAIL_MAT);
    m.position.set(bx, curbY, bz);
    scene.add(m);
  }
}

/** Coffer beam grids under the BIG rooms' ceilings (hall, mezzanines, lounges):
 *  a criss-cross of dark wood beams hanging 0.2 below the slab, splitting the
 *  blank ceiling into coffers that catch the cove glow. Small/dim/service rooms
 *  keep their flat moody ceilings.
 *
 *  Beams lie on a WORLD-ALIGNED lattice (multiples of SPACING) and their spans
 *  MERGE across adjacent qualifying rooms — a per-room grid broke and misaligned
 *  at half-wall dividers even though the ceiling slab is continuous. Crossings
 *  at full walls hide inside the wall body (walls rise past the beam depth).
 *  Spans are split around the atrium void and carve clearances around ceiling
 *  fire-alarm strobes + the recessed can fixtures. Only rooms under the roofed
 *  BUILDING qualify — the courtyard is an open-air ROOMS entry with no ceiling
 *  slab. Everything merges into ONE mesh. */
function buildCoffers(scene: THREE.Scene): void {
  const geos: THREE.BufferGeometry[] = [];
  const v = ATRIUM_VOID;
  // Vertical shafts the beams must never cross: the stair run + both lifts
  // punch through every slab, so their rects get carved on EVERY floor's grid
  // (floor 0's atrium room isn't coffered, which is why only the upper grids
  // visibly clipped the staircase/elevator).
  const shafts = [...STAIRS, ...ELEVATORS].map((s) => ({ minX: s.minX, maxX: s.maxX, minZ: s.minZ, maxZ: s.maxZ }));
  const B_W = 0.16, B_H = 0.2, SPACING = COFFER_SPACING, INSET = 0.5;
  const lattice = (lo: number, hi: number): number[] => {
    const out: number[] = [];
    for (let k = Math.ceil((lo + 1) / SPACING); k * SPACING <= hi - 1; k++) out.push(k * SPACING);
    return out;
  };
  // Coalesce the per-room cover intervals along one lattice line (rooms sharing
  // a boundary produce touching intervals → one continuous beam), then inset
  // the OUTER ends off the enclosing walls.
  const mergedSpans = (ivs: [number, number][]): [number, number][] => {
    ivs.sort((a, b) => a[0] - b[0]);
    const out: [number, number][] = [];
    for (const iv of ivs) {
      const last = out[out.length - 1];
      if (last && iv[0] <= last[1] + 0.6) last[1] = Math.max(last[1], iv[1]);
      else out.push([iv[0], iv[1]]);
    }
    return out.map(([a, b]) => [a + INSET, b - INSET]);
  };
  for (let F = 0; F <= 2; F++) {
    const rs = ROOMS.filter((r) => r.floor === F && roomHasCoffers(r));
    if (!rs.length) continue;
    const under = floorBaseY(F) + BUILD_H - 0.45; // slab's visible underside
    const yC = under - B_H / 2;
    // Keep-clear discs on this floor's ceiling: [x, z, radius].
    const clear: [number, number, number][] = rs.flatMap((r) =>
      fixturePositions(r).map(([cx, cz]) => [cx, cz, 1.0] as [number, number, number]));
    for (const a of CEIL_ALARM_CLEAR) if (a.floor === F) clear.push([a.x, a.z, 0.8]);
    const x0 = Math.min(...rs.map((r) => r.minX)), x1 = Math.max(...rs.map((r) => r.maxX));
    const z0 = Math.min(...rs.map((r) => r.minZ)), z1 = Math.max(...rs.map((r) => r.maxZ));
    for (const bx of lattice(x0, x1)) { // beams running along Z, spread across X
      const ivs = rs.filter((r) => bx >= r.minX + 0.4 && bx <= r.maxX - 0.4)
        .map((r) => [r.minZ, r.maxZ] as [number, number]);
      if (!ivs.length) continue;
      const cuts: [number, number][] = [];
      for (const [cx, cz, cr] of clear) if (Math.abs(cx - bx) < cr + B_W / 2) cuts.push([cz - cr, cz + cr]);
      if (bx > v.minX - 0.3 && bx < v.maxX + 0.3) cuts.push([v.minZ, v.maxZ]);
      for (const s of shafts) if (bx > s.minX - 0.3 && bx < s.maxX + 0.3) cuts.push([s.minZ - 0.3, s.maxZ + 0.3]);
      for (const [a, b] of cutSpans(mergedSpans(ivs), cuts)) {
        if (b - a < 1) continue;
        const geo = new THREE.BoxGeometry(B_W, B_H, b - a);
        geo.translate(bx, yC, (a + b) / 2);
        geos.push(geo);
      }
    }
    for (const bz of lattice(z0, z1)) { // beams running along X, spread across Z
      const ivs = rs.filter((r) => bz >= r.minZ + 0.4 && bz <= r.maxZ - 0.4)
        .map((r) => [r.minX, r.maxX] as [number, number]);
      if (!ivs.length) continue;
      const cuts: [number, number][] = [];
      for (const [cx, cz, cr] of clear) if (Math.abs(cz - bz) < cr + B_W / 2) cuts.push([cx - cr, cx + cr]);
      if (bz > v.minZ - 0.3 && bz < v.maxZ + 0.3) cuts.push([v.minX, v.maxX]);
      for (const s of shafts) if (bz > s.minZ - 0.3 && bz < s.maxZ + 0.3) cuts.push([s.minX - 0.3, s.maxX + 0.3]);
      for (const [a, b] of cutSpans(mergedSpans(ivs), cuts)) {
        if (b - a < 1) continue;
        const geo = new THREE.BoxGeometry(b - a, B_H, B_W);
        geo.translate((a + b) / 2, yC, bz);
        geos.push(geo);
      }
    }
  }
  addMerged(scene, geos, BASEBOARD_MAT, false, false);
}

/** A floor/ceiling rectangle. faceUp = floor (normal +Y), else ceiling (-Y).
 *  thickness>0 builds a solid slab box (y is the VISIBLE face) instead of a
 *  zero-thickness plane — used between storeys so nothing z-fights / shows through. */
function addSlab(scene: THREE.Scene, r: Rect, y: number, mat: THREE.Material, faceUp: boolean, thickness = 0, uvT = 0): void {
  const w = r.maxX - r.minX, d = r.maxZ - r.minZ;
  if (w <= 0.02 || d <= 0.02) return;
  const cx = (r.minX + r.maxX) / 2, cz = (r.minZ + r.maxZ) / 2;
  if (thickness > 0) {
    const box = new THREE.BoxGeometry(w, thickness, d);
    // Same world-space UV remap as the plane branch below, and needed for the
    // same reason: a BoxGeometry's UVs run 0..1 per FACE, so a textured ceiling
    // would stretch one copy of its texture across whatever slab it landed on —
    // giant planks over the hall, tiny ones over a small room, and a visible
    // scale jump at every seam. Mapping by world XZ makes the boards continuous
    // across the whole storey. The side faces get one axis flattened, which is
    // invisible on a 0.3-thick slab seen edge-on at ceiling height.
    if (uvT > 0) {
      const pos = box.attributes.position, uv = box.attributes.uv;
      for (let i = 0; i < pos.count; i++) uv.setXY(i, (cx + pos.getX(i)) / uvT, (cz + pos.getZ(i)) / uvT);
      uv.needsUpdate = true;
    }
    const m = new THREE.Mesh(box, mat);
    // y is the visible face: floor → top face at y; ceiling → bottom face at y.
    m.position.set(cx, faceUp ? y - thickness / 2 : y + thickness / 2, cz);
    m.receiveShadow = true;
    scene.add(m);
    return;
  }
  const geo = new THREE.PlaneGeometry(w, d);
  // uvT > 0 → tile the texture by WORLD position (tile = uvT units) instead of the
  // default 0..1 per-rect UVs. This keeps tiling continuous + uniform when a slab
  // is cut into sub-rects around holes (atrium/shafts) — otherwise each piece
  // stretches the texture to its own size (the floor 2/3 carpet seams).
  if (uvT > 0) {
    const pos = geo.attributes.position, uv = geo.attributes.uv;
    for (let i = 0; i < pos.count; i++) uv.setXY(i, (cx + pos.getX(i)) / uvT, (cz - pos.getY(i)) / uvT);
    uv.needsUpdate = true;
  }
  const m = new THREE.Mesh(geo, mat);
  m.rotation.x = faceUp ? -Math.PI / 2 : Math.PI / 2;
  m.position.set(cx, y, cz);
  m.receiveShadow = true;
  scene.add(m);
}

/** rect minus a hole → up to 4 border rects (guillotine split). */
function subtractRect(r: Rect, h: Rect): Rect[] {
  const ox0 = Math.max(r.minX, h.minX), ox1 = Math.min(r.maxX, h.maxX);
  const oz0 = Math.max(r.minZ, h.minZ), oz1 = Math.min(r.maxZ, h.maxZ);
  if (ox0 >= ox1 || oz0 >= oz1) return [r]; // no overlap
  const out: Rect[] = [];
  if (oz0 > r.minZ) out.push({ minX: r.minX, maxX: r.maxX, minZ: r.minZ, maxZ: oz0 });
  if (oz1 < r.maxZ) out.push({ minX: r.minX, maxX: r.maxX, minZ: oz1, maxZ: r.maxZ });
  if (ox0 > r.minX) out.push({ minX: r.minX, maxX: ox0, minZ: oz0, maxZ: oz1 });
  if (ox1 < r.maxX) out.push({ minX: ox1, maxX: r.maxX, minZ: oz0, maxZ: oz1 });
  return out;
}

export function addSlabWithHoles(scene: THREE.Scene, rect: Rect, y: number, mat: THREE.Material, faceUp: boolean, holes: Rect[], thickness = 0, uvT = 0): void {
  let rects: Rect[] = [rect];
  for (const hole of holes) {
    const next: Rect[] = [];
    for (const r of rects) next.push(...subtractRect(r, hole));
    rects = next;
  }
  for (const r of rects) addSlab(scene, r, y, mat, faceUp, thickness, uvT);
}

function buildFloorAndCeiling(scene: THREE.Scene): void {
  const footprint = rectOf(BUILDING);

  // Ground-floor carpet (tatami in anime) over the roofed building — no gaps at
  // doorways.
  const g0 = interiorFloor(0);
  addSlab(scene, footprint, 0, g0.mat, true, 0, g0.tile);

  // Open-air courtyard pavement (dark stone), slightly below the carpet level.
  const paveMat = new THREE.MeshStandardMaterial({ color: 0x23262e, roughness: 0.85, metalness: 0.1 });
  addSlab(scene, rectOf(COURTYARD), 0, paveMat, true);

  // Ground-floor accent floors (dim salon / service kitchen).
  for (const r of ROOMS) {
    if (r.floor !== 0 || (!r.dim && !r.service)) continue;
    addSlab(scene, rectOf(r), 0.01, r.service ? TILE_MAT : dimFloorMat(), true);
  }

  // Ground-floor ceiling over the WHOLE footprint (minus the stair/lift shafts),
  // sitting just under the floor-2 floor. Covering everything — including under
  // the floor-2 rooms — stops floor 1 being see-through from below (the floor-2
  // floor plane is single-sided and faces up, so it isn't visible from beneath).
  // Ground-floor ceiling: also open the central atrium so the hall is double-height.
  // A THICK slab (visible underside at BUILD_H-0.45) sits in the plenum below the
  // floor above so nothing from the storey above z-fights / shows through it.
  const ceil = interiorCeiling();
  addSlabWithHoles(scene, footprint, BUILD_H - 0.45, ceil.mat, false, [...shaftHolesAt(BUILD_H - 0.45), ATRIUM_VOID], CEIL_T, ceil.tile);

  // Upper storeys (floor 1, 2, …): each gets a floor slab + a ceiling slab as
  // SINGLE continuous planes over that storey's footprint (the rooms tile it
  // exactly). One slab avoids z-fighting seams where walls were opened between
  // rooms. Dim/service rooms get a thin accent overlay. The central atrium void
  // is a 2-storey light well (open through floor 1's floor only); higher floors
  // sit solid over it. The stair/lift shafts punch through every storey they
  // pass (computed per slab height), and the topmost ceiling is a solid roof.
  const upperFloors = [...new Set(ROOMS.filter((r) => r.floor > 0 && !r.annex).map((r) => r.floor))].sort((a, b) => a - b);
  for (const F of upperFloors) {
    const rs = ROOMS.filter((r) => r.floor === F && !r.annex); // annex (club) slabs are custom
    const footF: Rect = {
      minX: Math.min(...rs.map((r) => r.minX)), maxX: Math.max(...rs.map((r) => r.maxX)),
      minZ: Math.min(...rs.map((r) => r.minZ)), maxZ: Math.max(...rs.map((r) => r.maxZ)),
    };
    const base = floorBaseY(F);
    const ceilY = base + BUILD_H - 0.45; // visible underside; thick slab in the plenum
    const isRoof = rs.some((r) => r.open); // the open-air rooftop level
    // Floor slab: shaft holes + the central atrium void (open all the way up).
    const floorHoles = [...shaftHolesAt(base), ATRIUM_VOID];
    const fl = interiorFloor(F);
    addSlabWithHoles(scene, footF, base, isRoof ? DECK_MAT : fl.mat, true, floorHoles, 0, isRoof ? 0 : fl.tile);
    if (isRoof) {
      // Open-air roof: a clear walk-on skylight caps the atrium void, and only the
      // covered (non-open) rooms get a roof slab — the deck is open to the sky.
      addSlab(scene, rectOf(ATRIUM_VOID), base, SKYLIGHT_MAT, true);
      for (const r of rs) {
        if (r.open) continue;
        addSlabWithHoles(scene, rectOf(r), ceilY, ceil.mat, false, shaftHolesAt(ceilY), CEIL_T, ceil.tile);
      }
    } else {
      // Ceiling: a thick solid slab (no z-fight / see-through), punched for any
      // shaft continuing up + the atrium void (so the light well stays open).
      addSlabWithHoles(scene, footF, ceilY, ceil.mat, false, [...shaftHolesAt(ceilY), ATRIUM_VOID], CEIL_T, ceil.tile);
    }
    for (const r of rs) {
      if (r.open || (!r.dim && !r.service)) continue;
      const holes = shaftHolesAt(base).filter((h) => overlaps(h, rectOf(r)));
      addSlabWithHoles(scene, rectOf(r), base + 0.02, r.service ? TILE_MAT : dimFloorMat(), true, holes);
    }
  }
}

/** Length of the flush return at an exposed trim end. */
const TRIM_RETURN = 0.06;
/** Push a PROUD trim run (skirting / chair rail — both a hair wider than the
 *  wall so they read as architecture, not a painted band) along one wall
 *  segment. Where an end is EXPOSED the proud run stops short and a flush block
 *  (exactly the wall thickness, no lip) returns it into the wall face — without
 *  that, the lip carries on past the end of the wall and hangs over open floor
 *  as a black strip. Junction ends keep the full proud run, so corners still
 *  meet. Total length always equals the segment: the trim stays flush, never
 *  short. */
function pushProudRun(
  arr: THREE.BufferGeometry[], horizontal: boolean, thickness: number, height: number,
  proud: number, s: number, e: number, fixed: number, y: number, expS: boolean, expE: boolean,
): void {
  const mid = (s + e) / 2;
  const rs = expS ? Math.min(s + TRIM_RETURN, mid) : s;
  const re = expE ? Math.max(e - TRIM_RETURN, mid) : e;
  const box = (len: number, depth: number): THREE.BufferGeometry => horizontal
    ? new THREE.BoxGeometry(len, height, depth)
    : new THREE.BoxGeometry(depth, height, len);
  const put = (a: number, b: number, depth: number): void => {
    if (b - a < 1e-4) return;
    const c = (a + b) / 2;
    pushBox(arr, box(b - a, depth), horizontal ? c : fixed, y, horizontal ? fixed : c);
  };
  put(rs, re, thickness + proud); // proud main run
  put(s, rs, thickness);          // flush returns at exposed ends
  put(re, e, thickness);
}

function buildWall(scene: THREE.Scene, addCollider: AddCollider, w: WallSpec, doorHandles: DoorHandle[], merge: MeshMerge): void {
  const horizontal = w.z1 === w.z2; // wall varies along x
  const thickness = w.thickness ?? WALL_T;
  // Full-height walls stop just shy of the next floor's slab (BUILD_H === the
  // floor rise) so their tops tuck into the plenum between the ceiling slab
  // (BUILD_H - 0.15) and the floor-above slab (BUILD_H) — otherwise the top face
  // lands exactly on the upper floor and z-fights / pokes through it.
  const height = w.half ? HALF_WALL_H : (w.height ?? BUILD_H - 0.1);
  const floor = w.floor ?? 0;
  const baseY = floorBaseY(floor);
  const axisStart = horizontal ? Math.min(w.x1, w.x2) : Math.min(w.z1, w.z2);
  const axisEnd = horizontal ? Math.max(w.x1, w.x2) : Math.max(w.z1, w.z2);
  const fixed = horizontal ? w.z1 : w.x1;

  // Solid sub-segments are the wall span minus the door gaps.
  const doors = (w.doors ?? []).slice().sort((a, b) => a.start - b.start);
  let cursor = axisStart;
  const segs: [number, number][] = [];
  for (const d of doors) {
    if (d.start > cursor) segs.push([cursor, d.start]);
    cursor = Math.max(cursor, d.end);
  }
  if (cursor < axisEnd) segs.push([cursor, axisEnd]);

  for (const [s, e] of segs) {
    const len = e - s;
    if (len < 0.02) continue;
    const mid = (s + e) / 2;
    // Which ends of this sub-segment are EXPOSED (nothing to hide proud trim in)?
    // A wall end that meets no other wall, or — on a half-wall — a door-gap edge:
    // half-wall openings get no jamb, where full-wall ones do.
    const expS = Math.abs(s - axisStart) < 1e-6 ? !wallEndMeetsAnother(w, s, horizontal) : !!w.half;
    const expE = Math.abs(e - axisEnd) < 1e-6 ? !wallEndMeetsAnother(w, e, horizontal) : !!w.half;
    // Two-tone wall: walnut wainscot paneling below WAINSCOT_H (half-walls are
    // paneled head to toe — they're 1.3 tall, basically a wainscot band), a
    // damask-papered field above, split by a chair rail. UVs are rescaled to
    // world units so the patterns tile instead of stretching per segment.
    if (height <= WAINSCOT_H + 0.4) {
      const geo = horizontal
        ? new THREE.BoxGeometry(len, height, thickness)
        : new THREE.BoxGeometry(thickness, height, len);
      scaleUvs(geo, len / WAINS_UV_TILE, height / WAINS_UV_TILE);
      pushBox(merge.wains, geo, horizontal ? mid : fixed, baseY + height / 2, horizontal ? fixed : mid);
    } else {
      const lo = horizontal
        ? new THREE.BoxGeometry(len, WAINSCOT_H, thickness)
        : new THREE.BoxGeometry(thickness, WAINSCOT_H, len);
      scaleUvs(lo, len / WAINS_UV_TILE, WAINSCOT_H / WAINS_UV_TILE);
      pushBox(merge.wains, lo, horizontal ? mid : fixed, baseY + WAINSCOT_H / 2, horizontal ? fixed : mid);
      const upH = height - WAINSCOT_H;
      const up = horizontal
        ? new THREE.BoxGeometry(len, upH, thickness)
        : new THREE.BoxGeometry(thickness, upH, len);
      scaleUvs(up, len / wallUvTile(), upH / wallUvTile());
      pushBox(merge.wall, up, horizontal ? mid : fixed, baseY + WAINSCOT_H + upH / 2, horizontal ? fixed : mid);
      // Chair rail capping the paneling (same wood as the baseboards).
      pushProudRun(merge.base, horizontal, thickness, 0.09, 0.05, s, e, fixed, baseY + WAINSCOT_H + 0.045, expS, expE);
    }

    if (w.trim) {
      const tgeo = horizontal
        ? new THREE.BoxGeometry(len, 0.28, thickness + 0.04)
        : new THREE.BoxGeometry(thickness + 0.04, 0.28, len);
      pushBox(merge.trim, tgeo, horizontal ? mid : fixed, baseY + height - 1.2, horizontal ? fixed : mid);
    }

    // Baseboard skirting on every wall segment (both faces — the board is a hair
    // wider than the wall), so walls meet the carpet like architecture instead of
    // a hard box edge. Half-walls get it too; door gaps are naturally skipped.
    // At an exposed end the proud lip returns flush (see pushProudRun) instead of
    // carrying on past the wall face into open floor.
    pushProudRun(merge.base, horizontal, thickness, 0.22, 0.06, s, e, fixed, baseY + 0.11, expS, expE);

    // Warm emissive cove strip where full-height walls meet the ceiling slab
    // (underside at BUILD_H - 0.45) — reads as concealed cove lighting without
    // costing a single PointLight. Skipped for half/short walls.
    if (!w.half && height >= BUILD_H - 0.5) {
      const cgeo = horizontal
        ? new THREE.BoxGeometry(len, 0.12, thickness + 0.05)
        : new THREE.BoxGeometry(thickness + 0.05, 0.12, len);
      pushBox(merge.cove, cgeo, horizontal ? mid : fixed, baseY + BUILD_H - 0.45 - 0.06, horizontal ? fixed : mid);
    }

    // Collider for exactly this solid sub-segment (door gaps stay walkable).
    // Pass the wall top so the player can hop onto waist-high half-walls.
    const top = baseY + height;
    if (horizontal) addCollider(s, e, fixed - thickness / 2, fixed + thickness / 2, floor, top);
    else addCollider(fixed - thickness / 2, fixed + thickness / 2, s, e, floor, top);
  }

  for (const d of (w.doors ?? [])) {
    buildDoor(scene, d, horizontal, fixed, thickness, height, baseY, !!w.half, w.floor ?? 0, doorHandles, merge);
  }
}

function buildDoor(
  scene: THREE.Scene, d: DoorGap, horizontal: boolean,
  fixed: number, thickness: number, wallH: number, baseY: number, half: boolean,
  floor: number, doorHandles: DoorHandle[], merge: MeshMerge,
): void {
  const mid = (d.start + d.end) / 2;
  const gap = d.end - d.start;
  // Opening height: capped at the wall height (half-walls have a low opening
  // and need no lintel/jambs/leaf — they're just a gap in a waist-high rail).
  const openH = Math.min(DOOR_TOP, wallH);

  if (!half) {
    // Overhead lintel filling wall-top → DOOR_TOP so you can't see over.
    const lintelH = wallH - DOOR_TOP;
    if (lintelH > 0.1) {
      const lgeo = horizontal
        ? new THREE.BoxGeometry(gap, lintelH, thickness)
        : new THREE.BoxGeometry(thickness, lintelH, gap);
      scaleUvs(lgeo, gap / wallUvTile(), lintelH / wallUvTile()); // tiles in world units like the wall field
      pushBox(merge.wall, lgeo, horizontal ? mid : fixed, baseY + DOOR_TOP + lintelH / 2, horizontal ? fixed : mid);
    }

    // Slim gold door-frame jambs flanking the opening.
    for (const edge of [d.start, d.end]) {
      const jgeo = horizontal
        ? new THREE.BoxGeometry(0.14, openH, thickness + 0.06)
        : new THREE.BoxGeometry(thickness + 0.06, openH, 0.14);
      pushBox(merge.frame, jgeo, horizontal ? edge : fixed, baseY + openH / 2, horizontal ? fixed : edge);
    }
    // Head casing + cornice lip capping the jambs — matches the wall trim system
    // (baseboards/chair rails) so doorways read as finished openings, not gaps.
    const hgeo = horizontal
      ? new THREE.BoxGeometry(gap + 0.56, 0.26, thickness + 0.06)
      : new THREE.BoxGeometry(thickness + 0.06, 0.26, gap + 0.56);
    pushBox(merge.frame, hgeo, horizontal ? mid : fixed, baseY + openH + 0.13, horizontal ? fixed : mid);
    const cgeo = horizontal
      ? new THREE.BoxGeometry(gap + 0.9, 0.12, thickness + 0.1)
      : new THREE.BoxGeometry(thickness + 0.1, 0.12, gap + 0.9);
    pushBox(merge.frame, cgeo, horizontal ? mid : fixed, baseY + openH + 0.32, horizontal ? fixed : mid);

    // Door leaf/leaves — swung ~90° open and hinged at a JAMB EDGE (the leaf's
    // near edge sits on the hinge; the pivot Group is placed exactly at the jamb
    // and the leaf is offset half its width inside, so it rotates about the edge,
    // not its centre). Visual only (no collider) so the doorway stays passable.
    // Wide/exterior openings get two leaves hinged at opposite jambs.
    if (d.leaf) {
      const leafH = openH - 0.1;
      const double = d.exterior || gap >= 5;
      const leafW = (double ? gap / 2 : gap) - 0.06;
      const OPEN = 2.7; // ~155° — swings fully back to sit against the wall
      // dir = which way the leaf extends from its hinge jamb toward the opening;
      // rot = swing angle (the two halves of a double door mirror each other).
      const hinges = double
        ? [{ at: d.start, dir: 1, rot: -OPEN }, { at: d.end, dir: -1, rot: OPEN }]
        : [{ at: d.start, dir: 1, rot: -OPEN }];
      for (const h of hinges) {
        // The leaf's long axis must follow the wall direction: along X for a
        // horizontal wall, along Z for a vertical one. (Getting this wrong made
        // the leaf float sideways, detached from the jamb.)
        const geo = horizontal
          ? new THREE.BoxGeometry(leafW, leafH, 0.09)
          : new THREE.BoxGeometry(0.09, leafH, leafW);
        const leaf = new THREE.Mesh(geo, d.glass ? DOOR_GLASS_MAT : DOORLEAF_MAT);
        const pivot = new THREE.Group();
        // Pivot sits exactly on the jamb; the leaf is offset half its width so
        // its near edge rides the hinge (rotates about the edge, not the centre).
        if (horizontal) {
          pivot.position.set(h.at, baseY + leafH / 2, fixed);
          leaf.position.x = (leafW / 2) * h.dir;
        } else {
          pivot.position.set(fixed, baseY + leafH / 2, h.at);
          leaf.position.z = (leafW / 2) * h.dir;
        }
        pivot.add(leaf);
        scene.add(pivot);
        // Every leaf is an interactive handle. Auto doors (bathrooms, front
        // doors) start shut and swing open on approach; others start propped
        // open and are grab-to-toggle (F). Double doors register both leaves so
        // they swing together.
        pivot.rotation.y = d.auto ? 0 : h.rot;
        doorHandles.push({
          pivot,
          cx: horizontal ? mid : fixed,
          cz: horizontal ? fixed : mid,
          floor, closed: 0, open: h.rot, auto: !!d.auto,
        });
      }
    }
  }

  // Lit EXIT sign. On a full wall it mounts to the wall above the door; over a
  // half-wall opening (no wall above) it hangs from the ceiling on a drop rod so
  // it's always attached to something.
  // Door signs sit on the lintel above the opening; nudge them clear of the wall
  // face (sign box is only ~0.07 deep, walls are 0.5-0.7 thick → otherwise buried).
  const SIGN_OFF = 0.42;
  if (d.exitSign) {
    const faceNeg = d.exitFace ? d.exitFace === "neg" : fixed > 0;
    const off = faceNeg ? -SIGN_OFF : SIGN_OFF;
    const sx = horizontal ? mid : fixed + off, sz = horizontal ? fixed + off : mid;
    const sign = makeStaticSign("EXIT", "#33ff66", horizontal, faceNeg);
    // If the door also has a room-name sign, sit the EXIT sign higher so the two
    // never intersect (the name sits at DOOR_TOP + 0.4).
    const y = baseY + DOOR_TOP + (d.sign ? 1.05 : 0.5);
    sign.position.set(sx, y, sz);
    scene.add(sign);
    if (half) {
      // Drop rod + small canopy up to the ceiling.
      const top = baseY + BUILD_H;
      const rod = new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.03, top - (y + 0.28), 6), DOORFRAME_MAT);
      rod.position.set(sx, (y + 0.28 + top) / 2, sz);
      const canopy = new THREE.Mesh(new THREE.BoxGeometry(0.3, 0.06, 0.3), DOORFRAME_MAT);
      canopy.position.set(sx, top - 0.03, sz);
      scene.add(rod, canopy);
    } else {
      // Small mounting bracket bridging the sign back to the wall face.
      const bracket = new THREE.Mesh(
        horizontal ? new THREE.BoxGeometry(1.3, 0.5, 0.1) : new THREE.BoxGeometry(0.1, 0.5, 1.3),
        new THREE.MeshStandardMaterial({ color: 0x0a0c12, roughness: 0.6 }),
      );
      bracket.position.set(horizontal ? mid : fixed, y, horizontal ? fixed : mid);
      scene.add(bracket);
    }
  }

  // Static room sign anchored above the opening (e.g. restroom 🚹/🚺).
  if (d.sign) {
    const color = d.sign.includes("🚺") ? "#ff66bb" : d.sign.includes("🚹") ? "#66aaff" : "#cfd6e6";
    const faceNeg = fixed > 0;
    const off = faceNeg ? -SIGN_OFF : SIGN_OFF;
    const sign = makeStaticSign(d.sign, color, horizontal, faceNeg);
    const y = baseY + DOOR_TOP + 0.4;
    if (horizontal) sign.position.set(mid, y, fixed + off);
    else sign.position.set(fixed + off, y, mid);
    scene.add(sign);
  }
}

const SIGN_BACK_MAT = new THREE.MeshStandardMaterial({ color: 0x0a0c12, roughness: 0.6 });
markShared(SIGN_BACK_MAT);

/** A static (non-billboard) lit sign panel aligned to a wall. The text shows on
 *  ONE face only; the back + edges are a solid dark frame box (so a ceiling-hung
 *  sign isn't invisible from behind). `horizontal` = wall varies along x (panel
 *  faces ±z); `faceNeg` flips it to face the negative axis (toward the interior). */
export function makeStaticSign(text: string, color: string, horizontal: boolean, faceNeg: boolean, height = 0.55): THREE.Object3D {
  const tex = signTexture(text, color);
  const img = tex.image as HTMLCanvasElement;
  const h = height;
  const wq = (img.width / img.height) * h;
  const g = new THREE.Group();
  // Solid frame box (gives the sign a back + bezel); built facing +Z locally.
  const back = new THREE.Mesh(new THREE.BoxGeometry(wq + 0.06, h + 0.06, 0.07), SIGN_BACK_MAT);
  g.add(back);
  // Lit text panel just in front of the box face.
  const panel = new THREE.Mesh(
    new THREE.PlaneGeometry(wq, h),
    new THREE.MeshBasicMaterial({ map: tex, transparent: true, side: THREE.FrontSide, depthWrite: false }),
  );
  panel.position.z = 0.037;
  g.add(panel);
  if (horizontal) g.rotation.y = faceNeg ? Math.PI : 0;        // face -z / +z
  else g.rotation.y = faceNeg ? -Math.PI / 2 : Math.PI / 2;    // face -x / +x
  return g;
}

// Recessed-can look: a bright core tucked up near the slab, ringed by a dark
// metal rim slightly below it — from an angle the rim occludes the core edge,
// so the lamp reads as recessed instead of a glowing puck stuck on the ceiling.
const FIXTURE_GEO = new THREE.CylinderGeometry(0.48, 0.48, 0.12, 18);
const FIXTURE_RIM_GEO = new THREE.RingGeometry(0.46, 0.72, 24);
const FIXTURE_RIM_MAT = new THREE.MeshStandardMaterial({ color: 0x0b0d13, roughness: 0.5, metalness: 0.5 });
markShared(FIXTURE_GEO, FIXTURE_RIM_GEO, FIXTURE_RIM_MAT);
const fixtureMats = new Map<string, THREE.MeshStandardMaterial>();
function fixtureMat(color: number, intensity: number): THREE.MeshStandardMaterial {
  const key = `${color}:${intensity}`;
  let m = fixtureMats.get(key);
  if (!m) { m = new THREE.MeshStandardMaterial({ color, emissive: color, emissiveIntensity: intensity }); fixtureMats.set(key, m); }
  return m;
}

// Coffer lattice pitch — beams at multiples of this, cell centers at k*P + P/2.
const COFFER_SPACING = 4.5;
const snapToCofferCell = (c: number) =>
  Math.round((c - COFFER_SPACING / 2) / COFFER_SPACING) * COFFER_SPACING + COFFER_SPACING / 2;
/** Does this room get a coffer beam grid? (Shared filter for buildCoffers and
 *  the fixture snapping below.) Big, lit-style rooms under the roofed BUILDING;
 *  small/dim/service/annex/outdoor rooms keep flat ceilings. */
function roomHasCoffers(r: RoomSpec): boolean {
  return !r.open && !r.annex && !r.dim && !r.service
    && r.minX >= BUILDING.minX - 0.1 && r.maxX <= BUILDING.maxX + 0.1
    && r.minZ >= BUILDING.minZ - 0.1 && r.maxZ <= BUILDING.maxZ + 0.1
    && (r.maxX - r.minX) * (r.maxZ - r.minZ) >= 350;
}

/** Recessed-can fixture spots for a lit room — shared by buildRoomLight (which
 *  places the cans + light pools) and buildCoffers (which routes beams AROUND
 *  them so a beam never slices through a can). Sparse grid, inset 6u, skipping
 *  the room's noFixtureZone. In coffered rooms the cans SNAP to the nearest
 *  coffer cell center — a can near a beam line forced the keep-clear carve,
 *  which read as a hole punched in the ceiling grid; centered cans look
 *  designed and leave the grid continuous. */
function fixturePositions(r: RoomSpec): [number, number][] {
  if (!r.light) return [];
  const cols = (r.maxX - r.minX) > 22 ? 2 : 1;
  const rows = (r.maxZ - r.minZ) > 22 ? 2 : 1;
  const coffered = roomHasCoffers(r);
  const out: [number, number][] = [];
  for (let i = 0; i < cols; i++) {
    for (let j = 0; j < rows; j++) {
      let fx = THREE.MathUtils.lerp(r.minX + 6, r.maxX - 6, cols === 1 ? 0.5 : i / (cols - 1));
      let fz = THREE.MathUtils.lerp(r.minZ + 6, r.maxZ - 6, rows === 1 ? 0.5 : j / (rows - 1));
      if (coffered) { fx = snapToCofferCell(fx); fz = snapToCofferCell(fz); } // ≤2.25u move; fixtures start ≥6 from walls
      const nz = r.noFixtureZone;
      if (nz && fx >= nz.minX && fx <= nz.maxX && fz >= nz.minZ && fz <= nz.maxZ) continue;
      out.push([fx, fz]);
    }
  }
  return out;
}

function buildRoomLight(scene: THREE.Scene, r: RoomSpec): void {
  if (!r.light) return;
  const base = floorBaseY(r.floor);
  const ceil = r.ceilingY ?? base + BUILD_H;
  // PERF: no per-room PointLight (forward rendering evaluates every light on
  // every fragment — ~20 room lights tanked FPS). Rooms are lit by the global
  // ambient/hemisphere + these emissive ceiling fixtures (tinted to the room).
  // Dim rooms (high-limit salons) get a much fainter fixture so they read as
  // moodier/darker rather than just dark-coloured under full-bright fixtures.
  // Large open gaming floors (hall, mezzanines) get noticeably brighter fixtures
  // + light pools than the cosy side rooms — the side/dim rooms keep their mood.
  // The ceiling is 9m up and the lights use physical 1/d² decay, so they must be
  // hung well below it (and run hot) to actually reach the floor.
  const big = !r.dim && (r.maxX - r.minX) * (r.maxZ - r.minZ) > 1400;
  const mat = fixtureMat(r.light.color, r.dim ? 0.06 : (big ? 1.05 : 0.55));
  // Keep the LIGHT count low (forward rendering pays per light per fragment) — a
  // sparse 2×2 grid — but use gentle 1/d decay so each light spreads wide + even
  // and reaches the corners, instead of a 1/d² hotspot that needs many lights.
  // The big open gaming floors run noticeably brighter than the cosy/dim side
  // rooms (which keep their mood) so the main floor reads bright and inviting.
  // Pool lights sit AT fixture height (just under the can at base+8.45), not
  // hung mid-air: a light floating at y≈5 threw "phantom stage light" speculars
  // onto glossy floors with nothing visible to cast them ([[render gotchas]]).
  // Intensity/range compensate (decay 1 → scale by the height ratio) so floor
  // illumination is unchanged; speculars now line up with the glowing discs.
  const poolIntensity = r.dim ? 0 : (big ? 12.5 : 4.9);
  const poolRange = big ? 56 : 34;
  const poolDecay = 1.0;
  const poolY = base + 8.1;
  for (const [fx, fz] of fixturePositions(r)) {
    // NB: the slab's VISIBLE underside is ceil - 0.45 (thick slab in the
    // plenum) — the old disc at ceil - 0.18 was buried inside the slab and
    // never visible from below. Hang the can off the real underside.
    const under = ceil - 0.45;
    const disc = new THREE.Mesh(FIXTURE_GEO, mat);
    disc.position.set(fx, under - 0.03, fz); // core tucked up against the slab
    scene.add(disc);
    const rim = new THREE.Mesh(FIXTURE_RIM_GEO, FIXTURE_RIM_MAT);
    rim.rotation.x = Math.PI / 2; // annulus facing DOWN, just below the core
    rim.position.set(fx, under - 0.1, fz);
    scene.add(rim);
    // Real warm light pool under each fixture so the room is actually lit (not
    // just a glowing disc). Tagged so the scene culls these to the current floor
    // only (keeps the active light count bounded for forward rendering).
    if (poolIntensity > 0) {
      const pl = new THREE.PointLight(r.light.color, poolIntensity, poolRange, poolDecay);
      pl.position.set(fx, poolY, fz); // hung below the tall ceiling so it lights the floor
      pl.userData.roomLight = true;
      scene.add(pl);
    }
  }
  // Dim rooms get ONE real warm pool of light (a moody spill over the tables in
  // an otherwise dark room) — the actual "dim lighting", not just dark colours.
  if (r.dim) {
    const pool = new THREE.PointLight(r.light.color, 0.6, 20, 2);
    pool.position.set((r.minX + r.maxX) / 2, base + 4.4, (r.minZ + r.maxZ) / 2);
    scene.add(pool);
  }
}

// ── Stairs + elevators (Phase 2) ─────────────────────────────────────────────
function buildVerticalCirculation(scene: THREE.Scene, addCollider: AddCollider): ElevatorBuild[] {
  for (const s of STAIRS) buildStaircase(scene, s);   // steps only
  buildStairwellShell(scene, addCollider);            // ONE full-height glass + rails (no per-flight overlap)
  return ELEVATORS.map((e) => buildElevator(scene, addCollider, e));
}

/** A glass enclosure built per STAIRWELL (flights grouped by footprint), so the
 *  separate casino + nightclub stairwells each get their own shell. */
function buildStairwellShell(scene: THREE.Scene, addCollider: AddCollider): void {
  const groups = new Map<string, StairSpec[]>();
  for (const s of STAIRS) {
    const key = `${s.minX},${s.maxX},${s.minZ},${s.maxZ}`;
    (groups.get(key) ?? groups.set(key, []).get(key)!).push(s);
  }
  for (const flights of groups.values()) {
    if (flights.every((f) => f.neon)) continue; // open neon club stairs build no glass shell
    buildOneStairwellShell(scene, addCollider, flights);
  }
}

/** One stairwell's enclosure: a single full-height glass balustrade on the open
 *  side (so per-flight panels can't z-fight), a gold cap rail at each landing,
 *  open-side colliders per floor, and a top guard rail. */
function buildOneStairwellShell(scene: THREE.Scene, addCollider: AddCollider, flights: StairSpec[]): void {
  if (!flights.length) return;
  const minX = Math.min(...flights.map((s) => s.minX));
  const maxX = Math.max(...flights.map((s) => s.maxX));
  const minZ = Math.min(...flights.map((s) => Math.min(s.minZ, s.maxZ)));
  const maxZ = Math.max(...flights.map((s) => Math.max(s.minZ, s.maxZ)));
  const yLow = Math.min(...flights.map((s) => s.yLow));
  const yHigh = Math.max(...flights.map((s) => s.yHigh));
  const lowFloor = Math.round(yLow / FLOOR_RISE);
  const topFloor = Math.round(yHigh / FLOOR_RISE);
  // Single continuous glass on the open (west / minX) side.
  const glassH = (yHigh - yLow) + 1.8;
  const glass = new THREE.Mesh(new THREE.BoxGeometry(0.12, glassH, maxZ - minZ), GLASS_MAT);
  glass.position.set(minX, yLow + glassH / 2, (minZ + maxZ) / 2);
  scene.add(glass);
  // Glass return along the back/underside (minZ end) of the run — GROUND FLOOR
  // ONLY: there the z=minZ plane is under the rising flight (open base to enclose).
  // On every floor above, z=minZ is exactly where the stairs' top meets the floor
  // (the step-off), so a panel there would wall it shut.
  const back = new THREE.Mesh(new THREE.BoxGeometry(maxX - minX, FLOOR_RISE, 0.12), GLASS_MAT);
  back.position.set((minX + maxX) / 2, yLow + FLOOR_RISE / 2, minZ);
  scene.add(back);
  // Gold cap handrail at each landing + a collider so you can't step off the open side.
  for (let f = lowFloor; f <= topFloor; f++) {
    const cap = new THREE.Mesh(new THREE.BoxGeometry(0.16, 0.1, maxZ - minZ), RAIL_MAT);
    cap.position.set(minX, floorBaseY(f) + 1.1, (minZ + maxZ) / 2);
    scene.add(cap);
    addCollider(minX - 0.1, minX + 0.1, minZ, maxZ, f);
  }
  // Guard rail across the far (maxZ) edge of the well on the top arrival floor.
  addRail(scene, addCollider, { minX, maxX, minZ: maxZ - 0.1, maxZ: maxZ + 0.1 }, topFloor);
}

/** A glass balustrade with a gold cap + a full-floor collider, on one floor. */
function addRail(scene: THREE.Scene, addCollider: AddCollider, r: Rect, floor: number, height = 1.15): void {
  addCollider(r.minX, r.maxX, r.minZ, r.maxZ, floor);
  const w = Math.max(r.maxX - r.minX, 0.08), d = Math.max(r.maxZ - r.minZ, 0.08);
  const cx = (r.minX + r.maxX) / 2, cz = (r.minZ + r.maxZ) / 2;
  const base = floorBaseY(floor);
  const glass = new THREE.Mesh(new THREE.BoxGeometry(w, height, d), GLASS_MAT);
  glass.position.set(cx, base + height / 2, cz);
  const cap = new THREE.Mesh(new THREE.BoxGeometry(w + 0.04, 0.08, d + 0.04), RAIL_MAT);
  cap.position.set(cx, base + height, cz);
  scene.add(glass, cap);
}

function buildStaircase(scene: THREE.Scene, s: StairSpec): void {
  const width = s.maxX - s.minX;
  const cx = (s.minX + s.maxX) / 2;
  const n = 18;
  const run = s.highAt - s.lowAt;     // signed run along the axis
  const rise = s.yHigh - s.yLow;
  // Each tread is a chunky slab whose TOP sits at the tread height; the block
  // thickness is capped (~1.4) so a stacked upper flight reads as a normal flight
  // of steps over open headroom (not one solid mass that walls up at the landing).
  for (let i = 0; i < n; i++) {
    const treadY = s.yLow + rise * ((i + 1) / n);
    const rawH = treadY - s.yLow;
    if (rawH < 0.02) continue;
    const blockH = Math.min(rawH, 1.4);
    const zA = s.lowAt + run * (i / n);
    const zB = s.lowAt + run * ((i + 1) / n);
    const depth = Math.abs(zB - zA) + 0.03;
    const step = new THREE.Mesh(new THREE.BoxGeometry(width, blockH, depth), s.neon ? STEP_NEON : STEP_MAT);
    step.position.set(cx, treadY - blockH / 2, (zA + zB) / 2);
    step.castShadow = true;
    step.receiveShadow = true;
    scene.add(step);
    if (!s.neon) {
      // Casino-stair dressing: a red carpet runner down the centre of each tread
      // + a brass nosing strip on the exposed edge. Shared mats (RAIL_MAT gold
      // merges with the railings; one runner material) → merged draws.
      const runner = new THREE.Mesh(new THREE.BoxGeometry(width * 0.46, 0.04, depth + 0.02), STAIR_RUNNER);
      runner.position.set(cx, treadY + 0.005, (zA + zB) / 2);
      runner.receiveShadow = true;
      scene.add(runner);
      const edgeZ = zA + (run > 0 ? 0.045 : -0.045); // exposed (approach-side) tread lip
      const nosing = new THREE.Mesh(new THREE.BoxGeometry(width * 0.46 + 0.24, 0.05, 0.08), RAIL_MAT);
      nosing.position.set(cx, treadY + 0.005, edgeZ);
      scene.add(nosing);
    }
  }
}

const LIFT_DOOR_MAT = new THREE.MeshStandardMaterial({ color: 0x9aa0aa, roughness: 0.3, metalness: 0.85 });
// Matte cab floor — the old metallic deck mirrored the cab light blindingly.
const LIFT_FLOOR_MAT = new THREE.MeshStandardMaterial({ color: 0x1b1e28, roughness: 0.92, metalness: 0.04 });
const LIFT_PANEL_MAT = new THREE.MeshStandardMaterial({ color: 0x0c0e15, roughness: 0.5, metalness: 0.5 });
const LIFT_BTN_MAT = new THREE.MeshStandardMaterial({ color: 0xffe6a0, emissive: 0xffcf66, emissiveIntensity: 0.5, roughness: 0.4 });
markShared(LIFT_DOOR_MAT, LIFT_FLOOR_MAT, LIFT_PANEL_MAT, LIFT_BTN_MAT);

/** A realistic glass scenic lift: a full-height glazed shaft, a moving cab with a
 *  ceiling light + handrail + in-car operating panel, two sliding car doors, and
 *  per-floor landing doors, call panels, and a position indicator. The scene
 *  drives the cab height, door slide, and indicator state. */
function buildElevator(scene: THREE.Scene, addCollider: AddCollider, e: ElevatorSpec): ElevatorBuild {
  const w = e.maxX - e.minX, d = e.maxZ - e.minZ;
  const cx = (e.minX + e.maxX) / 2, cz = (e.minZ + e.maxZ) / 2;
  const H = 3.4;              // cab interior height
  const openW = 3.0;         // doorway width
  const leafW = openW / 2;   // each leaf is half the opening (slides by leafW)
  const doorH = 3.0;
  const shaftTop = e.yHigh + H + 0.4;
  const floors: number[] = [];
  for (let f = 0; f <= Math.round(e.yHigh / FLOOR_RISE); f++) floors.push(f);

  // ── Static shaft enclosure (glass on N/E/W; south is the doorways) ──
  for (const [px, pz] of [[e.minX, e.minZ], [e.maxX, e.minZ], [e.minX, e.maxZ], [e.maxX, e.maxZ]] as const) {
    const post = new THREE.Mesh(new THREE.CylinderGeometry(0.11, 0.11, shaftTop, 10), LIFT_MAT);
    post.position.set(px, shaftTop / 2, pz);
    scene.add(post);
  }
  const backGlass = new THREE.Mesh(new THREE.BoxGeometry(w, shaftTop, 0.06), GLASS_MAT);
  backGlass.position.set(cx, shaftTop / 2, e.maxZ);
  const westGlass = new THREE.Mesh(new THREE.BoxGeometry(0.06, shaftTop, d), GLASS_MAT);
  westGlass.position.set(e.minX, shaftTop / 2, cz);
  const eastGlass = new THREE.Mesh(new THREE.BoxGeometry(0.06, shaftTop, d), GLASS_MAT);
  eastGlass.position.set(e.maxX, shaftTop / 2, cz);
  // Roof cap over the shaft.
  const cap = new THREE.Mesh(new THREE.BoxGeometry(w + 0.2, 0.2, d + 0.2), LIFT_MAT);
  cap.position.set(cx, shaftTop, cz);
  scene.add(backGlass, westGlass, eastGlass, cap);

  // Barriers on the 3 glazed sides at every floor so you can only enter via the
  // south doorway (the ground gets collider-only barriers; upper landings get a
  // gold-capped guard rail as well).
  for (const f of floors) {
    if (f === 0) {
      addCollider(e.minX, e.maxX, e.maxZ - 0.08, e.maxZ + 0.08, 0);
      addCollider(e.minX - 0.08, e.minX + 0.08, e.minZ, e.maxZ, 0);
      addCollider(e.maxX - 0.08, e.maxX + 0.08, e.minZ, e.maxZ, 0);
      continue;
    }
    addRail(scene, addCollider, { minX: e.minX, maxX: e.maxX, minZ: e.maxZ - 0.08, maxZ: e.maxZ + 0.08 }, f);
    addRail(scene, addCollider, { minX: e.minX - 0.08, maxX: e.minX + 0.08, minZ: e.minZ, maxZ: e.maxZ }, f);
    addRail(scene, addCollider, { minX: e.maxX - 0.08, maxX: e.maxX + 0.08, minZ: e.minZ, maxZ: e.maxZ }, f);
  }

  // ── Per-floor landing doors, frames, call panel, and position indicator ──
  const landings: ElevatorBuild["landings"] = [];
  for (const f of floors) {
    const by = floorBaseY(f);
    // Door frame: header above the opening + two jambs flanking it.
    const header = new THREE.Mesh(new THREE.BoxGeometry(openW + 0.5, H - doorH, 0.16), LIFT_MAT);
    header.position.set(cx, by + doorH + (H - doorH) / 2, e.minZ);
    scene.add(header);
    for (const jx of [cx - openW / 2 - 0.12, cx + openW / 2 + 0.12]) {
      const jamb = new THREE.Mesh(new THREE.BoxGeometry(0.18, doorH, 0.18), LIFT_MAT);
      jamb.position.set(jx, by + doorH / 2, e.minZ);
      scene.add(jamb);
    }
    // Sliding landing door leaves (closed = meeting at centre).
    const doorL = new THREE.Mesh(new THREE.BoxGeometry(leafW, doorH, 0.07), LIFT_DOOR_MAT);
    doorL.position.set(cx - leafW / 2, by + doorH / 2, e.minZ);
    const doorR = new THREE.Mesh(new THREE.BoxGeometry(leafW, doorH, 0.07), LIFT_DOOR_MAT);
    doorR.position.set(cx + leafW / 2, by + doorH / 2, e.minZ);
    scene.add(doorL, doorR);
    // Hall call panel on the east jamb.
    const panel = new THREE.Mesh(new THREE.BoxGeometry(0.18, 0.5, 0.08), LIFT_PANEL_MAT);
    panel.position.set(cx + openW / 2 + 0.32, by + 1.4, e.minZ - 0.05);
    scene.add(panel);
    for (const dy of [0.1, -0.1]) {
      const btn = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.05, 0.04, 12), LIFT_BTN_MAT);
      btn.rotation.x = Math.PI / 2;
      btn.position.set(cx + openW / 2 + 0.32, by + 1.4 + dy, e.minZ - 0.1);
      scene.add(btn);
    }
    // Position indicator above the doorway (lit when the cab is at this floor).
    const indicator = new THREE.Mesh(
      new THREE.BoxGeometry(0.6, 0.18, 0.06),
      new THREE.MeshStandardMaterial({ color: 0x222530, emissive: 0x33ff66, emissiveIntensity: 0.0 }),
    );
    // Stand proud of the header face (front of the header sits at minZ-0.08);
    // its own back face must clear that or the two z-fight.
    indicator.position.set(cx, by + H - 0.3, e.minZ - 0.13);
    // Recoloured per landing by updateElevatorSystem. Every landing builds an
    // identical material, so without this the merge's dedupe would give them all
    // ONE material and the whole shaft would show a single floor's state.
    indicator.userData.noMerge = true;
    scene.add(indicator);
    landings.push({ floor: f, doorL, doorR, indicator });
  }

  // ── Moving cab (scene animates platform.y). Local floor top at local y = 0. ──
  const platform = new THREE.Group();
  const deck = new THREE.Mesh(new THREE.BoxGeometry(w - 0.16, 0.16, d - 0.16), LIFT_FLOOR_MAT);
  deck.position.y = -0.08; deck.castShadow = true;
  const deckTrim = new THREE.Mesh(new THREE.BoxGeometry(w - 0.05, 0.05, d - 0.05), RAIL_MAT);
  const ceiling = new THREE.Mesh(new THREE.BoxGeometry(w - 0.16, 0.14, d - 0.16), LIFT_MAT);
  ceiling.position.y = H;
  const ceilLight = new THREE.Mesh(new THREE.BoxGeometry(w - 0.9, 0.06, d - 0.9),
    new THREE.MeshStandardMaterial({ color: 0xfff4d8, emissive: 0xfff0c8, emissiveIntensity: 0.4 }));
  ceilLight.position.y = H - 0.1;
  platform.add(deck, deckTrim, ceiling, ceilLight);
  // Cab walls (back + sides) — glass so the scenic ride reads through; the south
  // face holds the car doors.
  const backWall = new THREE.Mesh(new THREE.BoxGeometry(w - 0.16, H, 0.06), GLASS_MAT);
  backWall.position.set(0, H / 2, d / 2 - 0.12);
  const leftWall = new THREE.Mesh(new THREE.BoxGeometry(0.06, H, d - 0.16), GLASS_MAT);
  leftWall.position.set(-(w / 2 - 0.1), H / 2, 0);
  const rightWall = new THREE.Mesh(new THREE.BoxGeometry(0.06, H, d - 0.16), GLASS_MAT);
  rightWall.position.set(w / 2 - 0.1, H / 2, 0);
  platform.add(backWall, leftWall, rightWall);
  // Handrail around the back + sides.
  for (const [rw, rd, rx, rz] of [[w - 0.3, 0.06, 0, d / 2 - 0.2], [0.06, d - 0.3, -(w / 2 - 0.15), 0], [0.06, d - 0.3, w / 2 - 0.15, 0]] as const) {
    const rail = new THREE.Mesh(new THREE.BoxGeometry(rw, 0.06, rd), RAIL_MAT);
    rail.position.set(rx, 1.05, rz);
    platform.add(rail);
  }
  // In-car operating panel (COP) on the right wall by the door.
  const cop = new THREE.Mesh(new THREE.BoxGeometry(0.1, 1.1, 0.4), LIFT_PANEL_MAT);
  cop.position.set(w / 2 - 0.16, 1.4, -(d / 2 - 0.7));
  platform.add(cop);
  // Buttons centred on the panel (was a fixed 1.7 - 0.28·i, which dropped the 4th
  // floor button off the bottom edge).
  const nBtn = floors.length, btnGap = 0.24;
  for (let i = 0; i < nBtn; i++) {
    const btn = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.05, 0.03, 12), LIFT_BTN_MAT);
    btn.rotation.z = Math.PI / 2;
    btn.position.set(w / 2 - 0.21, 1.4 + ((nBtn - 1) / 2 - i) * btnGap, -(d / 2 - 0.7));
    platform.add(btn);
  }
  // Sliding car doors on the south face (ride with the cab).
  const carDoorL = new THREE.Mesh(new THREE.BoxGeometry(leafW, doorH, 0.07), LIFT_DOOR_MAT);
  carDoorL.position.set(-leafW / 2, doorH / 2, -(d / 2 - 0.18));
  const carDoorR = new THREE.Mesh(new THREE.BoxGeometry(leafW, doorH, 0.07), LIFT_DOOR_MAT);
  carDoorR.position.set(leafW / 2, doorH / 2, -(d / 2 - 0.18));
  platform.add(carDoorL, carDoorR);
  platform.position.set(cx, e.yLow, cz);
  scene.add(platform);

  return { spec: e, platform, carDoorL, carDoorR, landings, leafW };
}

// Dev: this module is a live-instance engine — a hot patch can't swap code
// inside the already-running scene, which leaves MIXED module versions
// (stale loops/sockets/ghost cars). Force a clean full reload instead.
if (import.meta.hot) import.meta.hot.accept(() => { window.location.reload(); });
