// The world's visual STYLE — "vegas" (the built world) or "anime" (a Studio
// Ghibli / lo-fi-girl retheme of the same world).
//
// Anime mode is a re-skin, never a re-layout: every collider, station, seat,
// track and room stays exactly where it was, so multiplayer positions, the kart
// track and the in-world games are all style-agnostic. What changes is what you
// SEE — the palette, the trees, the roofs, the sky.
//
// ── Why a module-level flag instead of a parameter ──────────────────────────
// The decor package is ~20 modules of pure builder functions called in one pass
// from CasinoScene.buildWorld(). Threading a style argument down through every
// one of them would touch several hundred call sites to carry a value that is
// constant for the entire lifetime of a scene. The flag is set ONCE, before
// buildWorld() runs, and never changes while a scene is alive — switching styles
// tears the scene down and builds a new one. So the builders can read it as a
// constant, which is what it is.
//
// ── The tint registry ───────────────────────────────────────────────────────
// Most of the retheme is just colour. The shared materials (see materials.ts and
// the venue-local palettes) are module-level singletons reused by thousands of
// meshes, so recolouring the world is a matter of recolouring a few dozen
// objects — but a module singleton outlives the scene, so a naive `.setHex()`
// would leak the anime palette into a later vegas scene. tintable() records the
// AS-DECLARED colour at registration time, and applyStylePalette() always
// assigns from that baseline rather than from whatever is currently set. That
// makes style application idempotent and order-independent.

import * as THREE from "three";
import { markShared } from "./sharedResources";

export type WorldStyle = "vegas" | "anime";

export const WORLD_STYLES: readonly WorldStyle[] = ["vegas", "anime"] as const;

const STORAGE_KEY = "casino-world-style";

let style: WorldStyle = "vegas";

export function getWorldStyle(): WorldStyle {
  return style;
}

/** Convenience for the builders, which overwhelmingly ask "is it anime?". */
export function isAnime(): boolean {
  return style === "anime";
}

/** Set the style for the NEXT scene build. Callers rebuild the scene after this;
 *  changing it under a live scene does nothing on its own (see the note above). */
export function setWorldStyle(next: WorldStyle): void {
  style = next;
}

export function loadWorldStyle(): WorldStyle {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved === "anime" || saved === "vegas") return saved;
  } catch { /* private mode / no storage — fall through to the default */ }
  return "vegas";
}

export function saveWorldStyle(next: WorldStyle): void {
  try {
    localStorage.setItem(STORAGE_KEY, next);
  } catch { /* not worth failing a style change over */ }
}

// ── Tintable materials ──────────────────────────────────────────────────────

interface Tint {
  mat: THREE.MeshStandardMaterial;
  baseColor: number;
  animeColor: number;
  /** Captured only when an anime emissive is supplied, so materials that don't
   *  opt in keep whatever emissive they were built with. */
  baseEmissive?: number;
  animeEmissive?: number;
  baseEmissiveIntensity?: number;
  animeEmissiveIntensity?: number;
}

const tints: Tint[] = [];

/** Register a shared material's anime-mode colour and return the material, so a
 *  declaration can be wrapped in place:
 *
 *    export const WOOD = tintable(new THREE.MeshStandardMaterial({...}), 0x6b4630);
 *
 *  The baseline is read off the material HERE, at module load, before any style
 *  has been applied — which is why registration must happen at declaration and
 *  not later. Also marks the material shared: everything registered is by
 *  definition module-level, and an untagged one would be disposed out from under
 *  the registry on scene exit (see sharedResources.ts).
 *
 *  `animeEmissive` is for materials whose anime version should GLOW — paper
 *  lanterns, blossom under neon — and is ignored when omitted. */
export function tintable<M extends THREE.MeshStandardMaterial>(
  mat: M,
  animeColor: number,
  animeEmissive?: number,
  animeEmissiveIntensity?: number,
): M {
  const t: Tint = { mat, baseColor: mat.color.getHex(), animeColor };
  if (animeEmissive !== undefined) {
    t.baseEmissive = mat.emissive.getHex();
    t.animeEmissive = animeEmissive;
    t.baseEmissiveIntensity = mat.emissiveIntensity;
    t.animeEmissiveIntensity = animeEmissiveIntensity ?? Math.max(mat.emissiveIntensity, 0.35);
  }
  tints.push(t);
  tinted.add(mat);
  markShared(mat);
  return mat;
}

/** Exempt a material from the catch-all grade below without giving it a vegas
 *  counterpart. For materials that only ever exist in anime mode (the blossom,
 *  the vermilion, the lantern paper) — they were authored AS the anime palette,
 *  so grading them would shift colours that are already exactly right. */
export function handAuthored(...mats: THREE.Material[]): void {
  for (const m of mats) tinted.add(m);
}

