// Anime-mode decor: the props that only exist when the world style is "anime".
//
// Everything here is a drop-in REPLACEMENT or an ADDITION at an existing anchor —
// makeSakuraTree takes the same (x, z, seed) as makeStreetPalm and occupies the
// same footprint, so the caller's collider is unchanged; the eaves/lanterns/noren
// hang off facades that are already there. Nothing in this module moves a
// collider, a station, a seat or a road, because anime mode is a re-skin of the
// same walkable world (see worldStyle.ts).
//
// Style: Studio-Ghibli-adjacent rather than neon-Tokyo. Warm paper light, matte
// painted timber, deep vermilion, and blossom that reads pink at a distance and
// still has structure up close. The palette leans a couple of stops brighter and
// more saturated than the vegas world, because the anime look is an early-evening
// one — dusk rather than 2am.
//
// PERF: same rules as the rest of decor — module-level shared materials and a
// small set of shared geometries, so a whole boulevard of sakura collapses into a
// handful of draws in mergeSceneStatics. Per-tree variation comes from transforms
// (which the merge bakes), never from per-tree materials.

import * as THREE from "three";
import { markShared } from "../sharedResources";
import { handAuthored } from "../worldStyle";
import { emissive } from "./materials";

// ── Materials ───────────────────────────────────────────────────────────────

/** Sakura bark: grey-brown, matte, with the faint warmth real cherry bark has. */
export const SAKURA_BARK = new THREE.MeshStandardMaterial({ color: 0x5b4438, roughness: 0.92 });

/** Three blossom tints. A canopy built from one pink reads as a plastic blob; the
 *  spread is what makes it look like a mass of individual flowers from a distance.
 *  Slight emissive so blossom stays legible against a night sky without needing
 *  its own light — the same trick the neon props use. */
export const BLOSSOM_PALE = new THREE.MeshStandardMaterial({ color: 0xffdce9, roughness: 0.85, emissive: 0xff9ec7, emissiveIntensity: 0.14 });
export const BLOSSOM_MID = new THREE.MeshStandardMaterial({ color: 0xffbcd6, roughness: 0.85, emissive: 0xff7fb4, emissiveIntensity: 0.16 });
export const BLOSSOM_DEEP = new THREE.MeshStandardMaterial({ color: 0xf295bb, roughness: 0.88, emissive: 0xe06ba0, emissiveIntensity: 0.12 });
export const BLOSSOM_MATS = [BLOSSOM_PALE, BLOSSOM_MID, BLOSSOM_DEEP];

/** Vermilion (shu-iro) for torii and shrine trim — the single most recognisable
 *  colour in the whole style, so it gets its own material rather than a tint of
 *  something else. */
export const VERMILION = new THREE.MeshStandardMaterial({ color: 0xd93b28, roughness: 0.6, metalness: 0.05 });

/** Kawara roof tile: near-black charcoal with a ceramic sheen. */
export const KAWARA = new THREE.MeshStandardMaterial({ color: 0x2f3540, roughness: 0.42, metalness: 0.18, envMapIntensity: 0.55 });

/** Painted structural timber under the eaves. */
export const TIMBER = new THREE.MeshStandardMaterial({ color: 0x6b4a33, roughness: 0.8 });

/** Weathered granite for stone lanterns and shrine bases. */
export const GRANITE = new THREE.MeshStandardMaterial({ color: 0x7d7a72, roughness: 0.95 });

/** Lantern paper. Emissive rather than lit: a chōchin is a light source, and
 *  giving each one a real PointLight would cost more than the entire street. */
export const LANTERN_PAPER = new THREE.MeshStandardMaterial({
  color: 0xffd9a8, emissive: 0xffb45c, emissiveIntensity: 1.25, roughness: 0.9,
});
/** The red-banded variant, for the ones with a shop name on them. */
export const LANTERN_PAPER_RED = new THREE.MeshStandardMaterial({
  color: 0xff9a86, emissive: 0xe8422c, emissiveIntensity: 1.15, roughness: 0.9,
});
/** Lacquered wood caps + hanging cord. */
export const LANTERN_CAP = new THREE.MeshStandardMaterial({ color: 0x201a16, roughness: 0.7 });

/** Noren curtain fabric — indigo (ai-zome) and its off-white glyph band. */
export const NOREN_CLOTH = new THREE.MeshStandardMaterial({ color: 0x21365e, roughness: 0.95, side: THREE.DoubleSide });
export const NOREN_BAND = new THREE.MeshStandardMaterial({ color: 0xe8e2d2, roughness: 0.95, side: THREE.DoubleSide });

/** Shikkui — the lime plaster between the timbers on a machiya front. Warm cream,
 *  dead matte, and the brightest large surface in the style; it's what stops the
 *  buildings reading as dark boxes with Japanese hats on. */
export const PLASTER = new THREE.MeshStandardMaterial({ color: 0xe4d9c2, roughness: 0.96, metalness: 0 });

/** Dark stained timber for posts, lattice and signboards — sits against the
 *  plaster hard enough to draw the frame lines that define the look. */
export const DARK_TIMBER = new THREE.MeshStandardMaterial({ color: 0x2e2019, roughness: 0.85 });

markShared(
  SAKURA_BARK, BLOSSOM_PALE, BLOSSOM_MID, BLOSSOM_DEEP, VERMILION, KAWARA,
  TIMBER, GRANITE, LANTERN_PAPER, LANTERN_PAPER_RED, LANTERN_CAP,
  NOREN_CLOTH, NOREN_BAND, PLASTER, DARK_TIMBER,
);
// These only ever exist in anime mode — they ARE the target palette, so the
// catch-all grade must leave them alone (see worldStyle.applyAnimeGrade).
handAuthored(
  SAKURA_BARK, BLOSSOM_PALE, BLOSSOM_MID, BLOSSOM_DEEP, VERMILION, KAWARA,
  TIMBER, GRANITE, LANTERN_PAPER, LANTERN_PAPER_RED, LANTERN_CAP,
  NOREN_CLOTH, NOREN_BAND, PLASTER, DARK_TIMBER,
);

// ── Shared geometry ─────────────────────────────────────────────────────────

