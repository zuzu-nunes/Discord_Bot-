import { useCallback, useEffect, useState } from "react";
import { getLottery, type LotteryState } from "../api";

/** Steady poll. The pot moves whenever *anyone* buys a ticket, so a screen
 *  that only fetched on mount showed a number that was wrong within minutes. */
const POLL_MS = 15_000;
/** Across the nightly draw the pot is reset, so poll hard until the server's
 *  `next_draw` rolls forward rather than leaving a stale jackpot on screen. */
const SETTLE_MS = 3_000;

/**
 * Shared live lottery state for the Home teaser and the Lottery screen.
 *
 * Also owns the one-second `now` tick both screens need for the countdown —
 * one timer instead of each screen running its own next to a value that never
 * refreshed.
 */
/** @param enabled Pass false to hold the poll entirely — a signed-out guest has
 *  no identity for `/lottery`, and retrying every 15s would just fail forever. */
export function useLotteryState(userId: string, enabled = true) {
  const [state, setState] = useState<LotteryState | null>(null);
  const [now, setNow] = useState(() => Date.now());

  const refresh = useCallback(() => {
    if (!enabled) return Promise.resolve(null);
    return getLottery(userId).then((s) => { setState(s); return s; });
  }, [userId, enabled]);

  useEffect(() => { refresh().catch(() => {}); }, [refresh]);

  useEffect(() => {
    if (!enabled) return;
    const id = window.setInterval(() => { refresh().catch(() => {}); }, POLL_MS);
    return () => window.clearInterval(id);
  }, [refresh, enabled]);

  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, []);

  // `next_draw` comes from the draw loop's own next_iteration, so it only
  // advances once the draw has actually run — the right signal to stop on.
  const drawPassed = state?.next_draw != null && state.next_draw - now / 1000 <= 0;
  useEffect(() => {
    if (!drawPassed) return;
    const id = window.setInterval(() => { refresh().catch(() => {}); }, SETTLE_MS);
    return () => window.clearInterval(id);
  }, [drawPassed, refresh]);

  return { state, now, refresh };
}
