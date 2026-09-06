import { describe, it, expect } from "vitest";
import { tipTitle } from "./TipBox";

/** The server freezes a seat's tip the moment it commits (utils/xtreme_table.py
 *  `decide()`), so a player who took the 4x keeps reading 4x advice while the
 *  table walks on to the 2x and 1x stages. The title is what stops that looking
 *  like a stale tip: it names the decision the advice belongs to. */
describe("tipTitle", () => {
  it("names the stage for a live tip", () => {
    expect(tipTitle("preflop", false)).toBe("💡 Pre-Flop Tip");
    expect(tipTitle("flop", false)).toBe("💡 Flop Tip");
    expect(tipTitle("river", false)).toBe("💡 River Tip");
  });

  it("marks a committed tip as locked, with the multiplier it was taken at", () => {
    expect(tipTitle("preflop", true)).toBe("🔒 Your 4x Read (Pre-Flop)");
    expect(tipTitle("flop", true)).toBe("🔒 Your 2x Read (Flop)");
    expect(tipTitle("river", true)).toBe("🔒 Your 1x Read (River)");
  });

  it("falls back cleanly when the server sends no stage", () => {
    expect(tipTitle(null, false)).toBe("💡 Strategy Tip");
    expect(tipTitle(undefined, true)).toBe("💡 Strategy Tip");
    expect(tipTitle("showdown", true)).toBe("💡 Strategy Tip");
  });
});
