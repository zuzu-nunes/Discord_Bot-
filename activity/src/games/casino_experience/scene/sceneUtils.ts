// Small shared helpers: angle/rounding math, seat placement, and the scene-graph
// disposal walk.
//
// disposeGroup is the counterpart to sharedResources.markShared(): it frees
// everything it finds EXCEPT resources tagged userData.shared, which are owned
// by their module for the life of the app rather than by any one scene.

import * as THREE from "three";
import { stationById, type Station } from "../stations";

/** A frame-stable clock, drop-in for the THREE.Clock API we actually use.
 *
 *  THREE.Clock.getElapsedTime() is not a read: it calls getDelta() internally,
 *  which advances oldTime. With ~70 getElapsedTime() calls spread through a
 *  frame, the next getDelta() measured only the sliver since the LAST of them
 *  rather than the whole frame — so dt undercounted real elapsed time and
 *  wobbled with however much work happened to run after the final read.
 *  Everything dt drives inherited that wobble; the elevator cab, which moves at
 *  a constant dt-scaled rate against a fixed target, is where it showed up as
 *  visible stutter.
 *
 *  Here time advances exactly once per frame, in tick(). Every read within a
 *  frame therefore sees the same instant — which is what simulation code
 *  already assumed. */
export class FrameClock {
  elapsedTime = 0;
  private delta = 0;
  private oldTime = performance.now();

  /** Advance to now and return the frame delta. Call once, at the top of frame(). */
  tick(): number {
    const t = performance.now();
    this.delta = (t - this.oldTime) / 1000;
    this.oldTime = t;
    this.elapsedTime += this.delta;
    return this.delta;
  }

  getElapsedTime(): number { return this.elapsedTime; }
  getDelta(): number { return this.delta; }
}

export function round2(n: number): number { return Math.round(n * 100) / 100; }

export function lerpAngle(a: number, b: number, t: number): number {
  let d = (b - a) % (Math.PI * 2);
  if (d > Math.PI) d -= Math.PI * 2;
  if (d < -Math.PI) d += Math.PI * 2;
  return a + d * t;
}

/** Stable seat transform so a given player always sits in the same spot at a table. */
export function seatTransform(s: Station, pid: string): { x: number; z: number; ry: number } {
  const seats = s.seats ?? 4;
  let h = 0;
  for (let i = 0; i < pid.length; i++) h = (h * 31 + pid.charCodeAt(i)) | 0;
  const idx = Math.abs(h) % seats;
  const ang = (idx / seats) * Math.PI * 2;
  const r = s.kind === "slot" ? 1.9 : 3.0;
  const x = s.x + Math.cos(ang) * r;
  const z = s.z + Math.sin(ang) * r;
  return { x, z, ry: Math.atan2(s.x - x, s.z - z) }; // face the table
}

export function near(target: THREE.Vector3, stationId: string): boolean {
  const s = stationById(stationId);
  if (!s) return false;
  return Math.hypot(target.x - s.x, target.z - s.z) < 3.6;
}

// Dispose a material plus any textures it owns (map/normalMap/etc.). Without this
// the CanvasTextures baked into sign/slot/card/tower materials would leak GPU
// memory every time their mesh is torn down. Shared materials are left alone.
export function disposeMaterial(mat: THREE.Material) {
  if (mat.userData?.shared) return;
  const m = mat as unknown as Record<string, unknown>;
  for (const key of ["map", "normalMap", "roughnessMap", "metalnessMap", "emissiveMap", "aoMap", "alphaMap", "bumpMap"]) {
    const tex = m[key] as THREE.Texture | undefined;
    if (tex && typeof tex.dispose === "function" && !tex.userData?.shared) tex.dispose();
  }
  mat.dispose();
}

export function disposeGroup(group: THREE.Object3D) {
  group.traverse((o) => {
    const m = o as THREE.Mesh;
    // Skip geometry tagged shared (avatars.ts bake sources / hat geos, decor caches) —
    // disposing it would break every other user still on the floor; it's owned for the
    // app's life. An avatar's MERGED vertex-colour geometries are per-avatar (untagged)
    // and MUST be freed here, while its body material (AVATAR_BODY_MAT) is shared.
    if (m.geometry && !m.geometry.userData?.shared) m.geometry.dispose();
    const mat = (m as THREE.Mesh).material;
    // Skip materials shared across props (decor's cached emissive neon) — freeing
    // one would break every other mesh still using it; they live for the app.
    if (Array.isArray(mat)) mat.forEach((x) => disposeMaterial(x));
    else if (mat) disposeMaterial(mat as THREE.Material);
    const sp = o as THREE.Sprite;
    if (sp.isSprite && sp.material.map) sp.material.map.dispose();
  });
}
