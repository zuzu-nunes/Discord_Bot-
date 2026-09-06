import { describe, it, expect } from "vitest";
import { KartTrack, TRACK_HALF_W, ribbonEdge, supportPoint } from "./karting";

// Geometry guard for the Apex track spline.
//
// The spline is hand-authored control points fed through a Catmull-Rom curve,
// which means a plausible-looking edit can silently produce a corner tighter
// than the ribbon is wide — the inside edge then folds through itself. The
// builder hides that by pinching `hw` at high curvature, so the fold never
// renders, but you're left with a hairpin too narrow to actually race. These
// tests assert the geometry is right rather than merely un-ugly, so a future
// relayout can't reintroduce it unnoticed.
//
// Hall (v4): x[84,156] z[-268,-99], 18 high. Interior usable x[85,155] z[-267,-100].

const HALL = { minX: 85, maxX: 155, minZ: -267, maxZ: -100 };

// Keep-outs inside the hall that the ribbon must not run through.
const KEEPOUTS: { name: string; minX: number; maxX: number; minZ: number; maxZ: number }[] = [
  { name: "bathroom block", minX: 84, maxX: 91, minZ: -117, maxZ: -107 },
  { name: "reception/entrance", minX: 94, maxX: 117, minZ: -107, maxZ: -99 },
  { name: "grandstand", minX: 104, maxX: 140, minZ: -267, maxZ: -259 },
];

const track = new KartTrack();
const S = track.samples;
const N = S.length;

function lengthOf(): number {
  let L = 0;
  for (let i = 0; i < N; i++) {
    const a = S[i], b = S[(i + 1) % N];
    L += Math.hypot(b.x - a.x, b.y - a.y, b.z - a.z);
  }
  return L;
}

/** Horizontal radius of curvature at sample i, from the turn rate per unit length. */
function radiusAt(i: number): number {
  const a = S[(i - 1 + N) % N], c = S[(i + 1) % N];
  const ds = Math.hypot(c.x - a.x, c.z - a.z) / 2 || 1e-6;
  let dth = Math.atan2(c.tx, c.tz) - Math.atan2(a.tx, a.tz);
  while (dth > Math.PI) dth -= 2 * Math.PI;
  while (dth < -Math.PI) dth += 2 * Math.PI;
  return ds / Math.max(Math.abs(dth) / 2, 1e-6);
}

