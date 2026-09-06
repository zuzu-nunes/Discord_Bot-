import { useEffect, useRef } from "react";
import { requestWalletRefresh, setWalletPending } from "./api";

/** Wallet-pill syncing for a WebSocket game.
 *
 * Call the returned `sync(pending, settleMarker)` from the game's `ws.onmessage`
 * after parsing each state frame:
 *  - `pending` — the player's signed wager currently in play (negative = stake
 *    at risk, positive = a running tally not yet banked), or null/0 when nothing
 *    is on the line. Drives the little +/- chip on the pill.
 *  - `settleMarker` — a value that CHANGES whenever the server has just moved
 *    the player's money (e.g. a settle audit id, or "over" at game end). Each
 *    new marker fires one authoritative pill refresh; the server credits before
 *    broadcasting, so the follow-up fetch is accurate.
 *
 * The pending chip is cleared automatically when the game screen unmounts. */
export function useWalletSync() {
  const lastSettle = useRef<string | null>(null);
  useEffect(() => () => setWalletPending(null), []);
  return (pending: number | null, settleMarker: string | null) => {
    setWalletPending(pending && pending !== 0 ? pending : null);
    if (settleMarker && settleMarker !== lastSettle.current) {
      lastSettle.current = settleMarker;
      requestWalletRefresh();
    }
  };
}
