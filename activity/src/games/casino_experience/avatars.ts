import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import type { AvatarLook } from "./types";

// PERF: every avatar is the same set of primitive shapes — only the colors differ
// per person. The primitive SOURCE geometry is built once and shared (_geoCache);
// at build time the meshes that hang off the SAME rigid joint are merged into one
// geometry with baked per-vertex COLORS, and every merged part of every avatar
// renders with the single AVATAR_BODY_MAT (vertexColors). A standard clothed
// avatar is ~13 draw calls (was ~26–37 meshes × ~6 unique materials each), so a
// 40-avatar floor stops dominating the draw-call/material-switch budget.
//
// Disposal contract:
//   • merged geometries are PER-AVATAR (colors are baked in) → intentionally NOT
//     tagged userData.shared, so the scene's disposeGroup() frees them.
//   • the primitive bake sources (_geoCache), merged hat geometry, hat materials,
//     accent materials and AVATAR_BODY_MAT are shared/module-cached → tagged
//     userData.shared so disposeGroup() leaves them alive for the app's life.
const _geoCache = new Map<string, THREE.BufferGeometry>();
function sharedGeo(key: string, make: () => THREE.BufferGeometry): THREE.BufferGeometry {
  let g = _geoCache.get(key);
  if (!g) { g = make(); g.userData.shared = true; _geoCache.set(key, g); }
  return g;
}

// Procedural humanoid avatars — no asset files (matches the driving/royale scene
// conventions). Every avatar is a small THREE.Group assembled from primitives so
// it ships in the JS bundle: a believable low-poly person with a head + subtle
// face, a tapered torso, jointed arms and legs (built on pivot groups so the
// limbs swing from the shoulder/hip during the walk cycle), and an optional hat.
//
// Origin is at the FEET (y = 0 is the ground); the figure stands ~1.8 tall and
// faces +Z. The scene owns world position and the vertical bob — animateAvatar
// only rotates the limb pivots.

// ── Vertex-color bake ────────────────────────────────────────────────────────

/** THE one material every rigid (merged) body part of every avatar uses. Shared →
 *  tagged so disposeGroup() never frees it. Per-part color lives in the geometry's
 *  baked vertex-color attribute. Anything that needs to TINT a body (sweat sheen)
 *  must clone this first — see scene.sweatSkin. */
export const AVATAR_BODY_MAT = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.8, metalness: 0.03 });
AVATAR_BODY_MAT.userData.shared = true;

/** Small accent materials (clothed bulge / chest shaping) cached by color so they
 *  are shared across avatars — never disposed. */
const _accentMatCache = new Map<string, THREE.MeshStandardMaterial>();
function accentMat(color: number, roughness = 0.85, metalness = 0.04): THREE.MeshStandardMaterial {
  const key = `${color}:${roughness}:${metalness}`;
  let m = _accentMatCache.get(key);
  if (!m) {
    m = new THREE.MeshStandardMaterial({ color, roughness, metalness });
    m.userData.shared = true;
    _accentMatCache.set(key, m);
  }
  return m;
}

interface BakePart {
  geo: THREE.BufferGeometry;
  color: number;
  matrix?: THREE.Matrix4; // local transform baked into the vertices
  own?: boolean;          // true = throwaway geometry we may mutate (skips the protective clone)
}

const _bakeColor = new THREE.Color();
const _xq = new THREE.Quaternion();
const _xe = new THREE.Euler();
const _xp = new THREE.Vector3();
const _xs = new THREE.Vector3();
/** Local-transform matrix for a bake part (applied like a Mesh: scale → rotate → translate). */
function xform(px: number, py: number, pz: number, sx = 1, sy = 1, sz = 1, rx = 0, ry = 0, rz = 0): THREE.Matrix4 {
  _xq.setFromEuler(_xe.set(rx, ry, rz));
  return new THREE.Matrix4().compose(_xp.set(px, py, pz), _xq, _xs.set(sx, sy, sz));
}

/** Merge parts into ONE per-avatar geometry with a baked per-vertex color attribute.
 *  NOT tagged shared — colors are baked per avatar, so disposeGroup() frees it. */
function bakeGeometry(parts: BakePart[]): THREE.BufferGeometry {
  const geos: THREE.BufferGeometry[] = [];
  for (const p of parts) {
    const g = p.own ? p.geo : p.geo.clone();
    g.userData = {}; // clone() SHARES userData with the (shared-tagged) source — detach it
    if (p.matrix) g.applyMatrix4(p.matrix);
    const n = g.getAttribute("position").count;
    const rgb = new Float32Array(n * 3);
    _bakeColor.set(p.color); // sRGB hex → working (linear) space, same as material.color
    for (let i = 0; i < n * 3; i += 3) { rgb[i] = _bakeColor.r; rgb[i + 1] = _bakeColor.g; rgb[i + 2] = _bakeColor.b; }
    g.setAttribute("color", new THREE.BufferAttribute(rgb, 3));
    geos.push(g);
  }
  if (geos.length === 1) return geos[0];
  const merged = mergeGeometries(geos, false)!;
  for (const g of geos) g.dispose();
  return merged;
}

/** One mesh per rigid joint group: merged vertex-color geometry + the shared body material. */
function bakeMesh(parts: BakePart[]): THREE.Mesh {
  const m = new THREE.Mesh(bakeGeometry(parts), AVATAR_BODY_MAT);
  m.castShadow = true;
  return m;
}

/** Merge freshly-created (owned) geometries without a color attribute — used for the
 *  per-type shared hat geometry, whose material carries the color. */
function mergeRaw(parts: { geo: THREE.BufferGeometry; matrix?: THREE.Matrix4 }[]): THREE.BufferGeometry {
  const geos = parts.map((p) => { if (p.matrix) p.geo.applyMatrix4(p.matrix); return p.geo; });
  if (geos.length === 1) return geos[0];
  const merged = mergeGeometries(geos, false)!;
  for (const g of geos) g.dispose();
  return merged;
}

// ── Palettes ───────────────────────────────────────────────────────────────

export const SKINS: { name: string; color: number }[] = [
  { name: "Porcelain", color: 0xf6d2b8 },
  { name: "Sand", color: 0xe5b890 },
  { name: "Honey", color: 0xd6a06b },
  { name: "Tan", color: 0xc68642 },
  { name: "Umber", color: 0x8d5524 },
  { name: "Espresso", color: 0x5a3415 },
  { name: "Mint (alien)", color: 0x86e3a0 },
  { name: "Azure (android)", color: 0x7fb3ff },
];

