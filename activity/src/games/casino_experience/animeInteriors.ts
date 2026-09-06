// Anime-mode interior surfaces: the floor, wall and ceiling textures that
// re-skin the building itself.
//
// The exterior pass (decor/anime.ts) changed what the world looks like from the
// street, but players spend most of their time INSIDE, and a Japanese interior
// is defined by three surfaces before it's defined by any prop:
//
//   floor    tatami — woven rush mats with dark cloth borders, laid in a bond
//   wall     shoji — paper panels behind a kumiko lattice
//   ceiling  sao-buchi tenjō — pale plank boards under dark timber battens
//
// Get those three right and the room reads as Japanese before a single lantern
// is hung in it. So they're real textures rather than a recolour of the casino
// carpet and damask: a damask in cream is still a damask.
//
// ── Why this module is separate ─────────────────────────────────────────────
// building.ts and decor/ already import each other (building pulls signTexture
// from decor; decor/street pulls makeStaticSign from building). That cycle
// resolves, but it should not be deepened — so these live in a leaf module that
// imports nothing from either, and both can pull from it freely.
//
// Everything is drawn on a <canvas> at runtime, matching pbrTextures.ts: no
// image assets to ship, and every builder is LAZY because canvas 2D doesn't
// exist under jsdom in the tests.

import * as THREE from "three";
import { microNormal } from "./pbrTextures";
import { markShared } from "./sharedResources";
import { handAuthored } from "./worldStyle";
import { setAniso } from "./textureQuality";

/** World units per texture tile. These set the real-world scale of the weave and
 *  the lattice, so they're the numbers to touch if a surface reads too coarse.
 *
 *  A tatami tile holds a 2×4 bond of mats, so 3.6 world units per tile puts each
 *  mat at 1.8 × 0.9 — the actual size of a real one. A shoji tile holds two
 *  panels side by side, so 2.0 gives 1.0 × 2.0 panels, which is about right for
 *  a room-height screen. */
export const TATAMI_TILE = 3.6;
export const SHOJI_TILE = 2.0;
export const CEIL_PLANK_TILE = 4.0;
/** Nobedan paving — the slabs are ~1.2 m, so 4.8 per 4-slab tile. */
export const STONE_TILE = 4.8;
/** Engawa boards — a veranda plank is ~0.24 m wide, 8 to a tile. */
export const ENGAWA_TILE = 1.9;

/** Shared finishing helper: sRGB, repeat-wrapped, anisotropic, module-owned. */
function finish(c: HTMLCanvasElement): THREE.CanvasTexture {
  const tex = new THREE.CanvasTexture(c);
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(1, 1); // tiling comes from the slab's world-space UVs (addSlab uvT)
  tex.colorSpace = THREE.SRGBColorSpace;
  setAniso(tex);
  markShared(tex); // module-cached — never dispose across re-entries
  return tex;
}

function scratch(size: number): [HTMLCanvasElement, CanvasRenderingContext2D] {
  const c = document.createElement("canvas");
  c.width = c.height = size;
  return [c, c.getContext("2d")!];
}

// ── Tatami ──────────────────────────────────────────────────────────────────

/** Woven rush-grass mats with dark cloth borders (heri), laid in a running bond.
 *
 *  A mat is 2:1, so the 256px tile is a 2-wide × 4-tall bond of 128×64 mats with
 *  alternate rows offset by half a mat. That arrangement is real (and tiles
 *  seamlessly, which the classic pinwheel layout does not).
 *
 *  The heri runs along the two LONG edges only — that's what makes a floor read
 *  as tatami rather than as square lino, because the borders form long unbroken
 *  lines in one direction and short broken ones in the other. */