/** Recolour every registered material for `next`. Idempotent: each assignment
 *  comes from the recorded baseline, never from the current value, so applying
 *  the same style twice — or flipping back and forth — always lands exactly on
 *  the declared colours. Called by CasinoScene immediately before buildWorld().
 *
 *  Also undoes any grade left behind by a previous anime scene (see
 *  applyAnimeGrade) — module-level materials outlive the scene that graded them,
 *  so this is the only place that can guarantee a vegas build starts clean.
 *
 *  Cheap enough to be unconditional (a few dozen setHex calls); the materials
 *  are not yet compiled into programs at that point, so nothing recompiles. */
export function applyStylePalette(next: WorldStyle): void {
  restoreGraded();
  const anime = next === "anime";
  for (const t of tints) {
    t.mat.color.setHex(anime ? t.animeColor : t.baseColor);
    if (t.animeEmissive !== undefined) {
      t.mat.emissive.setHex(anime ? t.animeEmissive : t.baseEmissive!);
      t.mat.emissiveIntensity = anime ? t.animeEmissiveIntensity! : t.baseEmissiveIntensity!;
    }
    t.mat.needsUpdate = true;
  }
}

/** Test/introspection hook — how many materials are style-aware. */
export function tintCount(): number {
  return tints.length;
}

// ── The catch-all grade ─────────────────────────────────────────────────────
//
// tintable() covers the shared palette, but a large share of the world's colour
// lives in materials declared INSIDE builder functions — the boulevard asphalt,
// each venue's wall paint, every carpet. Those can't be registered at module
// load because they don't exist until the scene builds. Hand-editing all of them
// would mean touching a few hundred literals across every venue module, and each
// one would then need a second literal kept in sync forever.
//
// So anime mode finishes with a pass over the built scene that pushes whatever
// it finds toward the anime look: more saturated, a little brighter in the
// shadows, and neutral greys given a faint plum cast rather than staying dead.
// It's the cel-painted-background move — a real anime background painter does not
// use photographic greys, and this is what closes the gap between "Vegas at 2am"
// and "the same street, painted".
//
// What it deliberately does NOT touch:
//   - anything tintable() already owns (hand-authored; grading it would
//     double-shift a colour that was chosen deliberately),
//   - near-black materials, where saturation boosting produces a coloured
//     smudge rather than a colour,
//   - non-standard materials (MeshBasicMaterial is what the neon tubes and sign
//     plaques use — those are already the loudest things in the scene).
//
// Textured materials need no special case: a material with a map almost always
// carries a WHITE colour that multiplies it, and white has no saturation to
// boost, so it falls through unchanged.

const graded = new Map<THREE.Material, number>();
const tinted = new WeakSet<THREE.Material>();

const _hsl = { h: 0, s: 0, l: 0 };

/** Push one colour toward the anime palette. Exported for the tests, which are
 *  the only practical way to pin down a curve like this.
 *
 *  Works in sRGB, EXPLICITLY. three's colour management makes the working space
 *  linear, so a bare getHSL() reports linear lightness — and in linear space a
 *  perfectly ordinary mid-dark wall colour like #1a1a2e has L ≈ 0.019, i.e. it
 *  falls under any "is this basically black?" threshold a human would pick by
 *  eye. Grading against those numbers skipped most of the world and barely
 *  touched the rest. Every colour literal in this codebase was authored in sRGB,
 *  so that's the space the curve has to reason in. */
export function gradeColor(c: THREE.Color): void {
  c.getHSL(_hsl, THREE.SRGBColorSpace);
  if (_hsl.l < 0.05) return; // near-black: nothing meaningful to saturate
  if (_hsl.s < 0.06) {
    // Neutral. Give it a faint plum cast instead of leaving it photographic —
    // this is most of what separates a painted background from a rendered one.
    _hsl.h = 0.88;
    _hsl.s = 0.10;
  } else {
    _hsl.s = Math.min(1, _hsl.s * 1.45 + 0.06);
  }
  // Lift the shadows only. Anime backgrounds have a much higher black point than
  // a night render does; highlights are already where they should be, and
  // raising them too would just wash the scene out under bloom.
  if (_hsl.l < 0.5) _hsl.l = Math.min(0.5, _hsl.l * 1.2 + 0.035);
  c.setHSL(_hsl.h, _hsl.s, _hsl.l, THREE.SRGBColorSpace);
}

/** Grade every eligible material under `root`. Records each material's original
 *  colour first, so applyStylePalette() can put it all back. */
export function applyAnimeGrade(root: THREE.Object3D): void {
  root.traverse((o) => {
    const m = (o as THREE.Mesh).material as THREE.Material | THREE.Material[] | undefined;
    if (!m) return;
    for (const mat of Array.isArray(m) ? m : [m]) {
      if (!(mat as THREE.MeshStandardMaterial).isMeshStandardMaterial) continue;
      if (tinted.has(mat) || graded.has(mat)) continue;
      const sm = mat as THREE.MeshStandardMaterial;
      graded.set(sm, sm.color.getHex());
      gradeColor(sm.color);
      sm.needsUpdate = true;
    }
  });
}

function restoreGraded(): void {
  for (const [mat, hex] of graded) {
    (mat as THREE.MeshStandardMaterial).color.setHex(hex);
    mat.needsUpdate = true;
  }
  graded.clear();
}
