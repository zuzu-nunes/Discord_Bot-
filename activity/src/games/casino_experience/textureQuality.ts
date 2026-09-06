// Anisotropic filtering, in one place and clamped to what the device actually
// supports.
//
// Every texture builder used to hardcode its own anisotropy — some 8, some 4 —
// with no clamp at all. Setting a value above the GPU's maximum isn't an error,
// it's just silently ignored, so the hardcoding was equal parts unportable and
// inconsistent: the 4s landed on exactly the surfaces that need it most (bathroom
// tile, wall damask, signage, the roulette face — all viewed at grazing angles,
// which is the only place anisotropy does anything), while building.ts's carpet
// comment had already worked out that 8 was the right answer.

import type * as THREE from "three";

// Conservative until the renderer reports the real cap. Textures built before
// the scene exists (there shouldn't be any — the builders are lazy) still get a
// sane value rather than 1.
let _maxAnisotropy = 8;

/** Prime the clamp from the live renderer. Called once, before the world builds. */
export function setMaxAnisotropy(max: number): void {
  if (Number.isFinite(max) && max >= 1) _maxAnisotropy = max;
}

/** Apply anisotropic filtering, clamped to the device max. Returns the texture
 *  so it can be used inline in a builder chain. */
export function setAniso<T extends THREE.Texture>(tex: T, want = 8): T {
  tex.anisotropy = Math.min(want, _maxAnisotropy);
  return tex;
}
