import * as THREE from "three";
import { beforeEach, describe, expect, it } from "vitest";
import { setWorldStyle } from "../worldStyle";
import {
  BRIDGE_XS, STREAM_BED, STREAM_HALF, STREAM_STONE, STREAM_WATER, STREAM_Z,
  bankRuns, buildStream, onBridge,
} from "./mall";
import { buildCrosswalks, buildIntersectionSignals, buildRoadSigns } from "./street";

describe("mall bridges and banks", () => {
  it("bridges the old crosswalk lines and the cross-street mouth", () => {
    // These three are where people (and the server's sidewalk roamers, whose
    // routes still run x=+/-11 and the x[-9,9] mouth) already cross. If the
    // bridges moved off them the routes would walk through water.
    for (const x of [-11, 0, 11]) expect(BRIDGE_XS).toContain(x);
  });

  it("reports every bridge as on-bridge and the gaps as not", () => {
    for (const bx of BRIDGE_XS) expect(onBridge(bx)).toBe(true);
    expect(onBridge(-140)).toBe(false);
    expect(onBridge(150)).toBe(false);
  });

  it("gives the cross-street mouth a bridge wide enough to span it", () => {
    // The mouth is x[-9,9]; a 2-unit deck there would leave people stepping into
    // the stream on both sides of it.
    expect(onBridge(-8.5)).toBe(true);
    expect(onBridge(8.5)).toBe(true);
  });

  it("breaks the bank kerb at every bridge and nowhere else", () => {
    const runs = bankRuns(-160, 180);
    for (const [a, b] of runs) {
      expect(b).toBeGreaterThan(a);
      for (const bx of BRIDGE_XS) {
        // No run may contain a bridge centre — that's a kerb across the deck.
        expect(a < bx && bx < b).toBe(false);
      }
    }
  });

  it("covers the whole span apart from the decks", () => {
    const runs = bankRuns(-160, 180);
    const covered = runs.reduce((s, [a, b]) => s + (b - a), 0);
    const decks = 340 - covered;
    // Nine decks, one of them the 18-wide mouth: well under a third of the run.
    expect(decks).toBeGreaterThan(20);
    expect(decks).toBeLessThan(120);
    expect(runs[0][0]).toBe(-160);
    expect(runs[runs.length - 1][1]).toBe(180);
  });

  it("returns runs in order without overlaps", () => {
    const runs = bankRuns(-160, 180);
    for (let i = 1; i < runs.length; i++) expect(runs[i][0]).toBeGreaterThanOrEqual(runs[i - 1][1]);
  });
});