// Index 0 MUST be "Bald" (color 0) → render no scalp at all.
export const HAIRS: { name: string; color: number }[] = [
  { name: "Bald", color: 0 },
  { name: "Black", color: 0x1c1a1a },
  { name: "Brown", color: 0x5a3a22 },
  { name: "Chestnut", color: 0x7a4a2b },
  { name: "Blonde", color: 0xd9b35f },
  { name: "Auburn", color: 0x9c3b1b },
  { name: "Silver", color: 0xc9ccd4 },
  { name: "Pink (dyed)", color: 0xff6fae },
  { name: "Teal (dyed)", color: 0x2ec5c5 },
];

export const SHIRTS: { name: string; color: number }[] = [
  { name: "Crimson", color: 0xd33b4d },
  { name: "Royal", color: 0x3b6bd3 },
  { name: "Emerald", color: 0x2bb673 },
  { name: "Gold", color: 0xe0b13b },
  { name: "Violet", color: 0x8b5bff },
  { name: "Teal", color: 0x2bc5c5 },
  { name: "Charcoal", color: 0x2c3140 },
  { name: "Hot Pink", color: 0xff4fa3 },
];

export const PANTS: { name: string; color: number }[] = [
  { name: "Indigo Denim", color: 0x2d3a63 },
  { name: "Black", color: 0x1f2128 },
  { name: "Khaki", color: 0xb59b6b },
  { name: "Slate", color: 0x4a5160 },
  { name: "Olive", color: 0x556140 },
  { name: "Burgundy", color: 0x5e2230 },
];

export type HatType = "none" | "cap" | "fedora" | "cowboy" | "crown" | "party" | "beanie";
export const HATS: { name: string; type: HatType; color: number }[] = [
  { name: "None", type: "none", color: 0x000000 },
  { name: "Ball Cap", type: "cap", color: 0x222831 },
  { name: "Fedora", type: "fedora", color: 0x3a3a44 },
  { name: "Cowboy", type: "cowboy", color: 0x7a4a1e },
  { name: "Crown", type: "crown", color: 0xffcf3b },
  { name: "Party", type: "party", color: 0xff5bd0 },
  { name: "Beanie", type: "beanie", color: 0x9c3b1b },
];

// Outfit styles — accessory geometry layered over the shirt/pants colours so the
// same body can read as very different characters (a tux vs a dress vs a hoodie).
// Outfit indices are PERSISTED in each player's saved look and broadcast over
// the floor socket, so entries may be appended but never reordered or removed —
// renumbering would silently redress everyone who had saved a later outfit.
export const OUTFITS: { name: string }[] = [
  { name: "Plain" }, { name: "Suit" }, { name: "Tuxedo" },
  { name: "Dress" }, { name: "Vest" }, { name: "Hoodie" },
  { name: "Yukata" }, { name: "Happi" },
];

const OUTFIT_BLACK = 0x16171c;
const OUTFIT_WHITE = 0xf0ece2;
/** Obi sash / happi tie — a fixed contrast colour rather than the shirt colour,
 *  because the sash reading as a separate garment is the whole point of it. */
const OUTFIT_OBI = 0x8c2a35;
const SHOE_COLOR = 0x20242e;
const EYE_COLOR = 0x1a1a22;

/** Layer outfit accessories onto the torso group (lapels, bowtie, skirt, hood…) as ONE
 *  merged vertex-color mesh. Additive only — never restructures the body, so the pose
 *  interactions and the walk cycle are unaffected. `shirtColor` is the chosen shirt
 *  colour (= jacket). */
