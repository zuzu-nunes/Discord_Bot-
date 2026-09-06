import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, act } from "@testing-library/react";
import { useInWorldGames } from "./hooks/useInWorldGames";
import type { Station } from "./stations";

// The in-world craps table is the only place multi-bet exists — craps_game.play()
// always resolved a whole {spot: amount} dict, but the client used to fire one
// spot per roll. These pin the layout → single-request contract.

const crapsRoll = vi.fn();
vi.mock("../../api", () => ({
  crapsRoll: (...a: unknown[]) => crapsRoll(...a),
  warPlay: vi.fn(), baccaratPlay: vi.fn(), hlDeal: vi.fn(), hlGuess: vi.fn(),
  bjDeal: vi.fn(), bjAction: vi.fn(), vpDeal: vi.fn(), vpDraw: vi.fn(), vpDouble: vi.fn(),
  roulettePlay: vi.fn(), coinflip: vi.fn(), slotsSpin: vi.fn(), plinkoPlay: vi.fn(),
  minesDeal: vi.fn(), minesReveal: vi.fn(), minesCashout: vi.fn(),
  forfeitGame: vi.fn(() => Promise.resolve({ success: true, forfeited: false })),
  requestWalletRefresh: vi.fn(),
}));

const CRAPS_TABLE: Station = {
  id: "craps1", label: "Craps", emoji: "🎲", screen: "craps" as Station["screen"],
  x: 3, z: -4, floor: 0, ry: 0, kind: "table", color: 0xd6a33d,
};

function mount() {
  const scene = { showCrapsBets: vi.fn(), rollDice: vi.fn(), clearTableCards: vi.fn(), clearTableFocus: vi.fn(), setPlayingStation: vi.fn() };
  const timers: (() => void)[] = [];
  let g!: ReturnType<typeof useInWorldGames>;
  function Probe() {
    g = useInWorldGames({
      sceneRef: { current: scene } as never,
      youRef: { current: "me" } as never,
      later: (fn: () => void) => { timers.push(fn); return 0; },
      sendFloorMsg: () => {},
    });
    return null;
  }
  render(<Probe />);
  act(() => { g.setInWorld(CRAPS_TABLE); });
  return {
    scene, timers,
    get g() { return g; },
    /** Run every settle timer queued so far (the post-dice-roll payout). */
    settle: () => act(() => { timers.splice(0).forEach((fn) => fn()); }),
  };
}

beforeEach(() => {
  crapsRoll.mockReset();
  crapsRoll.mockResolvedValue({
    success: true, dice: [5, 6], total: 11, wagered: 400, net: 1200,
    results: [
      { type: "yo", label: "Yo (11)", amount: 100, multiplier: 16, payout: 1600, won: true },
      { type: "under", label: "Under 7", amount: 300, multiplier: 0, payout: 0, won: false },
    ],
  });
});

describe("in-world craps: multi-bet layout", () => {
  it("rolls every chipped spot in ONE request, summing repeat presses", async () => {
    const h = mount();
    act(() => { h.g.setTableBet(100); });
    act(() => { h.g.placeCrapsBet("under"); });
    act(() => { h.g.placeCrapsBet("under"); }); // pressing the bet stacks it
    act(() => { h.g.placeCrapsBet("under"); });
    act(() => { h.g.placeCrapsBet("yo"); });
    expect(h.g.crapsBets).toEqual({ under: 300, yo: 100 });
    expect(h.g.crapsTotal).toBe(400);

    await act(async () => { await h.g.rollCraps(); });
    expect(crapsRoll).toHaveBeenCalledTimes(1);
    expect(crapsRoll).toHaveBeenCalledWith({ under: 300, yo: 100 });
  });

  it("chips at the size showing when each spot was placed, not the latest", () => {
    const h = mount();
    act(() => { h.g.setTableBet(100); });
    act(() => { h.g.placeCrapsBet("field"); });
    act(() => { h.g.setTableBet(5000); });
    act(() => { h.g.placeCrapsBet("seven"); });
    expect(h.g.crapsBets).toEqual({ field: 100, seven: 5000 });
  });

  it("takes a single spot back down without touching the rest", () => {
    const h = mount();
    act(() => { h.g.setTableBet(250); });
    act(() => { h.g.placeCrapsBet("snake"); });
    act(() => { h.g.placeCrapsBet("boxcars"); });
    act(() => { h.g.clearCrapsSpot("snake"); });
    expect(h.g.crapsBets).toEqual({ boxcars: 250 });
    act(() => { h.g.clearCrapsBets(); });
    expect(h.g.crapsBets).toEqual({});
    expect(h.g.crapsTotal).toBe(0);
  });

  it("refuses to roll an empty layout instead of wagering nothing", async () => {
    const h = mount();
    await act(async () => { await h.g.rollCraps(); });
    expect(crapsRoll).not.toHaveBeenCalled();
  });

  it("names every winning spot in the result and clears the layout", async () => {
    const h = mount();
    act(() => { h.g.setTableBet(100); });
    act(() => { h.g.placeCrapsBet("yo"); });
    act(() => { h.g.placeCrapsBet("under"); });
    await act(async () => { await h.g.rollCraps(); });
    // Layout stays on the felt while the dice are in the air.
    expect(h.g.crapsBets).not.toEqual({});
    h.settle();
    expect(h.g.tableMsg).toContain("5 + 6 = 11");
    expect(h.g.tableMsg).toContain("Yo (11) 16×");
    expect(h.g.tableMsg).not.toContain("Under 7"); // losers aren't listed
    // Paid and gone — the next roll must not silently re-stake it.
    expect(h.g.crapsBets).toEqual({});
  });

  it("says so plainly when the whole layout misses", async () => {
    crapsRoll.mockResolvedValue({
      success: true, dice: [3, 4], total: 7, wagered: 200, net: -200,
      results: [{ type: "snake", label: "Snake Eyes", amount: 200, multiplier: 0, payout: 0, won: false }],
    });
    const h = mount();
    act(() => { h.g.setTableBet(200); });
    act(() => { h.g.placeCrapsBet("snake"); });
    await act(async () => { await h.g.rollCraps(); });
    h.settle();
    expect(h.g.tableMsg).toContain("no spots hit");
    expect(h.g.tableMsg).toContain("-200");
  });

  it("paints the chip stacks on the felt as spots are placed and cleared", () => {
    const h = mount();
    act(() => { h.g.setTableBet(100); });
    act(() => { h.g.placeCrapsBet("field"); });
    const laid = h.scene.showCrapsBets.mock.calls[h.scene.showCrapsBets.mock.calls.length - 1];
    expect(laid[0]).toBe(CRAPS_TABLE.x);
    expect(laid[3]).toEqual([expect.objectContaining({ amount: 100 })]);
    act(() => { h.g.clearCrapsBets(); });
    const cleared = h.scene.showCrapsBets.mock.calls[h.scene.showCrapsBets.mock.calls.length - 1];
    expect(cleared[3]).toEqual([]);
  });

  it("discards an unrolled layout when you walk away (it was never wagered)", () => {
    const h = mount();
    act(() => { h.g.setTableBet(100); });
    act(() => { h.g.placeCrapsBet("over"); });
    act(() => { h.g.leaveTable(); });
    expect(h.g.crapsBets).toEqual({});
    expect(crapsRoll).not.toHaveBeenCalled();
  });
});
