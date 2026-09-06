import { describe, it, expect } from "vitest";
import { WALL_STROBES, WALL_PULLS, CEILING_STROBES, EXTERIOR_STROBES } from "./safety";

// Fire-alarm appliance layout, audited rather than eyeballed. These tables are
// long, hand-maintained and spread over four floors plus eight outbuildings, so
// "is anything clustered / is every pull covered" is not a question anyone can
// answer by reading them.
//
// Found on the first run: eleven pull stations with no notification appliance
// within 12u, four genuine clusters, and a facade whose two speaker-strobes sat
// together over the entrance with a pull on only one side.

/** Every notification appliance (wall, ceiling, exterior), flattened. */
const NOTIF = [
  ...WALL_STROBES.map((s) => ({ x: s[0], z: s[1], face: s[2], f: s[3], kind: "wall" })),
  ...EXTERIOR_STROBES.map((s) => ({ x: s[0], z: s[1], face: s[2], f: s[3], kind: "exterior" })),
  // Ceiling units hang over floor-0 venues that have no tall wall to use.
  ...CEILING_STROBES.map((s) => ({ x: s[0], z: s[1], face: NaN, f: 0, kind: "ceiling" })),
];

const dist = (ax: number, az: number, bx: number, bz: number) => Math.hypot(ax - bx, az - bz);

describe("fire alarm coverage", () => {
  it("puts a notification appliance within reach of every pull station", () => {
    for (const p of WALL_PULLS) {
      let best = Infinity, kind = "none";
      for (const n of NOTIF) {
        if (n.f !== p[3]) continue;
        const d = dist(n.x, n.z, p[0], p[1]);
        if (d < best) { best = d; kind = n.kind; }
      }
      expect(best, `pull at (${p[0]}, ${p[1]}) floor ${p[3]} — nearest appliance is ${best.toFixed(1)}u (${kind})`)
        .toBeLessThan(12.5);
    }
  });

  // Same-facing only: two devices on OPPOSITE faces of one dividing wall are
  // 2u apart in plan but serve different rooms, and that is correct. Only
  // devices on the same wall, in the same room, can actually be clustered.
  it("does not cluster same-wall appliances of the same kind", () => {
    for (const [label, tbl] of [["strobe", WALL_STROBES], ["pull", WALL_PULLS]] as const) {
      for (let i = 0; i < tbl.length; i++) {
        for (let j = i + 1; j < tbl.length; j++) {
          const a = tbl[i], b = tbl[j];
          if (a[3] !== b[3]) continue;                 // different floors
          if (Math.abs(a[2] - b[2]) > 0.01) continue;  // different wall facing
          const d = dist(a[0], a[1], b[0], b[1]);
          expect(d, `${label}s at (${a[0]}, ${a[1]}) and (${b[0]}, ${b[1]}) on floor ${a[3]} are ${d.toFixed(1)}u apart`)
            .toBeGreaterThan(5);
        }
      }
    }
  });

  it("never stacks two appliances of the same kind at one spot", () => {
    for (const [label, tbl] of [["strobe", WALL_STROBES], ["pull", WALL_PULLS]] as const) {
      const seen = new Set<string>();
      for (const d of tbl) {
        const key = `${d[0]},${d[1]},${d[3]}`;
        expect(seen.has(key), `duplicate ${label} at (${d[0]}, ${d[1]}) floor ${d[3]}`).toBe(false);
        seen.add(key);
      }
    }
  });

  it("keeps every floor of the casino covered", () => {
    for (const floor of [0, 1, 2, 3]) {
      expect(WALL_PULLS.some((p) => p[3] === floor), `floor ${floor} has no pull station`).toBe(true);
      expect(NOTIF.some((n) => n.f === floor), `floor ${floor} has no notification appliance`).toBe(true);
    }
  });
});
