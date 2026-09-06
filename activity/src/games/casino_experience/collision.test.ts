import { describe, it, expect } from "vitest";
import * as THREE from "three";
import { pushOutAABB } from "./scene";

// Player radius baked into the resolver (scene.ts PLAYER_RADIUS).
const R = 0.5;
// A unit-ish box from (0,0) to (2,2) in the X/Z plane.
const B = { minX: 0, maxX: 2, minZ: 0, maxZ: 2 } as const;

function resolve(x: number, z: number): { x: number; z: number } {
  const p = new THREE.Vector3(x, 0, z);
  pushOutAABB(p, B.minX, B.maxX, B.minZ, B.maxZ);
  return { x: p.x, z: p.z };
}

describe("pushOutAABB (circle-vs-AABB closest-point resolution)", () => {
  it("leaves the point untouched when the circle clears the box", () => {
    // Closest point is (2,1); distance 1.0 > radius 0.5 → no overlap.
    const r = resolve(3, 1);
    expect(r.x).toBeCloseTo(3, 6);
    expect(r.z).toBeCloseTo(1, 6);
  });

  it("pushes straight out of a face, preserving the tangential axis (slide)", () => {
    // 0.2 into the +x face at z=1 → ejected to exactly radius off the face,
    // and z must not move (so diagonal motion slides along the wall).
    const r = resolve(2.3, 1.0);
    expect(r.x).toBeCloseTo(2 + R, 6); // 2.5
    expect(r.z).toBeCloseTo(1.0, 6);   // unchanged → tangential slide
  });

  it("pushes diagonally out of a corner (rounded, not edge-snapped)", () => {
    // Near the (2,2) corner: ejected along the corner diagonal to radius away.
    const r = resolve(2.2, 2.2);
    const dist = Math.hypot(r.x - 2, r.z - 2);
    expect(dist).toBeCloseTo(R, 6);
    expect(r.x).toBeGreaterThan(2.2); // moved out on +x
    expect(r.z).toBeGreaterThan(2.2); // and +z → genuinely diagonal
  });

  it("ejects out of the nearest face when the centre is deep inside the box", () => {
    // Centre at (0.4,1) → nearest face is minX → land just outside it.
    const r = resolve(0.4, 1.0);
    expect(r.x).toBeCloseTo(B.minX - R, 6); // -0.5
    expect(r.z).toBeCloseTo(1.0, 6);
  });
});
