import { describe, it, expect } from "vitest";
import { WALLS, hangsOverDoorway, wallEndMeetsAnother } from "./layout";
import { ART_SPOTS, ART_HALF_W } from "./decor/art";

// Floor-plan queries used by the geometry builders. Both of these exist because
// the plan is hundreds of lines of hand-typed coordinates: a painting hung at a
// z that happens to be a doorway, or a partition that stops in mid-air, only
// shows up in a screenshot otherwise.

describe("wall art placement", () => {
  it("hangs every canvas on solid wall, never across a doorway", () => {
    for (const [x, y, z, ry] of ART_SPOTS) {
      expect(hangsOverDoorway(x, y, z, ry, ART_HALF_W),
        `art at (${x}, ${y}, ${z}) hangs over a doorway`).toBe(false);
    }
  });

  it("catches the two spots that used to float in an opening", () => {
    // x=10 on the z=36 wall sat inside the ENTERTAINMENT portal (gap x[9,13]).
    expect(hangsOverDoorway(10, 3.8, 35.6, Math.PI, ART_HALF_W)).toBe(true);
    // z=-16 on the x=-28 wall sat in the DINER doorway (gap z[-16,-13]).
    expect(hangsOverDoorway(-27.62, 3.8, -16, Math.PI / 2, ART_HALF_W)).toBe(true);
  });
});

describe("wall end classification (proud-trim returns)", () => {
  const wall = (x1: number, z1: number, x2: number, z2: number, floor = 0) =>
    WALLS.find((w) => w.x1 === x1 && w.z1 === z1 && w.x2 === x2 && w.z2 === z2 && (w.floor ?? 0) === floor)!;

  it("treats the open-ended floor-0 partitions as exposed", () => {
    // Hall <-> bar half-wall: dies into the x=-28 wall, then just stops at x=-8.
    const barPartition = wall(-28, 22, -8, 22);
    expect(wallEndMeetsAnother(barPartition, -28, true)).toBe(true);
    expect(wallEndMeetsAnother(barPartition, -8, true)).toBe(false);
    // East divider: runs from the south perimeter and stops at z=16 by the atrium.
    const eastPartition = wall(28, -36, 28, 16);
    expect(wallEndMeetsAnother(eastPartition, -36, false)).toBe(true);
    expect(wallEndMeetsAnother(eastPartition, 16, false)).toBe(false);
  });

  it("keeps real corners and T-junctions as junctions", () => {
    const north = wall(-44, 56, 44, 56);                 // wing perimeter corners
    expect(wallEndMeetsAnother(north, -44, true)).toBe(true);
    expect(wallEndMeetsAnother(north, 44, true)).toBe(true);
    const divider = wall(-44, 36, 44, 36);               // wing divider, both ends
    expect(wallEndMeetsAnother(divider, -44, true)).toBe(true);
    expect(wallEndMeetsAnother(divider, 44, true)).toBe(true);
    const restrooms = wall(-44, 25, -28, 25);            // T into the x=-28 wall
    expect(wallEndMeetsAnother(restrooms, -28, true)).toBe(true);
  });
});
