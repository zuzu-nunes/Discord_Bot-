import { beforeEach, describe, expect, it } from "vitest";
import {
  __resetForTests, getSessionStats, isWagerScreen, netFor, observeBalance,
  resetSession, screenLabel, sessionLines, sessionTotals, subscribeSessionStats,
} from "./sessionStats";

describe("sessionStats", () => {
  beforeEach(() => __resetForTests());

  it("treats the first balance as a baseline, not a swing", () => {
    observeBalance(10_000, "blackjack");
    expect(netFor("blackjack")).toBe(0);
    expect(sessionLines()).toHaveLength(0);
    expect(getSessionStats().startBalance).toBe(10_000);
  });

  it("books each movement against the screen it happened on", () => {
    observeBalance(10_000, "blackjack");
    observeBalance(10_500, "blackjack"); // +500
    observeBalance(10_200, "blackjack"); // -300
    observeBalance(11_200, "slots");     // +1000

    expect(netFor("blackjack")).toBe(200);
    expect(netFor("slots")).toBe(1000);
    const bj = sessionLines().find((l) => l.key === "blackjack")!;
    expect(bj).toMatchObject({ up: 500, down: 300, swings: 2, best: 500, worst: 300 });
  });

  it("ignores sub-unit dust so rounding never registers as a result", () => {
    observeBalance(10_000, "slots");
    observeBalance(10_000.4, "slots");
    expect(sessionLines()).toHaveLength(0);
    // …but the balance itself still tracks.
    expect(getSessionStats().balance).toBe(10_000.4);
  });

  it("separates gambling P&L from bank/shop movement in the totals", () => {
    observeBalance(10_000, "blackjack");
    observeBalance(9_000, "blackjack");  // -1000 at the table
    observeBalance(14_000, "bank");      // +5000 withdrawn from the bank

    const t = sessionTotals();
    expect(t.gamesNet).toBe(-1000);      // the bank move is not a game result
    expect(t.walletChange).toBe(4000);   // …but the wallet really did go up
    expect(t.gamesPlayed).toBe(1);
    expect(t.worst).toBe(1000);
  });

  it("sorts the breakdown by the size of the swing", () => {
    observeBalance(10_000, "slots");
    observeBalance(10_100, "slots");   // +100
    observeBalance(5_100, "roulette"); // -5000
    expect(sessionLines().map((l) => l.key)).toEqual(["roulette", "slots"]);
  });

  it("re-baselines on reset instead of replaying the whole wallet", () => {
    observeBalance(10_000, "slots");
    observeBalance(12_000, "slots");
    resetSession();
    expect(sessionLines()).toHaveLength(0);
    expect(sessionTotals().walletChange).toBe(0);
    observeBalance(12_500, "slots");
    expect(netFor("slots")).toBe(500); // continues from the reset point, not 10_000
  });

  it("notifies subscribers and stops after unsubscribe", () => {
    let hits = 0;
    const off = subscribeSessionStats(() => { hits += 1; });
    observeBalance(10_000, "slots");
    observeBalance(10_400, "slots");
    expect(hits).toBe(2);
    off();
    observeBalance(10_900, "slots");
    expect(hits).toBe(2);
  });

  it("classifies wager screens apart from utility screens", () => {
    expect(isWagerScreen("blackjack")).toBe(true);
    expect(isWagerScreen("lottery")).toBe(true); // no players flag, still a wager
    expect(isWagerScreen("bank")).toBe(false);
    expect(isWagerScreen("shop")).toBe(false);
  });

  it("labels every screen it can be asked about, tile or not", () => {
    expect(screenLabel("blackjack").title).toBe("Blackjack");
    expect(screenLabel("home").title).toBe("Home");
    expect(screenLabel("totally-unknown")).toEqual({ title: "totally-unknown", emoji: "•" });
  });
});
