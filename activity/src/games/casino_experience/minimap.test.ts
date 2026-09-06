import { describe, expect, it } from "vitest";
import { extentFor, mapHeading } from "./Minimap";
import { ROOMS, WORLD } from "./layout";

describe("minimap extents", () => {
  it("floor 0 shows the whole world (casino + strip)", () => {
    const e = extentFor(0);
    expect(e).toEqual({ minX: WORLD.minX, maxX: WORLD.maxX, minZ: WORLD.minZ, maxZ: WORLD.maxZ });
  });

  it("upper-floor extent contains every room on that floor", () => {
    for (const floor of [1, 2, 3]) {
      const e = extentFor(floor);
      for (const r of ROOMS.filter((r) => r.floor === floor)) {
        expect(r.minX).toBeGreaterThanOrEqual(e.minX);
        expect(r.maxX).toBeLessThanOrEqual(e.maxX);
        expect(r.minZ).toBeGreaterThanOrEqual(e.minZ);
        expect(r.maxZ).toBeLessThanOrEqual(e.maxZ);
      }
    }
  });
});

describe("mapHeading", () => {
  // Avatars face +z at yaw 0 (avatars.ts). North (+z) is map-up; the
  // projection mirrors x (right-handed world, top-down), so world +x is
  // map-LEFT. Canvas rotation 0 points along canvas +x.
  it("yaw 0 (facing +z / north) points up the canvas", () => {
    expect(mapHeading(0)).toBeCloseTo(-Math.PI / 2);
  });
  it("yaw π (facing −z / south) points down the canvas", () => {
    expect(mapHeading(Math.PI)).toBeCloseTo(Math.PI / 2);
  });
  it("yaw π/2 (facing world +x) points map-left", () => {
    expect(Math.abs(mapHeading(Math.PI / 2))).toBeCloseTo(Math.PI);
  });
});