let _tatamiTex: THREE.CanvasTexture | null = null;
export function tatamiTexture(): THREE.CanvasTexture {
  if (_tatamiTex) return _tatamiTex;
  const S = 256, MW = 128, MH = 64;
  const [c, g] = scratch(S);

  // Two rush tones, alternated per mat. Fresh tatami is green, aged is gold;
  // a floor with both reads as a floor that has been lived on. The contrast is
  // deliberately generous — it's the main thing telling you where one mat ends
  // and the next begins, since the borders can't do that job alone (below).
  const TONES = ["#c6bd80", "#b3a768"];
  // Heri: indigo, and THIN. A mat's border meets its neighbour's, so whatever
  // width is used here shows up doubled — at 5px each the floor read as a stack
  // of heavy horizontal stripes with grass between them rather than as mats.
  const HERI = "#33406a";
  const HERI_EDGE = "#4c5b8a";  // its lit top edge
  const HERI_W = 3;

  g.fillStyle = "#171712";      // seam colour, showing between mats
  g.fillRect(0, 0, S, S);

  for (let row = 0; row < S / MH; row++) {
    const offset = (row % 2) * (MW / 2); // running bond
    // One extra mat per row so the half-mats at both ends stay covered.
    for (let col = -1; col <= S / MW; col++) {
      const x = col * MW + offset, y = row * MH;
      const tone = TONES[(row + col + 100) % 2];

      g.save();
      // A wider seam on the SHORT edges than the long ones. The long edges are
      // already separated by two heri; the short edges have nothing but this, and
      // without it a row of mats fuses into one continuous band of grass.
      g.beginPath();
      g.rect(x + 1.5, y + 0.5, MW - 3, MH - 1);
      g.clip();

      g.fillStyle = tone;
      g.fillRect(x, y, MW, MH);

      // Rush weave: fine lines running the LONG axis of the mat. This is the
      // detail the eye actually uses to tell tatami from a plain mat.
      g.strokeStyle = "rgba(0,0,0,0.10)";
      g.lineWidth = 1;
      for (let wy = y + 2; wy < y + MH; wy += 3) {
        g.beginPath(); g.moveTo(x, wy); g.lineTo(x + MW, wy); g.stroke();
      }
      // Cross-binding: the sparse perpendicular stitches holding the weave.
      g.strokeStyle = "rgba(255,255,255,0.07)";
      for (let wx = x + 6; wx < x + MW; wx += 12) {
        g.beginPath(); g.moveTo(wx, y); g.lineTo(wx, y + MH); g.stroke();
      }

      // Heri along the two long edges.
      g.fillStyle = HERI;
      g.fillRect(x, y, MW, HERI_W);
      g.fillRect(x, y + MH - HERI_W, MW, HERI_W);
      g.fillStyle = HERI_EDGE;
      g.fillRect(x, y + HERI_W, MW, 1);
      g.fillRect(x, y + MH - HERI_W - 1, MW, 1);

      g.restore();
    }
  }
  _tatamiTex = finish(c);
  return _tatamiTex;
}

let _tatamiMat: THREE.MeshStandardMaterial | null = null;
/** The tatami floor material. One instance for the whole building — unlike the
 *  casino carpet there is no per-floor colourway, because tatami doesn't have
 *  one; a floor of it looks the same on every storey and that IS the look. */
export function tatamiMaterial(): THREE.MeshStandardMaterial {
  if (_tatamiMat) return _tatamiMat;
  const m = new THREE.MeshStandardMaterial({
    map: tatamiTexture(),
    // Fine weave relief so the mats catch the AO/grazing light instead of
    // reading as a printed picture of tatami.
    normalMap: microNormal(0.45, 256, 24),
    roughness: 0.93, metalness: 0.0, envMapIntensity: 0.12,
  });
  markShared(m, m.normalMap!);
  handAuthored(m);
  _tatamiMat = m;
  return m;
}

// ── Shoji ───────────────────────────────────────────────────────────────────

