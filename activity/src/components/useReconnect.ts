import { useCallback, useEffect, useRef, useState } from "react";

/** Auto-reconnect for the WebSocket multiplayer games.
 *
 * Mobile sockets drop constantly (a backgrounded tab in a VC kills the
 * connection). Without this every game's `onclose` dumps the player straight
 * back to the join/stake screen mid-match. Because the server now rebinds a
 * reconnecting socket to the player's existing seat (by Discord uid), simply
 * re-running the game's `connect()` after a transient drop restores the seat.
 *
 * Wiring (3 touch-points per game):
 *   const rc = useReconnect(connect, () => setJoined(false));
 *   ws.onmessage = (ev) => { const data = JSON.parse(ev.data); rc.onMessage(data); ... }
 *   ws.onclose   = () => { wsRef.current = null; if (!rc.onClose()) setJoined(false); }
 *   // before any user-initiated leave / on unmount:  rc.markLeaving()
 *   {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
 */
export function useReconnect(connect: () => void, onGiveUp: () => void) {
  const connectRef = useRef(connect);
  connectRef.current = connect;
  const giveUpRef = useRef(onGiveUp);
  giveUpRef.current = onGiveUp;

  const [reconnecting, setReconnecting] = useState(false);
  const leavingRef = useRef(false);     // user chose to leave / component unmounting
  const activeRef = useRef(false);      // joined successfully at least once
  const awaitingRef = useRef(false);    // mid-rejoin, waiting for the first state frame
  const attemptsRef = useRef(0);
  const timerRef = useRef<number | null>(null);

  const MAX_ATTEMPTS = 6;

  const clearTimer = () => {
    if (timerRef.current != null) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  };

  const giveUp = useCallback(() => {
    clearTimer();
    awaitingRef.current = false;
    attemptsRef.current = MAX_ATTEMPTS;
    setReconnecting(false);
    giveUpRef.current();
  }, []);

  const schedule = useCallback(() => {
    if (attemptsRef.current >= MAX_ATTEMPTS) {
      giveUp();
      return;
    }
    attemptsRef.current += 1;
    awaitingRef.current = true;
    setReconnecting(true);
    const delay = Math.min(1000 * 2 ** (attemptsRef.current - 1), 6000);
    timerRef.current = window.setTimeout(() => connectRef.current(), delay);
  }, [giveUp]);

  /** Feed every parsed server message here. A state frame clears the overlay;
   * an error while we're mid-rejoin means the seat is gone — stop retrying. */
  const onMessage = useCallback(
    (data: unknown) => {
      const isError = !!data && typeof data === "object" && (data as { type?: string }).type === "error";
      if (isError) {
        if (awaitingRef.current) giveUp();
        return;
      }
      activeRef.current = true;
      awaitingRef.current = false;
      attemptsRef.current = 0;
      setReconnecting(false);
    },
    [giveUp],
  );

  /** Call from ws.onclose. Returns true if a reconnect was scheduled (so the
   * caller should NOT drop the player to the join screen). */
  const onClose = useCallback((): boolean => {
    if (leavingRef.current || !activeRef.current) return false;
    schedule();
    return true;
  }, [schedule]);

  /** Mark the session as intentionally ending (user pressed Leave / unmount),
   * so the imminent socket close doesn't trigger a reconnect. */
  const markLeaving = useCallback(() => {
    leavingRef.current = true;
    clearTimer();
  }, []);

  useEffect(() => () => clearTimer(), []);

  return { reconnecting, onMessage, onClose, markLeaving };
}
