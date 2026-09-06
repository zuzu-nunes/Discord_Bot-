import { describe, it, expect, afterEach } from "vitest";
import * as THREE from "three";
import { applyStylePalette, setWorldStyle } from "../worldStyle";
import {
  makeByobu, makeChochin, makeKakejiku, makeKawaraEaves, makeNoren, makeSakuraTree,
  makeStoneLantern, makeTorii, makeZabuton,
  BLOSSOM_MATS, SAKURA_BARK,
} from "./anime";
import { blocksDoor, blocksSignal, makeStreetPalm } from "./street";
import { makePlant, makeStool } from "./props";

// Anime mode is a RE-SKIN: the world it produces has to occupy the same space as
// the vegas one, because every collider, station and kart waypoint was authored
// against that space and none of them move. These tests pin the two properties
// that keep that true — footprint parity, and the swap actually happening at
// every anchor — plus the geometry facts that are easy to get backwards and
// impossible to notice from a code review (an eave that slopes the wrong way is
// a ski jump; a torii whose beams don't overhang is a doorframe).

afterEach(() => {
  setWorldStyle("vegas");
  applyStylePalette("vegas");
});

/** World-space AABB of everything under `o`. */
function bounds(o: THREE.Object3D): THREE.Box3 {
  o.updateMatrixWorld(true);
  return new THREE.Box3().setFromObject(o);
}

describe("makeSakuraTree", () => {
  it("stands at the anchor it was given", () => {
    const t = makeSakuraTree(12, -34, 7);
    expect(t.position.x).toBe(12);
    expect(t.position.z).toBe(-34);
  });

  it("keeps the street palm's footprint, so the caller's trunk collider still fits", () => {
    // The callers add a fixed ±0.42 collider around the anchor and assume the
    // trunk is the only thing at ground level. A canopy is allowed to spread —
    // that's what a cherry does — but the TRUNK must stay inside the collider.
    const t = makeSakuraTree(0, 0, 3);
    t.updateMatrixWorld(true);
    const box = new THREE.Box3();
    const atFoot = new THREE.Box3();
    let sawTrunk = false;
    t.traverse((o) => {
      const m = o as THREE.Mesh;
      if (!m.isMesh || m.material !== SAKURA_BARK) return;
      box.setFromObject(m);
      if (box.min.y < 0.5) { atFoot.union(box); sawTrunk = true; }
    });
    expect(sawTrunk).toBe(true);
    // The flared root collar is the widest thing down there, at radius 0.62.
    expect(Math.max(-atFoot.min.x, atFoot.max.x)).toBeLessThan(0.7);
    expect(Math.max(-atFoot.min.z, atFoot.max.z)).toBeLessThan(0.7);
  });

  it("is shorter than the palm it replaces, so it never fouls the lamp arms above", () => {
    setWorldStyle("vegas");
    const palm = bounds(makeStreetPalm(0, 0, 3));
    setWorldStyle("anime");
    const tree = bounds(makeStreetPalm(0, 0, 3));
    expect(tree.max.y).toBeLessThan(palm.max.y);
    // Street lamp heads hang at y≈9.9; leave real clearance under them.
    expect(tree.max.y).toBeLessThan(8);
  });

  it("is deterministic — the same seed builds the same tree", () => {
    const a = bounds(makeSakuraTree(0, 0, 9));
    const b = bounds(makeSakuraTree(0, 0, 9));
    expect(a.min.toArray()).toEqual(b.min.toArray());
    expect(a.max.toArray()).toEqual(b.max.toArray());
  });

  it("varies with the seed, so a row doesn't read as clones", () => {
    const a = bounds(makeSakuraTree(0, 0, 3));
    const b = bounds(makeSakuraTree(0, 0, 4));
    expect(a.max.toArray()).not.toEqual(b.max.toArray());
  });

  it("uses only the shared blossom materials, so a whole row merges", () => {
    const seen = new Set<THREE.Material>();
    makeSakuraTree(0, 0, 5).traverse((o) => {
      const m = o as THREE.Mesh;
      if (m.isMesh) seen.add(m.material as THREE.Material);
    });
    for (const m of seen) {
      expect([SAKURA_BARK, ...BLOSSOM_MATS]).toContain(m);
    }
  });
});