describe("Apex track geometry", () => {
  it("is long enough to be worth racing (3-level target ~850u)", () => {
    const L = lengthOf();
    expect(L).toBeGreaterThan(800);
  });

  it("uses all three levels", () => {
    const maxY = Math.max(...S.map((s) => s.y));
    const minY = Math.min(...S.map((s) => s.y));
    expect(minY).toBeLessThan(0.2);   // touches the ground floor
    expect(maxY).toBeGreaterThan(10); // reaches the top deck
  });

  // The constraint that matters most: a hairpin must never be tighter than the
  // ribbon is wide, or the track collapses in on itself at the apex.
  it("has no corner tight enough to fold the ribbon", () => {
    let worst = { i: -1, r: Infinity };
    for (let i = 0; i < N; i++) {
      const r = radiusAt(i);
      if (r < worst.r) worst = { i, r };
    }
    const s = S[worst.i];
    const where = `sample ${worst.i} at (${s.x.toFixed(1)}, ${s.z.toFixed(1)}) r=${worst.r.toFixed(2)}`;
    // Radius must clear the half-width with margin, so the inner edge stays
    // convex and the corner is still driveable at racing speed.
    expect(worst.r, `tightest corner: ${where}`).toBeGreaterThan(TRACK_HALF_W + 1.6);
  });

  it("keeps full ribbon width everywhere (no emergency pinching)", () => {
    let worst = { i: -1, hw: Infinity };
    for (let i = 0; i < N; i++) if (S[i].hw < worst.hw) worst = { i, hw: S[i].hw };
    const s = S[worst.i];
    const where = `sample ${worst.i} at (${s.x.toFixed(1)}, ${s.z.toFixed(1)}) hw=${worst.hw.toFixed(2)}`;
    // The pinch exists as a safety net; if it engages hard, the layout is wrong.
    expect(worst.hw, `narrowest point: ${where}`).toBeGreaterThan(TRACK_HALF_W * 0.86);
  });

  it("stays inside the hall, ribbon edges included", () => {
    for (const s of S) {
      const pad = s.hw + 0.8; // ribbon half-width + rail
      expect(s.x - pad, `x low at z=${s.z.toFixed(1)}`).toBeGreaterThan(HALL.minX);
      expect(s.x + pad, `x high at z=${s.z.toFixed(1)}`).toBeLessThan(HALL.maxX);
      expect(s.z - pad, `z low at x=${s.x.toFixed(1)}`).toBeGreaterThan(HALL.minZ);
      expect(s.z + pad, `z high at x=${s.x.toFixed(1)}`).toBeLessThan(HALL.maxZ);
    }
  });

  it("avoids the bathroom, reception and grandstand footprints", () => {
    for (const k of KEEPOUTS) {
      for (let i = 0; i < N; i++) {
        const s = S[i];
        // Ground-level structures only block ground-level track; the upper
        // decks legitimately fly over them.
        if (s.y > 3.5) continue;
        const pad = s.hw;
        const hit = s.x + pad > k.minX && s.x - pad < k.maxX
          && s.z + pad > k.minZ && s.z - pad < k.maxZ;
        expect(hit, `sample ${i} (${s.x.toFixed(1)}, ${s.z.toFixed(1)}) runs through ${k.name}`).toBe(false);
      }
    }
  });

  it("never climbs steeper than a kart can pull", () => {
    let worst = { i: -1, g: 0 };
    for (let i = 0; i < N; i++) {
      const a = S[i], b = S[(i + 1) % N];
      const run = Math.hypot(b.x - a.x, b.z - a.z) || 1e-6;
      const g = Math.abs(b.y - a.y) / run;
      if (g > worst.g) worst = { i, g };
    }
    const s = S[worst.i];
    expect(worst.g, `steepest at sample ${worst.i} (${s.x.toFixed(1)}, ${s.z.toFixed(1)}) = ${(worst.g * 100).toFixed(0)}%`)
      .toBeLessThan(0.24);
  });

  // Two stretches of track may share a footprint only if one flies over the
  // other with real headroom. Anything else is two ribbons intersecting.
  it("separates crossing passes either laterally or vertically", () => {
    const GAP = 45; // samples; below this we're looking at the same stretch
    const CLEAR_Y = 4.5;
    const STRIDE = 3; // ~1.3u apart — far finer than the ~7u threshold, keeps this O(n^2) check quick
    for (let i = 0; i < N; i += STRIDE) {
      for (let j = i + GAP; j < N; j += STRIDE) {
        if (N - (j - i) < GAP) continue; // wrap-around neighbours
        const a = S[i], b = S[j];
        const dy = Math.abs(a.y - b.y);
        if (dy >= CLEAR_Y) continue; // a legitimate over/under
        const need = a.hw + b.hw + 0.6;
        const d = Math.hypot(a.x - b.x, a.z - b.z);
        expect(d, `samples ${i} (${a.x.toFixed(1)},${a.z.toFixed(1)},y${a.y.toFixed(1)}) and ${j} (${b.x.toFixed(1)},${b.z.toFixed(1)},y${b.y.toFixed(1)}) overlap with only ${dy.toFixed(1)}u of height between them`)
          .toBeGreaterThan(need);
      }
    }
  });

  // Banking has two easy-to-invert conventions stacked on each other: (sx,sz)
  // is LEFT of travel, and a positive roll about the forward axis lifts the
  // left side. Get either backwards and every corner banks the wrong way —
  // karts leaning out of turns like a bad cartoon. Assert the geometry instead.
  it("banks so the OUTSIDE edge of a corner is the high one", () => {
    let checked = 0;
    for (let i = 0; i < N; i++) {
      const s = S[i];
      if (Math.abs(s.bank) < 0.06) continue; // effectively flat; nothing to prove
      // Which side is the outside? The turn centre lies opposite it. Measure the
      // turn direction over a WIDE window, matching the window the bank itself
      // is smoothed over. Two places where a narrow measure gives the wrong
      // answer: straights beside a banked corner, whose residual tilt is the
      // transition easing in (wanted) but whose local turn direction is noise;
      // and S-bend inflections, where local curvature has already flipped while
      // the smoothed bank is still rolling through flat — as it must, since a
      // surface cannot change its banking instantaneously.
      const a = S[(i - 30 + N) % N], c = S[(i + 30) % N];
      let dth = Math.atan2(c.tx, c.tz) - Math.atan2(a.tx, a.tz);
      while (dth > Math.PI) dth -= 2 * Math.PI;
      while (dth < -Math.PI) dth += 2 * Math.PI;
      // Over this 60-sample (~26u) window, dth = 26/radius. A 0.45 gate means
      // radius < ~58u — an actual corner. Below that the sample is on a near
      // straight whose small residual roll is the previous corner unwinding.
      if (Math.abs(dth) < 0.45) continue;
      // Traversing a circle, the outside edge sits on +s when dth < 0.
      const outsideOffset = dth < 0 ? s.hw : -s.hw;
      const yOutside = track.surfaceY(s, outsideOffset);
      const yInside = track.surfaceY(s, -outsideOffset);
      expect(yOutside, `sample ${i} banks the wrong way`).toBeGreaterThan(yInside);
      checked++;
    }
    expect(checked, "no banked corners found — banking is not being applied").toBeGreaterThan(80);
  });

  it("keeps banking gentle and smooth", () => {
    let maxBank = 0, maxStep = 0;
    for (let i = 0; i < N; i++) {
      const s = S[i], t = S[(i + 1) % N];
      maxBank = Math.max(maxBank, Math.abs(s.bank));
      // The thing that actually shows is the height step at the ribbon EDGE
      // between adjacent samples — that is what reads as a crease. Measuring it
      // in metres beats a raw radian delta, whose acceptable value depends on
      // sample spacing and ribbon width.
      maxStep = Math.max(maxStep, Math.abs(track.surfaceY(t, t.hw) - track.surfaceY(s, s.hw)
        - (t.y - s.y)));
    }
    expect(maxBank).toBeLessThan(0.26); // ~15deg; beyond this karts look wall-pasted
    expect(maxStep).toBeLessThan(0.03); // <3cm edge step between samples ~0.44u apart
  });

  // Banking pivots the cross-section about the centreline, so the inside edge
  // drops below it. On the ground sections there is only 0.14u of clearance
  // over the venue slab, and a banked corner ate straight through the floor.
  it("never dips a ribbon edge below the venue slab", () => {
    let worst = { i: -1, y: Infinity };
    for (let i = 0; i < N; i++) {
      const s = S[i];
      const lo = Math.min(track.surfaceY(s, s.hw), track.surfaceY(s, -s.hw));
      if (lo < worst.y) worst = { i, y: lo };
    }
    const s = S[worst.i];
    expect(worst.y, `lowest ribbon edge at sample ${worst.i} (${s.x.toFixed(1)}, ${s.z.toFixed(1)}) bank=${s.bank.toFixed(2)}`)
      .toBeGreaterThanOrEqual(-0.001);
  });

  // Support columns are grown to supportPoint(); the pit aprons are built from
  // ribbonEdge(). Both answer "where is the ribbon's surface at this offset",
  // and if they ever disagree one of the two systems is meeting thin air.
  it("agrees with ribbonEdge about where the ribbon surface is", () => {
    for (let i = 0; i < N; i += 37) {
      for (const sgn of [-1, 1]) {
        const a = supportPoint(S[i], sgn * S[i].hw);
        const b = ribbonEdge(track, i, sgn);
        expect(Math.hypot(a.x - b.x, a.y - b.y, a.z - b.z),
          `supportPoint and ribbonEdge disagree at sample ${i}`).toBeLessThan(1e-9);
      }
    }
  });

  // Posts used to be grown to the CENTRELINE height, which on a banked corner
  // is up to hw*sin(bank) from the surface they are supposed to hold up — 0.64u
  // at the worst corner here. One row speared through the deck, the other
  // stopped short of it.
  it("accounts for banking when landing a support on the deck", () => {
    let maxOffset = 0;
    for (const s of S) {
      if (s.y < 1.2) continue;
      for (const dir of [-1, 1]) {
        const off = dir * (s.hw - 1);
        maxOffset = Math.max(maxOffset, Math.abs(supportPoint(s, off).y - (s.y + 0.14)));
      }
    }
    expect(maxOffset, "support height ignores banking entirely").toBeGreaterThan(0.3);
  });

  it("is a closed loop with even sampling", () => {
    let maxStep = 0;
    for (let i = 0; i < N; i++) {
      const a = S[i], b = S[(i + 1) % N];
      maxStep = Math.max(maxStep, Math.hypot(b.x - a.x, b.y - a.y, b.z - a.z));
    }
    expect(maxStep).toBeLessThan(2.0); // no gap the collision walk could skip
  });
});