/** ONE blossom clump, reused for every cluster on every tree at different scales
 *  and rotations. Icosahedron rather than a UV sphere: at this size the flat
 *  facets catch light in a way that suggests packed flowers, and it costs a
 *  fraction of the triangles. Detail 1 = 80 faces. */
export const BLOSSOM_GEO = new THREE.IcosahedronGeometry(1, 1);
{
  // Squash slightly and roughen the silhouette. A perfect sphere reads as a
  // lollipop; pushing each vertex out by a deterministic amount gives the clump
  // a lumpy edge that survives being scaled to any size.
  const pos = BLOSSOM_GEO.attributes.position;
  const v = new THREE.Vector3();
  for (let i = 0; i < pos.count; i++) {
    v.fromBufferAttribute(pos, i);
    // Deterministic hash of the position — no Math.random, so the geometry is
    // identical between sessions and merges byte-for-byte with itself.
    const n = Math.sin(v.x * 12.9898 + v.y * 78.233 + v.z * 37.719) * 43758.5453;
    v.multiplyScalar(0.84 + (n - Math.floor(n)) * 0.32);
    v.y *= 0.78;
    pos.setXYZ(i, v.x, v.y, v.z);
  }
  BLOSSOM_GEO.computeVertexNormals();
}

/** A single fallen-petal quad, used for the blossom drift caught on the ground
 *  and the sparse petals hanging in the canopy. */
export const PETAL_GEO = new THREE.CircleGeometry(0.09, 5);

markShared(BLOSSOM_GEO, PETAL_GEO);

// ── Sakura tree ─────────────────────────────────────────────────────────────

/** A blossoming cherry, drop-in for makeStreetPalm(x, z, seed).
 *
 *  Structure: a short leaning trunk that forks into 4-6 upswept limbs, each
 *  ending in a blossom clump, with a broad crown clump over the fork to tie them
 *  into one canopy. Real cherries branch low and spread wide, which is exactly
 *  what makes them read as sakura rather than "pink tree" — so the limbs go OUT
 *  further than they go up.
 *
 *  Height matches the palm it replaces closely enough that the street's sight
 *  lines, sign clearances and lamp arms are unchanged. */
export function makeSakuraTree(x: number, z: number, seed: number): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, 0, z);

  // Deterministic per-tree jitter from the caller's seed — same seed, same tree.
  let s = (Math.abs(Math.round(seed * 2654435761)) % 100000) + 1;
  const rnd = () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; };

  // Fork height + limb rise + crown radius have to sum to well under the street
  // lamp heads at y≈9.9, and under the boulevard's hung signage — a cherry that
  // outgrows the palm it replaced would push its canopy through both.
  const trunkH = 3.0 + (seed % 3) * 0.45;    // fork height
  const lean = 0.045 + (seed % 5) * 0.01;
  const leanDir = (seed * 2.4) % (Math.PI * 2);

  // Trunk: three tapered segments, each offset along the lean so the trunk
  // curves instead of tilting rigidly (same construction as the street palm).
  const SEGS = 3, segH = trunkH / SEGS;
  let topX = 0, topZ = 0;
  for (let i = 0; i < SEGS; i++) {
    const seg = new THREE.Mesh(
      new THREE.CylinderGeometry(0.3 - i * 0.055, 0.38 - i * 0.055, segH + 0.12, 8),
      SAKURA_BARK,
    );
    const off = lean * segH * (i + 0.5);
    seg.position.set(Math.cos(leanDir) * off, segH * (i + 0.5), Math.sin(leanDir) * off);
    seg.castShadow = i === 0;
    g.add(seg);
    topX = Math.cos(leanDir) * off; topZ = Math.sin(leanDir) * off;
  }
  // Flared root collar — cherries thicken sharply at the base. Kept inside the
  // ±0.42 trunk collider the callers register, so you can't clip into the flare.
  const collar = new THREE.Mesh(new THREE.CylinderGeometry(0.36, 0.5, 0.45, 8), SAKURA_BARK);
  collar.position.y = 0.22;
  g.add(collar);

  const fork = new THREE.Group();
  fork.position.set(topX, trunkH, topZ);
  fork.rotation.y = seed;
  g.add(fork);

  const limbs = 4 + (seed % 3);
  for (let i = 0; i < limbs; i++) {
    const a = (i / limbs) * Math.PI * 2 + rnd() * 0.35;
    const reach = 1.9 + rnd() * 1.3;         // horizontal spread
    const rise = 1.25 + rnd() * 0.85;        // vertical gain (cherries spread more than they climb)
    const len = Math.hypot(reach, rise);

    // Cylinder is built along +Y, so aim it by tilting off vertical by the limb's
    // pitch and then spinning that tilt around Y to the limb's bearing.
    const limb = new THREE.Mesh(new THREE.CylinderGeometry(0.075, 0.17, len, 6), SAKURA_BARK);
    limb.geometry.translate(0, len / 2, 0);  // pivot at the fork, not the middle
    limb.rotation.order = "YXZ";
    limb.rotation.y = a;
    limb.rotation.x = Math.atan2(reach, rise);
    fork.add(limb);

    const tipX = Math.sin(a) * reach, tipY = rise, tipZ = Math.cos(a) * reach;

    // Blossom clump at the limb tip, plus a smaller one part-way along it so the
    // canopy has depth instead of a ring of pom-poms.
    const tipClump = new THREE.Mesh(BLOSSOM_GEO, BLOSSOM_MATS[i % BLOSSOM_MATS.length]);
    tipClump.position.set(tipX, tipY, tipZ);
    tipClump.scale.setScalar(1.0 + rnd() * 0.45);
    tipClump.rotation.set(rnd() * 3.14, rnd() * 3.14, rnd() * 3.14);
    tipClump.castShadow = true;
    fork.add(tipClump);

    const mid = new THREE.Mesh(BLOSSOM_GEO, BLOSSOM_MATS[(i + 1) % BLOSSOM_MATS.length]);
    mid.position.set(tipX * 0.55, tipY * 0.5 + 0.15, tipZ * 0.55);
    mid.scale.setScalar(0.7 + rnd() * 0.35);
    mid.rotation.set(rnd() * 3.14, rnd() * 3.14, rnd() * 3.14);
    fork.add(mid);
  }

  // Crown clump over the fork, flattened wide — this is what closes the gaps
  // between limbs and makes the whole thing read as one canopy from a distance.
  const crown = new THREE.Mesh(BLOSSOM_GEO, BLOSSOM_PALE);
  crown.position.set(0, 1.75, 0);
  crown.scale.set(2.3, 1.35, 2.3);
  crown.castShadow = true;
  fork.add(crown);

  // A ring of fallen petals at the foot of the trunk. Flat on the ground, just
  // above the pavement slab — the detail that tells you the tree is SHEDDING,
  // which is most of what makes a sakura scene feel like one.
  for (let i = 0; i < 9; i++) {
    const a = rnd() * Math.PI * 2, r = 0.75 + rnd() * 1.5;
    const p = new THREE.Mesh(PETAL_GEO, BLOSSOM_MATS[i % BLOSSOM_MATS.length]);
    p.rotation.x = -Math.PI / 2;
    p.rotation.z = rnd() * Math.PI;
    p.position.set(Math.cos(a) * r, 0.055, Math.sin(a) * r);
    g.add(p);
  }

  return g;
}

