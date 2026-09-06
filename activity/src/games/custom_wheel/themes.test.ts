import { describe, it, expect } from "vitest";
import { THEMES, THEME_ORDER } from "./themes";

/** The wheel paints every segment label in ONE `text` color, so a palette that
 *  mixes pale and near-black slices makes half its labels unreadable. These
 *  guard the invariants a hand-picked palette can quietly break. */
const rel = (hex: string) => {
  const c = [1, 3, 5].map((i) => {
    const v = parseInt(hex.slice(i, i + 2), 16) / 255;
    return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
  });
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
};
const contrast = (a: string, b: string) => {
  const [hi, lo] = [rel(a), rel(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

describe("wheel themes", () => {
  it("THEME_ORDER lists every palette exactly once", () => {
    expect([...THEME_ORDER].sort()).toEqual(Object.keys(THEMES).sort());
    expect(new Set(THEME_ORDER).size).toBe(THEME_ORDER.length);
  });

  it("includes the anime/sakura set", () => {
    for (const key of ["sakura", "yozakura", "matcha", "koi"] as const) {
      expect(THEME_ORDER).toContain(key);
    }
  });

  it.each(THEME_ORDER)("%s is a complete, well-formed palette", (key) => {
    const p = THEMES[key];
    expect(p.name.length).toBeGreaterThan(0);
    expect(p.emoji.length).toBeGreaterThan(0);
    expect(p.segments.length).toBeGreaterThanOrEqual(4);
    for (const hex of [...p.segments, p.rim, p.hub, p.text]) {
      expect(hex).toMatch(/^#[0-9a-f]{6}$/);
    }
  });

  it.each(THEME_ORDER)("%s keeps every segment on one side of its label color", (key) => {
    // The real invariant: one `text` color serves all segments, so they must all
    // be lighter than it or all darker. A palette mixing pale and near-black
    // slices leaves half its labels invisible whichever text color it picks.
    const p = THEMES[key];
    const t = rel(p.text);
    const lighter = p.segments.map((s) => rel(s) > t);
    expect(new Set(lighter).size).toBe(1);
    for (const seg of p.segments) expect(contrast(p.text, seg)).toBeGreaterThan(1.8);
  });

  it.each(["sakura", "yozakura", "matcha", "koi"] as const)(
    "%s clears the 3:1 large-text contrast floor", (key) => {
      // Held to WCAG's large/bold-text floor (the labels are 700-weight). The
      // five original palettes predate this and sit lower — see the invariant
      // above, which is what all nine are required to satisfy.
      const p = THEMES[key];
      for (const seg of p.segments) {
        expect(contrast(p.text, seg)).toBeGreaterThanOrEqual(3);
      }
    },
  );

  it.each(THEME_ORDER)("%s has distinguishable neighbouring segments", (key) => {
    const segs = THEMES[key].segments;
    for (let i = 0; i < segs.length; i++) {
      expect(segs[i]).not.toBe(segs[(i + 1) % segs.length]);
    }
  });
});
