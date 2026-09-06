import { describe, it, expect } from "vitest";
import * as THREE from "three";
import { buildSpine, channelGeometry, type SpinePiece } from "./trackGeometry";

function path(fn: (t: number) => [number, number, number], n = 20) {
  return Array.from({ length: n }, (_, i) => new THREE.Vector3(...fn(i / (n - 1))));
}

function verts(geo: THREE.BufferGeometry) {
  const a = geo.getAttribute("position") as THREE.BufferAttribute;
  return Array.from({ length: a.count }, (_, i) =>
    new THREE.Vector3(a.getX(i), a.getY(i), a.getZ(i)));
}

const tube = (y: number, next?: number[]): SpinePiece =>
  ({ kind: "tube", path: [[0, y, 0], [10, y - 1, 0]], ...(next ? { next } : {}) });

describe("buildSpine", () => {
  it("takes the primary route through a fork, not both branches", () => {
    const pieces: SpinePiece[] = [
      tube(0, [1]),          // 0 chamber
      tube(-10, [3]),        // 1 branch a  <- primary
      tube(-10, [3]),        // 2 branch b
      tube(-20, []),         // 3 merge
    ];
    const spine = buildSpine(pieces);
    // 3 pieces * 2 points — branch b must not be walked
    expect(spine).toHaveLength(6);
    expect(spine.some((v) => v.y === -20)).toBe(true);
  });

  it("survives a legacy payload with no `next` links at all", () => {
    // A server on an older build sends a flat chain and no graph. This threw
    // "Cannot read properties of undefined (reading '0')" and took the whole
    // race screen down with it.
    const pieces: SpinePiece[] = [tube(0), tube(-10), tube(-20)];
    expect(() => buildSpine(pieces)).not.toThrow();
    expect(buildSpine(pieces)).toHaveLength(6);
  });

  it("terminates on a graph that loops back on itself", () => {
    const pieces: SpinePiece[] = [tube(0, [1]), tube(-10, [0])];
    expect(buildSpine(pieces)).toHaveLength(4);
  });

  it("ignores a next index that points off the end", () => {
    expect(() => buildSpine([tube(0, [99])])).not.toThrow();
    expect(buildSpine([tube(0, [99])])).toHaveLength(2);
  });

  it("walks funnels and the pool as well as tubes", () => {
    const pieces: SpinePiece[] = [
      { kind: "tube", path: [[0, 0, 0]], next: [1] },
      { kind: "funnel", cx: 1, cz: 2, y_top: -5, y_hole: -12, next: [2] },
      { kind: "pool", cx: 3, cz: 4, y_water: -30 },
    ];
    const spine = buildSpine(pieces);
    expect(spine).toHaveLength(4);          // 1 + 2 (funnel top/hole) + 1
    expect(spine[3].y).toBe(-30);
  });
});

describe("channelGeometry", () => {
  it("opens upward — the floor is a full radius below the axis, the walls stop short of the top", () => {
    const r = 3;
    const { geo } = channelGeometry(path((t) => [t * 40, 0, 0]), r, r, 96);
    const ys = verts(geo).map((v) => v.y);
    expect(Math.min(...ys)).toBeCloseTo(-r, 2);          // deck sits at -r
    // the 96° cut leaves the walls at r*cos(48°) ≈ 0.669r, well short of +r
    expect(Math.max(...ys)).toBeCloseTo(r * Math.cos(THREE.MathUtils.degToRad(48)), 2);
    expect(Math.max(...ys)).toBeLessThan(r * 0.8);
  });

  it("closes into a full tube when the gap is zero (drop shafts)", () => {
    const r = 2.5;
    const { geo } = channelGeometry(path((t) => [t * 20, 0, 0]), r, r, 0);
    const ys = verts(geo).map((v) => v.y);
    expect(Math.max(...ys)).toBeCloseTo(r, 2);
    expect(Math.min(...ys)).toBeCloseTo(-r, 2);
  });

  it("survives a vertical drop without emitting NaNs", () => {
    // world-up projected onto a vertical tangent collapses to zero; if the frame
    // fallback misfires every vertex goes NaN and the piece silently vanishes.
    const { geo } = channelGeometry(path((t) => [0, -t * 30, 0]), 2.7, 2.7, 96);
    expect(verts(geo).every((v) => isFinite(v.x) && isFinite(v.y) && isFinite(v.z))).toBe(true);
  });

  it("survives a path that doubles back on itself", () => {
    const { geo } = channelGeometry(path((t) => [Math.cos(t * 6) * 10, -t * 20, Math.sin(t * 6) * 10], 40), 2.7, 2.7, 96);
    expect(verts(geo).every((v) => isFinite(v.y))).toBe(true);
  });

  it("tapers from the wide trough down to the narrow chute", () => {
    const { geo } = channelGeometry(path((t) => [t * 30, 0, 0]), 5.2, 2.7, 96);
    const vs = verts(geo);
    const depthAt = (x: number) => {
      const near = vs.filter((v) => Math.abs(v.x - x) < 1.0);
      return -Math.min(...near.map((v) => v.y));
    };
    expect(depthAt(0)).toBeCloseTo(5.2, 1);
    expect(depthAt(30)).toBeCloseTo(2.7, 1);
    expect(depthAt(15)).toBeGreaterThan(3.5);
    expect(depthAt(15)).toBeLessThan(4.5);
  });

  it("hands back both open edges so the rails can be laid along them", () => {
    const pts = path((t) => [t * 20, -t * 4, 0]);
    const { edgeA, edgeB } = channelGeometry(pts, 3, 3, 96);
    expect(edgeA).toHaveLength(pts.length);
    expect(edgeB).toHaveLength(pts.length);
    // the two rails sit on opposite sides of the axis
    expect(Math.sign(edgeA[5].z - pts[5].z)).toBe(-Math.sign(edgeB[5].z - pts[5].z));
  });

  it("builds a watertight index buffer", () => {
    const { geo } = channelGeometry(path((t) => [t * 20, 0, 0], 12), 3, 3, 96);
    const idx = geo.getIndex()!;
    const count = (geo.getAttribute("position") as THREE.BufferAttribute).count;
    expect(idx.count % 3).toBe(0);
    for (let i = 0; i < idx.count; i++) expect(idx.getX(i)).toBeLessThan(count);
  });
});