/** A small potted/planter cherry — the planter-scale counterpart, drop-in for the
 *  "palm" kind in makePlant. Sits inside the caller's pot, so it starts at the
 *  pot rim rather than at ground level. */
export function makePottedSakura(rnd: () => number): THREE.Group {
  const g = new THREE.Group();
  const th = 1.5 + rnd() * 0.4;
  const trunk = new THREE.Mesh(new THREE.CylinderGeometry(0.07, 0.12, th, 8), SAKURA_BARK);
  trunk.position.y = 0.6 + th / 2;
  trunk.castShadow = true;
  g.add(trunk);
  const crownY = 0.6 + th;
  for (let i = 0; i < 5; i++) {
    const a = (i / 5) * Math.PI * 2 + rnd() * 0.4;
    const r = 0.3 + rnd() * 0.28;
    const clump = new THREE.Mesh(BLOSSOM_GEO, BLOSSOM_MATS[i % BLOSSOM_MATS.length]);
    clump.position.set(Math.cos(a) * r, crownY + rnd() * 0.3, Math.sin(a) * r);
    clump.scale.setScalar(0.42 + rnd() * 0.2);
    clump.castShadow = true;
    g.add(clump);
  }
  const cap = new THREE.Mesh(BLOSSOM_GEO, BLOSSOM_PALE);
  cap.position.y = crownY + 0.34;
  cap.scale.set(0.72, 0.46, 0.72);
  g.add(cap);
  return g;
}

// ── Chōchin (hanging paper lantern) ─────────────────────────────────────────

/** One paper lantern hanging from (x, y, z) — the ribbed body plus its wood caps
 *  and a short cord up to the mount. `red` picks the shop-sign variant.
 *
 *  `y` is the mount point (where the cord attaches), not the lantern centre, so
 *  callers can hand it a lamp arm / eave height directly. */
export function makeChochin(x: number, y: number, z: number, scale = 1, red = false): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, y, z);

  const cordLen = 0.35 * scale;
  const cord = new THREE.Mesh(new THREE.CylinderGeometry(0.015, 0.015, cordLen, 4), LANTERN_CAP);
  cord.position.y = -cordLen / 2;
  g.add(cord);

  const bodyH = 0.62 * scale, bodyR = 0.24 * scale;
  const cy = -cordLen - bodyH / 2;
  // Barrel profile: a lathe would be truer, but a 10-segment cylinder with the
  // caps pinching it top and bottom gives the same silhouette for a fraction of
  // the triangles, and matters because these hang in rows down a whole street.
  const body = new THREE.Mesh(new THREE.CylinderGeometry(bodyR * 0.72, bodyR * 0.72, bodyH, 10, 1), red ? LANTERN_PAPER_RED : LANTERN_PAPER);
  body.position.y = cy;
  g.add(body);
  const belly = new THREE.Mesh(new THREE.SphereGeometry(bodyR, 10, 7), red ? LANTERN_PAPER_RED : LANTERN_PAPER);
  belly.position.y = cy;
  belly.scale.y = (bodyH / 2) / bodyR;
  g.add(belly);

  for (const [cyy, cr] of [[cy + bodyH / 2, bodyR * 0.5], [cy - bodyH / 2, bodyR * 0.42]] as const) {
    const cap = new THREE.Mesh(new THREE.CylinderGeometry(cr, cr, 0.05 * scale, 10), LANTERN_CAP);
    cap.position.y = cyy;
    g.add(cap);
  }
  // Two dark bands standing in for the printed characters — deliberately abstract
  // rather than fake kanji, which at this size would be illegible noise anyway.
  for (const off of [0.1, -0.1]) {
    const band = new THREE.Mesh(new THREE.CylinderGeometry(bodyR * 1.005, bodyR * 1.005, 0.045 * scale, 10, 1, true), LANTERN_CAP);
    band.position.y = cy + off * scale;
    g.add(band);
  }
  return g;
}

// ── Torii gate ──────────────────────────────────────────────────────────────

/** A vermilion torii spanning `width`, standing `height` tall, facing along `ry`.
 *
 *  Proper proportions matter here — a torii with straight, equal-length beams
 *  just looks like a doorframe. The kasagi (top beam) overhangs the pillars
 *  generously and carries a slight upward tilt at each end; the shimaki sits
 *  under it; the nuki (lower tie beam) is shorter and passes THROUGH the pillars;
 *  and the gakuzuka is the little post between them. */
