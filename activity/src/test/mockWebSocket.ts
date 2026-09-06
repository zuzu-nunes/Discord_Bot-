import { act } from "@testing-library/react";
import { vi } from "vitest";

/** A stand-in for the browser WebSocket that lets a test drive a game's socket:
 * inspect what the client SENT (join payloads, actions) and push server frames
 * (`receive`) or simulate a drop (`serverClose`). Install it before rendering a
 * WS game component with `installMockWebSocket()`. */
export class MockWebSocket {
  static instances: MockWebSocket[] = [];
  static last(): MockWebSocket {
    return MockWebSocket.instances[MockWebSocket.instances.length - 1];
  }
  static reset() {
    MockWebSocket.instances = [];
  }

  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSING = 2;
  static readonly CLOSED = 3;

  url: string;
  readyState = MockWebSocket.CONNECTING;
  sent: string[] = [];
  onopen: ((ev?: unknown) => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  onclose: ((ev?: unknown) => void) | null = null;
  onerror: ((ev?: unknown) => void) | null = null;

  constructor(url: string) {
    this.url = url;
    MockWebSocket.instances.push(this);
  }

  // ── WebSocket API the client uses ──────────────────────────────────────
  send(data: string) {
    this.sent.push(data);
  }
  close() {
    if (this.readyState === MockWebSocket.CLOSED) return;
    this.readyState = MockWebSocket.CLOSED;
    act(() => this.onclose?.({}));
  }

  // ── test drivers ───────────────────────────────────────────────────────
  /** Fire onopen (the client then sends its join payload). */
  open() {
    this.readyState = MockWebSocket.OPEN;
    act(() => this.onopen?.({}));
  }
  /** Deliver a server message (object is JSON-stringified for the client). */
  receive(obj: unknown) {
    act(() => this.onmessage?.({ data: JSON.stringify(obj) }));
  }
  /** Simulate the connection dropping from the server side. */
  serverClose() {
    this.readyState = MockWebSocket.CLOSED;
    act(() => this.onclose?.({}));
  }

  /** Parsed view of everything the client has sent so far. */
  sentMessages(): Record<string, unknown>[] {
    return this.sent.map((s) => JSON.parse(s));
  }
}

// Install a plain FUNCTION as the global `WebSocket` (not the class itself).
// The game components are JSX/Babel-compiled and mis-handle `new <class>` for a
// stubbed global ("class constructor cannot be invoked without new"); a function
// that simply returns `new MockWebSocket(url)` is safe whether the transpiled
// call site uses `new` or not, and `new fn()` adopts the returned instance.
function WebSocketShim(url: string): MockWebSocket {
  return new MockWebSocket(url);
}
WebSocketShim.CONNECTING = MockWebSocket.CONNECTING;
WebSocketShim.OPEN = MockWebSocket.OPEN;
WebSocketShim.CLOSING = MockWebSocket.CLOSING;
WebSocketShim.CLOSED = MockWebSocket.CLOSED;

export function installMockWebSocket(): typeof MockWebSocket {
  MockWebSocket.reset();
  vi.stubGlobal("WebSocket", WebSocketShim);
  return MockWebSocket;
}
