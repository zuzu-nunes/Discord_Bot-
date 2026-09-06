import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { InviteButton } from "./InviteButton";
import * as discord from "../discord";
import type { Session } from "../discord";

function session(over: Partial<Session>): Session {
  return {
    accessToken: "",
    userId: "1",
    username: "tester",
    instanceId: "i",
    guildId: null,
    mock: false,
    ...over,
  };
}

describe("InviteButton (server-only gating)", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("renders nothing outside a server (real session, no guildId)", () => {
    const { container } = render(<InviteButton session={session({ mock: false, guildId: null })} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("shows a disabled-style hint in mock/dev mode without calling the SDK", () => {
    const spy = vi.spyOn(discord, "inviteToActivity");
    render(<InviteButton session={session({ mock: true, guildId: null })} />);
    fireEvent.click(screen.getByRole("button", { name: /invite/i }));
    expect(screen.getByText(/Available inside Discord/i)).toBeInTheDocument();
    expect(spy).not.toHaveBeenCalled(); // never hits the SDK in dev
  });

  it("opens the native invite dialog when in a server voice channel", async () => {
    const spy = vi.spyOn(discord, "inviteToActivity").mockResolvedValue({ ok: true });
    render(<InviteButton session={session({ mock: false, guildId: "guild-123" })} />);
    fireEvent.click(screen.getByRole("button", { name: /invite/i }));
    await waitFor(() => expect(spy).toHaveBeenCalledTimes(1));
  });

  it("surfaces a reason when the invite is rejected", async () => {
    vi.spyOn(discord, "inviteToActivity").mockResolvedValue({
      ok: false,
      reason: "You don't have permission to create invites in this channel.",
    });
    render(<InviteButton session={session({ mock: false, guildId: "guild-123" })} />);
    fireEvent.click(screen.getByRole("button", { name: /invite/i }));
    await waitFor(() =>
      expect(screen.getByText(/don't have permission/i)).toBeInTheDocument(),
    );
  });
});