export function makeTorii(x: number, z: number, ry: number, width = 6, height = 6): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, 0, z);
  g.rotation.y = ry;

  const pillarR = height * 0.055;
  const half = width / 2;
  for (const sx of [-half, half]) {
    // Pillars lean inward very slightly (uchikorobi) — barely visible, but it's
    // the difference between "torii" and "two posts".
    const p = new THREE.Mesh(new THREE.CylinderGeometry(pillarR * 0.88, pillarR, height, 12), VERMILION);
    p.position.set(sx, height / 2, 0);
    p.rotation.z = (sx > 0 ? 1 : -1) * 0.018;
    p.castShadow = true;
    g.add(p);
    // Stone footing.
    const foot = new THREE.Mesh(new THREE.CylinderGeometry(pillarR * 1.5, pillarR * 1.7, 0.35, 12), GRANITE);
    foot.position.set(sx, 0.17, 0);
    g.add(foot);
  }

  const over = width * 0.22;                 // kasagi overhang per side
  const kasagiLen = width + over * 2;
  // Kasagi: three segments — a level centre and two ends tilted up — approximating
  // the continuous curve at a fraction of the cost of a real curved beam.
  const beamH = height * 0.055, beamD = pillarR * 2.1;
  const centre = new THREE.Mesh(new THREE.BoxGeometry(kasagiLen * 0.62, beamH, beamD), VERMILION);
  centre.position.y = height;
  centre.castShadow = true;
  g.add(centre);
  for (const sx of [-1, 1]) {
    const wing = new THREE.Mesh(new THREE.BoxGeometry(kasagiLen * 0.23, beamH, beamD), VERMILION);
    wing.position.set(sx * kasagiLen * 0.415, height + kasagiLen * 0.23 * 0.5 * 0.16, 0);
    wing.rotation.z = -sx * 0.16;
    g.add(wing);
  }
  // Shimaki — the flat beam immediately below the kasagi.
  const shimaki = new THREE.Mesh(new THREE.BoxGeometry(width + over * 1.4, beamH * 0.7, beamD * 0.85), VERMILION);
  shimaki.position.y = height - beamH * 0.9;
  g.add(shimaki);

  // Nuki — shorter, lower, and it pokes out past each pillar.
  const nukiY = height * 0.74;
  const nuki = new THREE.Mesh(new THREE.BoxGeometry(width + pillarR * 3.2, beamH * 0.72, beamD * 0.7), VERMILION);
  nuki.position.y = nukiY;
  g.add(nuki);

  // Gakuzuka — the short post between nuki and shimaki, dead centre.
  const gaku = new THREE.Mesh(new THREE.BoxGeometry(pillarR * 1.1, height - beamH * 0.9 - nukiY, beamD * 0.6), VERMILION);
  gaku.position.y = (nukiY + height - beamH * 0.9) / 2;
  g.add(gaku);

  return g;
}

// ── Noren (split doorway curtain) ───────────────────────────────────────────

/** The short split curtain hung across a shop doorway. `w`/`h` are the opening;
 *  the curtain covers the top third of it, which is what noren actually do — you
 *  walk through by pushing the panels apart with your shoulders.
 *
 *  Rendered as `panels` separate quads with real gaps between them, because the
 *  vertical slits ARE the read; a single textured quad looks like a banner. */
export function makeNoren(
  x: number, y: number, z: number, w: number, h: number, ry: number, panels = 3,
): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, y, z);
  g.rotation.y = ry;

  // Rod across the top.
  const rod = new THREE.Mesh(new THREE.CylinderGeometry(0.035, 0.035, w + 0.16, 6), TIMBER);
  rod.rotation.z = Math.PI / 2;
  g.add(rod);

  const gap = 0.045;
  const pw = (w - gap * (panels - 1)) / panels;
  for (let i = 0; i < panels; i++) {
    const px = -w / 2 + pw / 2 + i * (pw + gap);
    const cloth = new THREE.Mesh(new THREE.PlaneGeometry(pw, h), NOREN_CLOTH);
    cloth.position.set(px, -h / 2 - 0.02, 0);
    g.add(cloth);
    // Off-white band across the top of every panel — the strip a shop's name is
    // dyed onto. Continuous across the split, which is why it's per-panel.
    const band = new THREE.Mesh(new THREE.PlaneGeometry(pw, h * 0.26), NOREN_BAND);
    band.position.set(px, -h * 0.13 - 0.02, 0.006);
    g.add(band);
  }
  return g;
}

// ── Kawara eaves ────────────────────────────────────────────────────────────

/** A tiled eave to cap a facade. The group's origin is where the eave meets the
 *  WALL — (x, y, z) — and it projects `depth` outward along +z of `ry`, sloping
 *  DOWN as it goes, so the lip ends up below and in front of the attachment
 *  point. That's the way round a real eave works, and getting it backwards gives
 *  you a ski jump.
 *
 *  This is the single highest-leverage anime prop in the world — a flat Vegas box
 *  facade with a tiled overhang reads immediately as a Japanese shopfront, and it
 *  costs one box plus a row of ridge tiles. */
export function makeKawaraEaves(
  x: number, y: number, z: number, w: number, ry: number, depth = 1.5,
): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, y, z);
  g.rotation.y = ry;

  const pitch = 0.3;                    // drop over the run — shallow, as tiled eaves are
  const drop = depth * pitch;
  // Rotating about +X by +θ carries the +z end downward, which is the direction
  // the lip needs to go.
  const tilt = Math.atan2(drop, depth);

  const slab = new THREE.Mesh(new THREE.BoxGeometry(w, 0.12, Math.hypot(depth, drop)), KAWARA);
  slab.rotation.x = tilt;
  slab.position.set(0, -drop / 2, depth / 2);
  slab.castShadow = true;
  g.add(slab);

  // Ridge tiles: rounded caps running down the slope, one row across the width.
  // The detail that stops the slab reading as a plain shelf. ONE shared geometry
  // for the row (and a fresh one per eave, which is what lets each eave pick its
  // own depth) — the merge pass collapses the row into a single draw regardless.
  const tileGeo = new THREE.CylinderGeometry(0.07, 0.07, Math.hypot(depth, drop) * 0.98, 6);
  const rows = Math.max(3, Math.round(w / 0.45));
  for (let i = 0; i < rows; i++) {
    const tx = -w / 2 + (i + 0.5) * (w / rows);
    const t = new THREE.Mesh(tileGeo, KAWARA);
    t.rotation.x = Math.PI / 2 + tilt; // lay the cylinder along the slope
    // Lifted along the slab's normal so the tiles sit ON the slab, not in it.
    t.position.set(tx, -drop / 2 + 0.09 * Math.cos(tilt), depth / 2 + 0.09 * Math.sin(tilt));
    g.add(t);
  }
  // Fascia board along the lip + the bracket timbers under it (kumimono, heavily
  // simplified) so the overhang has something visible holding it up.
  const fascia = new THREE.Mesh(new THREE.BoxGeometry(w, 0.22, 0.1), TIMBER);
  fascia.position.set(0, -drop - 0.06, depth);
  g.add(fascia);
  const brackets = Math.max(2, Math.round(w / 2.6));
  for (let i = 0; i < brackets; i++) {
    const bx = -w / 2 + (i + 0.5) * (w / brackets);
    const br = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.14, depth * 0.85), TIMBER);
    br.position.set(bx, -drop * 0.45 - 0.16, depth * 0.44);
    g.add(br);
  }
  return g;
}

