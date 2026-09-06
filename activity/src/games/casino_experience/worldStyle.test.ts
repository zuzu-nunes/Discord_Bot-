import { describe, it, expect, beforeEach, afterEach } from "vitest";
import * as THREE from "three";
import {
  applyAnimeGrade, applyStylePalette, getWorldStyle, gradeColor, isAnime,
  loadWorldStyle, saveWorldStyle, setWorldStyle, tintable,
} from "./worldStyle";

// The palette machinery is what makes anime mode safe to toggle: shared
// materials are module singletons that outlive any one scene, so a style that
// doesn't fully undo itself leaks pink into the next vegas build. Everything
// below is about that round trip.

afterEach(() => {
  setWorldStyle("vegas");
  applyStylePalette("vegas");
});

describe("world style flag", () => {
  it("defaults to vegas", () => {
    expect(getWorldStyle()).toBe("vegas");
    expect(isAnime()).toBe(false);
  });

  it("round-trips through localStorage", () => {
    saveWorldStyle("anime");
    expect(loadWorldStyle()).toBe("anime");
    saveWorldStyle("vegas");
    expect(loadWorldStyle()).toBe("vegas");
  });

  it("falls back to vegas for anything unrecognised in storage", () => {
    localStorage.setItem("casino-world-style", "cyberpunk");
    expect(loadWorldStyle()).toBe("vegas");
    localStorage.removeItem("casino-world-style");
  });
});

describe("tintable", () => {
  it("marks the material shared so disposeGroup can't free it out from under the registry", () => {
    const m = tintable(new THREE.MeshStandardMaterial({ color: 0x112233 }), 0xaabbcc);
    expect(m.userData.shared).toBe(true);
  });

  it("swaps to the anime colour and back to the DECLARED colour", () => {
    const m = tintable(new THREE.MeshStandardMaterial({ color: 0x112233 }), 0xaabbcc);
    applyStylePalette("anime");
    expect(m.color.getHex()).toBe(0xaabbcc);
    applyStylePalette("vegas");
    expect(m.color.getHex()).toBe(0x112233);
  });

  it("is idempotent — repeats and flip-flops land on the same colours", () => {
    const m = tintable(new THREE.MeshStandardMaterial({ color: 0x203040 }), 0x506070);
    applyStylePalette("anime");
    applyStylePalette("anime");
    expect(m.color.getHex()).toBe(0x506070);
    applyStylePalette("vegas");
    applyStylePalette("anime");
    applyStylePalette("vegas");
    expect(m.color.getHex()).toBe(0x203040);
  });

  it("swaps emissive only for materials that opted in", () => {
    const glow = tintable(
      new THREE.MeshStandardMaterial({ color: 0x333333, emissive: 0x010101, emissiveIntensity: 0.2 }),
      0x999999, 0xff0000, 0.9,
    );
    const plain = tintable(
      new THREE.MeshStandardMaterial({ color: 0x333333, emissive: 0x020202, emissiveIntensity: 0.3 }),
      0x999999,
    );
    applyStylePalette("anime");
    expect(glow.emissive.getHex()).toBe(0xff0000);
    expect(glow.emissiveIntensity).toBe(0.9);
    expect(plain.emissive.getHex()).toBe(0x020202);
    expect(plain.emissiveIntensity).toBe(0.3);
    applyStylePalette("vegas");
    expect(glow.emissive.getHex()).toBe(0x010101);
    expect(glow.emissiveIntensity).toBe(0.2);
  });
});