function applyOutfit(outfitIdx: number | undefined, torso: THREE.Object3D, shirtColor: number): void {
  const idx = (((outfitIdx ?? 0) % OUTFITS.length) + OUTFITS.length) % OUTFITS.length;
  if (idx === 0) return;
  const parts: BakePart[] = [];
  switch (idx) {
    case 1: // Suit — peaked lapels + a tie
    case 2: { // Tuxedo — lapels + white shirt front + bowtie
      const lapelColor = idx === 2 ? OUTFIT_BLACK : shirtColor;
      for (const s of [-1, 1] as const) {
        parts.push({ geo: new THREE.BoxGeometry(0.1, 0.34, 0.03), color: lapelColor, matrix: xform(s * 0.11, 0.06, 0.31, 1, 1, 1, 0, 0, s * 0.34), own: true });
      }
      if (idx === 2) {
        parts.push({ geo: new THREE.BoxGeometry(0.13, 0.34, 0.02), color: OUTFIT_WHITE, matrix: xform(0, 0.04, 0.31), own: true });
        parts.push({ geo: new THREE.BoxGeometry(0.13, 0.05, 0.04), color: OUTFIT_BLACK, matrix: xform(0, 0.27, 0.33), own: true });
      } else {
        parts.push({ geo: new THREE.BoxGeometry(0.05, 0.32, 0.02), color: OUTFIT_BLACK, matrix: xform(0, 0.04, 0.32), own: true });
      }
      break;
    }
    case 3: { // Dress — a skirt (hip→hem taper) hugging the flared pelvis, then flaring out
      parts.push({ geo: new THREE.CylinderGeometry(0.31, 0.48, 0.55, 20, 1, true), color: shirtColor, matrix: xform(0, -0.6, 0), own: true });
      break;
    }
    case 4: { // Vest — two dark front panels (shirt shows in the V) + a bowtie
      for (const s of [-1, 1] as const) {
        parts.push({ geo: new THREE.BoxGeometry(0.15, 0.46, 0.03), color: OUTFIT_BLACK, matrix: xform(s * 0.12, -0.02, 0.31, 1, 1, 1, 0, 0, s * 0.12), own: true });
      }
      parts.push({ geo: new THREE.BoxGeometry(0.12, 0.05, 0.04), color: OUTFIT_BLACK, matrix: xform(0, 0.27, 0.33), own: true });
      break;
    }
    case 5: { // Hoodie — a hood behind the neck + a front pocket
      parts.push({ geo: new THREE.SphereGeometry(0.2, 14, 10, 0, Math.PI * 2, 0, Math.PI * 0.62), color: shirtColor, matrix: xform(0, 0.32, -0.11, 1, 1, 1, -0.35), own: true });
      parts.push({ geo: new THREE.BoxGeometry(0.28, 0.15, 0.05), color: shirtColor, matrix: xform(0, -0.12, 0.31), own: true });
      break;
    }
    case 6: { // Yukata — crossed lapels closing LEFT over right, a wide obi sash
      //   with its knot at the back, and a long skirt over the legs.
      // The lapel crossing direction is not a detail to fudge: right-over-left
      // is how the dead are dressed. These tilt so the left panel finishes on
      // top, which is the way a living person wears it.
      for (const s of [-1, 1] as const) {
        parts.push({
          geo: new THREE.BoxGeometry(0.13, 0.44, 0.03), color: shirtColor,
          // The left panel (s = -1) sits a hair proud so it reads as the outer one.
          matrix: xform(s * 0.09, 0.02, s === -1 ? 0.325 : 0.315, 1, 1, 1, 0, 0, s * 0.30), own: true,
        });
      }
      // Obi: a wide band round the waist, plus the knot behind.
      parts.push({ geo: new THREE.CylinderGeometry(0.33, 0.33, 0.2, 18, 1, true), color: OUTFIT_OBI, matrix: xform(0, -0.26, 0), own: true });
      parts.push({ geo: new THREE.BoxGeometry(0.22, 0.17, 0.12), color: OUTFIT_OBI, matrix: xform(0, -0.26, -0.3), own: true });
      // Skirt, narrower than the Dress flare — a yukata hangs straight.
      parts.push({ geo: new THREE.CylinderGeometry(0.32, 0.4, 0.62, 20, 1, true), color: shirtColor, matrix: xform(0, -0.66, 0), own: true });
      // Sleeves: the deep hanging panels that make the silhouette.
      for (const s of [-1, 1] as const) {
        parts.push({ geo: new THREE.BoxGeometry(0.1, 0.3, 0.24), color: shirtColor, matrix: xform(s * 0.3, -0.08, 0), own: true });
      }
      break;
    }
    case 7: { // Happi — the short festival coat: open front panels, a contrast
      //   collar band running down both sides, and a waist tie.
      for (const s of [-1, 1] as const) {
        parts.push({ geo: new THREE.BoxGeometry(0.14, 0.5, 0.03), color: shirtColor, matrix: xform(s * 0.14, -0.02, 0.30), own: true });
        parts.push({ geo: new THREE.BoxGeometry(0.05, 0.52, 0.035), color: OUTFIT_WHITE, matrix: xform(s * 0.06, -0.02, 0.315), own: true });
      }
      // Collar across the shoulders, joining the two front bands.
      parts.push({ geo: new THREE.BoxGeometry(0.3, 0.05, 0.04), color: OUTFIT_WHITE, matrix: xform(0, 0.25, 0.315), own: true });
      parts.push({ geo: new THREE.CylinderGeometry(0.33, 0.33, 0.08, 18, 1, true), color: OUTFIT_OBI, matrix: xform(0, -0.22, 0), own: true });
      break;
    }
  }
  if (parts.length) torso.add(bakeMesh(parts));
}

/** Curated casino-character presets for the skin picker (full looks). */
export const SKIN_PRESETS: { name: string; emoji: string; look: AvatarLook }[] = [
  { name: "High Roller", emoji: "🤵", look: { skin: 5, hair: 6, shirt: 6, pants: 1, hat: 2, outfit: 1 } },
  { name: "Tuxedo VIP", emoji: "🎩", look: { skin: 0, hair: 1, shirt: 6, pants: 1, hat: 0, outfit: 2 } },
  { name: "Showgirl", emoji: "💃", look: { skin: 0, hair: 7, shirt: 7, pants: 1, hat: 4, outfit: 3 } },
  { name: "Cowboy", emoji: "🤠", look: { skin: 3, hair: 2, shirt: 0, pants: 0, hat: 3, outfit: 0 } },
  { name: "Mobster", emoji: "🕴️", look: { skin: 1, hair: 1, shirt: 6, pants: 1, hat: 2, outfit: 1 } },
  { name: "Disco Diva", emoji: "🪩", look: { skin: 2, hair: 8, shirt: 3, pants: 1, hat: 5, outfit: 3 } },
  { name: "Card Dealer", emoji: "🃏", look: { skin: 0, hair: 2, shirt: 6, pants: 1, hat: 0, outfit: 4 } },
  { name: "Punk", emoji: "🎸", look: { skin: 0, hair: 7, shirt: 6, pants: 1, hat: 0, outfit: 5 } },
  { name: "Tech Bro", emoji: "💻", look: { skin: 1, hair: 2, shirt: 1, pants: 3, hat: 6, outfit: 5 } },
  { name: "Goth", emoji: "🖤", look: { skin: 0, hair: 1, shirt: 6, pants: 1, hat: 0, outfit: 0 } },
  { name: "Tourist", emoji: "📸", look: { skin: 2, hair: 0, shirt: 5, pants: 2, hat: 1, outfit: 0 } },
  { name: "Royalty", emoji: "👑", look: { skin: 0, hair: 4, shirt: 4, pants: 5, hat: 4, outfit: 1 } },
  { name: "Gambler", emoji: "🎲", look: { skin: 4, hair: 1, shirt: 2, pants: 3, hat: 1, outfit: 0 } },
  { name: "Hostess", emoji: "🍸", look: { skin: 2, hair: 5, shirt: 7, pants: 1, hat: 0, outfit: 3 } },
  { name: "Android", emoji: "🤖", look: { skin: 7, hair: 6, shirt: 5, pants: 3, hat: 0, outfit: 0 } },
  { name: "Hanami", emoji: "🌸", look: { skin: 0, hair: 1, shirt: 7, pants: 1, hat: 0, outfit: 6 } },
  { name: "Festival", emoji: "🏮", look: { skin: 1, hair: 2, shirt: 6, pants: 1, hat: 0, outfit: 7 } },
];

export const DEFAULT_LOOK: AvatarLook = { skin: 1, hair: 1, shirt: 1, pants: 0, hat: 0, outfit: 0 };

// ── Look helpers ─────────────────────────────────────────────────────────────

function pick<T>(arr: T[], i: number | undefined): T {
  const n = arr.length;
  const k = Number.isFinite(i) ? (i as number) : 0;
  return arr[(((k % n) + n) % n)];
}

