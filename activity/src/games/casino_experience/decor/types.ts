import * as THREE from "three";

// Types shared across the decor package.
//
// They live here rather than in whichever module happened to declare them first,
// because a type owned by a leaf module drags every consumer into an import
// cycle with it — AlarmHandles sitting in entry.ts (which imports every builder)
// was on its own responsible for most of the cycles in this package.

/** Register a solid AABB the player can't walk through. `top` (world Y of the
 *  collider's top) lets the player jump onto low half-walls; omitted = unjumpable. */
export type AddCollider = (minX: number, maxX: number, minZ: number, maxZ: number, floor?: number, top?: number, bottom?: number) => void;

/** Register a walkable surface at height, for ramps/platforms. */
export type AddPlatform = (minX: number, maxX: number, minZ: number, maxZ: number, yLo: number, yHi: number, axis: "x" | "z" | "flat") => void;

/** Fire-alarm hardware the scene animates: strobe lenses + pull-station spots. */
export interface AlarmHandles {
  lenses: THREE.Mesh[];
  pulls: { x: number; z: number; floor: number; y?: number }[];
}
