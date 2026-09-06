import { describe, it, expect } from "vitest";
import { KartTrack, KART_DESK, KART_PITS, PIT_GAPS, PIT_WALKWAY, WALKWAY_HALF_W, groundClear, ribbonEdge } from "../karting";
import { APEX_BANNERS, APEX_DOOR, APEX_JUMBOTRON, APEX_PIT_LANE } from "./apexVenue";

// The hall's overhead dressing is hand-placed, and hand-placed things drift out
// of true whenever the track moves. Both of these shipped wrong once: the
// jumbotron was on a mast in the middle of the south bay with 19 track samples
// running through its screen, and the banners hung 1.5u over the top deck —
// less than a kart and driver are tall.

const track = new KartTrack();

/** Highest point of any ribbon directly beneath a footprint. */
function trackTopUnder(cx: number, cz: number, halfW: number, halfD: number): number {
  let top = 0;
  for (const s of track.samples) {
    if (Math.abs(s.x - cx) < halfW + s.hw && Math.abs(s.z - cz) < halfD + s.hw) top = Math.max(top, s.y);
  }
  return top;
}

// A kart plus its driver, measured up from the ribbon surface.
const KART_HEIGHT = 1.9;
// Lighting trusses span the hall; nothing hung may reach them.
const TRUSS_Y = 15.95;

describe("Apex overhead dressing", () => {
  it("hangs banners clear of the decks below and the trusses above", () => {
    const bottom = APEX_BANNERS.y - APEX_BANNERS.h / 2;
    const top = APEX_BANNERS.y + APEX_BANNERS.h / 2;
    expect(top, "banner reaches the lighting trusses").toBeLessThan(TRUSS_Y);
    for (const bx of APEX_BANNERS.xs) {
      for (const bz of APEX_BANNERS.zs) {
        const deck = trackTopUnder(bx, bz, APEX_BANNERS.w / 2, APEX_BANNERS.h / 2);
        expect(bottom - deck, `banner at (${bx}, ${bz}) only clears the deck by ${(bottom - deck).toFixed(1)}u`)
          .toBeGreaterThan(KART_HEIGHT);
      }
    }
  });

  it("keeps the jumbotron off the racing line at every height it occupies", () => {
    const { x, z, y, w, h } = APEX_JUMBOTRON;
    expect(groundClear(track, x, z, w / 2, y + h / 2), "jumbotron intersects the track").toBe(true);
  });
});