/** Paper panels behind a kumiko lattice. Two panels per tile, each divided into
 *  a 3 × 6 grid of paper cells inside a heavier frame.
 *
 *  Drawn in FULL colour rather than as a near-white overlay (the way the vegas
 *  damask is): shoji is a pale surface, and the point of the swap is that the
 *  walls stop being dark navy. The material's base colour knocks the result back
 *  so it still sits in a night interior. */
let _shojiTex: THREE.CanvasTexture | null = null;
export function shojiTexture(): THREE.CanvasTexture {
  if (_shojiTex) return _shojiTex;
  const S = 256, PW = 128;
  const [c, g] = scratch(S);

  const PAPER = "#efe6d2", TIMBER = "#4a3627", FRAME = "#3a2a1d";

  g.fillStyle = TIMBER;
  g.fillRect(0, 0, S, S);

  const F = 4; // panel frame width — thin, or the wall reads as barred windows
  for (let p = 0; p < S / PW; p++) {
    const x0 = p * PW;
    // Panel frame, then the paper field inside it.
    g.fillStyle = FRAME;
    g.fillRect(x0, 0, PW, S);
    g.fillStyle = PAPER;
    g.fillRect(x0 + F, F, PW - F * 2, S - F * 2);

    // Washi is uneven. Kept very faint and soft-edged: at full strength the
    // blotches read as scattered dots stuck to the paper rather than as fibre
    // in it. Deterministic positions so the texture is stable between sessions.
    for (let i = 0; i < 22; i++) {
      const bx = x0 + 8 + ((i * 47) % (PW - 20));
      const by = 8 + ((i * 91) % (S - 20));
      const r = 6 + ((i * 13) % 11);
      const grad = g.createRadialGradient(bx, by, 0, bx, by, r);
      grad.addColorStop(0, i % 2 ? "rgba(255,255,255,0.14)" : "rgba(158,140,106,0.09)");
      grad.addColorStop(1, "rgba(255,255,255,0)");
      g.fillStyle = grad;
      g.beginPath(); g.arc(bx, by, r, 0, Math.PI * 2); g.fill();
    }

    // Kumiko: 3 columns × 6 rows of cells. The muntins are thin, which is what
    // keeps a shoji looking delicate rather than like a warehouse window.
    g.fillStyle = TIMBER;
    const cols = 3, rows = 6, iw = PW - F * 2, ih = S - F * 2;
    for (let i = 1; i < cols; i++) g.fillRect(x0 + F + (i * iw) / cols - 1, F, 2, ih);
    for (let j = 1; j < rows; j++) g.fillRect(x0 + F, F + (j * ih) / rows - 1, iw, 2);
    // The koshi rail: one heavier horizontal, landing exactly ON a muntin line so
    // it thickens that member instead of adding a second line beside it.
    g.fillStyle = FRAME;
    g.fillRect(x0 + F, F + (4 * ih) / rows - 2.5, iw, 5);
  }
  _shojiTex = finish(c);
  return _shojiTex;
}

// ── Plank ceiling (sao-buchi tenjō) ─────────────────────────────────────────

/** Pale cedar boards running one way, crossed by darker timber battens.
 *
 *  The vegas ceiling is a flat near-black slab, which is the right call for a
 *  windowless casino and completely wrong here — a Japanese room's ceiling is a
 *  visible, warm, structural thing, and leaving it black would have every
 *  interior still reading as a modern box with tatami on the floor. */
