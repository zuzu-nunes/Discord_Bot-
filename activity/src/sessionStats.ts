// Per-session profit/loss ledger.
//
// Every authoritative wallet balance the WalletPill sees is fed through
// `observeBalance()`; the difference from the previous observation is one
// "swing", attributed to whichever screen the player was on. That one hook
// covers the whole arcade — HTTP games (whose responses carry a new balance),
// WebSocket games (which fire a wallet refresh the moment the server settles),
// the bank, the shop — with no per-game instrumentation to keep in sync.
//
// What it is NOT: a hand/round counter. A game that debits a stake and credits
// a payout in two separate movements shows up as two swings, so `swings` is
// labelled as balance movements, never as rounds played. `net` is exact.
//
// Lives for the session: persisted to sessionStorage so a reload inside the
// same launch keeps the running total, and gone when the Activity is closed.
// (Discord's embedded webview partitions storage per client, so treat a
// disappearing session as normal, not as a bug.)

import type { Screen } from "./App";
import { TILES } from "./gameTiles";

export interface GameLine {
  /** Screen key the movements were attributed to. */
  key: string;
  /** Signed sum of every movement. */
  net: number;
  /** Sum of the positive movements, and of the negative ones (as a positive). */
  up: number;
  down: number;
  /** Count of balance movements — see the note above: not rounds. */
  swings: number;
  /** Largest single gain, and largest single loss (stored positive). */
  best: number;
  worst: number;
  firstAt: number;
  lastAt: number;
}

export interface SessionStats {
  startedAt: number;
  /** First balance observed this session, and the most recent one. */
  startBalance: number | null;
  balance: number | null;
  games: Record<string, GameLine>;
}

const STORE_KEY = "activity-session-stats";
/** Movements smaller than this are ignored — rounding dust, never a result. */
const MIN_MOVEMENT = 1;

// Screens that don't carry a `players` flag on their tile but still move
// gambling money, so they belong in the games half of the breakdown.
const EXTRA_WAGER_SCREENS = new Set<string>(["lottery"]);

const TILE_BY_KEY = new Map(TILES.map((t) => [t.key as string, t]));

// Screens with no Home tile of their own still need a name if money moves there.
const EXTRA_LABELS: Record<string, { title: string; emoji: string }> = {
  home: { title: "Home", emoji: "🏠" },
  admin: { title: "Admin", emoji: "🛠️" },
  gamecontrol: { title: "Game Control", emoji: "🎛️" },
  health: { title: "Service Health", emoji: "🩺" },
  overwatchquiz: { title: "Overwatch Quiz", emoji: "🧠" },
  fortnitequiz: { title: "Fortnite Quiz", emoji: "🧩" },
};

/** Display name + emoji for a screen key, for the breakdown rows. */
export function screenLabel(key: string): { title: string; emoji: string } {
  const tile = TILE_BY_KEY.get(key);
  if (tile) return { title: tile.title, emoji: tile.emoji };
  return EXTRA_LABELS[key] ?? { title: key, emoji: "•" };
}

/** True for screens where money moving means a wager was resolved, as opposed
 *  to the bank/shop moving money around at the player's request. Drives the
 *  in-game session meter (shown on games only) and the breakdown grouping. */
export function isWagerScreen(key: string): boolean {
  if (EXTRA_WAGER_SCREENS.has(key)) return true;
  return TILE_BY_KEY.get(key)?.players !== undefined;
}

function emptyLine(key: string, at: number): GameLine {
  return { key, net: 0, up: 0, down: 0, swings: 0, best: 0, worst: 0, firstAt: at, lastAt: at };
}

function freshStats(): SessionStats {
  return { startedAt: Date.now(), startBalance: null, balance: null, games: {} };
}

function load(): SessionStats {
  try {
    const raw = sessionStorage.getItem(STORE_KEY);
    if (!raw) return freshStats();
    const parsed = JSON.parse(raw) as SessionStats;
    if (!parsed || typeof parsed !== "object" || !parsed.games) return freshStats();
    return parsed;
  } catch {
    return freshStats();
  }
}