describe("buildStream", () => {
  const build = () => {
    setWorldStyle("anime");
    const g = new THREE.Group();
    const cols: number[][] = [];
    buildStream(g, (a, b, c, d) => { cols.push([a, b, c, d]); }, -160, 180);
    return { g, cols };
  };
  const meshes = (g: THREE.Group, mat: THREE.Material) => {
    const out: THREE.Mesh[] = [];
    g.traverse((o) => { if ((o as THREE.Mesh).isMesh && (o as THREE.Mesh).material === mat) out.push(o as THREE.Mesh); });
    return out;
  };

  it("clears the mall paving by enough to survive a 340-unit grazing view", () => {
    // Paving is laid at y=0.03. The bed shipped at 0.034 once — a 4 mm gap over
    // a surface you sight down the whole length of — and z-fought to the
    // horizon. Both surfaces need real separation, not merely a positive one.
    const { g } = build();
    const [bed] = meshes(g, STREAM_BED);
    const [water] = meshes(g, STREAM_WATER);
    expect(bed.position.y - 0.03).toBeGreaterThanOrEqual(0.015);
    expect(water.position.y - bed.position.y).toBeGreaterThanOrEqual(0.02);
  });

  it("rails the WATER edges, not the entrances", () => {
    // The stream runs along x, so you cross it in z: the rails must run along z
    // at x = ±halfW. First cut put them on the deck's long (z) edges, which
    // fenced off both ways ON and left both drops open.
    const { g } = build();
    const rails: THREE.Mesh[] = [];
    g.traverse((o) => {
      const m = o as THREE.Mesh;
      if (!m.isMesh || !(m.geometry instanceof THREE.BoxGeometry)) return;
      const p = m.geometry.parameters;
      // A rail: long, thin, and up at handrail height.
      if (p.height === 0.1 && m.position.y > 0.8) rails.push(m);
    });
    expect(rails.length).toBe(BRIDGE_XS.length * 2);
    for (const r of rails) {
      const p = (r.geometry as THREE.BoxGeometry).parameters;
      expect(p.depth).toBeGreaterThan(p.width);      // long in z, not in x
      expect(r.position.z).toBeCloseTo(STREAM_Z);    // spanning the water, not beside it
    }
  });

  it("stands both rails of a bridge on opposite sides of its deck", () => {
    const { g } = build();
    for (const bx of BRIDGE_XS) {
      const xs: number[] = [];
      g.traverse((o) => {
        const m = o as THREE.Mesh;
        if (!m.isMesh || !(m.geometry instanceof THREE.BoxGeometry)) return;
        if ((m.geometry.parameters).height !== 0.1 || m.position.y < 0.8) return;
        if (Math.abs(m.position.x - bx) < 12) xs.push(m.position.x);
      });
      const mine = xs.filter((x) => Math.abs(x - bx) > 0.5);
      expect(mine.some((x) => x < bx)).toBe(true);
      expect(mine.some((x) => x > bx)).toBe(true);
    }
  });

  it("runs the water the full length of the boulevard", () => {
    // A stream that starts and stops inside the playable area reads as a pond.
    const { g } = build();
    const [water] = meshes(g, STREAM_WATER);
    water.updateMatrixWorld(true);
    const box = new THREE.Box3().setFromObject(water);
    expect(box.max.x - box.min.x).toBeCloseTo(340, 0);
  });

  it("puts NO collider on the water, the kerbs or the bridges", () => {
    // The rill is wadeable by design — a fenced channel would cut the mall in
    // half. Every collider here must belong to a tree or a lantern, i.e. sit
    // clear of the channel.
    const { cols } = build();
    for (const [minX, maxX, minZ, maxZ] of cols) {
      const cz = (minZ + maxZ) / 2;
      expect(Math.abs(cz - STREAM_Z)).toBeGreaterThan(STREAM_HALF);
      expect(maxX).toBeGreaterThan(minX);
    }
  });

  it("collides the trees and lanterns it plants", () => {
    // The other half of the rule: anything solid you could walk into gets one.
    const { cols } = build();
    expect(cols.length).toBeGreaterThan(20);
  });

  it("spans each bridge deck clear across the channel", () => {
    const { g } = build();
    for (const deck of meshes(g, STREAM_STONE)) {
      deck.updateMatrixWorld(true);
      const box = new THREE.Box3().setFromObject(deck);
      const isDeck = box.max.y > 0.15 && box.max.z - box.min.z > STREAM_HALF * 2;
      if (!isDeck) continue;
      expect(box.min.z).toBeLessThan(STREAM_Z - STREAM_HALF);
      expect(box.max.z).toBeGreaterThan(STREAM_Z + STREAM_HALF);
    }
  });

  it("keeps stepping stones out of the bridge decks", () => {
    const { g } = build();
    for (const m of meshes(g, STREAM_STONE)) {
      m.updateMatrixWorld(true);
      const box = new THREE.Box3().setFromObject(m);
      const isStone = box.max.x - box.min.x < 1.5;
      if (isStone) expect(onBridge((box.min.x + box.max.x) / 2)).toBe(false);
    }
  });
});

describe("street furniture is gone on the mall", () => {
  const count = (fn: (s: THREE.Scene, add: () => void) => void) => {
    const s = new THREE.Scene();
    let colliders = 0;
    fn(s, () => { colliders++; });
    let meshes = 0;
    s.traverse((o) => { if ((o as THREE.Mesh).isMesh) meshes++; });
    return { meshes, colliders };
  };

  beforeEach(() => setWorldStyle("anime"));

  it("builds no signals, crosswalks or road signs in anime", () => {
    expect(count((s) => buildIntersectionSignals(s)).meshes).toBe(0);
    expect(count((s) => buildCrosswalks(s)).meshes).toBe(0);
    expect(count((s, add) => buildRoadSigns(s, add as never)).meshes).toBe(0);
  });

  it("still builds all three in vegas", () => {
    setWorldStyle("vegas");
    expect(count((s) => buildIntersectionSignals(s)).meshes).toBeGreaterThan(0);
    expect(count((s) => buildCrosswalks(s)).meshes).toBeGreaterThan(0);
    expect(count((s, add) => buildRoadSigns(s, add as never)).meshes).toBeGreaterThan(0);
  });

  it("drops the road signs' post colliders with them", () => {
    // Documented divergence: anime has fewer colliders than vegas here. Asserted
    // so it stays a decision rather than becoming a surprise.
    setWorldStyle("vegas");
    const vegas = count((s, add) => buildRoadSigns(s, add as never)).colliders;
    setWorldStyle("anime");
    const anime = count((s, add) => buildRoadSigns(s, add as never)).colliders;
    expect(vegas).toBeGreaterThan(0);
    expect(anime).toBe(0);
  });
});