export function normalizeLook(look?: Partial<AvatarLook> | null): AvatarLook {
  const f = (v: number | undefined, d: number) => (Number.isFinite(v) ? (v as number) : d);
  return {
    skin: f(look?.skin, DEFAULT_LOOK.skin),
    hair: f(look?.hair, DEFAULT_LOOK.hair),
    shirt: f(look?.shirt, DEFAULT_LOOK.shirt),
    pants: f(look?.pants, DEFAULT_LOOK.pants),
    hat: f(look?.hat, DEFAULT_LOOK.hat),
    outfit: f(look?.outfit, DEFAULT_LOOK.outfit ?? 0),
    gender: look?.gender === "female" ? "female" : "male", // default MALE
    nude: !!look?.nude,
    penisLen: slider01(look?.penisLen),
    penisGirth: slider01(look?.penisGirth),
    ballsSize: slider01(look?.ballsSize),
    breastSize: slider01(look?.breastSize),
    tightness: slider01(look?.tightness),
  };
}

// ── Anatomy sliders (0..1, default 0.5) → geometry, shared by the nude build
//    (addToplessExtras) and the clothed bulge below. ──
const slider01 = (v: number | undefined) => (Number.isFinite(v) ? Math.min(1, Math.max(0, v as number)) : 0.5);
const alerp = (a: number, b: number, t: number) => a + (b - a) * t;
/** Male anatomy dims (cartoonish; 0.5 reads "somewhat big"). */
export function maleAnatomy(look?: Partial<AvatarLook> | null): { len: number; rad: number; ball: number } {
  return {
    len: alerp(0.12, 0.34, slider01(look?.penisLen)),
    rad: alerp(0.035, 0.075, slider01(look?.penisGirth)),
    ball: alerp(0.075, 0.14, slider01(look?.ballsSize)),
  };
}
/** Female anatomy dims: breast radius + crotch "hole" radius (looser = bigger). */
export function femaleAnatomy(look?: Partial<AvatarLook> | null): { breast: number; hole: number } {
  return {
    breast: alerp(0.10, 0.19, slider01(look?.breastSize)),
    hole: alerp(0.015, 0.08, 1 - slider01(look?.tightness)),
  };
}

// ── Hat builder ──────────────────────────────────────────────────────────────

// Hat colors are fixed per type (the HATS palette), so the material is module-cached
// per type (shared) and the multi-part hat geometry is merged ONCE per type into the
// shared geo cache → a hat costs 1 draw (2 for the party hat's glowing pom).
const _hatMatCache = new Map<HatType, THREE.MeshStandardMaterial>();
function hatMaterial(type: HatType, color: number): THREE.MeshStandardMaterial {
  let m = _hatMatCache.get(type);
  if (!m) {
    m = new THREE.MeshStandardMaterial({
      color,
      roughness: type === "crown" ? 0.25 : 0.7,
      metalness: type === "crown" ? 0.85 : 0.08,
    });
    m.userData.shared = true;
    _hatMatCache.set(type, m);
  }
  return m;
}
let _pomMat: THREE.MeshStandardMaterial | undefined; // emissive → can't join the plain hat mat

function hatParts(type: HatType): { geo: THREE.BufferGeometry; matrix?: THREE.Matrix4 }[] {
  switch (type) {
    case "cap": return [
      { geo: new THREE.SphereGeometry(0.3, 16, 12, 0, Math.PI * 2, 0, Math.PI / 2) },
      { geo: new THREE.BoxGeometry(0.34, 0.04, 0.28), matrix: xform(0, 0.02, 0.26) },
    ];
    case "fedora": return [
      { geo: new THREE.CylinderGeometry(0.42, 0.42, 0.04, 22) },
      { geo: new THREE.CylinderGeometry(0.26, 0.28, 0.26, 22), matrix: xform(0, 0.14, 0) },
    ];
    case "cowboy": return [
      { geo: new THREE.CylinderGeometry(0.5, 0.5, 0.04, 22), matrix: xform(0, 0, 0, 1, 1, 1.15) },
      { geo: new THREE.CylinderGeometry(0.24, 0.3, 0.34, 18), matrix: xform(0, 0.18, 0) },
    ];
    case "crown": {
      const parts: { geo: THREE.BufferGeometry; matrix?: THREE.Matrix4 }[] = [
        { geo: new THREE.CylinderGeometry(0.3, 0.3, 0.16, 12) },
      ];
      for (let i = 0; i < 6; i++) {
        const a = (i / 6) * Math.PI * 2;
        parts.push({ geo: new THREE.ConeGeometry(0.07, 0.18, 6), matrix: xform(Math.cos(a) * 0.27, 0.16, Math.sin(a) * 0.27) });
      }
      return parts;
    }
    case "party": return [{ geo: new THREE.ConeGeometry(0.26, 0.5, 18), matrix: xform(0, 0.22, 0) }];
    case "beanie": return [
      { geo: new THREE.SphereGeometry(0.31, 18, 12, 0, Math.PI * 2, 0, Math.PI * 0.62) },
      { geo: new THREE.TorusGeometry(0.3, 0.05, 10, 22), matrix: xform(0, 0.02, 0, 1, 1, 1, Math.PI / 2) },
    ];
    default: return [];
  }
}

function hatMesh(type: HatType, color: number): THREE.Object3D | null {
  if (type === "none") return null;
  const g = new THREE.Group();
  const main = new THREE.Mesh(sharedGeo(`hat.${type}`, () => mergeRaw(hatParts(type))), hatMaterial(type, color));
  main.castShadow = true;
  g.add(main);
  if (type === "party") {
    if (!_pomMat) {
      _pomMat = new THREE.MeshStandardMaterial({ color: 0xffffff, emissive: 0xffffff, emissiveIntensity: 0.4 });
      _pomMat.userData.shared = true;
    }
    const pom = new THREE.Mesh(sharedGeo("party.pom", () => new THREE.SphereGeometry(0.08, 10, 8)), _pomMat);
    pom.position.y = 0.48;
    pom.castShadow = true;
    g.add(pom);
  }
  return g;
}

// ── Limb builder ─────────────────────────────────────────────────────────────

/**
 * Build a limb hanging from a joint. Returns a pivot Object3D positioned at the
 * joint; the limb meshes are children of the pivot, offset downward so rotating
 * the pivot about X swings the whole limb from the shoulder/hip.
 *
 * Two meshes per limb: the upper segment (alone under the hip/shoulder pivot) and
 * the lower segment MERGED with the hand/shoe (they share the knee/elbow joint
 * rigidly, so they bake into one vertex-color geometry).
 */