// ── Hip roof (yosemune-zukuri) ──────────────────────────────────────────────

/** A pitched, tiled hip roof to sit on top of a flat box building.
 *
 *  A Japanese building is read from its ROOF before anything else — the eaves
 *  and the shopfront dressing help, but a flat parapet still says "Vegas box".
 *  This puts a real pitched roof over the whole footprint: four slopes rising to
 *  a ridge that runs along the longer axis, overhanging on every side, with a
 *  heavy ridge beam and end blocks (onigawara) capping it.
 *
 *  `w`/`d` are the building footprint; the roof overhangs by `over` all round.
 *  Deliberately shallow-pitched and height-capped: the venues here range from a
 *  6.5-unit dive bar to an 18-unit kart barn, and a pitch proportional to a
 *  169-unit-deep footprint would put a roof the size of a small hill over it. */
export function makeHipRoof(
  cx: number, cz: number, w: number, d: number, baseY: number, over = 0.9,
): THREE.Group {
  const g = new THREE.Group();
  g.position.set(cx, baseY, cz);
  // The ridge runs along the LONGER axis; build with that axis along local X and
  // turn the whole roof a quarter if the footprint is deeper than it is wide.
  const long = Math.max(w, d), short = Math.min(w, d);
  if (d > w) g.rotation.y = Math.PI / 2;

  const half = short / 2 + over;                              // eave overhang from the ridge line
  const ridgeH = Math.min(3.4, Math.max(1.4, half * 0.5));    // capped — see note above
  const run = Math.hypot(half, ridgeH);
  const tilt = Math.atan2(ridgeH, half);
  // Hips climb at the same pitch as the long slopes, so they meet the ridge
  // `half` in from each end — which is what shortens the ridge to (long - short).
  const ridgeLen = Math.max(0.8, long + over * 2 - half * 2);

  /** One slope: a slab hinged at the ridge, dropping to the eave. `yaw` aims it. */
  const slope = (span: number, yaw: number) => {
    const pivot = new THREE.Group();
    pivot.rotation.y = yaw;
    const slab = new THREE.Mesh(new THREE.BoxGeometry(span, 0.16, run), KAWARA);
    slab.rotation.x = tilt;      // +X rotation carries the +z (eave) end downward
    slab.position.set(0, ridgeH / 2, half / 2);
    slab.castShadow = true;
    pivot.add(slab);
    // Hanagawara — the thickened tile course along the eave lip. One bar plus a
    // capped rib count, rather than a tile per 40cm: at these spans a real tile
    // row would be thousands of meshes per building for a detail nobody can
    // resolve from the street.
    const lip = new THREE.Mesh(new THREE.BoxGeometry(span, 0.22, 0.26), KAWARA);
    lip.position.set(0, -0.02, half);
    pivot.add(lip);
    const ribs = Math.min(24, Math.max(4, Math.round(span / 2.4)));
    // ONE rib geometry per slope, not per rib: the merge pass collapses them all
    // into a single draw either way, but minting ~500 identical cylinders across
    // the five venues is build-time work for nothing.
    const ribGeo = new THREE.CylinderGeometry(0.07, 0.07, run * 0.96, 5);
    for (let i = 0; i < ribs; i++) {
      const rx = -span / 2 + (i + 0.5) * (span / ribs);
      const rib = new THREE.Mesh(ribGeo, KAWARA);
      rib.rotation.x = Math.PI / 2 + tilt;
      rib.position.set(rx, ridgeH / 2 + 0.09 * Math.cos(tilt), half / 2 + 0.09 * Math.sin(tilt));
      pivot.add(rib);
    }
    g.add(pivot);
  };
  slope(long + over * 2, 0);
  slope(long + over * 2, Math.PI);
  slope(short + over * 2, Math.PI / 2);
  slope(short + over * 2, -Math.PI / 2);

  // Munagawara — the heavy ridge beam, with an onigawara block at each end.
  const ridge = new THREE.Mesh(new THREE.BoxGeometry(ridgeLen, 0.34, 0.62), KAWARA);
  ridge.position.y = ridgeH + 0.06;
  ridge.castShadow = true;
  g.add(ridge);
  for (const s of [-1, 1] as const) {
    const oni = new THREE.Mesh(new THREE.BoxGeometry(0.34, 0.62, 0.76), KAWARA);
    oni.position.set(s * ridgeLen / 2, ridgeH + 0.2, 0);
    g.add(oni);
  }
  return g;
}

// ── Machiya shopfront ───────────────────────────────────────────────────────

/** Timber-framed shopfront dressing around a venue's entrance: corner posts, a
 *  three-bay frame around the door, koshi lattice infill either side of it, a
 *  plaster panel over the door and a standing kanban signboard.
 *
 *  Concentrated at the ENTRANCE rather than spread over the whole facade, for
 *  two reasons. It's where players look and walk, so the detail lands. And each
 *  venue's facade already carries hand-placed windows, neon, awnings and poster
 *  cases at heights this module has no way to know — a full-width plaster band
 *  or lattice would bury them. The three bays around the door are the one strip
 *  of every facade that is guaranteed clear.
 *
 *  Everything here is an axis-aligned box on a z-facing wall, so this builds in
 *  WORLD coordinates and takes `front` (+1 = the facade looks toward +z) rather
 *  than rotating a group. A rotated group would mean mirroring every x the
 *  caller passes in — x0, x1 and doorC all — which is exactly the kind of
 *  half-applied transform that puts a shopfront on the back of a building.
 *  `zFace` is the wall's outer face; depth offsets are multiplied by `front`. */