let _ceilPlankTex: THREE.CanvasTexture | null = null;
export function ceilingPlankTexture(): THREE.CanvasTexture {
  if (_ceilPlankTex) return _ceilPlankTex;
  const S = 256, PLANK = 32, BATTEN = 128;
  const [c, g] = scratch(S);

  const TONES = ["#a08967", "#967e5d", "#a98f6b", "#8f7855"];

  for (let i = 0; i < S / PLANK; i++) {
    const y = i * PLANK;
    g.fillStyle = TONES[i % TONES.length];
    g.fillRect(0, y, S, PLANK);
    // Grain along the board.
    g.strokeStyle = "rgba(60,40,24,0.20)";
    g.lineWidth = 1;
    for (let k = 0; k < 5; k++) {
      const gy = y + 4 + k * 6;
      g.beginPath();
      g.moveTo(0, gy);
      for (let x = 0; x <= S; x += 16) g.lineTo(x, gy + Math.sin(x * 0.05 + i * 2 + k) * 1.6);
      g.stroke();
    }
    // Shadowed joint between boards.
    g.fillStyle = "rgba(28,18,10,0.55)";
    g.fillRect(0, y, S, 1.5);
  }

  // Sao-buchi: the battens laid ACROSS the boards, proud of them.
  for (let x = 0; x < S; x += BATTEN) {
    g.fillStyle = "#3d2a1c";
    g.fillRect(x, 0, 9, S);
    g.fillStyle = "rgba(255,255,255,0.09)"; // lit edge, so it reads as proud
    g.fillRect(x, 0, 2, S);
  }
  _ceilPlankTex = finish(c);
  return _ceilPlankTex;
}

let _ceilMat: THREE.MeshStandardMaterial | null = null;
/** The plank ceiling material. Deliberately a SEPARATE material from the vegas
 *  CEIL_MAT rather than a recolour of it: the vegas ceiling is a near-black
 *  no-map slab, and swapping a map on and off a shared module singleton across
 *  style changes is exactly the kind of state that leaks between scenes. */
export function ceilingPlankMaterial(): THREE.MeshStandardMaterial {
  if (_ceilMat) return _ceilMat;
  const m = new THREE.MeshStandardMaterial({
    map: ceilingPlankTexture(),
    // Knocked back from full brightness: it's still a night interior, and a
    // ceiling at full albedo bounces far too much under the cove strips.
    color: 0x9a9188,
    roughness: 0.88, metalness: 0.0, envMapIntensity: 0.1,
  });
  markShared(m);
  handAuthored(m);
  _ceilMat = m;
  return m;
}

// ── Dim-room floor ──────────────────────────────────────────────────────────

let _darkWoodFloorTex: THREE.CanvasTexture | null = null;
/** Dark polished boards for the dim salons, where tatami would be wrong — those
 *  rooms are moody by design and a pale woven floor would light them up. */
export function darkBoardTexture(): THREE.CanvasTexture {
  if (_darkWoodFloorTex) return _darkWoodFloorTex;
  const S = 256, PLANK = 42;
  const [c, g] = scratch(S);
  const TONES = ["#3a2a1e", "#33241a", "#402f22", "#2e2118"];
  for (let i = 0; i < Math.ceil(S / PLANK); i++) {
    const y = i * PLANK;
    g.fillStyle = TONES[i % TONES.length];
    g.fillRect(0, y, S, PLANK);
    g.strokeStyle = "rgba(20,12,6,0.35)";
    g.lineWidth = 1;
    for (let k = 0; k < 6; k++) {
      const gy = y + 5 + k * 6;
      g.beginPath();
      g.moveTo(0, gy);
      for (let x = 0; x <= S; x += 16) g.lineTo(x, gy + Math.sin(x * 0.04 + i * 3 + k) * 2);
      g.stroke();
    }
    g.fillStyle = "rgba(12,8,4,0.7)";
    g.fillRect(0, y, S, 2);
  }
  _darkWoodFloorTex = finish(c);
  return _darkWoodFloorTex;
}

let _darkBoardMat: THREE.MeshStandardMaterial | null = null;
export function darkBoardMaterial(): THREE.MeshStandardMaterial {
  if (_darkBoardMat) return _darkBoardMat;
  const m = new THREE.MeshStandardMaterial({
    map: darkBoardTexture(),
    normalMap: microNormal(0.3, 256, 12),
    roughness: 0.6, metalness: 0.05, envMapIntensity: 0.25,
  });
  markShared(m, m.normalMap!);
  handAuthored(m);
  _darkBoardMat = m;
  return m;
}