let stats: SessionStats = load();
// The previous observation, used to derive each movement. Deliberately NOT
// persisted: after a reload the first observation must re-baseline, or a gap
// spanning minutes of play elsewhere would land as one giant bogus swing.
let lastSeen: number | null = null;

const listeners = new Set<() => void>();

function persist() {
  try {
    sessionStorage.setItem(STORE_KEY, JSON.stringify(stats));
  } catch {
    /* storage full or blocked — the in-memory ledger still works */
  }
}

function emit() {
  persist();
  for (const fn of listeners) {
    try {
      fn();
    } catch {
      /* a bad subscriber must not stop the others */
    }
  }
}

/** Feed the ledger an authoritative wallet balance. `screen` is the screen the
 *  movement should be booked against — normally where the player is now, but
 *  the reconciliation fetch fired by a screen change passes the screen they
 *  just LEFT, so money settled on the way out (cashing a poker stack, say)
 *  lands on the right game. */
export function observeBalance(balance: number, screen: string): void {
  if (!Number.isFinite(balance)) return;
  const at = Date.now();
  if (stats.startBalance === null) stats.startBalance = balance;
  stats.balance = balance;

  const prev = lastSeen;
  lastSeen = balance;
  const delta = prev === null ? 0 : balance - prev;
  if (Math.abs(delta) < MIN_MOVEMENT) {
    emit();
    return;
  }

  const line = stats.games[screen] ?? (stats.games[screen] = emptyLine(screen, at));
  line.net += delta;
  line.swings += 1;
  line.lastAt = at;
  if (delta > 0) {
    line.up += delta;
    line.best = Math.max(line.best, delta);
  } else {
    line.down += -delta;
    line.worst = Math.max(line.worst, -delta);
  }
  emit();
}

export function getSessionStats(): SessionStats {
  return stats;
}

/** Net for one screen — what the in-game session meter shows. */
export function netFor(screen: Screen | string): number {
  return stats.games[screen]?.net ?? 0;
}

/** Every line with at least one movement, biggest swing first. */
export function sessionLines(): GameLine[] {
  return Object.values(stats.games)
    .filter((l) => l.swings > 0)
    .sort((a, b) => Math.abs(b.net) - Math.abs(a.net) || b.lastAt - a.lastAt);
}

/** Session totals across the wager screens only (the gambling P&L), plus the
 *  overall wallet change, which also includes bank/shop movement. */
export function sessionTotals() {
  const lines = sessionLines();
  const wagered = lines.filter((l) => isWagerScreen(l.key));
  const sum = (ls: GameLine[], pick: (l: GameLine) => number) =>
    ls.reduce((n, l) => n + pick(l), 0);
  return {
    gamesNet: sum(wagered, (l) => l.net),
    gamesUp: sum(wagered, (l) => l.up),
    gamesDown: sum(wagered, (l) => l.down),
    swings: sum(wagered, (l) => l.swings),
    best: wagered.reduce((n, l) => Math.max(n, l.best), 0),
    worst: wagered.reduce((n, l) => Math.max(n, l.worst), 0),
    gamesPlayed: wagered.length,
    walletChange:
      stats.balance !== null && stats.startBalance !== null
        ? stats.balance - stats.startBalance
        : 0,
  };
}

/** Wipe the ledger and re-baseline off the balance we're currently showing, so
 *  "reset" means "from here", not "from an unknown number". */
export function resetSession(): void {
  const balance = stats.balance;
  stats = freshStats();
  stats.startBalance = balance;
  stats.balance = balance;
  lastSeen = balance;
  emit();
}

export function subscribeSessionStats(fn: () => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

/** Test seam — drops both the ledger and the baseline. */
export function __resetForTests(): void {
  stats = freshStats();
  lastSeen = null;
  try {
    sessionStorage.removeItem(STORE_KEY);
  } catch {
    /* ignore */
  }
}
