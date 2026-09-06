import { describe, it, expect } from "vitest";
import * as THREE from "three";
import { AVATAR_BODY_MAT, buildAvatar, animateAvatar, DEFAULT_LOOK } from "./avatars";

function meshesOf(g: THREE.Object3D): THREE.Mesh[] {
  const out: THREE.Mesh[] = [];
  g.traverse((o) => { if ((o as THREE.Mesh).isMesh) out.push(o as THREE.Mesh); });
  return out;
}

// The joint/mesh names scene.ts, strippers.ts and decor.ts read off userData.parts.
const JOINTS = ["head", "torso", "leftArm", "rightArm", "leftLeg", "rightLeg", "leftKnee", "rightKnee"] as const;

describe("buildAvatar (merged vertex-color rig)", () => {
  it("exposes the full userData.parts contract", () => {
    const a = buildAvatar(DEFAULT_LOOK);
    const p = a.userData.parts as Record<string, unknown>;
    for (const k of JOINTS) expect(p[k], k).toBeInstanceOf(THREE.Object3D);
    expect((p.torsoMesh as THREE.Mesh).isMesh).toBe(true);
    expect((p.chest as THREE.Mesh).isMesh).toBe(true);
    expect((p.hips as THREE.Mesh).isMesh).toBe(true);
    expect(typeof p.skinColor).toBe("number");
    // Elbow pivots the dancer rig derives (buildLimb names the elbow "knee").
    expect((p.leftArm as THREE.Object3D).userData.knee).toBeInstanceOf(THREE.Object3D);
    expect((p.rightArm as THREE.Object3D).userData.knee).toBeInstanceOf(THREE.Object3D);
    // The thigh must stay the hip pivot's FIRST child — scene.setupPee recolours
    // leg.children[0] for the "pants down" treatment.
    expect(((p.leftLeg as THREE.Object3D).children[0] as THREE.Mesh).isMesh).toBe(true);
    expect(((p.rightLeg as THREE.Object3D).children[0] as THREE.Mesh).isMesh).toBe(true);
  });

  it("keeps per-avatar draw calls low (<=16 meshes) across looks", () => {
    // Standard clothed male / female
    expect(meshesOf(buildAvatar(DEFAULT_LOOK)).length).toBeLessThanOrEqual(16);
    expect(meshesOf(buildAvatar({ ...DEFAULT_LOOK, gender: "female" })).length).toBeLessThanOrEqual(16);
    // Nude builds (anatomy is added by the scene, not buildAvatar)
    expect(meshesOf(buildAvatar({ ...DEFAULT_LOOK, nude: true })).length).toBeLessThanOrEqual(16);
    expect(meshesOf(buildAvatar({ ...DEFAULT_LOOK, gender: "female", nude: true })).length).toBeLessThanOrEqual(16);
    // Dressed-up: crown hat + tuxedo outfit + hair — the worst case stays lean.
    expect(meshesOf(buildAvatar({ skin: 0, hair: 4, shirt: 4, pants: 5, hat: 4, outfit: 2 })).length).toBeLessThanOrEqual(16);
    // Party hat has an extra emissive pom mesh; female Disco Diva is the worst case.
    expect(meshesOf(buildAvatar({ skin: 2, hair: 8, shirt: 3, pants: 1, hat: 5, outfit: 3, gender: "female" })).length).toBeLessThanOrEqual(16);
  });

  it("shares ONE vertex-color material; merged geometry is per-avatar and disposable", () => {
    const a = buildAvatar(DEFAULT_LOOK);
    const b = buildAvatar({ skin: 4, hair: 3, shirt: 2, pants: 5 });
    const bodyA = meshesOf(a).filter((m) => m.material === AVATAR_BODY_MAT);
    const bodyB = meshesOf(b).filter((m) => m.material === AVATAR_BODY_MAT);
    expect(bodyA.length).toBeGreaterThan(0);
    expect(bodyB.length).toBeGreaterThan(0);
    expect(AVATAR_BODY_MAT.vertexColors).toBe(true);
    expect(AVATAR_BODY_MAT.userData.shared).toBe(true); // disposeGroup must skip the material...
    for (const m of [...bodyA, ...bodyB]) {
      expect(m.geometry.userData?.shared).toBeFalsy();  // ...but free every merged geometry
      expect(m.geometry.getAttribute("color")).toBeTruthy();
    }
    // No baked geometry leaks between two different avatars.
    const geosA = new Set(bodyA.map((m) => m.geometry));
    for (const m of bodyB) expect(geosA.has(m.geometry)).toBe(false);
  });

  it("keeps the dynamic (runtime-scaled/toggled) parts as separate meshes", () => {
    // Clothed male → arousal-tented pants bulge exists; nude male → real anatomy replaces it.
    expect(meshesOf(buildAvatar({ ...DEFAULT_LOOK, gender: "male" })).some((m) => m.userData.maleBulge)).toBe(true);
    expect(meshesOf(buildAvatar({ ...DEFAULT_LOOK, gender: "male", nude: true })).some((m) => m.userData.maleBulge)).toBe(false);
    // Clothed female → a merged chest-shaping mesh tagged for the nude build to hide.
    const shaping = meshesOf(buildAvatar({ ...DEFAULT_LOOK, gender: "female" })).filter((m) => m.userData.bulge);
    expect(shaping.length).toBe(1);
    // Dynamic parts must NOT sit on the shared vertex-color material (the scene hides/
    // scales them; addToplessExtras assumes plain colour materials).
    for (const m of shaping) expect(m.material).not.toBe(AVATAR_BODY_MAT);
  });

  it("still articulates through animateAvatar on the merged build", () => {
    const a = buildAvatar(DEFAULT_LOOK);
    const p = a.userData.parts as { leftLeg: THREE.Object3D; rightLeg: THREE.Object3D; leftArm: THREE.Object3D };
    animateAvatar(a, Math.PI / 2, true);
    expect(p.leftLeg.rotation.x).toBeCloseTo(0.6, 5);   // walk swing amplitude
    expect(p.rightLeg.rotation.x).toBeCloseTo(-0.6, 5); // opposite phase
    animateAvatar(a, 0.3, false, "hands_up", 0.25);
    expect(p.leftArm.rotation.x).toBeLessThan(-1);      // dance pose raised the arms
  });

  it("swapping torsoMesh/chest/hips materials still works (topless / pants-down treatments)", () => {
    const a = buildAvatar(DEFAULT_LOOK);
    const p = a.userData.parts as { torsoMesh: THREE.Mesh; chest: THREE.Mesh; hips: THREE.Mesh };
    const skin = new THREE.MeshStandardMaterial({ color: 0xd6a06b });
    p.torsoMesh.material = skin;
    p.chest.material = skin;   // alias of torsoMesh — must not throw / must stick
    expect(p.torsoMesh.material).toBe(skin);
    // Hips are a SEPARATE mesh so "pants down" can bare just the pelvis.
    expect(p.hips).not.toBe(p.torsoMesh);
    expect(p.hips.material).toBe(AVATAR_BODY_MAT);
  });
});
