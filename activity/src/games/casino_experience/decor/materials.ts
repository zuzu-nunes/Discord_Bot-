// The casino's GLOBAL material palette — the finishes reused across every venue
// (wood, gold, velvet, chrome, foliage…) plus the two colour-keyed caches that
// let repeated emissive props share one material instance.
//
// Venue-LOCAL materials (STRIP_*, STALL_*, SIG_*, ALARM_*) deliberately stay in
// their own venue module next to the builders that use them, rather than piling
// up here — locality is the point of the split.
//
// Everything here is module-level and therefore owned by the module for the life
// of the app — hence markShared() on all of it. See sharedResources.ts for why
// that matters, and sharedResources.test.ts for the guard that enforces it.

import * as THREE from "three";
import { markShared } from "../sharedResources";
import { tintable } from "../worldStyle";


// ── Shared materials (reused across many props for performance) ─────────────
//
// The tintable(…) wrapper registers a material's ANIME-mode colour alongside its
// declared one; applyStylePalette() swaps between the two before each build. The
// anime palette is a warmer, more saturated take on the same finish — honey
// timber instead of dark walnut, vermilion instead of oxblood, a Ghibli green
// instead of a dark hedge — so props keep their identity while the world's whole
// colour temperature moves. See worldStyle.ts.
export const WOOD = tintable(new THREE.MeshStandardMaterial({ color: 0x4a2c17, roughness: 0.7, metalness: 0.05 }), 0x7d5734);
export const DARK_WOOD = tintable(new THREE.MeshStandardMaterial({ color: 0x2a1810, roughness: 0.65, metalness: 0.1 }), 0x40291a);
export const GLOSS_TOP = tintable(new THREE.MeshStandardMaterial({ color: 0x101218, roughness: 0.15, metalness: 0.6 }), 0x1d1728);
export const GOLD = tintable(new THREE.MeshStandardMaterial({ color: 0xd9a93b, roughness: 0.25, metalness: 0.95, emissive: 0x4a3208, emissiveIntensity: 0.5 }), 0xf2ca5e, 0x6b4a10, 0.6);
export const VELVET = tintable(new THREE.MeshStandardMaterial({ color: 0x7a1530, roughness: 0.95, metalness: 0.0 }), 0xa8272c);
export const PORCELAIN = new THREE.MeshStandardMaterial({ color: 0xe8eef2, roughness: 0.4, metalness: 0.05 });
// Bathroom ceramic: a touch off-white and much less glossy than PORCELAIN, with
// the environment reflection dialled down, so toilets/sinks read as glazed
// porcelain with a soft sheen instead of blowing out into bloom-white mirrors.
export const CERAMIC = new THREE.MeshStandardMaterial({ color: 0xd6dde1, roughness: 0.55, metalness: 0.04, envMapIntensity: 0.45 });
// Brushed chrome for faucets, dryers, grab bars, dispensers.
export const CHROME = new THREE.MeshStandardMaterial({ color: 0xc7ccd2, roughness: 0.3, metalness: 0.9, envMapIntensity: 0.7 });
export const POT = tintable(new THREE.MeshStandardMaterial({ color: 0x33271c, roughness: 0.8 }), 0x4c3a28);
// Anime foliage runs several stops brighter and greener. Night-render greens are
// nearly black, which is correct for a photoreal 2am street and completely wrong
// for a painted one — Ghibli greenery reads as GREEN even after dark.
export const FOLIAGE = tintable(new THREE.MeshStandardMaterial({ color: 0x2f7d3a, roughness: 0.9 }), 0x54a84c);
// Extra greenery palette + pot finishes so planters vary (see makePlant).
export const FOLIAGE_DARK = tintable(new THREE.MeshStandardMaterial({ color: 0x245f2c, roughness: 0.9 }), 0x3d8440);
export const FOLIAGE_LIGHT = tintable(new THREE.MeshStandardMaterial({ color: 0x4fa85a, roughness: 0.85 }), 0x7ecb6f);
export const FROND = tintable(new THREE.MeshStandardMaterial({ color: 0x2c8a3e, roughness: 0.9, side: THREE.DoubleSide }), 0x5eb050);
export const TERRACOTTA = tintable(new THREE.MeshStandardMaterial({ color: 0xa8552e, roughness: 0.85 }), 0xc4703a);
export const STONE_POT = tintable(new THREE.MeshStandardMaterial({ color: 0x6b6660, roughness: 0.85 }), 0x8b867c);
export const FLOWERS = [0xff5a8a, 0xffd23b, 0xff7a3b, 0xe85bff].map(
  (c) => new THREE.MeshStandardMaterial({ color: c, emissive: c, emissiveIntensity: 0.18, roughness: 0.7 }),
);
export const CHAIR_MAT = tintable(new THREE.MeshStandardMaterial({ color: 0x3a2018, roughness: 0.7 }), 0x5c3728);
markShared(
  WOOD, DARK_WOOD, GLOSS_TOP, GOLD, VELVET, PORCELAIN, CERAMIC, CHROME, POT,
  FOLIAGE, FOLIAGE_DARK, FOLIAGE_LIGHT, FROND, TERRACOTTA, STONE_POT, CHAIR_MAT,
  ...FLOWERS,
);

// Cache identical neon materials so repeated emissive props (dance-floor tiles,
// slot screens, string-light bulbs…) share ONE material instance instead of one
// each. That both saves memory/shader uploads AND lets the static merge pass
// (mergeSceneStatics) collapse them into far fewer draws — e.g. ~340 dance tiles
// using 6 colors become a handful of merged meshes. None of these materials are
// mutated at runtime (the alarm strobes use alarmLensMat(), the lift indicators
// their own inline material, and fire flicker touches scale/light, not the
// material), so sharing is invisible. Tagged shared so disposeGroup leaves them.
export const _emissiveCache = new Map<string, THREE.MeshStandardMaterial>();
export function emissive(color: number, intensity = 1.0): THREE.MeshStandardMaterial {
  const key = `${color}:${intensity}`;
  let m = _emissiveCache.get(key);
  if (!m) {
    m = new THREE.MeshStandardMaterial({ color, emissive: color, emissiveIntensity: intensity });
    m.userData.shared = true;
    _emissiveCache.set(key, m);
  }
  return m;
}

/** Cached fog-free neon material (skyline tower crowns/spires — one per colour
 *  instead of one per tower, so crowns of the same colour merge). */
export const _neonMatCache = new Map<number, THREE.MeshBasicMaterial>();
export function neonMat(color: number): THREE.MeshBasicMaterial {
  let m = _neonMatCache.get(color);
  if (!m) { m = new THREE.MeshBasicMaterial({ color, fog: false }); m.userData.shared = true; _neonMatCache.set(color, m); }
  return m;
}
