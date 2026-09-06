import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { CustomWheel } from "./CustomWheel";
import { installMockWebSocket, MockWebSocket } from "../../test/mockWebSocket";
import type { Session } from "../../discord";
import type { WheelState } from "./types";

function session(over: Partial<Session> = {}): Session {
  return {
    accessToken: "", userId: "1", username: "tester",
    instanceId: "i", guildId: null, mock: true, ...over,
  };
}

/** A joined-lobby state frame. Defaults make the local player the wheelmaster. */
function state(over: Partial<WheelState> = {}): WheelState {
  return {
    type: "state", you: "wh1", master: "wh1", is_master: true,
    players: [{ pid: "wh1", name: "tester", linked: false }],
    items: [{ id: "wi1", label: "Risk" }, { id: "wi2", label: "Trivia" }],
    proposals: [], spin: null, theme: "classic",
    steam_configured: false, you_linked: false,
    saved: [], saved_max: 5, ...over,
  };
}

/** Render, join, and push one state frame — leaves the lobby on screen. */
function enterLobby(over: Partial<WheelState> = {}) {
  render(<CustomWheel session={session()} onBack={() => {}} />);
  fireEvent.click(screen.getByRole("button", { name: /enter the wheel room/i }));
  const ws = MockWebSocket.last();
  ws.open();
  ws.receive(state(over));
  return ws;
}

const SAVE = { id: "ws1", name: "Friday", count: 2, theme: "sakura" as const, saved_at: 1 };

describe("CustomWheel", () => {
  // Braces matter: a hook that RETURNS installMockWebSocket()'s value (the
  // MockWebSocket class) makes vitest treat that class as a teardown callback and
  // call it without `new`.
  beforeEach(() => { installMockWebSocket(); });

  it("shows the landing screen with an Enter button before joining", () => {
    render(<CustomWheel session={session()} onBack={() => {}} />);
    expect(screen.getByText("Custom Wheel")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /enter the wheel room/i })).toBeInTheDocument();
  });

  it("calls onBack from the landing back button", () => {
    const onBack = vi.fn();
    render(<CustomWheel session={session()} onBack={onBack} />);
    fireEvent.click(screen.getByRole("button", { name: /back/i }));
    expect(onBack).toHaveBeenCalledTimes(1);
  });
});

describe("CustomWheel saved wheels", () => {
  beforeEach(() => { installMockWebSocket(); });

  it("sends save_wheel with the typed name", () => {
    const ws = enterLobby();
    fireEvent.change(screen.getByPlaceholderText("Name this wheel…"),
                     { target: { value: "Friday Games" } });
    fireEvent.click(screen.getByRole("button", { name: /save/i }));
    expect(ws.sentMessages()).toContainEqual({ type: "save_wheel", name: "Friday Games" });
  });

  it("falls back to a generated name when none is typed", () => {
    const ws = enterLobby();
    fireEvent.click(screen.getByRole("button", { name: /save/i }));
    expect(ws.sentMessages()).toContainEqual({ type: "save_wheel", name: "Wheel of 2" });
  });

  it("refuses to save with every slot used, unless the name overwrites one", () => {
    const saved = Array.from({ length: 5 }, (_, i) => ({ ...SAVE, id: `ws${i}`, name: `W${i}` }));
    const ws = enterLobby({ saved });
    const nameInput = screen.getByPlaceholderText("Name this wheel…");

    fireEvent.change(nameInput, { target: { value: "Brand New" } });
    fireEvent.click(screen.getByRole("button", { name: /save/i }));
    expect(ws.sentMessages().some((m) => m.type === "save_wheel")).toBe(false);
    expect(screen.getByText(/used all 5 slots/i)).toBeInTheDocument();

    // An existing name overwrites that slot instead of needing a free one.
    fireEvent.change(nameInput, { target: { value: "w2" } });
    fireEvent.click(screen.getByRole("button", { name: /save/i }));
    expect(ws.sentMessages()).toContainEqual({ type: "save_wheel", name: "w2" });
  });

  it("requires a confirming second click before replacing the wheel", () => {
    const ws = enterLobby({ saved: [SAVE] });
    const chip = screen.getByRole("button", { name: /Friday/ });

    fireEvent.click(chip);
    expect(ws.sentMessages().some((m) => m.type === "load_wheel")).toBe(false);
    expect(screen.getByText(/click again to replace/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Replace\?/ }));
    expect(ws.sentMessages()).toContainEqual({ type: "load_wheel", id: "ws1" });
  });

  it("loads straight away when the wheel is empty", () => {
    const ws = enterLobby({ items: [], saved: [SAVE] });
    fireEvent.click(screen.getByRole("button", { name: /Friday/ }));
    expect(ws.sentMessages()).toContainEqual({ type: "load_wheel", id: "ws1" });
  });

  it("lets a guest delete but not load their saves", () => {
    const ws = enterLobby({
      master: "wh2", is_master: false,
      players: [{ pid: "wh1", name: "tester", linked: false },
                { pid: "wh2", name: "host", linked: false }],
      saved: [SAVE],
    });
    expect(screen.getByRole("button", { name: /Friday/ })).toBeDisabled();

    fireEvent.click(screen.getByTitle("Delete “Friday”"));
    expect(ws.sentMessages()).toContainEqual({ type: "delete_wheel", id: "ws1" });
  });

  it("shows an empty-state hint with no saves", () => {
    enterLobby();
    expect(screen.getByText(/nothing saved yet/i)).toBeInTheDocument();
  });
});

describe("CustomWheel duplicate item", () => {
  beforeEach(() => { installMockWebSocket(); });

  it("re-adds an item's label when the wheelmaster hits +", () => {
    const ws = enterLobby();
    fireEvent.click(screen.getByTitle('Add another "Trivia"'));
    expect(ws.sentMessages()).toContainEqual({ type: "add_item", label: "Trivia" });
  });

  it("hides + from non-masters", () => {
    enterLobby({ you: "wh2", is_master: false });
    expect(screen.queryByTitle(/add another/i)).not.toBeInTheDocument();
  });

  it("disables + once the wheel is full", () => {
    const items = Array.from({ length: 30 }, (_, i) => ({ id: `wi${i}`, label: `Item ${i}` }));
    enterLobby({ items });
    expect(screen.getAllByTitle(/wheel is full/i)[0]).toBeDisabled();
  });
});