// ── Nobedan stone paving ────────────────────────────────────────────────────

/** Cut granite slabs with recessed joints — the paved approach (nobedan) that
 *  runs up to a genkan, and the floor of any hall that wants stone rather than
 *  matting: entrance lobbies, the bank, the foot of a grand stair.
 *
 *  Replaces polished Vegas marble, and deliberately isn't a recolour of it: the
 *  point of marble is a continuous mirror-polished sheet with veins running
 *  through it, and the point of this is discrete slabs with shadowed joints. A
 *  cream-tinted marble would still read as a hotel lobby. */
let _stoneTex: THREE.CanvasTexture | null = null;
export function stoneTexture(): THREE.CanvasTexture {
  if (_stoneTex) return _stoneTex;
  const S = 256, SLAB = 64;
  const [c, g] = scratch(S);

  g.fillStyle = "#26241f"; // the joint, showing between slabs
  g.fillRect(0, 0, S, S);

  const TONES = ["#7a756a", "#6e6a61", "#837d71", "#726d64", "#7d786d", "#68645c"];
  const n = S / SLAB;
  for (let row = 0; row < n; row++) {
    // Half-slab offset on alternate rows: a running bond, not a grid. A grid of
    // square stones reads as bathroom tile no matter what colour it is.
    const off = (row % 2) * (SLAB / 2);
    for (let col = -1; col <= n; col++) {
      const x = col * SLAB + off, y = row * SLAB;
      g.fillStyle = TONES[(row * 3 + col + 12) % TONES.length];
      g.fillRect(x + 2, y + 2, SLAB - 4, SLAB - 4);
      // Granite speckle. Deterministic (a sine hash, not Math.random) so the
      // texture is byte-identical between sessions and between styles.
      for (let i = 0; i < 90; i++) {
        const hx = Math.sin((row * 31 + col * 17 + i) * 12.9898) * 43758.5453;
        const hy = Math.sin((row * 13 + col * 41 + i) * 78.233) * 43758.5453;
        const px = x + 3 + (Math.abs(hx) % (SLAB - 6));
        const py = y + 3 + (Math.abs(hy) % (SLAB - 6));
        g.fillStyle = i % 3 === 0 ? "rgba(255,255,255,0.10)" : "rgba(30,26,20,0.16)";
        g.fillRect(px, py, 1.5, 1.5);
      }
      // Chamfered top edge, so the joint reads as a recess between two solid
      // stones rather than as a painted black line.
      g.fillStyle = "rgba(255,255,255,0.09)";
      g.fillRect(x + 2, y + 2, SLAB - 4, 1.5);
      g.fillStyle = "rgba(0,0,0,0.22)";
      g.fillRect(x + 2, y + SLAB - 4, SLAB - 4, 2);
    }
  }
  _stoneTex = finish(c);
  return _stoneTex;
}

let _stoneMat: THREE.MeshStandardMaterial | null = null;
export function stoneMaterial(): THREE.MeshStandardMaterial {
  if (_stoneMat) return _stoneMat;
  const m = new THREE.MeshStandardMaterial({
    map: stoneTexture(),
    normalMap: microNormal(0.5, 256, 20),
    // Damp stone, not polished slab: enough sheen to catch a lantern, nowhere
    // near enough to mirror the ceiling the way the marble it replaces did.
    roughness: 0.72, metalness: 0.0, envMapIntensity: 0.25,
  });
  markShared(m, m.normalMap!);
  handAuthored(m);
  _stoneMat = m;
  return m;
}

// ── Engawa boards ───────────────────────────────────────────────────────────

/** Wide honey-cedar veranda boards, worn smooth. The warm counterpart to
 *  darkBoardTexture: used where a room should read open and daylit rather than
 *  moody — the atrium, a shopfront floor, the foot of a stair. */
