import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { useReconnect } from "./useReconnect";

describe("useReconnect", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  function setup() {
    const connect = vi.fn();
    const giveUp = vi.fn();
    const hook = renderHook(() => useReconnect(connect, giveUp));
    return { connect, giveUp, hook };
  }

  it("does not reconnect a drop before the player ever joined", () => {
    const { connect, hook } = setup();
    // onClose before any state frame → not an active session.
    let scheduled = true;
    act(() => { scheduled = hook.result.current.onClose(); });
    expect(scheduled).toBe(false);
    expect(hook.result.current.reconnecting).toBe(false);
    expect(connect).not.toHaveBeenCalled();
  });

  it("schedules a reconnect after an unexpected drop once joined", () => {
    const { connect, hook } = setup();
    act(() => hook.result.current.onMessage({ phase: "lobby" })); // joined
    let scheduled = false;
    act(() => { scheduled = hook.result.current.onClose(); });
    expect(scheduled).toBe(true);
    expect(hook.result.current.reconnecting).toBe(true);
    expect(connect).not.toHaveBeenCalled(); // deferred
    act(() => vi.advanceTimersByTime(1000));
    expect(connect).toHaveBeenCalledTimes(1); // first backoff step
  });

  it("clears the overlay when a fresh state frame arrives after reconnect", () => {
    const { hook } = setup();
    act(() => hook.result.current.onMessage({ phase: "lobby" }));
    act(() => { hook.result.current.onClose(); });
    expect(hook.result.current.reconnecting).toBe(true);
    act(() => hook.result.current.onMessage({ phase: "playing" }));
    expect(hook.result.current.reconnecting).toBe(false);
  });

  it("gives up (and stops the overlay) if the rejoin is rejected with an error", () => {
    const { giveUp, hook } = setup();
    act(() => hook.result.current.onMessage({ phase: "lobby" }));
    act(() => { hook.result.current.onClose(); }); // now awaiting rejoin
    act(() => hook.result.current.onMessage({ type: "error", error: "Game in progress" }));
    expect(giveUp).toHaveBeenCalledTimes(1);
    expect(hook.result.current.reconnecting).toBe(false);
  });

  it("does NOT reconnect after the user intentionally leaves", () => {
    const { connect, hook } = setup();
    act(() => hook.result.current.onMessage({ phase: "lobby" }));
    act(() => hook.result.current.markLeaving());
    let scheduled = true;
    act(() => { scheduled = hook.result.current.onClose(); });
    expect(scheduled).toBe(false);
    act(() => vi.advanceTimersByTime(10_000));
    expect(connect).not.toHaveBeenCalled();
  });

  it("gives up after exhausting the attempt budget", () => {
    const { giveUp, hook } = setup();
    act(() => hook.result.current.onMessage({ phase: "lobby" }));
    // Each cycle: close schedules an attempt, timer fires connect, socket
    // closes again without ever delivering a state frame.
    for (let i = 0; i < 6; i++) {
      act(() => { hook.result.current.onClose(); });
      act(() => vi.advanceTimersByTime(6000));
    }
    // 7th close should exceed MAX_ATTEMPTS and give up.
    act(() => { hook.result.current.onClose(); });
    expect(giveUp).toHaveBeenCalled();
    expect(hook.result.current.reconnecting).toBe(false);
  });
});