export function makeShopfront(
  x0: number, x1: number, zFace: number, front: 1 | -1,
  wallH: number, openH: number, doorC: number, doorW: number,
): THREE.Group {
  const g = new THREE.Group();
  /** Depth `t` proud of the facade, on whichever side the facade faces. */
  const out = (t: number) => zFace + t * front;

  const BAY = 3.2;                                 // post spacing either side of the door
  const postTop = openH + 0.35;
  const post = (px: number, h: number, thick = 0.26) => {
    const p = new THREE.Mesh(new THREE.BoxGeometry(thick, h, 0.3), DARK_TIMBER);
    p.position.set(px, h / 2, out(0.16));
    g.add(p);
  };

  // Three-bay frame: posts at the door jambs and one bay out on each side.
  const jamb = doorW / 2 + 0.2;
  const posts = [doorC - jamb - BAY, doorC - jamb, doorC + jamb, doorC + jamb + BAY]
    .filter((px) => px > x0 + 0.4 && px < x1 - 0.4);
  for (const px of posts) post(px, postTop);
  // Building corner posts — they tie the frame to the ends of the facade.
  post(x0 + 0.35, Math.min(wallH - 0.3, postTop + 1.2), 0.34);
  post(x1 - 0.35, Math.min(wallH - 0.3, postTop + 1.2), 0.34);

  // Head beam spanning only the framed bays (not the whole facade — see note).
  const beamL = doorC - jamb - BAY, beamR = doorC + jamb + BAY;
  const beam = new THREE.Mesh(new THREE.BoxGeometry(beamR - beamL, 0.3, 0.34), DARK_TIMBER);
  beam.position.set((beamL + beamR) / 2, postTop, out(0.18));
  g.add(beam);

  // Koshi — vertical timber lattice filling the two bays flanking the door. Kept
  // low (knee to chest height) so it can never reach a facade window.
  const latY0 = 0.35, latY1 = 2.25;
  for (const [bx0, bx1] of [[doorC - jamb - BAY, doorC - jamb], [doorC + jamb, doorC + jamb + BAY]] as const) {
    if (bx0 < x0 + 0.4 || bx1 > x1 - 0.4) continue;
    const panel = new THREE.Mesh(new THREE.BoxGeometry(bx1 - bx0, latY1 - latY0, 0.06), PLASTER);
    panel.position.set((bx0 + bx1) / 2, (latY0 + latY1) / 2, out(0.05));
    g.add(panel);
    const slats = Math.max(6, Math.round((bx1 - bx0) / 0.22));
    for (let i = 0; i < slats; i++) {
      const sx = bx0 + (i + 0.5) * ((bx1 - bx0) / slats);
      const s = new THREE.Mesh(new THREE.BoxGeometry(0.055, latY1 - latY0, 0.07), DARK_TIMBER);
      s.position.set(sx, (latY0 + latY1) / 2, out(0.11));
      g.add(s);
    }
    for (const railY of [latY0, latY1]) { // top + bottom rails
      const rail = new THREE.Mesh(new THREE.BoxGeometry(bx1 - bx0, 0.12, 0.13), DARK_TIMBER);
      rail.position.set((bx0 + bx1) / 2, railY, out(0.12));
      g.add(rail);
    }
  }

  // Plaster transom over the doorway, between the door head and the beam.
  if (postTop - openH > 0.15) {
    const transom = new THREE.Mesh(new THREE.BoxGeometry(doorW + 0.4, postTop - openH, 0.08), PLASTER);
    transom.position.set(doorC, (openH + postTop) / 2, out(0.06));
    g.add(transom);
  }

  // Kanban — the tall standing signboard beside the entrance. Sited just OUTSIDE
  // the framed bays: put inside one, it stands 40cm proud of the lattice behind
  // it and reads as a plank floating over the slats rather than as a signboard
  // propped against the shopfront.
  const kx = doorC + jamb + BAY + 0.9;
  if (kx > x0 + 0.6 && kx < x1 - 0.6) {
    const board = new THREE.Mesh(new THREE.BoxGeometry(0.62, 3.1, 0.12), DARK_TIMBER);
    board.position.set(kx, 1.85, out(0.42));
    board.castShadow = true;
    g.add(board);
    const face = new THREE.Mesh(new THREE.BoxGeometry(0.46, 2.8, 0.04), PLASTER);
    face.position.set(kx, 1.85, out(0.5));
    g.add(face);
    const capBoard = new THREE.Mesh(new THREE.BoxGeometry(0.8, 0.14, 0.3), KAWARA);
    capBoard.position.set(kx, 3.47, out(0.42));
    g.add(capBoard);
    for (const foot of [-0.22, 0.22]) {
      const f = new THREE.Mesh(new THREE.BoxGeometry(0.16, 0.3, 0.5), DARK_TIMBER);
      f.position.set(kx + foot, 0.15, out(0.42));
      g.add(f);
    }
  }
  return g;
}

// ── Ishidōrō (stone lantern) ────────────────────────────────────────────────

/** The squat stone garden lantern — base, shaft, light box with a glowing core,
 *  and a pagoda cap. Reads as "this is a Japanese garden" from thirty metres. */
export function makeStoneLantern(x: number, z: number, scale = 1): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, 0, z);
  g.scale.setScalar(scale);

  const base = new THREE.Mesh(new THREE.CylinderGeometry(0.42, 0.52, 0.3, 8), GRANITE);
  base.position.y = 0.15;
  base.castShadow = true;
  g.add(base);
  const shaft = new THREE.Mesh(new THREE.CylinderGeometry(0.17, 0.2, 0.85, 8), GRANITE);
  shaft.position.y = 0.72;
  g.add(shaft);
  const plate = new THREE.Mesh(new THREE.CylinderGeometry(0.38, 0.3, 0.12, 8), GRANITE);
  plate.position.y = 1.2;
  g.add(plate);

  // Light box: granite corner posts around a glowing core, so the light escapes
  // through the gaps the way it does through the paper panels of a real one.
  const core = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.42, 0.42), emissive(0xffcb7a, 1.5));
  core.position.y = 1.5;
  g.add(core);
  for (const [px, pz] of [[-0.24, -0.24], [0.24, -0.24], [-0.24, 0.24], [0.24, 0.24]] as const) {
    const post = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.5, 0.08), GRANITE);
    post.position.set(px, 1.5, pz);
    g.add(post);
  }
  // Pagoda cap: an 8-sided cone, wide and shallow, with a finial.
  const cap = new THREE.Mesh(new THREE.ConeGeometry(0.55, 0.34, 8), GRANITE);
  cap.position.y = 1.92;
  cap.castShadow = true;
  g.add(cap);
  const finial = new THREE.Mesh(new THREE.SphereGeometry(0.09, 8, 6), GRANITE);
  finial.position.y = 2.13;
  g.add(finial);
  return g;
}

