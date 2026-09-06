import { describe, it, expect } from "vitest";
import * as THREE from "three";
import { mergeSceneStatics } from "./building";
import { FLOOR_RISE } from "./layout";

// Count the renderable meshes left in a scene (what becomes draw calls).
function meshCount(scene: THREE.Scene): number {
  let n = 0;
  scene.traverse((o) => { if ((o as THREE.Mesh).isMesh) n++; });
  return n;
}

function box(mat: THREE.Material, x = 0, y = 0, z = 0): THREE.Mesh {
  const m = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), mat);
  m.position.set(x, y, z);
  return m;
}

describe("mergeSceneStatics", () => {
  it("collapses opaque meshes that share a material on the same floor into one", () => {
    const scene = new THREE.Scene();
    const mat = new THREE.MeshStandardMaterial({ color: 0x445566 });
    scene.add(box(mat, 0), box(mat, 2), box(mat, 4)); // 3 identical-material boxes, floor 0
    expect(meshCount(scene)).toBe(3);
    mergeSceneStatics(scene);
    expect(meshCount(scene)).toBe(1); // → one merged draw
  });

  it("keeps the merged geometry faithful (vertex count is the sum of sources)", () => {
    const scene = new THREE.Scene();
    const mat = new THREE.MeshStandardMaterial({ color: 0x112233 });
    const a = box(mat, 0), b = box(mat, 3);
    const per = a.geometry.getAttribute("position").count;
    scene.add(a, b);
    mergeSceneStatics(scene);
    let merged: THREE.Mesh | null = null;
    scene.traverse((o) => { if ((o as THREE.Mesh).isMesh) merged = o as THREE.Mesh; });
    expect(merged!.geometry.getAttribute("position").count).toBe(per * 2);
  });

  it("does not merge transparent surfaces", () => {
    const scene = new THREE.Scene();
    const glass = new THREE.MeshStandardMaterial({ color: 0x88ccff, transparent: true });
    scene.add(box(glass, 0), box(glass, 2));
    mergeSceneStatics(scene);
    expect(meshCount(scene)).toBe(2);
  });

  it("skips meshes tagged userData.noMerge and dynamic-flagged subtrees", () => {
    const scene = new THREE.Scene();
    const mat = new THREE.MeshStandardMaterial({ color: 0x223344 });
    const keep = box(mat, 0); keep.userData.noMerge = true;
    const avatar = new THREE.Group(); avatar.userData.parts = {};
    const limb = box(mat, 1); avatar.add(limb); // excluded via ancestor flag
    const fire = new THREE.Group(); fire.userData.fire = {};
    const flame = box(mat, 2); fire.add(flame);
    const lens = box(mat, 3); lens.userData.alarmLens = true;
    scene.add(keep, avatar, fire, lens);
    mergeSceneStatics(scene);
    // Nothing eligible (every box is excluded), so all 4 meshes survive untouched.
    expect(meshCount(scene)).toBe(4);
  });

  it("buckets by floor so cross-floor geometry stays separate", () => {
    const scene = new THREE.Scene();
    const mat = new THREE.MeshStandardMaterial({ color: 0x556677 });
    scene.add(box(mat, 0, 0), box(mat, 2, 0));           // floor 0 (×2 → merge)
    scene.add(box(mat, 0, FLOOR_RISE), box(mat, 2, FLOOR_RISE)); // floor 1 (×2 → merge)
    mergeSceneStatics(scene);
    expect(meshCount(scene)).toBe(2); // one merged mesh per floor
  });

  // Material dedupe collapses identical-looking materials so more meshes share a
  // bucket. That is fatal for anything the scene animates through its material:
  // signal lamps and elevator indicators are all built from the same
  // description, so they would end up sharing ONE instance and every lamp in the
  // world would show whichever state was written last. It broke the traffic
  // signals exactly that way.
  it("leaves a noMerge mesh with its own material instance", () => {
    const scene = new THREE.Scene();
    const mk = () => new THREE.MeshStandardMaterial({ color: 0x223344, emissive: 0x00ff00, emissiveIntensity: 0 });
    const a = box(mk(), 0), b = box(mk(), 3);
    const lamp = box(mk(), 6);
    lamp.userData.noMerge = true;
    scene.add(a, b, lamp);
    const lampMat = lamp.material;
    mergeSceneStatics(scene);
    expect(lamp.material).toBe(lampMat); // not swapped for a shared canonical one
    expect(lamp.parent).toBe(scene);     // and still a real mesh in the scene
    expect(a.material).toBe(b.material); // the ordinary pair DID dedupe
  });

  it("leaves a lone mesh in its bucket untouched", () => {
    const scene = new THREE.Scene();
    const mat = new THREE.MeshStandardMaterial({ color: 0x778899 });
    const only = box(mat, 0);
    scene.add(only);
    mergeSceneStatics(scene);
    let survivor: THREE.Mesh | null = null;
    scene.traverse((o) => { if ((o as THREE.Mesh).isMesh) survivor = o as THREE.Mesh; });
    expect(survivor).toBe(only); // same instance, not a rebuilt merge
  });
});