describe("gradeColor", () => {
  it("leaves near-black alone rather than turning it into a coloured smudge", () => {
    const c = new THREE.Color(0x050505);
    gradeColor(c);
    expect(c.getHex()).toBe(0x050505);
  });

  it("leaves white alone, so textured materials (white tint over a map) pass through", () => {
    const c = new THREE.Color(0xffffff);
    gradeColor(c);
    expect(c.getHex()).toBe(0xffffff);
  });

  it("gives a mid grey a faint plum cast instead of leaving it photographic", () => {
    const c = new THREE.Color(0x555555);
    gradeColor(c);
    const hsl = { h: 0, s: 0, l: 0 };
    c.getHSL(hsl, THREE.SRGBColorSpace);
    expect(hsl.s).toBeGreaterThan(0.05);
    expect(hsl.h).toBeCloseTo(0.88, 2);
  });

  it("saturates a colour that already has hue, keeping the hue", () => {
    const before = new THREE.Color(0x2f7d3a); // the foliage green
    const after = before.clone();
    gradeColor(after);
    const b = { h: 0, s: 0, l: 0 }, a = { h: 0, s: 0, l: 0 };
    before.getHSL(b, THREE.SRGBColorSpace); after.getHSL(a, THREE.SRGBColorSpace);
    expect(a.s).toBeGreaterThan(b.s);
    expect(a.h).toBeCloseTo(b.h, 3);
  });

  it("lifts shadows but never pushes past mid — bloom would blow out a lifted highlight", () => {
    const dark = new THREE.Color(0x1a1a2e);
    const before = { h: 0, s: 0, l: 0 }, after = { h: 0, s: 0, l: 0 };
    dark.getHSL(before, THREE.SRGBColorSpace);
    gradeColor(dark);
    dark.getHSL(after, THREE.SRGBColorSpace);
    expect(after.l).toBeGreaterThan(before.l);
    expect(after.l).toBeLessThanOrEqual(0.5);
  });

  it("reasons in sRGB, not the linear working space", () => {
    // Regression guard. #1a1a2e is an ordinary dark wall colour — L≈0.16 in sRGB,
    // but ≈0.019 in linear. A bare getHSL() reports the linear figure, which
    // falls under the near-black cutoff, so the whole grade quietly no-ops on
    // most of the world. This is exactly how the first version shipped broken.
    const c = new THREE.Color(0x1a1a2e);
    gradeColor(c);
    expect(c.getHex()).not.toBe(0x1a1a2e);
  });
});

describe("applyAnimeGrade", () => {
  let scene: THREE.Scene;

  beforeEach(() => {
    scene = new THREE.Scene();
  });

  it("grades in-scene standard materials and applyStylePalette puts them back", () => {
    const mat = new THREE.MeshStandardMaterial({ color: 0x2f7d3a });
    scene.add(new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), mat));
    applyAnimeGrade(scene);
    expect(mat.color.getHex()).not.toBe(0x2f7d3a);
    applyStylePalette("vegas");
    expect(mat.color.getHex()).toBe(0x2f7d3a);
  });

  it("skips materials tintable() already owns, so a hand-picked colour isn't double-shifted", () => {
    const owned = tintable(new THREE.MeshStandardMaterial({ color: 0x2f7d3a }), 0x54a84c);
    scene.add(new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), owned));
    applyStylePalette("anime");
    applyAnimeGrade(scene);
    expect(owned.color.getHex()).toBe(0x54a84c);
  });

  it("skips non-standard materials — MeshBasic is what the neon runs on", () => {
    const neon = new THREE.MeshBasicMaterial({ color: 0xff2bd0 });
    scene.add(new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), neon));
    applyAnimeGrade(scene);
    expect(neon.color.getHex()).toBe(0xff2bd0);
  });

  it("grades a material shared by many meshes exactly once", () => {
    const mat = new THREE.MeshStandardMaterial({ color: 0x2f7d3a });
    for (let i = 0; i < 5; i++) scene.add(new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), mat));
    applyAnimeGrade(scene);
    const once = mat.color.getHex();
    applyAnimeGrade(scene); // a second pass must be a no-op, not a second shift
    expect(mat.color.getHex()).toBe(once);
  });

  it("handles multi-material meshes", () => {
    const a = new THREE.MeshStandardMaterial({ color: 0x2f7d3a });
    const b = new THREE.MeshStandardMaterial({ color: 0x7d2f3a });
    scene.add(new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), [a, b]));
    applyAnimeGrade(scene);
    expect(a.color.getHex()).not.toBe(0x2f7d3a);
    expect(b.color.getHex()).not.toBe(0x7d2f3a);
  });
});