function buildLimb(opts: {
  jointY: number;
  jointX: number;
  upperLen: number;
  upperRadius: number;
  upperColor: number;
  lowerLen: number;
  lowerRadius: number;
  lowerColor: number;
  end: BakePart & { z?: number }; // hand sphere or shoe, placed at the limb tip
}): THREE.Object3D {
  const pivot = new THREE.Object3D();
  pivot.position.set(opts.jointX, opts.jointY, 0);

  // Upper segment — kept as the pivot's FIRST child: the scene's "pants down"
  // treatment (setupPee) recolours pivot.children[0] as the bare thigh.
  const upper = bakeMesh([{
    geo: sharedGeo(`cap:${opts.upperRadius}:${opts.upperLen}`, () => new THREE.CapsuleGeometry(opts.upperRadius, opts.upperLen, 4, 10)),
    color: opts.upperColor,
  }]);
  upper.position.y = -opts.upperLen / 2 - opts.upperRadius;
  pivot.add(upper);

  // Mid-joint (knee/elbow) pivot at the bottom of the upper segment, so the lower
  // segment can bend independently (used by the seated pose). Defaults to 0 → the
  // limb is straight, so the walk cycle (which only rotates the hip pivot) is
  // unchanged. Exposed via pivot.userData.knee.
  const lowerTopY = -opts.upperLen - opts.upperRadius * 2;
  const knee = new THREE.Object3D();
  knee.position.y = lowerTopY;
  pivot.add(knee);

  const lower = bakeMesh([
    {
      geo: sharedGeo(`cap:${opts.lowerRadius}:${opts.lowerLen}`, () => new THREE.CapsuleGeometry(opts.lowerRadius, opts.lowerLen, 4, 10)),
      color: opts.lowerColor,
      matrix: xform(0, -opts.lowerLen / 2 - opts.lowerRadius, 0),
    },
    { geo: opts.end.geo, color: opts.end.color, matrix: xform(0, -(opts.lowerLen + opts.lowerRadius * 2), opts.end.z ?? 0) },
  ]);
  knee.add(lower);

  pivot.userData.knee = knee;
  return pivot;
}

// ── Face ─────────────────────────────────────────────────────────────────────

/** Face detail (eyes, nose, ears) as bake parts — merged into the single head mesh. */
function faceParts(skinColor: number): BakePart[] {
  const eyeGeo = sharedGeo("face.eye", () => new THREE.SphereGeometry(0.035, 8, 8));
  const earGeo = sharedGeo("face.ear", () => new THREE.SphereGeometry(0.07, 8, 8));
  const noseGeo = sharedGeo("face.nose", () => new THREE.ConeGeometry(0.05, 0.1, 8));
  const parts: BakePart[] = [];
  for (const sx of [-0.1, 0.1]) parts.push({ geo: eyeGeo, color: EYE_COLOR, matrix: xform(sx, 0.03, 0.27) });
  // Small nose (skin-toned), rotated to point forward.
  parts.push({ geo: noseGeo, color: skinColor, matrix: xform(0, -0.04, 0.29, 1, 1, 1, Math.PI / 2) });
  // Ears (skin-toned).
  for (const sx of [-0.29, 0.29]) parts.push({ geo: earGeo, color: skinColor, matrix: xform(sx, 0, 0, 0.5, 1, 0.7) });
  return parts;
}

// ── Avatar builder ───────────────────────────────────────────────────────────

/** Build a fresh avatar group (origin at the feet, ~1.8 tall, facing +Z). */
/** Bake an avatar's jointed meshes into one mesh per material, in ROOT-LOCAL
 *  space, and attach them hidden. Returns { parts, lod } for swapping.
 *
 *  An avatar is ~13 meshes so its limbs can swing from their joints. Past a
 *  couple of dozen units you cannot see limb swing at all, but you still pay 13
 *  draw calls for it — and a busy floor of NPCs was the single largest draw
 *  category in the scene after the static world merged.
 *
 *  The bake is a frozen standing pose (whatever the joints hold when called), so
 *  it only stands in at distances where the walk cycle is already invisible.
 *  Built lazily on first use: an NPC that never gets far away never pays for it.
 *
 *  Returns null if there's nothing to collapse. */
export function buildAvatarLod(root: THREE.Object3D): { parts: THREE.Mesh[]; lod: THREE.Mesh[] } | null {
  const byMat = new Map<THREE.Material, THREE.BufferGeometry[]>();
  const parts: THREE.Mesh[] = [];
  root.updateMatrixWorld(true);
  const inv = new THREE.Matrix4().copy(root.matrixWorld).invert();
  const tmp = new THREE.Matrix4();
  root.traverse((o) => {
    const m = o as THREE.Mesh;
    if (!m.isMesh || Array.isArray(m.material) || !m.geometry || m.userData.avatarLod) return;
    byMat.set(m.material as THREE.Material, [
      ...(byMat.get(m.material as THREE.Material) ?? []),
      m.geometry.clone().applyMatrix4(tmp.multiplyMatrices(inv, m.matrixWorld)),
    ]);
    parts.push(m);
  });
  if (parts.length < 2) { for (const g of byMat.values()) for (const x of g) x.dispose(); return null; }
  const lod: THREE.Mesh[] = [];
  for (const [mat, geos] of byMat) {
    let g: THREE.BufferGeometry | null = null;
    try { g = geos.length > 1 ? mergeGeometries(geos, false) : geos[0].clone(); } catch { g = null; }
    if (!g) { for (const m of lod) m.geometry.dispose(); for (const gg of byMat.values()) for (const x of gg) x.dispose(); return null; }
    g.computeBoundingSphere();
    const mesh = new THREE.Mesh(g, mat);
    mesh.userData.avatarLod = true;
    mesh.visible = false;
    mesh.castShadow = false; mesh.receiveShadow = false; // it only ever stands in at range
    root.add(mesh);
    lod.push(mesh);
  }
  for (const g of byMat.values()) for (const x of g) x.dispose();
  return { parts, lod };
}

