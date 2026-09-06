import * as THREE from "three";
import { beforeEach, describe, expect, it } from "vitest";
import {
  CEIL_PLANK_TILE, ENGAWA_TILE, STONE_TILE,
  ceilingPlankMaterial, darkBoardMaterial, engawaMaterial, rakedGravelMaterial,
  stoneMaterial, surfacePlane, tatamiMaterial,
} from "./animeInteriors";
import { NAGESHI_MAT, stripShell, type AnimeInterior } from "./decor/street";
import { setWorldStyle } from "./worldStyle";

// Canvas 2D is a no-op recorder under jsdom (see test/setup.ts), so every
// texture here comes out blank. Nothing below asserts on pixels — it asserts on
// the geometry, tiling and material identity wrapped around them, which is the
// part a regression can silently break. What the surfaces LOOK like still needs
// eyes on a real canvas.

describe("anime interior surfaces", () => {
  it("caches one material per surface, so a whole building merges into one draw", () => {
    // Module singletons. If any of these started returning a fresh material per
    // call, every slab would land in its own merge bucket.
    expect(tatamiMaterial()).toBe(tatamiMaterial());
    expect(stoneMaterial()).toBe(stoneMaterial());
    expect(engawaMaterial()).toBe(engawaMaterial());
    expect(darkBoardMaterial()).toBe(darkBoardMaterial());
    expect(ceilingPlankMaterial()).toBe(ceilingPlankMaterial());
    expect(rakedGravelMaterial()).toBe(rakedGravelMaterial());
  });

  it("marks every cached material shared, so disposeGroup can't free it", () => {
    for (const m of [tatamiMaterial(), stoneMaterial(), engawaMaterial(), darkBoardMaterial(), ceilingPlankMaterial(), rakedGravelMaterial()]) {
      expect(m.userData.shared).toBe(true);
    }
  });

  it("keeps stone and engawa visually distinct from each other", () => {
    // They're used side by side (stone at the door, boards at the stair), so a
    // copy-paste that pointed both at the same map would be invisible in a diff
    // and obvious in the world.
    expect(stoneMaterial().map).not.toBe(engawaMaterial().map);
    expect(engawaMaterial().map).not.toBe(darkBoardMaterial().map);
  });

  it("makes gravel fully matte — it replaces a polished metallic ring", () => {
    const m = rakedGravelMaterial();
    expect(m.roughness).toBe(1);
    expect(m.metalness).toBe(0);
    expect(m.envMapIntensity).toBeLessThan(0.2);
  });
});

describe("surfacePlane", () => {
  const uvSpan = (mesh: THREE.Mesh) => {
    const uv = mesh.geometry.attributes.uv as THREE.BufferAttribute;
    let maxU = 0, maxV = 0;
    for (let i = 0; i < uv.count; i++) {
      maxU = Math.max(maxU, uv.getX(i));
      maxV = Math.max(maxV, uv.getY(i));
    }
    return [maxU, maxV];
  };

  it("tiles the map every `tile` world units regardless of the plane's size", () => {
    const mat = new THREE.MeshStandardMaterial();
    const [u, v] = uvSpan(surfacePlane(24, 6, 3, mat));
    expect(u).toBeCloseTo(8);
    expect(v).toBeCloseTo(2);
  });

  it("scales the GEOMETRY's uvs, never the shared texture's repeat", () => {
    // The materials are singletons shared by every surface using them. Setting
    // `repeat` on one caller's behalf would retile everyone else's floor.
    const before = engawaMaterial().map!.repeat.clone();
    surfacePlane(40, 40, ENGAWA_TILE, engawaMaterial());
    expect(engawaMaterial().map!.repeat).toEqual(before);
  });

  it("faces up by default and down for a ceiling", () => {
    expect(surfacePlane(4, 4, 1, new THREE.MeshStandardMaterial()).rotation.x).toBeCloseTo(-Math.PI / 2);
    expect(surfacePlane(4, 4, 1, new THREE.MeshStandardMaterial(), -1).rotation.x).toBeCloseTo(Math.PI / 2);
  });

  it("only receives shadow when it's a floor", () => {
    expect(surfacePlane(4, 4, 1, new THREE.MeshStandardMaterial()).receiveShadow).toBe(true);
    expect(surfacePlane(4, 4, 1, new THREE.MeshStandardMaterial(), -1).receiveShadow).toBe(false);
  });
});

