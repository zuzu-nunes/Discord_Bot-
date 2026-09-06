import { useEffect, useRef, useState } from "react";
import { getBalance } from "../api";
import type { Session } from "../discord";
import { SessionStatsPanel } from "./SessionStatsPanel";
import { isWagerScreen, netFor, observeBalance, subscribeSessionStats } from "../sessionStats";

const POLL_MS = 30_000;

/** Always-visible wallet balance, fixed in the bottom-left corner of every
 * screen. Updates four ways:
 *  - instantly, via the "wallet:balance" event api.ts broadcasts whenever a
 *    response carries a new wallet total (covers every HTTP game action);
 *  - on "wallet:refresh" (coalesced), an authoritative re-fetch fired by
 *    WebSocket games the instant the server settles money (their payloads carry
 *    only a net delta, not an absolute total);
 *  - a slow poll (catch-all);
 *  - on tab refocus.
 * A "wallet:pending" event attaches a small +/- chip showing money committed to
 * an in-progress game that hasn't reconciled into the total yet. The chip is
 * cleared on game resolution and whenever the screen changes.
 * Pulses green/red when the number moves so wins/losses register at a glance.
 *
 * Every balance it sees is also fed to the session ledger (sessionStats.ts) —
 * this is the ONLY feed, which is why the running P&L needs no per-game wiring.
 * Alongside sits a session meter showing the current game's net, and clicking
 * the pill opens the full breakdown. */
export function WalletPill({ session, screen }: { session: Session; screen: string }) {
  const [balance, setBalance] = useState<number | null>(null);
  const [pulse, setPulse] = useState<"up" | "down" | null>(null);
  const [pending, setPending] = useState<number | null>(null);
  const [panel, setPanel] = useState(false);
  const [sessionNet, setSessionNet] = useState(0);
  const prevRef = useRef<number | null>(null);
  const pulseTimer = useRef<number | null>(null);
  const refreshTimer = useRef<number | null>(null);
  // The mount effect's listeners live for the life of the pill, so they can't
  // close over `screen` — they read it here instead.
  const screenRef = useRef(screen);
  screenRef.current = screen;

  function apply(next: number, attributeTo?: string) {
    const prev = prevRef.current;
    prevRef.current = next;
    setBalance(next);
    observeBalance(next, attributeTo ?? screenRef.current);
    if (prev !== null && next !== prev) {
      setPulse(next > prev ? "up" : "down");
      if (pulseTimer.current) window.clearTimeout(pulseTimer.current);
      pulseTimer.current = window.setTimeout(() => setPulse(null), 900);
    }
  }

  /** `attributeTo` books whatever this fetch reveals against a specific screen.
   * Only the screen-change reconciliation passes it (with the screen just left),
   * so money settled on the way out lands on the game that settled it. */
  function refresh(attributeTo?: string) {
    getBalance(session.userId)
      .then((b) => apply(b.currency, attributeTo))
      .catch(() => {});
  }

  // Coalesce bursts of wallet:refresh (a settle can trigger several) into one
  // fetch so we never hammer the endpoint.
  function scheduleRefresh() {
    if (refreshTimer.current) return;
    refreshTimer.current = window.setTimeout(() => {
      refreshTimer.current = null;
      refresh();
    }, 350);
  }

  useEffect(() => {
    refresh();
    const onPush = (e: Event) => apply((e as CustomEvent<number>).detail);
    const onRefresh = () => scheduleRefresh();
    const onPending = (e: Event) => setPending((e as CustomEvent<number | null>).detail);
    const onVis = () => {
      if (!document.hidden) refresh();
    };
    const poll = window.setInterval(refresh, POLL_MS);
    const unsub = subscribeSessionStats(() => setSessionNet(netFor(screenRef.current)));
    window.addEventListener("wallet:balance", onPush);
    window.addEventListener("wallet:refresh", onRefresh);
    window.addEventListener("wallet:pending", onPending);
    document.addEventListener("visibilitychange", onVis);
    return () => {
      window.clearInterval(poll);
      unsub();
      window.removeEventListener("wallet:balance", onPush);
      window.removeEventListener("wallet:refresh", onRefresh);
      window.removeEventListener("wallet:pending", onPending);
      document.removeEventListener("visibilitychange", onVis);
      if (pulseTimer.current) window.clearTimeout(pulseTimer.current);
      if (refreshTimer.current) window.clearTimeout(refreshTimer.current);
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Changing screens clears any stale pending chip (a game can't be in progress
  // for us once we've navigated away) and reconciles the balance — this catches
  // money settled on leave, e.g. cashing a poker/xtreme stack back to the wallet,
  // which is why that fetch is attributed to the screen we're leaving.
  const leavingRef = useRef(screen);
  useEffect(() => {
    const left = leavingRef.current;
    leavingRef.current = screen;
    setPending(null);
    setSessionNet(netFor(screen));
    refresh(left);
  }, [screen]); // eslint-disable-line react-hooks/exhaustive-deps

  // The meter is for "am I up or down at this table" — meaningless on the bank
  // or the shop, where money moves because you told it to.
  const showMeter = isWagerScreen(screen) && sessionNet !== 0;

  return (
    <>
      <div className="wallet-dock">
        <button
          className={`wallet-pill${pulse ? ` ${pulse}` : ""}`}
          title="Wallet balance — click for session stats"
          aria-label="Wallet balance and session stats"
          onClick={() => { refresh(); setPanel(true); }}
        >
          💰 {balance === null ? "…" : balance.toLocaleString()}
          {pending != null && pending !== 0 && (
            <span
              className={`wallet-pending ${pending > 0 ? "up" : "down"}`}
              title="Pending result for the game in progress"
            >
              {pending > 0 ? "+" : "−"}{Math.abs(pending).toLocaleString()}
            </span>
          )}
        </button>
        {showMeter && (
          <button
            className={`session-meter ${sessionNet > 0 ? "up" : "down"}`}
            title="Your net on this game since the arcade opened — click for the full breakdown"
            aria-label={`Session net on this game: ${sessionNet > 0 ? "up" : "down"} ${Math.abs(sessionNet).toLocaleString()}`}
            onClick={() => setPanel(true)}
          >
            <span aria-hidden>{sessionNet > 0 ? "▲" : "▼"}</span>
            {sessionNet > 0 ? "+" : "−"}{Math.abs(Math.round(sessionNet)).toLocaleString()}
          </button>
        )}
      </div>
      {panel && <SessionStatsPanel onClose={() => setPanel(false)} />}
    </>
  );
}
