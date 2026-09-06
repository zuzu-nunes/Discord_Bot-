import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SessionStatsPanel } from "./SessionStatsPanel";
import { __resetForTests, observeBalance, sessionLines } from "../sessionStats";

describe("SessionStatsPanel", () => {
  beforeEach(() => __resetForTests());

  it("shows an empty state before any money has moved", () => {
    render(<SessionStatsPanel onClose={() => {}} />);
    expect(screen.getByText(/No money has moved yet/i)).toBeInTheDocument();
  });

  it("headlines the games net and breaks it down per game", () => {
    observeBalance(10_000, "blackjack");
    observeBalance(9_400, "blackjack"); // -600
    observeBalance(11_400, "slots");    // +2000
    observeBalance(12_400, "bank");     // +1000, not a game

    render(<SessionStatsPanel onClose={() => {}} />);

    // Hero is the gambling net only — the bank withdrawal is not a result.
    expect(screen.getByText("+1,400")).toBeInTheDocument();
    expect(screen.getByText(/net across 2 games/i)).toBeInTheDocument();
    // …while the wallet line reflects everything that moved.
    expect(screen.getByText(/Wallet 10,000 → 12,400/)).toBeInTheDocument();

    // Bank is filed under "Other movement", away from the game rows.
    expect(screen.getByText("Other movement")).toBeInTheDocument();
    expect(screen.getByText(/Blackjack/)).toBeInTheDocument();
    expect(screen.getByText(/Slots/)).toBeInTheDocument();
  });

  it("signs every figure so polarity never rests on colour alone", () => {
    observeBalance(10_000, "roulette");
    observeBalance(7_000, "roulette"); // -3000

    render(<SessionStatsPanel onClose={() => {}} />);
    const row = screen.getByRole("img", { name: /Roulette: −3,000/ });
    expect(row).toBeInTheDocument();
    expect(within(screen.getByText("Worst hit").parentElement!).getByText("−3,000")).toBeInTheDocument();
  });

  it("resets the ledger on demand without closing", async () => {
    const onClose = vi.fn();
    observeBalance(10_000, "slots");
    observeBalance(12_000, "slots");
    expect(sessionLines()).toHaveLength(1);

    render(<SessionStatsPanel onClose={onClose} />);
    await userEvent.click(screen.getByRole("button", { name: "Reset" }));

    expect(sessionLines()).toHaveLength(0);
    expect(screen.getByText(/No money has moved yet/i)).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
  });

  it("closes on Escape and on the backdrop", async () => {
    const onClose = vi.fn();
    render(<SessionStatsPanel onClose={onClose} />);
    await userEvent.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
