import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { Home } from "./Home";
import type { Session } from "../discord";

// Home fans out to half a dozen endpoints on mount. Stub the whole client so the
// test can assert WHICH of them a guest is allowed to trigger (answer: none).
const api = vi.hoisted(() => ({
  adminWhoami: vi.fn(async () => ({ is_admin: false })),
  claimDaily: vi.fn(async () => ({ success: true, reward: 100 })),
  getDailyStatus: vi.fn(async () => ({ claimable: true, remaining_seconds: 0 })),
  getEffects: vi.fn(async () => ({ effects: [] })),
  getActiveMultiplayer: vi.fn(async () => ({ games: [] })),
  getDailyChallenge: vi.fn(async () => ({ game: null })),
  getLottery: vi.fn(async () => ({ pot: 1234, next_draw: null, must_win: false })),
}));
vi.mock("../api", () => api);

function session(over: Partial<Session> = {}): Session {
  return {
    accessToken: "t", userId: "42", username: "tester",
    instanceId: "i", guildId: null, mock: false, ...over,
  };
}

const GUEST = session({ userId: "", username: "Guest", guest: true });

describe("Home (signed in)", () => {
  beforeEach(() => vi.clearAllMocks());

  it("loads the player's own state and shows the full grid", async () => {
    render(<Home session={session()} onNavigate={() => {}} />);
    await waitFor(() => expect(api.getEffects).toHaveBeenCalled());
    expect(api.getDailyStatus).toHaveBeenCalled();
    expect(api.getLottery).toHaveBeenCalled();
    expect(screen.getByRole("button", { name: /🎁 Daily/ })).toBeInTheDocument();
    expect(screen.getByText("Blackjack")).toBeInTheDocument();
    expect(screen.getByText(/Signed in as tester/)).toBeInTheDocument();
  });
});

describe("Home (guest)", () => {
  beforeEach(() => vi.clearAllMocks());

  it("makes no personal API calls — a guest has no identity to fetch", async () => {
    render(<Home session={GUEST} onNavigate={() => {}} />);
    await waitFor(() => expect(screen.getByText("About the Bot")).toBeInTheDocument());
    for (const fn of [api.getEffects, api.adminWhoami, api.getDailyStatus,
                      api.getDailyChallenge, api.getActiveMultiplayer, api.getLottery]) {
      expect(fn).not.toHaveBeenCalled();
    }
  });

  it("offers About the Bot and nothing else", () => {
    render(<Home session={GUEST} onNavigate={() => {}} />);
    expect(screen.getByText("About the Bot")).toBeInTheDocument();
    for (const hidden of ["Blackjack", "Bank & Investments", "Shop", "My Profile",
                          "Casino Experience", "Custom Wheel", "Trivia"]) {
      expect(screen.queryByText(hidden)).not.toBeInTheDocument();
    }
  });

  it("drops the personal chrome and explains why", () => {
    render(<Home session={GUEST} onNavigate={() => {}} />);
    expect(screen.queryByRole("button", { name: /🎁/ })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Search games")).not.toBeInTheDocument();
    expect(screen.queryByText("Active effects")).not.toBeInTheDocument();
    expect(screen.getByText(/browsing signed out/i)).toBeInTheDocument();
    expect(screen.getByText(/open the activity from Discord to play/i)).toBeInTheDocument();
  });
});