export function buildAvatar(look?: Partial<AvatarLook> | null, opts?: { shadows?: boolean }): THREE.Group {
  const L = normalizeLook(look);
  const root = new THREE.Group();

  const skinColor = pick(SKINS, L.skin).color;
  const hair = pick(HAIRS, L.hair);
  const shirtColor = pick(SHIRTS, L.shirt).color;
  const pantsColor = pick(PANTS, L.pants).color;
  const hat = pick(HATS, L.hat);

  // ── Torso: a human silhouette — broad chest + shoulders pinching to a slim waist,
  //    then a flared pelvis. Centered ~1.15. All the SHIRT-coloured upper-body shapes
  //    (ribcage, chest/pecs cap, both deltoid shoulders) share the rigid torso joint,
  //    so they merge into ONE mesh — exposed as BOTH parts.torsoMesh and parts.chest
  //    (addToplessExtras swaps the material on both names; same mesh now). ──
  const torso = new THREE.Object3D();
  torso.position.y = 1.15;
  const torsoMesh = bakeMesh([
    // Ribcage → waist: wide at the top, nipped in at the waist. Flattened front-to-back
    // (z < x) so the torso reads as an oval cross-section, not a round barrel.
    { geo: sharedGeo("body.torso", () => new THREE.CylinderGeometry(0.26, 0.165, 0.6, 20, 1)), color: shirtColor, matrix: xform(0, 0, 0, 1, 1, 0.8) },
    // Chest / pecs cap — rounds and broadens the upper torso (also flatter front-to-back).
    { geo: sharedGeo("body.chest", () => new THREE.SphereGeometry(0.3, 20, 14)), color: shirtColor, matrix: xform(0, 0.27, 0, 1.05, 0.62, 0.7) },
    // Rounded deltoid shoulders the arms hang from — broadens the frame above the waist.
    { geo: sharedGeo("body.shoulder", () => new THREE.SphereGeometry(0.12, 14, 10)), color: shirtColor, matrix: xform(-0.27, 0.28, 0, 1, 0.82, 1) },
    { geo: sharedGeo("body.shoulder", () => new THREE.SphereGeometry(0.12, 14, 10)), color: shirtColor, matrix: xform(0.27, 0.28, 0, 1, 0.82, 1) },
  ]);
  torso.add(torsoMesh);
  // Pelvis (pants-colored): a rounded hip sphere — wider than the nipped waist but
  // tapering back IN at the bottom where the legs emerge, so it reads as hips. Kept
  // as its OWN mesh (not merged into the shirt bake): the scene swaps just its
  // material for the "pants down" / topless treatments (setupPee, addToplessExtras).
  const hips = bakeMesh([
    { geo: sharedGeo("body.hips", () => new THREE.SphereGeometry(0.27, 20, 14)), color: pantsColor, matrix: xform(0, -0.36, 0, 1.05, 0.62, 0.76) },
  ]);
  torso.add(hips);
  // Subtle frontal bulge in the pants (MALE, clothed) sized from the penis sliders, so
  // it reads everywhere (normal casino too). Tagged so the nude build hides it (real
  // genitalia replace it). Skipped when nude or female. DYNAMIC (scaled with arousal,
  // toggled by the nude build) → stays a separate mesh on a cached accent material.
  if (L.gender === "male" && !L.nude) {
    const { len, rad } = maleAnatomy(L);
    // A soft shaft bulge: a SOLID ellipsoid that INTERSECTS the pelvis on the front of the
    // crotch — its back half is buried in the hips (so it merges into the pants, no floating
    // edge) and the front half gives it real depth/volume. Oval so it reads as the shaft
    // running up the front; kept high + short enough that it never pokes out below the pelvis.
    const r = 0.055 + rad * 0.3 + len * 0.05;
    const bulge = new THREE.Mesh(new THREE.SphereGeometry(r, 14, 12), accentMat(pantsColor));
    bulge.scale.set(0.88, 1.12, 0.52); // soft + small when soft; grows with arousal (see scene.stepPatron)
    bulge.position.set(0, -0.42, 0.13);
    bulge.rotation.x = -0.12;
    bulge.castShadow = true;
    bulge.userData.bulge = true;        // hidden by the nude build
    bulge.userData.maleBulge = true;    // grown with arousal while clothed
    bulge.userData.baseScale = bulge.scale.clone();
    torso.add(bulge);
  } else if (L.gender === "female" && !L.nude) {
    // Subtle clothed chest shaping (shirt-coloured), the female analog of the bulge —
    // sized from breastSize, tagged so the nude build hides it (real breasts replace).
    // The pair is only ever shown/hidden together (never animated individually), so
    // both spheres merge into ONE mesh; per-avatar geometry (slider-sized) → disposable.
    const { breast } = femaleAnatomy(L);
    const cr = breast * 0.78; // a touch smaller under clothing
    const b = new THREE.Mesh(mergeRaw([
      { geo: new THREE.SphereGeometry(cr, 12, 10), matrix: xform(-0.12, 0.05, 0.18, 1, 0.85, 0.8) },
      { geo: new THREE.SphereGeometry(cr, 12, 10), matrix: xform(0.12, 0.05, 0.18, 1, 0.85, 0.8) },
    ]), accentMat(shirtColor));
    b.castShadow = true;
    b.userData.bulge = true;
    torso.add(b);
  }
  applyOutfit(L.outfit, torso, shirtColor); // layer jacket/dress/vest/hood accessories (one merged mesh)
  root.add(torso);

  // ── Neck (skin) — a root child (doesn't articulate), so it bakes alone. ──
  const neck = bakeMesh([{ geo: sharedGeo("body.neck", () => new THREE.CylinderGeometry(0.1, 0.12, 0.12, 12)), color: skinColor }]);
  neck.position.y = 1.5;
  root.add(neck);

  // ── Head (skin) with face + hair — all rigid on the head joint → ONE merged mesh. ──
  const head = new THREE.Object3D();
  head.position.y = 1.7;
  const headParts: BakePart[] = [
    { geo: sharedGeo("body.skull", () => new THREE.SphereGeometry(0.27, 20, 16)), color: skinColor, matrix: xform(0, 0, 0, 1, 1.08, 1) },
    ...faceParts(skinColor),
  ];
  // Hair scalp cap — skip when Bald (index 0 / color 0).
  if (hair.color !== 0) {
    headParts.push({
      geo: sharedGeo("body.scalp", () => new THREE.SphereGeometry(0.285, 20, 16, 0, Math.PI * 2, 0, Math.PI * 0.55)),
      color: hair.color,
      matrix: xform(0, 0.03, 0),
    });
  }
  head.add(bakeMesh(headParts));
  // Smaller head for a less cartoonish, more human head-to-body ratio.
  head.scale.setScalar(0.86);
  root.add(head);

  // Hat sits on the crown of the (now smaller) head.
  const h = hatMesh(hat.type, hat.color);
  if (h) {
    h.scale.setScalar(0.86);
    h.position.y = 1.86;
    root.add(h);
  }

  // ── Arms: shirt-colored upper (sleeve), skin forearm + hand. Pivot at shoulder ~1.45. ──
  const SHOULDER_Y = 1.45;
  const makeArm = (side: -1 | 1): THREE.Object3D => buildLimb({
    jointY: SHOULDER_Y,
    jointX: side * 0.32,
    upperLen: 0.22,
    upperRadius: 0.062,
    upperColor: shirtColor,
    lowerLen: 0.22,
    lowerRadius: 0.05,
    lowerColor: skinColor,
    end: { geo: sharedGeo("body.hand", () => new THREE.SphereGeometry(0.062, 10, 8)), color: skinColor },
  });
  const leftArm = makeArm(-1);
  const rightArm = makeArm(1);
  root.add(leftArm, rightArm);

  // ── Legs: pants-colored thigh + shin, dark shoe. Pivot at hip ~0.9. ──
  const HIP_Y = 0.9;
  const makeLeg = (side: -1 | 1): THREE.Object3D => buildLimb({
    jointY: HIP_Y,
    jointX: side * 0.15, // a touch wider so the legs come off the flared pelvis
    upperLen: 0.3,
    upperRadius: 0.086,
    upperColor: pantsColor,
    lowerLen: 0.3,
    lowerRadius: 0.07,
    lowerColor: pantsColor,
    end: { geo: sharedGeo("body.shoe", () => new THREE.BoxGeometry(0.13, 0.09, 0.25)), color: SHOE_COLOR, z: 0.05 }, // toe points forward (+Z)
  });
  const leftLeg = makeLeg(-1);
  const rightLeg = makeLeg(1);
  root.add(leftLeg, rightLeg);

  root.userData.parts = {
    head, torso, leftArm, rightArm, leftLeg, rightLeg,
    // torsoMesh + chest are the SAME merged mesh (they were always recoloured together);
    // hips stays its own mesh. skinColor is exposed so strippers can bare the skin
    // (see addToplessExtras in scene.ts).
    torsoMesh, chest: torsoMesh, hips, skinColor,
    leftKnee: leftLeg.userData.knee as THREE.Object3D,
    rightKnee: rightLeg.userData.knee as THREE.Object3D,
  };
  root.userData.lookKey = `${L.skin}.${L.hair}.${L.shirt}.${L.pants}.${L.hat}.${L.outfit}`;

  // Decor crowds + NPCs pass {shadows:false}: the overhead key light is blocked
  // by ceilings indoors so their contact shadows aren't visible anyway, and
  // dropping dozens of articulated avatars out of the per-frame shadow pass is a
  // big draw-call saving. The local player / remote players keep their shadow.
  if (opts?.shadows === false) {
    root.traverse((o) => { if ((o as THREE.Mesh).isMesh) (o as THREE.Mesh).castShadow = false; });
  }
  return root;
}