// ── Kakejiku (hanging scroll) ───────────────────────────────────────────────

/** Three ink-painting scrolls, cached, to hang where the vegas world hangs its
 *  framed Vegas prints. A kakejiku is silk-mounted: brocade bands top and
 *  bottom, a paper field between them, and a wooden roller at each end — so the
 *  proportions are much taller and narrower than a framed canvas, and it hangs
 *  flat on the wall rather than sitting in a box frame.
 *
 *  Painted in ink-wash rather than colour. A Ghibli interior's art is quiet; the
 *  loud thing in the room should be the lanterns. */
const _scrollMats: (THREE.MeshStandardMaterial | null)[] = [null, null, null];
export function kakejikuMat(v: number): THREE.MeshStandardMaterial {
  const i = ((v % 3) + 3) % 3;
  const hit = _scrollMats[i];
  if (hit) return hit;
  const W = 128, H = 320;
  const cv = document.createElement("canvas");
  cv.width = W; cv.height = H;
  const x = cv.getContext("2d")!;

  // Silk mounting: brocade bands top + bottom, paper field between.
  x.fillStyle = "#3d2f4a"; x.fillRect(0, 0, W, H);              // brocade
  x.fillStyle = "#8a6f9c";                                        // its woven pattern
  for (let py = 0; py < H; py += 8) for (let px = (py / 8) % 2 ? 4 : 0; px < W; px += 8) x.fillRect(px, py, 3, 3);
  x.fillStyle = "#efe6d0"; x.fillRect(6, 46, W - 12, H - 92);   // washi field

  x.strokeStyle = "#2a2a30"; x.fillStyle = "#2a2a30"; x.lineCap = "round";
  if (i === 0) {
    // Distant mountains under a rising sun, with mist bands left unpainted.
    x.fillStyle = "#c0483a";
    x.beginPath(); x.arc(W / 2, 118, 24, 0, Math.PI * 2); x.fill();
    x.fillStyle = "#4a4a55";
    for (const [mx, mw, mh] of [[30, 60, 46], [74, 66, 60], [10, 52, 34]] as const) {
      x.beginPath(); x.moveTo(mx, 200); x.lineTo(mx + mw / 2, 200 - mh); x.lineTo(mx + mw, 200); x.closePath(); x.fill();
    }
    x.fillStyle = "#efe6d0"; // mist: paint the paper back OVER the peaks
    for (const my of [168, 186]) x.fillRect(6, my, W - 12, 7);
    x.fillStyle = "#6a6a76";
    x.beginPath(); x.ellipse(W / 2, 232, 44, 7, 0, 0, Math.PI * 2); x.fill(); // water
  } else if (i === 1) {
    // Bamboo — three stalks with nodes and a few leaves.
    for (const [sx, sw] of [[38, 7], [66, 9], [88, 5]] as const) {
      x.fillStyle = "#4a5a3a";
      x.fillRect(sx, 60, sw, 200);
      x.fillStyle = "#33402a";
      for (let ny = 78; ny < 260; ny += 34) x.fillRect(sx - 1, ny, sw + 2, 3);
      for (let ny = 96; ny < 250; ny += 52) {
        x.beginPath();
        x.ellipse(sx + sw + 12, ny, 14, 3.5, -0.5, 0, Math.PI * 2); x.fill();
        x.ellipse(sx - 12, ny + 16, 14, 3.5, 0.5, 0, Math.PI * 2); x.fill();
      }
    }
  } else {
    // A single brushed character-like glyph. Deliberately abstract strokes
    // rather than a real kanji: a wrong or mangled character is worse than none.
    x.lineWidth = 9;
    x.beginPath(); x.moveTo(34, 92); x.lineTo(96, 92); x.stroke();
    x.beginPath(); x.moveTo(64, 76); x.lineTo(64, 176); x.stroke();
    x.beginPath(); x.moveTo(40, 138); x.lineTo(92, 132); x.stroke();
    x.lineWidth = 7;
    x.beginPath(); x.moveTo(62, 168); x.quadraticCurveTo(38, 196, 30, 226); x.stroke();
    x.beginPath(); x.moveTo(66, 168); x.quadraticCurveTo(92, 196, 102, 226); x.stroke();
    x.fillStyle = "#b03a2e"; // the artist's seal
    x.fillRect(84, 246, 18, 18);
  }
  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace;
  markShared(tex);
  const m = new THREE.MeshStandardMaterial({ map: tex, roughness: 0.92 });
  markShared(m);
  handAuthored(m);
  _scrollMats[i] = m;
  return m;
}

export const SCROLL_GEO = new THREE.PlaneGeometry(1.5, 3.4);
markShared(SCROLL_GEO);

/** A wall-hung scroll: the painting plus a roller batten top and bottom. Built
 *  at the origin facing +z; the caller positions and rotates it, exactly like
 *  the framed art it replaces. */
export function makeKakejiku(variant: number): THREE.Group {
  const g = new THREE.Group();
  const art = new THREE.Mesh(SCROLL_GEO, kakejikuMat(variant));
  g.add(art);
  for (const [ry, r] of [[1.78, 0.075], [-1.78, 0.09]] as const) {
    const roller = new THREE.Mesh(new THREE.CylinderGeometry(r, r, 1.66, 8), DARK_TIMBER);
    roller.rotation.z = Math.PI / 2;
    roller.position.set(0, ry, -0.03);
    g.add(roller);
  }
  return g;
}

// ── Byōbu (folding screen) ──────────────────────────────────────────────────

