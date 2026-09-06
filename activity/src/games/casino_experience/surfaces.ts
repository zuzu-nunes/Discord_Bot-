// Phase 2 verticality: region-based height sampling. The horizontal movement &
// collision in scene.ts are unchanged; height (y) is computed as a pure function
// of (x, z, currentFloor, elevatorState) AFTER resolvePoint each frame. No
// physics engine, no per-mesh raycast — just rectangle tests against the stair
// ramps + elevator footprints declared in layout.ts.
import { STAIRS, ELEVATORS, FLOOR_RISE, type StairSpec, type ElevatorSpec } from "./layout";

export interface StairSample {
  y: number;       // walkable height at (x,z) on the ramp
  t: number;       // 0 at the bottom, 1 at the top
  stair: StairSpec;
  lowFloor: number;
  highFloor: number;
}

/** If (x,z) is on a stair ramp, return its interpolated height + progress.
 *  Stacked flights share a footprint, so we keep only flights reachable from the
 *  player's current floor and, among those, the one whose surface is nearest the
 *  player's feet — that picks the right flight at a shared landing without flicker. */
export function stairAt(x: number, z: number, feetY: number, currentFloor: number): StairSample | null {
  let best: StairSample | null = null;
  let bestDy = Infinity;
  for (const s of STAIRS) {
    if (x < s.minX || x > s.maxX || z < s.minZ || z > s.maxZ) continue;
    const lowFloor = Math.round(s.yLow / FLOOR_RISE);
    const highFloor = Math.round(s.yHigh / FLOOR_RISE);
    if (currentFloor !== lowFloor && currentFloor !== highFloor) continue;
    const pos = s.axis === "z" ? z : x;
    let t = (pos - s.lowAt) / (s.highAt - s.lowAt);
    t = Math.max(0, Math.min(1, t));
    const y = s.yLow + (s.yHigh - s.yLow) * t;
    const dy = Math.abs(y - feetY);
    if (dy < bestDy) { bestDy = dy; best = { y, t, stair: s, lowFloor, highFloor }; }
  }
  return best;
}

/** The elevator whose footprint contains (x,z), if any. */
export function elevatorAt(x: number, z: number): ElevatorSpec | null {
  for (const e of ELEVATORS) {
    if (x >= e.minX && x <= e.maxX && z >= e.minZ && z <= e.maxZ) return e;
  }
  return null;
}
