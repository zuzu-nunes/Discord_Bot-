// Module-level THREE resources ("shared" resources) and the tag that protects them.
//
// The casino builds its props out of a small set of materials/geometries created
// ONCE at module load and reused by every prop that wants them. They're owned by
// the module for the lifetime of the app, not by any one scene.
//
// scene.ts's disposeGroup() walks the scene on exit and frees every geometry,
// material and texture it finds — EXCEPT those tagged `userData.shared`. An
// untagged module-level resource therefore gets torn down while the module still
// points at it. Nothing crashes (three re-uploads from the texture's source and
// re-links the program on next use), but the next visit silently pays a fresh
// GPU upload + shader link for the whole building and decor set — which is
// exactly the cost prewarmFloors() exists to eliminate, so the second visit ends
// up slower than the first. It also drops the streamed PBR maps that
// applyPbrRelief() attaches onto these same consts.
//
// So: anything created at module scope must be tagged. `sharedResources.test.ts`
// enforces it by parsing the sources, because the rule is invisible at the point
// of declaration and had already drifted (every plain const in building.ts and
// most of decor.ts was untagged).

import type * as THREE from "three";

type Shareable = THREE.Material | THREE.BufferGeometry | THREE.Texture;

/** Tag module-level resources as owned-by-the-module, so disposeGroup() leaves
 *  them alone. Variadic + returns nothing: call it once per declaration cluster,
 *  right below the cluster, so the tag stays next to what it protects.
 *
 *  Tagging a MATERIAL also protects its maps — disposeMaterial() bails out
 *  before touching them — so a texture only needs tagging in its own right if
 *  it's cached separately from the material that uses it. */
export function markShared(...resources: (Shareable | null | undefined)[]): void {
  for (const r of resources) {
    if (r) r.userData.shared = true;
  }
}