// ── Animation ────────────────────────────────────────────────────────────────

interface AvatarParts {
  head: THREE.Object3D;
  torso: THREE.Object3D;
  leftArm: THREE.Object3D;
  rightArm: THREE.Object3D;
  leftLeg: THREE.Object3D;
  rightLeg: THREE.Object3D;
}

// ── Head anchoring ──────────────────────────────────────────────────────────
// The head is a ROOT child (kept OUT of the torso hierarchy so idle/walk head
// motion stays simple), parked at y=1.7 — 0.55 above the torso pivot (y=1.15).
// A pose that leans/folds the torso (kneel / bent-over / "on all fours") would
// otherwise leave the head floating upright off the neck. anchorHeadToTorso
// slides the head onto the rotated neck so it stays glued to the body; reset
// parks it back. Call anchorHeadToTorso AFTER setting torso.rotation.x.
const HEAD_BASE_Y = 1.7;
const TORSO_PIVOT_Y = 1.15;
const NECK_OFFSET = HEAD_BASE_Y - TORSO_PIVOT_Y; // 0.55 — head's reach up the spine
export function anchorHeadToTorso(head: THREE.Object3D, torsoLeanX: number): void {
  head.position.set(0, TORSO_PIVOT_Y + NECK_OFFSET * Math.cos(torsoLeanX), NECK_OFFSET * Math.sin(torsoLeanX));
}
export function resetHeadAnchor(head: THREE.Object3D): void {
  head.position.set(0, HEAD_BASE_Y, 0);
}

/**
 * Pose the avatar's limbs. `phase` is a continuously advancing time value;
 * `moving` toggles between an opposite-phase walk cycle and a calm idle sway.
 * Optional `danceId` and `beatPhase` (0–1) activate a dance mode when not moving.
 * Never touches group.position — the scene owns world position and bob.
 */