let _engawaTex: THREE.CanvasTexture | null = null;
export function engawaTexture(): THREE.CanvasTexture {
  if (_engawaTex) return _engawaTex;
  const S = 256, PLANK = 32;
  const [c, g] = scratch(S);
  const TONES = ["#9c7f56", "#a98b60", "#93764f", "#a4865b", "#8d7149", "#b09163", "#977a52", "#a08256"];
  for (let i = 0; i < S / PLANK; i++) {
    const y = i * PLANK;
    g.fillStyle = TONES[i % TONES.length];
    g.fillRect(0, y, S, PLANK);
    // Grain, drawn as long wandering strokes along the board.
    g.lineWidth = 1;
    for (let k = 0; k < 7; k++) {
      g.strokeStyle = k % 2 ? "rgba(74,52,28,0.16)" : "rgba(255,232,196,0.10)";
      const gy = y + 3 + k * 4;
      g.beginPath();
      g.moveTo(0, gy);
      for (let x = 0; x <= S; x += 16) g.lineTo(x, gy + Math.sin(x * 0.045 + i * 2.3 + k) * 1.5);
      g.stroke();
    }
    // A knot or two, so the boards aren't uniform.
    if (i % 3 === 0) {
      const kx = ((i * 83) % (S - 40)) + 20;
      const grad = g.createRadialGradient(kx, y + PLANK / 2, 1, kx, y + PLANK / 2, 7);
      grad.addColorStop(0, "rgba(58,38,18,0.55)");
      grad.addColorStop(1, "rgba(58,38,18,0)");
      g.fillStyle = grad;
      g.beginPath(); g.ellipse(kx, y + PLANK / 2, 9, 6, 0, 0, Math.PI * 2); g.fill();
    }
    // Shadowed joint between boards, with the lit arris of the next one below.
    g.fillStyle = "rgba(30,20,10,0.5)";
    g.fillRect(0, y, S, 1.5);
    g.fillStyle = "rgba(255,236,200,0.10)";
    g.fillRect(0, y + 1.5, S, 1);
  }
  _engawaTex = finish(c);
  return _engawaTex;
}

let _engawaMat: THREE.MeshStandardMaterial | null = null;
export function engawaMaterial(): THREE.MeshStandardMaterial {
  if (_engawaMat) return _engawaMat;
  const m = new THREE.MeshStandardMaterial({
    map: engawaTexture(),
    normalMap: microNormal(0.28, 256, 16),
    // Boards walked on for decades: a soft sheen along the grain, not a lacquer.
    roughness: 0.5, metalness: 0.0, envMapIntensity: 0.3,
  });
  markShared(m, m.normalMap!);
  handAuthored(m);
  _engawaMat = m;
  return m;
}

// ── Karesansui gravel ───────────────────────────────────────────────────────

/** Raked white gravel, furrows running as CONCENTRIC RINGS about the tile
 *  centre — drawn for a RingGeometry, whose UVs map the ring's bounding square
 *  to 0..1, so a circle in this texture is a circle in the world.
 *
 *  Not tileable, and doesn't need to be: it's applied once, unrepeated, to the
 *  one ring it was drawn for. Anything else would want the furrows straight. */
