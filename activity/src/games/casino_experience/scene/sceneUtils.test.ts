import { describe, it, expect } from "vitest";
import { FrameClock } from "./sceneUtils";

// Why this exists: the scene reads clock.getElapsedTime() ~70 times a frame and
// derives dt from the clock once. THREE.Clock.getElapsedTime() is not a read —
// it calls getDelta() internally and advances oldTime — so the frame delta ended
// up measuring only the time since the LAST of those 70 reads. dt undercounted
// the frame and wobbled with whatever ran after the final read, and everything
// dt drives (elevator cabs, doors, NPC gait) stuttered.
describe("FrameClock", () => {
  it("does not advance time when elapsed is read", () => {
    const c = new FrameClock();
    c.tick();
    const first = c.getElapsedTime();
    for (let i = 0; i < 50; i++) c.getElapsedTime();
    expect(c.getElapsedTime()).toBe(first); // reads are pure
  });

  it("keeps the delta stable across reads within one frame", () => {
    const c = new FrameClock();
    c.tick();
    const d = c.tick();
    c.getElapsedTime();
    c.getElapsedTime();
    expect(c.getDelta()).toBe(d); // reading elapsed did not eat the delta
  });

  it("advances only in tick, and accumulates elapsed by the delta", () => {
    const c = new FrameClock();
    c.tick();
    const before = c.getElapsedTime();
    const d = c.tick();
    expect(c.getElapsedTime()).toBeCloseTo(before + d, 10);
  });
});
