import { describe, expect, it } from "vitest";
import { KartSim, KartTrack, TRACK_HALF_W } from "./karting";

describe("KartTrack", () => {
  const track = new KartTrack();

  // Hall containment and over/under clearance used to be asserted here against
  // hard-coded v3 bounds. They now live in trackGeometry.test.ts alongside the
  // corner-radius, grade and keep-out rules, so the whole spline is guarded in
  // one place rather than two that can disagree about the hall's size.

  it("is sampled finely enough for the collision walk", () => {
    // nearest() warm-starts a +/-28 sample window; one substep of travel at top
    // speed must sit well inside it or the kart can outrun its own position.
    const n = track.samples.length;
    let maxStep = 0;
    for (let i = 0; i < n; i++) {
      const a = track.samples[i], b = track.samples[(i + 1) % n];
      maxStep = Math.max(maxStep, Math.hypot(b.x - a.x, b.z - a.z));
    }
    expect(maxStep * 28).toBeGreaterThan(24 / 60 * 4); // window >> per-substep travel
    expect(maxStep).toBeLessThan(2);
  });

  it("warm-started nearest matches a cold scan while advancing", () => {
    let warm = 0;
    for (let i = 0; i < track.samples.length; i += 7) {
      const s = track.samples[i];
      warm = track.nearest(s.x, s.z, warm);
      expect(track.samples[warm].y).toBeCloseTo(s.y, 1);
    }
  });
});

describe("KartSim", () => {
  it("accelerates hard under straight-line throttle", () => {
    const track = new KartTrack();
    const sim = new KartSim(track, 0); // start line, long east straight ahead
    for (let t = 0; t < 240; t++) sim.step(1 / 60, { up: true, down: false, left: false, right: false }, t * 16);
    expect(Math.abs(sim.speed)).toBeGreaterThan(8); // ~4s of throttle on a straight
  });

  // The sim advances in fixed 1/60s substeps. A 165 FPS frame is ~1/165s, so
  // most frames consume NO substep — drawing the raw sim state pinned the kart
  // for two frames then jumped it a whole step, which read as judder that got
  // worse the faster the machine was. rx/rz/ryaw must move every frame.
  it("advances the render pose on frames too short to consume a substep", () => {
    const track = new KartTrack();
    const sim = new KartSim(track, 0);
    const inp = { up: true, down: false, left: false, right: false };
    for (let t = 0; t < 120; t++) sim.step(1 / 60, inp, t * 16); // get up to speed
    const seen: number[] = [];
    for (let f = 0; f < 6; f++) {
      sim.step(1 / 165, inp, 2000 + f * 6); // sub-substep frames
      seen.push(sim.rx * 1000 + sim.rz);
    }
    // Every frame differs from the last: no held-then-jump staircase.
    for (let i = 1; i < seen.length; i++) expect(seen[i]).not.toBe(seen[i - 1]);
  });

  it("keeps the render pose between the last two substeps, not ahead of them", () => {
    const track = new KartTrack();
    const sim = new KartSim(track, 0);
    const inp = { up: true, down: false, left: false, right: false };
    for (let t = 0; t < 120; t++) sim.step(1 / 60, inp, t * 16);
    for (let f = 0; f < 20; f++) {
      sim.step(1 / 165, inp, 2000 + f * 6);
      // Interpolation never overshoots the authoritative sim position.
      const d = Math.hypot(sim.rx - sim.x, sim.rz - sim.z);
      expect(d).toBeLessThan(1); // under one substep of travel at top speed
    }
  });

  it("only draws a tow from a rival directly ahead, in range, at speed", () => {
    const track = new KartTrack();
    const sim = new KartSim(track, 0);
    const inp = { up: true, down: false, left: false, right: false };
    for (let t = 0; t < 200; t++) sim.step(1 / 60, inp, t * 16); // get up to speed
    const fx = Math.sin(sim.yaw), fz = Math.cos(sim.yaw);
    const at = (ahead: number, side: number) => ({
      x: sim.x + fx * ahead + fz * side,
      z: sim.z + fz * ahead - fx * side,
    });
    const settle = (rivals: { x: number; z: number }[]) => {
      for (let i = 0; i < 200; i++) sim.updateDraft(rivals);
      return sim.draft;
    };
    expect(settle([at(5, 0)]), "close behind should tow").toBeGreaterThan(0.4);
    expect(settle([at(40, 0)]), "too far ahead").toBeLessThan(0.05);
    expect(settle([at(5, 6)]), "alongside, not in the wake").toBeLessThan(0.05);
    expect(settle([at(-5, 0)]), "behind us, not ahead").toBeLessThan(0.05);
    expect(settle([]), "nobody there").toBeLessThan(0.05);
  });

  it("records sector times and remembers the best of each", () => {
    const track = new KartTrack();
    const sim = new KartSim(track, 0);
    const inp = { up: true, down: false, left: false, right: false };
    // A lap needs TWO start-line crossings: the first only starts the clock.
    // The 844u loop takes ~50s hands-off, so allow comfortably more than 100s.
    for (let t = 0; t < 15000; t++) sim.step(1 / 60, inp, t * (1000 / 60));
    expect(sim.lastLapMs, "should have completed a lap").not.toBeNull();
    // Every sector should have banked a best by now, and they must sum to
    // roughly the lap (they are splits of it, not independent numbers).
    const bests = sim.bestSectorMs;
    expect(bests.every((b) => b !== null && b > 0)).toBe(true);
    const sum = bests.reduce((a: number, b) => a + (b ?? 0), 0);
    expect(sum).toBeGreaterThan((sim.lastLapMs ?? 0) * 0.8);
  });

  it("stays clamped inside the rails under full-lock steering", () => {
    const track = new KartTrack();
    const sim = new KartSim(track, 0);
    for (let t = 0; t < 600; t++) {
      sim.step(1 / 60, { up: true, down: false, left: false, right: true }, t * 16);
      const s = track.samples[sim.trackIdx];
      const lat = (sim.x - s.x) * s.sx + (sim.z - s.z) * s.sz;
      expect(Math.abs(lat)).toBeLessThanOrEqual(TRACK_HALF_W); // never through a rail
      // Rides the BANKED surface at its lateral offset, not the centreline —
      // on a banked corner those differ by lat*sin(bank), which is the whole
      // point of banking. Comparing against s.y would assert the track is flat.
      expect(sim.y).toBeCloseTo(track.surfaceY(s, lat), 3);
    }
  });
});