let _gravelTex: THREE.CanvasTexture | null = null;
export function rakedGravelTexture(): THREE.CanvasTexture {
  if (_gravelTex) return _gravelTex;
  const S = 512, C = S / 2;
  const [c, g] = scratch(S);

  g.fillStyle = "#8e897b";
  g.fillRect(0, 0, S, S);

  // Grain: dense fine stones. Coarse enough to read as gravel at walking
  // distance, fine enough that the furrows stay the dominant pattern.
  for (let i = 0; i < 9000; i++) {
    const hx = Math.abs(Math.sin(i * 12.9898) * 43758.5453) % S;
    const hy = Math.abs(Math.sin(i * 78.233) * 43758.5453) % S;
    const v = i % 4;
    g.fillStyle = v === 0 ? "rgba(226,220,203,0.55)" : v === 1 ? "rgba(58,54,46,0.35)" : "rgba(174,167,150,0.4)";
    g.fillRect(hx, hy, 2, 2);
  }

  // Furrows. Each is a shadowed trough with a lit crest just outside it, which
  // is what makes raked gravel read as three-dimensional rather than as a
  // pattern of concentric lines printed on a mat. 4px pitch over the ring's
  // visible band puts them ~0.15 m apart — real rake spacing.
  for (let r = 8; r < C * 1.45; r += 4) {
    g.strokeStyle = "rgba(52,48,40,0.34)";
    g.lineWidth = 1.6;
    g.beginPath(); g.arc(C, C, r, 0, Math.PI * 2); g.stroke();
    g.strokeStyle = "rgba(240,236,222,0.30)";
    g.lineWidth = 1.4;
    g.beginPath(); g.arc(C, C, r + 2, 0, Math.PI * 2); g.stroke();
  }
  _gravelTex = finish(c);
  return _gravelTex;
}

let _gravelMat: THREE.MeshStandardMaterial | null = null;
export function rakedGravelMaterial(): THREE.MeshStandardMaterial {
  if (_gravelMat) return _gravelMat;
  const m = new THREE.MeshStandardMaterial({
    map: rakedGravelTexture(),
    // Fully matte. The surface it replaces is a polished metallic ring whose
    // whole job was to throw the ceiling back at you; gravel that did the same
    // would bloom into a white disc under the atrium chandelier.
    roughness: 1.0, metalness: 0.0, envMapIntensity: 0.05,
    color: 0xb9b2a2,
  });
  markShared(m);
  handAuthored(m);
  _gravelMat = m;
  return m;
}

// ── Sand plaster ────────────────────────────────────────────────────────────

/** Wall colours for the street venues in anime mode.
 *
 *  Flat colours rather than a texture, on purpose: the venue walls are
 *  BoxGeometry segments whose UVs run 0..1 per face, so a mapped material
 *  stretches a 33 m wall and a 0.45 m return to the same span. Giving them
 *  world-space UVs would mean rewriting stripWallSeg for every venue's benefit
 *  and the walls are almost entirely hidden behind fittings anyway. What
 *  actually sells the room is the ceiling, the floor and the nageshi rail — all
 *  of which do get real texture. */
export const PLASTER_WARM = 0x6b5a48;   // jurakukabe — earth-sand plaster
export const PLASTER_DARK = 0x2e2530;   // a moodier room (the club)
export const PLASTER_ASH = 0x4a4640;    // cool grey-brown (workshops, back of house)

// ── Placement helpers ───────────────────────────────────────────────────────

/** A horizontal texture-mapped plane sized in world units, with UVs scaled so
 *  the map tiles at `tile` units regardless of the plane's size.
 *
 *  Scales the geometry's UVs rather than the texture's `repeat`, because these
 *  materials are module singletons shared by every surface that uses them —
 *  setting `repeat` on one caller's behalf would silently retile everyone
 *  else's floor. `up = -1` faces the plane downward, for ceilings. */
export function surfacePlane(w: number, d: number, tile: number, mat: THREE.Material, up: 1 | -1 = 1): THREE.Mesh {
  const geo = new THREE.PlaneGeometry(w, d);
  const uv = geo.attributes.uv as THREE.BufferAttribute;
  for (let i = 0; i < uv.count; i++) {
    uv.setXY(i, uv.getX(i) * (w / tile), uv.getY(i) * (d / tile));
  }
  uv.needsUpdate = true;
  const m = new THREE.Mesh(geo, mat);
  m.rotation.x = up === 1 ? -Math.PI / 2 : Math.PI / 2;
  m.receiveShadow = up === 1;
  return m;
}