describe("the style swap reaches every anchor", () => {
  it("makeStreetPalm returns a cherry in anime mode and a palm otherwise", () => {
    setWorldStyle("vegas");
    const palm = makeStreetPalm(0, 0, 3);
    let sawBlossom = false;
    palm.traverse((o) => {
      const m = o as THREE.Mesh;
      if (m.isMesh && BLOSSOM_MATS.includes(m.material as THREE.MeshStandardMaterial)) sawBlossom = true;
    });
    expect(sawBlossom).toBe(false);

    setWorldStyle("anime");
    const tree = makeStreetPalm(0, 0, 3);
    tree.traverse((o) => {
      const m = o as THREE.Mesh;
      if (m.isMesh && BLOSSOM_MATS.includes(m.material as THREE.MeshStandardMaterial)) sawBlossom = true;
    });
    expect(sawBlossom).toBe(true);
  });

  it("potted palms become potted cherries", () => {
    setWorldStyle("anime");
    const pot = makePlant(0, 0, "palm");
    let sawBlossom = false;
    pot.traverse((o) => {
      const m = o as THREE.Mesh;
      if (m.isMesh && BLOSSOM_MATS.includes(m.material as THREE.MeshStandardMaterial)) sawBlossom = true;
    });
    expect(sawBlossom).toBe(true);
  });

  it("leaves the other plant kinds alone — only palms convert", () => {
    setWorldStyle("anime");
    for (const kind of ["bush", "fern", "snake", "topiary", "flower"] as const) {
      let sawBlossom = false;
      makePlant(0, 0, kind).traverse((o) => {
        const m = o as THREE.Mesh;
        if (m.isMesh && BLOSSOM_MATS.includes(m.material as THREE.MeshStandardMaterial)) sawBlossom = true;
      });
      expect(sawBlossom, `${kind} should not blossom`).toBe(false);
    }
  });
});