describe("stripShell anime interior", () => {
  const build = (interior?: AnimeInterior) => {
    const g = new THREE.Group();
    // A 30 x 40 venue, 8 tall, door centred on the +z front wall.
    stripShell(g, () => {}, -15, 15, -40, 0, 8, new THREE.MeshStandardMaterial(), 0, 4, 1, interior);
    return g;
  };
  const withMaterial = (g: THREE.Group, mat: THREE.Material) => {
    const out: THREE.Mesh[] = [];
    g.traverse((o) => { if ((o as THREE.Mesh).isMesh && (o as THREE.Mesh).material === mat) out.push(o as THREE.Mesh); });
    return out;
  };

  beforeEach(() => setWorldStyle("anime"));

  it("lays a floor, a plank ceiling and a nageshi rail by default", () => {
    const g = build();
    expect(withMaterial(g, darkBoardMaterial())).toHaveLength(1);
    expect(withMaterial(g, ceilingPlankMaterial())).toHaveLength(1);
    expect(withMaterial(g, NAGESHI_MAT)).toHaveLength(3); // back + two sides
  });

  it("hangs the ceiling just under the roof slab's underside", () => {
    // The roof box is 0.4 thick centred on h, so its underside is at h - 0.2.
    // A ceiling at or above that pokes through into the sky.
    const [ceil] = withMaterial(build(), ceilingPlankMaterial());
    expect(ceil.position.y).toBeLessThan(8 - 0.2);
    expect(ceil.position.y).toBeGreaterThan(8 - 0.4);
  });

  it("lays the floor above the shell slab's top face", () => {
    // The slab is 0.08 thick centred on 0, so its top is 0.04. Below that and
    // the boards are buried; far above and you step onto a lip.
    const [floor] = withMaterial(build(), darkBoardMaterial());
    expect(floor.position.y).toBeGreaterThan(0.04);
    expect(floor.position.y).toBeLessThan(0.1);
  });

  it("leaves the FRONT wall railless — the doorway opening crosses it", () => {
    const rails = withMaterial(build(), NAGESHI_MAT);
    // Front wall is at z = 0 (front = 1 → fz = z1). No rail may sit near it.
    for (const r of rails) expect(r.position.z).toBeLessThan(-0.2);
  });

  it("tiles the floor at real-world scale, not once across the whole room", () => {
    const [floor] = withMaterial(build({ floor: "stone" }), stoneMaterial());
    const uv = floor.geometry.attributes.uv as THREE.BufferAttribute;
    let maxU = 0;
    for (let i = 0; i < uv.count; i++) maxU = Math.max(maxU, uv.getX(i));
    expect(maxU).toBeCloseTo((30 - 0.9) / STONE_TILE);
  });

  it("honours every opt-out — the kart barn wants none of the three", () => {
    const g = build({ floor: "none", ceiling: false, rail: false });
    expect(withMaterial(g, darkBoardMaterial())).toHaveLength(0);
    expect(withMaterial(g, ceilingPlankMaterial())).toHaveLength(0);
    expect(withMaterial(g, NAGESHI_MAT)).toHaveLength(0);
  });

  it("picks the requested floor surface", () => {
    expect(withMaterial(build({ floor: "engawa" }), engawaMaterial())).toHaveLength(1);
    expect(withMaterial(build({ floor: "tatami" }), tatamiMaterial())).toHaveLength(1);
    expect(withMaterial(build({ floor: "stone" }), stoneMaterial())).toHaveLength(1);
  });

  it("keeps the interior inside the walls, not overhanging them", () => {
    const [floor] = withMaterial(build(), darkBoardMaterial());
    floor.updateMatrixWorld(true);
    const box = new THREE.Box3().setFromObject(floor);
    expect(box.min.x).toBeGreaterThan(-15);
    expect(box.max.x).toBeLessThan(15);
    expect(box.min.z).toBeGreaterThan(-40);
    expect(box.max.z).toBeLessThan(0);
  });

  it("adds none of it in vegas mode", () => {
    setWorldStyle("vegas");
    const g = build();
    expect(withMaterial(g, darkBoardMaterial())).toHaveLength(0);
    expect(withMaterial(g, ceilingPlankMaterial())).toHaveLength(0);
    expect(withMaterial(g, NAGESHI_MAT)).toHaveLength(0);
  });

  it("uses the plank ceiling material shared with the main building", () => {
    // The venues and building.ts must land in the SAME merge bucket — two
    // separate "plank ceiling" materials would double the ceiling draws.
    const [ceil] = withMaterial(build(), ceilingPlankMaterial());
    expect(ceil.material).toBe(ceilingPlankMaterial());
    expect(CEIL_PLANK_TILE).toBeGreaterThan(0);
  });
});
