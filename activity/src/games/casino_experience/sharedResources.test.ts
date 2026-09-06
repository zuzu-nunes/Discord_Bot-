import { describe, it, expect } from "vitest";
import * as THREE from "three";
// Sources pulled in as text via Vite's ?raw glob. Deliberately not node:fs —
// the project has no @types/node, and ?raw resolves through the same module
// graph as the code under test.
//
// Globbed rather than listed by hand: a hand-written list silently stops
// covering anything that gets added or moved, which for a rule this invisible
// means it would rot exactly when it's needed. Every source in the experience
// is scanned, so new modules are covered the moment they exist.
const RAW = import.meta.glob("./**/*.ts", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
import { markShared } from "./sharedResources";

// ── Behaviour ────────────────────────────────────────────────────────────────

describe("markShared", () => {
  it("tags materials, geometries and textures so disposeGroup skips them", () => {
    const mat = new THREE.MeshStandardMaterial();
    const geo = new THREE.BoxGeometry(1, 1, 1);
    const tex = new THREE.Texture();
    markShared(mat, geo, tex);
    expect(mat.userData.shared).toBe(true);
    expect(geo.userData.shared).toBe(true);
    expect(tex.userData.shared).toBe(true);
  });

  it("ignores null/undefined so lazily-built singletons can be passed straight in", () => {
    expect(() => markShared(null, undefined)).not.toThrow();
  });
});

// ── Source guard ─────────────────────────────────────────────────────────────
// The real point of this file. disposeGroup() frees everything in the scene that
// isn't tagged, so an untagged module-level resource is torn down on exit while
// the module still points at it — the next visit then silently re-uploads it,
// undoing prewarmFloors(). Nothing at the declaration site hints at this rule,
// which is how every plain const in building.ts and most of decor.ts came to be
// untagged. Parse the sources and enforce it.

// Files with no module-level resources at all (pbrTextures.ts, for instance —
// every builder in it is lazy, since canvas 2D isn't available under jsdom)
// simply contribute nothing. The suite-level count below is what stops the whole
// guard from passing vacuously.
const FILES: [string, string][] = Object.entries(RAW)
  .filter(([path]) => !path.endsWith(".test.ts"))
  .sort(([a], [b]) => a.localeCompare(b));

/** Module-level (column 0) bindings that construct a THREE resource.
 *
 *  The optional `tintable(` prefix matters: worldStyle.tintable() wraps a
 *  material declaration to register its anime-mode colour, and without this the
 *  regex would stop matching every material it wraps — quietly dropping them
 *  from the guard at the exact moment they gained a second owner. */
function moduleLevelResources(src: string): string[] {
  const re = /^(?:export\s+)?(?:const|let)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?:\[\s*)?(?:tintable\(\s*)?new THREE\.\w*(?:Material|Geometry|Texture)\b/gm;
  const names: string[] = [];
  for (let m = re.exec(src); m; m = re.exec(src)) names.push(m[1]);
  return names;
}

/** True when `name` is tagged — directly (`X.userData.shared = true`), by being
 *  passed to markShared(...) (including spread for array bindings), or by being
 *  declared through tintable(), which marks its argument shared on the way past
 *  precisely so a style-aware material can't be left untagged. */
function isTagged(src: string, name: string): boolean {
  const n = name.replace(/\$/g, "\\$");
  if (new RegExp(`\\b${n}\\b[\\w[\\]().]*\\.userData\\.shared`).test(src)) return true;
  if (new RegExp(`\\b${n}\\b\\s*(?::[^=]+)?=\\s*tintable\\(`).test(src)) return true;
  for (const call of src.match(/markShared\(([\s\S]*?)\);/g) ?? []) {
    if (new RegExp(`(?:^|[\\s(,.])\\.{0,3}${n}\\b`).test(call)) return true;
  }
  return false;
}

describe("shared-resource tagging", () => {
  it("actually finds resources to check", () => {
    // Guard the guard. Per-file assertions can't carry this: most files legitimately
    // declare nothing at module level, so "no resources found" is only suspicious in
    // aggregate. Without it, a regex that silently stopped matching — or a glob that
    // resolved to nothing — would turn the whole suite green while protecting zero.
    expect(FILES.length).toBeGreaterThan(10);
    const total = FILES.reduce((n, [, src]) => n + moduleLevelResources(src).length, 0);
    expect(total).toBeGreaterThan(60);
  });

  for (const [file, src] of FILES) {
    const names = moduleLevelResources(src);
    if (!names.length) continue; // nothing at module level here
    it(`${file}: every module-level THREE resource is tagged shared`, () => {
      expect(names.filter((n) => !isTagged(src, n))).toEqual([]);
    });
  }
});