describe("kerbside greenery placement", () => {
  // The greenery row is laid out on a fixed 13-unit pitch from x=-86 (world
  // x = 10 + x), and both keep-out rules exist because something was actually
  // standing in front of something else. These pin the concrete positions rather
  // than the predicate, because the pitch is what decides whether a keep-out
  // catches anything at all — widen the row spacing and a silently-passing
  // `some()` check stops protecting the door it was written for.
  const ROW: number[] = [];
  for (let x = -86; x <= 96; x += 13) ROW.push(10 + x);

  it("keeps every street-facing doorway clear", () => {
    // Each entry is [door centre, which sidewalk] — the five venue doors on the
    // boulevard. Nothing in the row may land within a canopy's reach of one.
    const doors: [number, "n" | "s"][] = [[-61, "n"], [-27, "s"], [27, "s"], [65, "s"], [97, "s"]];
    for (const [dx, row] of doors) {
      const planted = ROW.filter((wx) => Math.abs(wx) >= 10.5 && !blocksDoor(wx, row));
      const nearest = Math.min(...planted.map((wx) => Math.abs(wx - dx)));
      expect(nearest, `greenery too close to the door at x=${dx}`).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("actually removes something at each door — a keep-out that catches nothing is a no-op", () => {
    for (const [dx, row] of [[-61, "n"], [-27, "s"], [27, "s"], [65, "s"], [97, "s"]] as const) {
      const caught = ROW.filter((wx) => Math.abs(wx) >= 10.5 && blocksDoor(wx, row));
      expect(caught.length, `the keep-out at x=${dx} matches no row position`).toBeGreaterThan(0);
    }
  });

  it("keeps tree canopies off the intersection's pedestrian signals", () => {
    // The signal heads sit at x=±12.9. The row positions at -11 and 15 are the
    // ones that were swallowing them.
    expect(blocksSignal(-11)).toBe(true);
    expect(blocksSignal(15)).toBe(true);
    // ...and the next position out in each direction is far enough to keep its tree.
    expect(blocksSignal(-24)).toBe(false);
    expect(blocksSignal(28)).toBe(false);
  });
});

describe("makeKawaraEaves", () => {
  it("slopes DOWN and OUT from where it meets the wall", () => {
    // The failure this exists for: get the tilt sign wrong and the eave rises as
    // it projects, which reads as a ski jump bolted to the shopfront.
    const e = makeKawaraEaves(0, 10, 0, 6, 0, 2);
    const b = bounds(e);
    expect(b.max.z).toBeGreaterThan(1.8);   // projects out along +z
    expect(b.min.z).toBeLessThan(0.2);      // starts at the wall
    // The ridge tiles sit PROUD of the slab, so the topmost point is a little
    // above the attachment plane — that's the real shape of an eave. What must
    // not happen is the slab climbing as it projects.
    expect(b.max.y).toBeLessThan(10.3);
    expect(b.min.y).toBeLessThan(9.6);      // the lip hangs clearly below it
  });

  it("projects the other way when rotated to face -z", () => {
    const b = bounds(makeKawaraEaves(0, 10, 0, 6, Math.PI, 2));
    expect(b.min.z).toBeLessThan(-1.8);
    expect(b.max.z).toBeLessThan(0.2);
  });

  it("spans the width it was asked for", () => {
    const b = bounds(makeKawaraEaves(0, 10, 0, 12, 0, 1.5));
    expect(b.max.x - b.min.x).toBeGreaterThanOrEqual(12);
    expect(b.max.x - b.min.x).toBeLessThan(12.5);
  });
});

describe("makeTorii", () => {
  it("overhangs the pillars — otherwise it's just a doorframe", () => {
    const b = bounds(makeTorii(0, 0, 0, 10, 7));
    expect(b.max.x - b.min.x).toBeGreaterThan(11.5); // kasagi runs well past ±5
  });

  it("stands the height it was asked for and starts at the ground", () => {
    const b = bounds(makeTorii(0, 0, 0, 10, 7));
    expect(b.min.y).toBeLessThan(0.1);
    expect(b.max.y).toBeGreaterThan(6.8);
    expect(b.max.y).toBeLessThan(7.8);
  });

  it("leaves the gate mouth clear at head height", () => {
    // Nothing may cross the centreline below the nuki — players walk through it.
    const t = makeTorii(0, 0, 0, 10, 7);
    t.updateMatrixWorld(true);
    const box = new THREE.Box3();
    t.traverse((o) => {
      const m = o as THREE.Mesh;
      if (!m.isMesh) return;
      box.setFromObject(m);
      if (box.min.y < 2.5) expect(Math.abs(box.min.x)).toBeGreaterThan(3);
    });
  });
});

describe("the small props", () => {
  it("a chōchin hangs BELOW its mount point", () => {
    const b = bounds(makeChochin(0, 4, 0, 1, false));
    expect(b.max.y).toBeLessThanOrEqual(4.01);
    expect(b.min.y).toBeLessThan(3.2);
  });

  it("noren panels have real gaps between them — the splits are the whole read", () => {
    const H = 1;
    const n = makeNoren(0, 3, 0, 3, H, 0, 3);
    n.updateMatrixWorld(true);
    const spans: [number, number][] = [];
    const box = new THREE.Box3();
    n.traverse((o) => {
      const m = o as THREE.Mesh;
      // Full-height cloth panels only. The rod runs the whole width and would
      // mask a gap; the name band shares each panel's x-span AND its top edge,
      // so height is the only thing that tells the two apart.
      if (!m.isMesh || !(m.geometry instanceof THREE.PlaneGeometry)) return;
      box.setFromObject(m);
      if (box.max.y - box.min.y < H * 0.5) return;
      spans.push([box.min.x, box.max.x]);
    });
    expect(spans.length).toBe(3);
    spans.sort((a, b) => a[0] - b[0]);
    for (let i = 1; i < spans.length; i++) {
      expect(spans[i][0] - spans[i - 1][1]).toBeGreaterThan(0.01);
    }
  });

  it("a stone lantern sits on the ground and scales as a whole", () => {
    const small = bounds(makeStoneLantern(0, 0, 1));
    const big = bounds(makeStoneLantern(0, 0, 2));
    expect(small.min.y).toBeLessThan(0.05);
    expect(big.max.y).toBeCloseTo(small.max.y * 2, 3);
  });
});

describe("interior props", () => {
  it("a byobu stands up, folds, and doesn't lie flat against its wall", () => {
    // A screen with no fold reads as a painted wall panel. The zig-zag is what
    // makes it a freestanding object, so it must have real depth.
    const b = bounds(makeByobu(0, 0, 0, 4, 2.4));
    expect(b.min.y).toBeLessThan(0.05);
    expect(b.max.y).toBeGreaterThan(2.3);
    expect(b.max.z - b.min.z).toBeGreaterThan(0.3);
  });

  it("a kakejiku hangs centred on its hook, taller than it is wide", () => {
    const s = bounds(makeKakejiku(0));
    expect(s.max.y - s.min.y).toBeGreaterThan(s.max.x - s.min.x);
    // Centred vertically on the origin, so the caller's wall spot still aims at
    // the middle of it the way the framed canvas did.
    expect(Math.abs(s.max.y + s.min.y)).toBeLessThan(0.1);
  });

  it("all three scroll variants build", () => {
    for (const v of [0, 1, 2]) expect(bounds(makeKakejiku(v)).max.y).toBeGreaterThan(1.5);
  });

  it("a zabuton is a flat cushion sitting ON the height it was given", () => {
    const z = bounds(makeZabuton(0, 1.05, 0));
    expect(z.min.y).toBeGreaterThanOrEqual(1.04);
    expect(z.max.y - z.min.y).toBeLessThan(0.25); // flat, not a beanbag
  });

  it("the anime stool keeps the vegas seat height", () => {
    // Every bar counter height and every seated pose in the building is measured
    // against a 1.05 seat surface. A cushion that sat ON TOP of the old pad
    // would put everyone at the bar a hand's width too high.
    setWorldStyle("vegas");
    const vegas = bounds(makeStool());
    setWorldStyle("anime");
    const anime = bounds(makeStool());
    expect(anime.max.y).toBeCloseTo(vegas.max.y, 1);
    expect(anime.min.y).toBeLessThan(0.05); // still stands on the floor
  });
});