export function animateAvatar(
  group: THREE.Group,
  phase: number,
  moving: boolean,
  danceId?: string | null,
  beatPhase?: number
): void {
  const parts = group.userData.parts as AvatarParts | undefined;
  if (!parts) return;
  const { head, torso, leftArm, rightArm, leftLeg, rightLeg } = parts;
  // Restore the head to its default neck position — a prior leaning pose (sex acts)
  // may have slid it onto the folded torso; walk/idle keep the torso upright.
  resetHeadAnchor(head);
  // Clear any leftover gesture roll (e.g. the smoke/drink raise sets rightArm.z);
  // active gestures re-apply it AFTER this call, so this just resets when idle —
  // without it the arm stayed rolled inward after smoking.
  leftArm.rotation.z = 0;
  rightArm.rotation.z = 0;

  // ── Dance modes override walk/idle when not moving ──
  if (!moving && danceId && beatPhase !== undefined) {
    const b = beatPhase * Math.PI * 2; // full cycle per beat
    const s = Math.sin(b);
    const hb = Math.sin(b * 0.5); // half-beat
    torso.rotation.x = 0;
    head.rotation.x = 0;
    // Reset all z-rotations first; individual dances set only what they need
    leftArm.rotation.z = 0;
    rightArm.rotation.z = 0;
    leftLeg.rotation.z = 0;
    rightLeg.rotation.z = 0;
    switch (danceId) {
      case "hands_up":
        leftArm.rotation.x = -1.6 + Math.sin(phase * 2) * 0.2;
        rightArm.rotation.x = -1.6 + Math.sin(phase * 2 + 0.8) * 0.2;
        leftLeg.rotation.x = hb * 0.25;
        rightLeg.rotation.x = -hb * 0.25;
        torso.rotation.y = s * 0.08;
        head.rotation.y = s * 0.12;
        break;
      case "robot":
        { const q = Math.round(Math.sin(phase) * 4) / 4; // quantized snap
          leftArm.rotation.x = -0.9 + q * 0.4;
          rightArm.rotation.x = 0.9 - q * 0.4;
          leftLeg.rotation.x = q * 0.3;
          rightLeg.rotation.x = -q * 0.3;
          torso.rotation.y = Math.round(Math.sin(phase * 0.5) * 2) / 2 * 0.15;
          head.rotation.y = Math.round(Math.cos(phase * 0.5) * 2) / 2 * 0.2;
        }
        break;
      case "two_step":
        leftArm.rotation.x = -0.4 + s * 0.35;
        rightArm.rotation.x = -0.4 - s * 0.35;
        leftLeg.rotation.x = s * 0.55;
        rightLeg.rotation.x = -s * 0.55;
        torso.rotation.y = s * 0.18;
        torso.rotation.x = Math.abs(s) * 0.06;
        head.rotation.y = -s * 0.12;
        break;
      case "gas_spin":
        leftArm.rotation.x = -0.6;
        rightArm.rotation.x = -0.6;
        leftArm.rotation.z = 0.7 + s * 0.2;
        rightArm.rotation.z = -(0.7 + s * 0.2);
        leftLeg.rotation.x = hb * 0.35;
        rightLeg.rotation.x = -hb * 0.35;
        torso.rotation.y = Math.sin(phase * 0.8) * 0.3;
        head.rotation.y = Math.sin(phase * 0.8) * 0.2;
        break;
      case "vogue":
        leftArm.rotation.x = -1.3 + Math.sin(phase * 0.6) * 0.5;
        rightArm.rotation.x = Math.sin(phase * 0.6 + 1.0) * 0.6;
        leftArm.rotation.z = 0.4;
        rightArm.rotation.z = -0.3;
        leftLeg.rotation.x = hb * 0.2;
        rightLeg.rotation.x = 0;
        torso.rotation.y = Math.sin(phase * 0.4) * 0.25;
        head.rotation.x = Math.sin(phase * 0.4) * 0.1;
        head.rotation.y = Math.sin(phase * 0.4 + 0.5) * 0.15;
        break;
      case "shuffle":
        leftArm.rotation.x = -0.2 + s * 0.15;
        rightArm.rotation.x = -0.2 - s * 0.15;
        leftLeg.rotation.x = Math.sin(phase * 3) * 0.5;
        rightLeg.rotation.x = Math.sin(phase * 3 + Math.PI) * 0.5;
        torso.rotation.y = s * 0.12;
        head.rotation.y = s * 0.08;
        break;
      default:
        // Fallback: gentle idle bob
        leftArm.rotation.x = s * 0.15;
        rightArm.rotation.x = -s * 0.15;
        leftLeg.rotation.x = hb * 0.1;
        rightLeg.rotation.x = -hb * 0.1;
        torso.rotation.y = s * 0.05;
        head.rotation.y = s * 0.08;
    }
    return;
  }

  if (moving) {
    const swing = Math.sin(phase);
    const legAmp = 0.6;
    const armAmp = 0.45;
    // Legs swing in opposite phase to each other.
    leftLeg.rotation.x = swing * legAmp;
    rightLeg.rotation.x = -swing * legAmp;
    // Arms swing opposite to the same-side leg.
    leftArm.rotation.x = -swing * armAmp;
    rightArm.rotation.x = swing * armAmp;
    // Tiny torso counter-rotation and a forward lean while striding.
    torso.rotation.y = swing * 0.06;
    torso.rotation.x = 0.05;
    head.rotation.y = -swing * 0.04;
    head.rotation.x = 0;
    leftArm.rotation.z = 0;
    rightArm.rotation.z = 0;
  } else {
    // Calm idle: gentle breathing sway + subtle head bob.
    const slow = Math.sin(phase * 0.5);
    const slow2 = Math.sin(phase * 0.5 + 0.6);
    leftArm.rotation.x = slow * 0.07;
    rightArm.rotation.x = slow2 * 0.07;
    leftLeg.rotation.x = 0;
    rightLeg.rotation.x = 0;
    torso.rotation.y = slow * 0.02;
    torso.rotation.x = 0;
    head.rotation.x = slow * 0.04;
    head.rotation.y = slow2 * 0.05;
    leftArm.rotation.z = 0;
    rightArm.rotation.z = 0;
  }
}

// ── Name sprite ──────────────────────────────────────────────────────────────

/** A floating name label as a canvas-textured sprite (no DOM, no CSS2DRenderer). */
export function makeNameSprite(name: string): THREE.Sprite {
  const pad = 16;
  const canvas = document.createElement("canvas");
  const ctx = canvas.getContext("2d")!;
  ctx.font = "600 40px system-ui, sans-serif";
  const w = Math.ceil(ctx.measureText(name).width) + pad * 2;
  canvas.width = w;
  canvas.height = 64;
  const c = canvas.getContext("2d")!;
  c.font = "600 40px system-ui, sans-serif";
  c.textBaseline = "middle";
  c.textAlign = "center";
  c.fillStyle = "rgba(10,12,18,0.72)";
  roundRect(c, 0, 8, w, 48, 12);
  c.fill();
  c.fillStyle = "#fff";
  c.fillText(name, w / 2, 34);

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  const mat = new THREE.SpriteMaterial({ map: tex, transparent: true, depthWrite: false });
  const sprite = new THREE.Sprite(mat);
  const scale = 0.9;
  sprite.scale.set((w / 64) * scale, scale, 1);
  return sprite;
}

function roundRect(c: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  c.beginPath();
  c.moveTo(x + r, y);
  c.arcTo(x + w, y, x + w, y + h, r);
  c.arcTo(x + w, y + h, x, y + h, r);
  c.arcTo(x, y + h, x, y, r);
  c.arcTo(x, y, x + w, y, r);
  c.closePath();
}

// Dev: this module is a live-instance engine — a hot patch can't swap code
// inside the already-running scene, which leaves MIXED module versions
// (stale loops/sockets/ghost cars). Force a clean full reload instead.
if (import.meta.hot) import.meta.hot.accept(() => { window.location.reload(); });