describe("Apex pit lane", () => {
  it("lays the lane slab entirely off the ground-level track", () => {
    const { x0, x1, z0, z1 } = APEX_PIT_LANE;
    const bad: string[] = [];
    for (let x = x0; x <= x1; x += 1) {
      for (let z = z0; z <= z1; z += 1) {
        if (!groundClear(track, x, z, 0.2)) bad.push(`(${x}, ${z})`);
      }
    }
    expect(bad.length, `lane overlaps the racing line at ${bad.slice(0, 5).join(" ")}`).toBe(0);
  });

  it("parks every mountable kart on the lane, clear of the track", () => {
    const { x0, x1, z0, z1 } = APEX_PIT_LANE;
    for (const p of KART_PITS) {
      expect(p.x > x0 && p.x < x1 && p.z > z0 && p.z < z1,
        `kart at (${p.x}, ${p.z}) is not on the pit lane slab`).toBe(true);
      expect(groundClear(track, p.x, p.z, 1.2),
        `kart at (${p.x}, ${p.z}) is parked on the racing line`).toBe(true);
    }
  });

  it("gives the lane BOTH an entry and an exit", () => {
    // One opening is a slip road. A pit lane you can only leave by is wrong.
    expect(PIT_GAPS.length).toBe(2);
  });

  // The whole point of siting the pit beside the east straight: the track there
  // is at the SAME height as the lane, so the connections are flat aprons. Two
  // earlier locations put it against banked, elevated ribbon and needed 17u
  // ramps, which read as floating sheets no matter how they were built.
  it("connects at track height, so the aprons are flat", () => {
    const { z0, z1 } = APEX_PIT_LANE;
    for (const gap of PIT_GAPS) {
      for (const i of [gap.from, gap.to]) {
        const e = ribbonEdge(track, i, gap.side);
        expect(Math.abs(e.y - 0.15), `opening at sample ${i} is ${e.y.toFixed(2)} up — that needs a ramp`)
          .toBeLessThan(0.35);
        // ...and it has to be beside the lane, not somewhere else entirely.
        expect(e.z, `opening at sample ${i} is off the end of the lane`).toBeGreaterThan(z0 - 4);
        expect(e.z).toBeLessThan(z1 + 4);
      }
    }
  });

  it("keeps the aprons short enough to read as a join", () => {
    const { x1 } = APEX_PIT_LANE;
    for (const gap of PIT_GAPS) {
      for (const i of [gap.from, gap.to]) {
        const e = ribbonEdge(track, i, gap.side);
        const span = e.x - x1;
        expect(span, `apron at sample ${i} spans ${span.toFixed(1)}u`).toBeGreaterThan(0.5);
        expect(span, `apron at sample ${i} spans ${span.toFixed(1)}u — too far to read as a join`).toBeLessThan(12);
      }
    }
  });

  it("opens the rail wide enough at each gap, with rail left between them", () => {
    PIT_GAPS.forEach((gap, gi) => {
      const a = ribbonEdge(track, gap.from, gap.side);
      const b = ribbonEdge(track, gap.to, gap.side);
      const width = Math.hypot(a.x - b.x, a.z - b.z);
      expect(width, `pit gap ${gi} is only ${width.toFixed(1)}u wide`).toBeGreaterThan(6);
      expect(gap.to).toBeGreaterThan(gap.from); // the strip split assumes this
    });
    for (let i = 1; i < PIT_GAPS.length; i++) {
      expect(PIT_GAPS[i].from, "pit gaps overlap or are out of order")
        .toBeGreaterThan(PIT_GAPS[i - 1].to);
    }
  });

  it("puts the garage bays alongside the lane, clear of the parked karts", () => {
    const { z0, z1 } = APEX_PIT_LANE;
    for (const bz of APEX_PIT_LANE.bays) {
      expect(bz).toBeGreaterThan(z0);
      expect(bz).toBeLessThan(z1);
    }
    // Karts sit east of the bay openings, out in the lane.
    for (const p of KART_PITS) expect(p.x).toBeGreaterThan(APEX_PIT_LANE.x0 + 5);
  });

  it("puts the rental desk within reach of the doorway, off the track", () => {
    // Renting at reception is the alternative to walking the length of the hall
    // to the pit lane, so it has to be right where you come in — and its
    // trigger radius must not overlap the racing line.
    // Clear of the opening you walk through — centred at 102 the 5u desk
    // overhung it — but still close enough to be the obvious first thing you
    // meet on the way in.
    expect(KART_DESK.x - KART_DESK.halfW, "the desk overhangs the doorway")
      .toBeGreaterThan(APEX_DOOR.x1 + 1);
    expect(KART_DESK.x).toBeLessThan(APEX_DOOR.x1 + 20);
    expect(groundClear(track, KART_DESK.x, KART_DESK.z, KART_DESK.range),
      "the rent-a-kart prompt would fire while standing on the track").toBe(true);
  });

  // The walkway was PATHFOUND at 2.6u headroom, not drawn by hand. A hand-drawn
  // diagonal from the pit to the door crosses the racing line three times; this
  // route crosses it zero times by running under the elevated sections. These
  // assertions are what stop a future "tidy up" from straightening it back into
  // the track.
  it("routes from the pit lane to the door without touching the racing line", () => {
    const [sx, sz] = PIT_WALKWAY[0];
    const [ex, ez] = PIT_WALKWAY[PIT_WALKWAY.length - 1];
    const L = APEX_PIT_LANE;
    expect(sx > L.x0 && sx < L.x1 && sz > L.z0 && sz < L.z1, "walkway does not start in the pit lane").toBe(true);
    expect(Math.hypot(ex - (APEX_DOOR.x0 + APEX_DOOR.x1) / 2, ez - -99),
      "walkway does not finish at the door").toBeLessThan(8);

    for (let i = 0; i < PIT_WALKWAY.length - 1; i++) {
      const [ax, az] = PIT_WALKWAY[i], [bx, bz] = PIT_WALKWAY[i + 1];
      const n = Math.max(2, Math.ceil(Math.hypot(bx - ax, bz - az) * 3));
      for (let k = 0; k <= n; k++) {
        const t = k / n;
        const x = ax + (bx - ax) * t, z = az + (bz - az) * t;
        // Nothing at walking height may be within a pedestrian's width.
        const blocked = track.samples.some((s) =>
          s.y < 2.6 && Math.hypot(s.x - x, s.z - z) < s.hw + WALKWAY_HALF_W - 0.45);
        expect(blocked, `walkway runs into the track at (${x.toFixed(1)}, ${z.toFixed(1)})`).toBe(false);
      }
    }
  });

  it("leaves the front doorway clear", () => {
    const inDoor = (x: number) => x > APEX_DOOR.x0 - 3 && x < APEX_DOOR.x1 + 3;
    expect(inDoor(APEX_PIT_LANE.x0) || inDoor(APEX_PIT_LANE.x1), "pit lane blocks the entrance").toBe(false);
    for (const p of KART_PITS) expect(inDoor(p.x), `kart at x=${p.x} is in the doorway`).toBe(false);
  });
});