let _byobuMat: THREE.MeshStandardMaterial | null = null;
/** Gold-leaf ground with an ink pine branch — the classic screen. */
function byobuMat(): THREE.MeshStandardMaterial {
  if (_byobuMat) return _byobuMat;
  const W = 256, H = 256;
  const cv = document.createElement("canvas");
  cv.width = W; cv.height = H;
  const x = cv.getContext("2d")!;
  // Gold leaf, laid in squares with visible joins — that grid IS the look.
  x.fillStyle = "#c9a552"; x.fillRect(0, 0, W, H);
  x.strokeStyle = "rgba(160,124,50,0.55)"; x.lineWidth = 1;
  for (let i = 0; i <= W; i += 32) {
    x.beginPath(); x.moveTo(i, 0); x.lineTo(i, H); x.stroke();
    x.beginPath(); x.moveTo(0, i); x.lineTo(W, i); x.stroke();
  }
  for (let i = 0; i < 90; i++) { // leaf variation
    x.fillStyle = i % 2 ? "rgba(255,226,150,0.16)" : "rgba(150,112,40,0.12)";
    x.fillRect(((i * 53) % 8) * 32, ((i * 31) % 8) * 32, 32, 32);
  }
  // Ink pine: a trunk sweeping in from the left with needle clusters.
  x.strokeStyle = "#2f2a24"; x.lineCap = "round"; x.lineWidth = 9;
  x.beginPath(); x.moveTo(-10, 236); x.quadraticCurveTo(70, 200, 96, 120); x.stroke();
  x.lineWidth = 5;
  x.beginPath(); x.moveTo(72, 178); x.quadraticCurveTo(120, 168, 168, 186); x.stroke();
  x.beginPath(); x.moveTo(92, 132); x.quadraticCurveTo(140, 108, 196, 118); x.stroke();
  x.fillStyle = "#33402a";
  for (const [cx, cy, r] of [[168, 182, 26], [200, 116, 24], [108, 108, 20], [232, 150, 18]] as const) {
    for (let k = 0; k < 14; k++) {
      const a = (k / 14) * Math.PI * 2;
      x.beginPath();
      x.ellipse(cx + Math.cos(a) * r * 0.6, cy + Math.sin(a) * r * 0.6, r * 0.42, r * 0.14, a, 0, Math.PI * 2);
      x.fill();
    }
  }
  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace;
  markShared(tex);
  const m = new THREE.MeshStandardMaterial({ map: tex, roughness: 0.72, metalness: 0.25, envMapIntensity: 0.4, side: THREE.DoubleSide });
  markShared(m);
  handAuthored(m);
  _byobuMat = m;
  return m;
}

/** A folding screen standing in a corner. Panels zig-zag so it stands up on its
 *  own the way a real one does — a flat screen reads as a painted wall panel.
 *  No collider: it's set against a corner, out of the walking line, and anime
 *  mode must not change where you can walk. */
export function makeByobu(x: number, z: number, ry: number, panels = 4, h = 2.4): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, 0, z);
  g.rotation.y = ry;
  const pw = 0.85, fold = 0.26;
  const mat = byobuMat();
  for (let i = 0; i < panels; i++) {
    // Alternate the hinge angle so the screen concertinas.
    const sign = i % 2 === 0 ? 1 : -1;
    const px = -((panels - 1) * pw) / 2 + i * pw;
    const panel = new THREE.Mesh(new THREE.BoxGeometry(pw, h, 0.05), mat);
    panel.position.set(px, h / 2, sign * fold * 0.5);
    panel.rotation.y = -sign * 0.3;
    panel.castShadow = true;
    g.add(panel);
    // Lacquer edging down each hinge line.
    const edge = new THREE.Mesh(new THREE.BoxGeometry(0.06, h, 0.09), LANTERN_CAP);
    edge.position.set(px + pw / 2, h / 2, 0);
    g.add(edge);
  }
  return g;
}

// ── Zabuton (floor cushion) ─────────────────────────────────────────────────

let _zabutonMat: THREE.MeshStandardMaterial | null = null;
function zabutonMat(): THREE.MeshStandardMaterial {
  if (!_zabutonMat) {
    _zabutonMat = new THREE.MeshStandardMaterial({ color: 0x8c2a35, roughness: 0.95 });
    markShared(_zabutonMat);
    handAuthored(_zabutonMat);
  }
  return _zabutonMat;
}

/** A flat square cushion with a tufted centre, sized to sit on a stool seat or
 *  straight on the tatami. `y` is the cushion's underside. */
export function makeZabuton(x: number, y: number, z: number, size = 0.62): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, y, z);
  const pad = new THREE.Mesh(new THREE.BoxGeometry(size, 0.11, size), zabutonMat());
  pad.position.y = 0.055;
  pad.castShadow = true;
  g.add(pad);
  // The central tuft + corner tassels that stop it reading as a plain slab.
  const tuft = new THREE.Mesh(new THREE.SphereGeometry(0.045, 8, 6), LANTERN_CAP);
  tuft.position.y = 0.105;
  tuft.scale.y = 0.5;
  g.add(tuft);
  for (const [sx, sz] of [[-1, -1], [1, -1], [-1, 1], [1, 1]] as const) {
    const t = new THREE.Mesh(new THREE.SphereGeometry(0.035, 6, 5), LANTERN_CAP);
    t.position.set(sx * size * 0.44, 0.055, sz * size * 0.44);
    g.add(t);
  }
  return g;
}

// ── Hanging blossom garland ─────────────────────────────────────────────────

/** A run of blossom sprigs strung between two points — the strung decoration
 *  under a hanami awning. Sags naturally: the y follows a parabola between the
 *  ends, which is close enough to a catenary at these spans that nobody could
 *  tell the difference. */
export function makeBlossomGarland(
  x0: number, z0: number, x1: number, z1: number, y: number, sag = 0.7,
): THREE.Group {
  const g = new THREE.Group();
  const span = Math.hypot(x1 - x0, z1 - z0);
  const n = Math.max(4, Math.round(span / 1.6));
  for (let i = 0; i <= n; i++) {
    const t = i / n;
    const dip = Math.sin(t * Math.PI) * sag;
    const sprig = new THREE.Mesh(BLOSSOM_GEO, BLOSSOM_MATS[i % BLOSSOM_MATS.length]);
    sprig.position.set(x0 + (x1 - x0) * t, y - dip, z0 + (z1 - z0) * t);
    sprig.scale.setScalar(0.2 + (i % 3) * 0.05);
    g.add(sprig);
  }
  return g;
}
