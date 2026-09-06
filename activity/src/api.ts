// Thin client for the bot's economy API (cogs/activity_api.py), reached through
// the Discord proxy at a relative /api path (one origin, one Cloudflare tunnel).
//
// Real Discord: every request carries the user's Discord access token; the
// server validates it and derives the real user_id from it (the client never
// asserts its own user_id for money-moving calls).
//
// Local dev (mock) mode: no token; the Vite proxy injects the shared secret
// server-side (trusted path), so the client passes its dev user_id in the body
// for writes. See docs/DISCORD_ACTIVITY_PLAN.md §B.

import { getSession } from "./discord";
import type { BuffInfo } from "./components/BuffBanner";

async function authedFetch(path: string, init: RequestInit = {}) {
  const session = getSession();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...((init.headers as Record<string, string>) ?? {}),
  };
  // Real Discord sends the token; mock mode relies on the dev-proxy secret. A
  // guest (standalone web, skipped sign-in) has neither — send no credential at
  // all rather than an empty bearer, so the only routes that answer are the
  // genuinely public ones (/about, /version, …).
  if (!session.mock && !session.guest) {
    headers["Authorization"] = `Bearer ${session.accessToken}`;
  }

  const res = await fetch(`/api${path}`, { ...init, headers });
  if (!res.ok) {
    const detail = await res.text().catch(() => "");
    throw new Error(`API ${path} -> ${res.status} ${detail}`);
  }
  const data = await res.json();
  broadcastBalance(data);
  return data;
}

/** Route an external image URL through the bot's same-origin proxy so it loads
 * inside the Discord Activity iframe. The iframe CSP blocks images from
 * arbitrary external CDNs (OverFast/Blizzard hero art, Fortnite-API/Epic shop
 * icons); the proxy re-serves them from the activity's own origin. Empty values
 * and already-relative/same-origin URLs pass through untouched. */
export function proxyImg(url?: string | null): string | undefined {
  if (!url) return undefined;
  if (!/^https?:\/\//i.test(url)) return url; // relative / same-origin already
  return `/api/img?url=${encodeURIComponent(url)}`;
}

/** Most money-moving responses carry the wallet total under one of these keys.
 * Surface it as a window event so the global WalletPill updates instantly
 * after any game action, without every screen having to wire it up. */
function broadcastBalance(data: unknown): void {
  if (!data || typeof data !== "object") return;
  const d = data as Record<string, unknown>;
  const bal = [d.new_balance, d.wallet_balance, d.currency].find(
    (v) => typeof v === "number" && Number.isFinite(v),
  );
  if (typeof bal === "number") {
    window.dispatchEvent(new CustomEvent("wallet:balance", { detail: bal }));
  }
}

/** Ask the global WalletPill to re-fetch the authoritative balance now.
 * HTTP game responses update the pill instantly via broadcastBalance, but
 * WebSocket games (poker, gauntlet, the PvP party games, …) carry only a net
 * delta in their settle payloads — not an absolute total. Call this the moment
 * the server has moved the player's money (it credits before broadcasting, so
 * the follow-up fetch is accurate) and the pill syncs without waiting for its
 * slow poll. */
export function requestWalletRefresh(): void {
  window.dispatchEvent(new Event("wallet:refresh"));
}

/** Show (or clear) a "pending" chip on the WalletPill for money that's committed
 * to an in-progress game but not yet reconciled into the wallet total: a
 * negative delta for stake you've wagered and could lose, a positive one for a
 * running tally you'll bank at settle. Pass null to clear it (game resolved or
 * you left the screen). */
export function setWalletPending(delta: number | null): void {
  window.dispatchEvent(new CustomEvent("wallet:pending", { detail: delta }));
}

/** In mock mode the trusted path needs an explicit user_id in the body.
 * NOTE: send it as a STRING — Discord snowflake IDs exceed JS's safe integer
 * range, so Number() would corrupt them. The bot parses the string with int(). */
function bodyUser(): Record<string, unknown> {
  const s = getSession();
  return s.mock ? { user_id: s.userId } : {};
}

export interface Balance {
  user_id: number;
  currency: number;
  social_score: number;
}

export interface Portfolio {
  user_id: number;
  bank_balance: number;
  bonds: Array<Record<string, unknown>>;
  stocks: Array<Record<string, unknown>>;
  crypto: Array<Record<string, unknown>>;
  commodities: Array<Record<string, unknown>>;
  index_funds: Array<Record<string, unknown>>;
}

export interface BankResult {
  success: boolean;
  reason?: string;
  wallet_balance?: number;
  bank_balance?: number;
  tx_id?: string;
  audit_id?: string;
}

export function getBalance(userId: string): Promise<Balance> {
  return authedFetch(`/economy/balance/${userId}`);
}

export function getNetWorth(userId: string): Promise<{ user_id: number; net_worth: number }> {
  return authedFetch(`/economy/networth/${userId}`);
}

export interface Effect {
  emoji: string;
  label: string;
  detail: string;
  kind: "positive" | "negative" | "neutral";
  expires_at?: number;
}
export function getEffects(userId: string): Promise<{ effects: Effect[] }> {
  return authedFetch(`/economy/effects/${userId}`);
}

// ── Player Hub ─────────────────────────────────────────────────────────────
export interface Profile {
  avatar?: string | null;
  rank?: number | null;
  rank_total?: number | null;
  currency: number;
  social_score: number;
  net_worth: number;
  title: string | null;
  achievements_unlocked: number;
  voice_minutes: number;
  total_gambling_transactions: number;
  rpg: { level: number; xp: number; xp_to_next: number; strength: number; agility: number; intelligence: number; luck: number; degenerate: number };
  game_stats: Record<string, { wins: number; losses: number; total?: number }>;
}
export function getProfile(userId: string): Promise<Profile> {
  return authedFetch(`/economy/profile/${userId}`);
}

export interface GameStatsSummary {
  total: number; win: number; loss: number; other: number; win_rate: number;
  games: Record<string, { total: number; win: number; loss: number; other: number }>;
}
export function getGameStats(scope: "self" | "server", range: string): Promise<{ scope: string; range: string; summary: GameStatsSummary }> {
  const s = getSession();
  const as = s.mock ? `&as_user=${s.userId}` : "";
  return authedFetch(`/economy/gamestats?scope=${scope}&range=${range}${as}`);
}

export interface Achievement {
  id: string;
  name: string;
  emoji: string;
  description: string;
  unlocked: boolean;
}
export function getAchievements(userId: string): Promise<{ title: string | null; unlocked_count: number; total: number; achievements: Achievement[] }> {
  return authedFetch(`/economy/achievements/${userId}`);
}

export interface LeaderRow {
  user_id: number;
  name: string;
  currency: number;
  social_score: number;
  avatar?: string | null;
}
export function getPlayerLeaderboard(sortBy: "currency" | "social_score"): Promise<{ sort_by: string; leaderboard: LeaderRow[] }> {
  return authedFetch(`/economy/leaderboard?sort_by=${sortBy}`);
}

// ── Now Playing (live multiplayer rooms) ────────────────────────────────────
export interface ActiveGame {
  key: string;
  title: string;
  emoji: string;
  players: number;
  spectators: number;
  phase: string;
  spectatable: boolean;
}
export function getActiveMultiplayer(): Promise<{ games: ActiveGame[] }> {
  return authedFetch(`/multiplayer/active`);
}

// ── Daily challenge (featured game w/ win bonus) ────────────────────────────
export interface DailyChallenge {
  game: string | null;
  display?: string;
  boost?: number;
  screen?: string | null;
}
export function getDailyChallenge(): Promise<DailyChallenge> {
  return authedFetch(`/economy/challenge`);
}

// ── Music ──────────────────────────────────────────────────────────────────
export interface MusicQueueItem {
  title: string;
  requested_by?: string;
  thumbnail?: string | null;
  duration?: number | null;
  uploader?: string | null;
}
/** On-air payload from the Radio cog, folded into the music state so one poll
 *  covers both. `on_air: false` means the queue (or nothing) owns the voice
 *  client — every other field is only present while broadcasting. */
export interface RadioState {
  on_air: boolean;
  station_key?: string;
  station?: string;
  game?: string;
  genre?: string;
  /** The song inside the mix, when the upload has a followable tracklist. */
  song?: string | null;
  next_song?: string | null;
  mix_title?: string | null;
  thumbnail?: string | null;
  duration?: number | null;
  position?: number;
  /** Wall-clock epoch (seconds) `position` was measured at. */
  position_at?: number;
  tuned_by?: string | null;
  tuned_at?: number;
}
export interface MusicState {
  connected: boolean; playing: boolean; paused: boolean;
  current: { title: string; requested_by?: string; duration?: number; thumbnail?: string; url?: string; position?: number } | null;
  queue: MusicQueueItem[];
  queue_len: number;
  play_started_at?: number | null;
  radio?: RadioState;
}
export function getMusicState(): Promise<MusicState> {
  return authedFetch(`/music/state`);
}
export function musicControl(action: "pause" | "resume" | "skip" | "stop"): Promise<MusicState & { success: boolean; reason?: string }> {
  return postTolerant("/music/control", { action }) as unknown as Promise<MusicState & { success: boolean; reason?: string }>;
}
export function musicSeek(seconds: number): Promise<MusicState & { success: boolean; reason?: string }> {
  return postTolerant("/music/seek", { position: seconds }) as unknown as Promise<MusicState & { success: boolean; reason?: string }>;
}

// ── Shop / Inventory ─────────────────────────────────────────────────────
export interface ShopItem { id: string; name: string; cost: number; desc: string; target?: boolean }
export function getBuffShop(): Promise<{ items: ShopItem[] }> { return authedFetch(`/shop/buffs`); }
export function getFullShop(): Promise<{ items: ShopItem[] }> { return authedFetch(`/shop/items`); }
export function buyBuff(item: string, targetUserId?: string): Promise<InvestResult> {
  return postTolerant("/shop/buy", { item, ...(targetUserId ? { target_user_id: targetUserId } : {}) });
}
export function purchaseItem(item: string, qty: number): Promise<InvestResult> {
  return postTolerant("/shop/purchase", { item, qty });
}
export interface InvItem { id: string; name: string; count: number }
export function getInventory(userId: string): Promise<{ inventory: InvItem[] }> { return authedFetch(`/inventory/${userId}`); }

// ── Premium animated themes (permanent one-time unlocks) ───────────────────
export interface ThemeShopItem { id: string; name: string; cost: number; desc: string; kind: "theme" }
export function getThemeShop(): Promise<{ items: ThemeShopItem[] }> { return authedFetch(`/shop/themes`); }
export function buyTheme(item: string): Promise<InvestResult> {
  return postTolerant("/shop/themes/buy", { item });
}
export function consumeItem(item: string, targetUserId?: string): Promise<InvestResult> {
  return postTolerant("/inventory/use", { item, ...(targetUserId ? { target_user_id: targetUserId } : {}) });
}

// ── Lottery ──────────────────────────────────────────────────────────────
export interface LotteryState {
  /** Effective price after any promo — what a ticket costs right now. */
  pot: number; ticket_price: number; my_tickets: string[]; my_count: number;
  total_tickets?: number; next_draw?: number | null; draw_display?: string;
  /** Size of the Quick Pick number space — the real odds come from this. */
  number_space?: number; lotto_boost?: boolean;
  /** Quick Pick width, the nightly per-player ticket cap, and how many more
   *  tickets this player may still be issued tonight. All server-owned: the
   *  cap is enforced server-side and this is only so the UI can say so. */
  digits?: number; max_tickets?: number; my_allowance?: number;
  /** suffix-match depth → payout multiple of the ticket price. Shipped rather
   *  than hardcoded so the prize table can't drift from the draw. */
  consolation_prizes?: Record<string, number>;
  must_win?: boolean; rollover_count?: number; must_win_rollovers?: number;
  // ── Promotions ──
  /** Undiscounted price, for the struck-through "was" figure. */
  base_ticket_price?: number;
  /** Half-price Sunday & Monday (ET). */
  discount_active?: boolean; discount_pct?: number;
  /** The draw being bought into is a Free Ticket Sunday draw. */
  free_ticket_draw?: boolean;
  /** …and everyone's free Quick Pick has already been handed out. */
  free_ticket_granted?: boolean;
  next_free_ticket_date?: string | null;
  /** How many of `my_count` were free (auto-enrolled) tickets. */
  my_free_count?: number;
}
export function getLottery(userId: string): Promise<LotteryState> {
  const s = getSession();
  return authedFetch(`/lottery${s.mock ? `?as_user=${userId}` : ""}`);
}
export function buyTickets(amount: number): Promise<InvestResult> { return postTolerant("/lottery/buy", { amount }); }

export interface ViceResult {
  success: boolean; reason?: string; new_balance?: number;
  item?: string; kind?: "drink" | "drug"; name?: string;
  luck_pct?: number; duration?: number; vice_luck_mult?: number; vice_luck_remaining?: number;
}
/** Buy a casino bar drink / dealer drug — debits Bucks, applies the vice luck buff. */
export function buyVice(item: string): Promise<ViceResult> {
  return postTolerant("/casino/vice/buy", { item }) as unknown as Promise<ViceResult>;
}

export interface AlarmResult { success: boolean; reason?: string; new_balance?: number; fine?: number; }
/** Pull a fire-alarm station — a flat fine (balance may go negative). The 3D
 *  strobes + siren are driven client-side once this resolves. */
export function pullFireAlarm(): Promise<AlarmResult> {
  return postTolerant("/casino/alarm/pull", {}) as unknown as Promise<AlarmResult>;
}

/** Got run over by an NPC car on the strip — a flat mandatory 5,000 fine (balance
 *  may go negative). The death/respawn is driven client-side. */
export function roadkillFine(): Promise<AlarmResult> {
  return postTolerant("/casino/roadkill", {}) as unknown as Promise<AlarmResult>;
}

export interface TipResult { success: boolean; reason?: string; awarded?: number; new_balance?: number; }
/** The watching crowd tips the patron for a hot open-floor show. Server caps by `hype`
 *  (0..1) + rate-limits per user (~40s) so it can't be farmed. */
export function stripTip(hype: number): Promise<TipResult> {
  return postTolerant("/strip/tip", { hype }) as unknown as Promise<TipResult>;
}

export interface TossResult { success: boolean; reason?: string; awarded?: number; new_balance?: number; }
/** Claim the small "swish" reward for landing a paper towel in the bin on the
 *  first shot. The server validates + rate-limits so it can't be farmed. */
export function tossTrashPrize(): Promise<TossResult> {
  return postTolerant("/casino/bathroom/toss", {}) as unknown as Promise<TossResult>;
}

// ── Substance system (Bad Decisions) ──────────────────────────────────────────
export interface SubstanceBuyResult {
  success: boolean; reason?: string; new_balance?: number;
  item_id?: string; name?: string;
  // Active effects after this purchase
  intox_load?: number; heat?: number;
  odds_mod?: number; payout_mult?: number;
  addiction?: number; tolerance?: number;
  // OD triggered?
  od_triggered?: boolean; od_chip_loss?: number;
  // Mixing chaos effect (if 2+ substances active on buy)
  chaos_effect?: string | null;
  // Antidote / detox confirmation
  detox_cleared?: boolean; antidote_added?: boolean; buzz_cleared?: number;
}

export interface SubstanceStateResult {
  success: boolean;
  active: Record<string, { expires_at: number; comedown_until: number; dose_count: number }>;
  addiction: Record<string, number>;
  tolerance: Record<string, number>;
  intox_load: number;
  heat: number;
  antidote_charges: number;
  buzz: number;
  in_medbay_until: number;
  withdrawal: Record<string, boolean>;
  chaos_effect: string | null;
}

/** Buy a named substance or safety item from the floor dealer. */
export function buySubstance(itemId: string): Promise<SubstanceBuyResult> {
  return postTolerant("/casino/substance/buy", { item: itemId }) as unknown as Promise<SubstanceBuyResult>;
}

/** Fetch the player's current substance state (active effects, addiction, etc.).
 *
 *  Without a user id this 400s ("user_id required") for the whole dev session:
 *  authedFetch authenticates mock mode with the shared proxy secret and sends no
 *  user, and the server's _resolve_user rejects a trusted call naming nobody. The
 *  effect was that the entire substance system — buzz meter, chaos rolls, medbay
 *  — was untestable locally while looking like a scene bug.
 *
 *  NOTE the parameter is `user_id`, not the `as_user` most GETs here use:
 *  handle_substance_state reads query["user_id"] directly rather than going
 *  through the shared as_user helper. Sending as_user looks right and still
 *  400s. */
export function getSubstanceState(): Promise<SubstanceStateResult> {
  const s = getSession();
  return authedFetch(`/casino/substance/state${s.mock ? `?user_id=${s.userId}` : ""}`);
}

/** Use a safety item (detox_pack, antidote, diner_food). */
export function useSubstanceItem(itemId: string): Promise<SubstanceBuyResult> {
  return postTolerant("/casino/substance/item", { item: itemId }) as unknown as Promise<SubstanceBuyResult>;
}

/** Buy a tiered buzz drink at the bar (uses new buzz meter). */
export function buyBuzzDrink(itemId: string): Promise<SubstanceBuyResult> {
  return postTolerant("/casino/substance/buy", { item: itemId }) as unknown as Promise<SubstanceBuyResult>;
}

// ── Trivia ─────────────────────────────────────────────────────────────────
export interface TriviaQuestion { success: boolean; reason?: string; question: string; options: string[]; category: string; difficulty: string; reward: number }
export interface TriviaResult { success: boolean; reason?: string; correct: boolean; correct_answer: string; reward: number; new_balance: number; buff?: BuffInfo | null }
export function triviaStart(): Promise<TriviaQuestion> { return postTolerant("/trivia/start", {}) as unknown as Promise<TriviaQuestion>; }
export function triviaAnswer(answer: string): Promise<TriviaResult> { return postTolerant("/trivia/answer", { answer }) as unknown as Promise<TriviaResult>; }

// ── Wordle (daily, shared with the !wordle command) ─────────────────────────
export type WordleTileState = "correct" | "present" | "absent";
export interface WordleRow {
  word: string;
  states: WordleTileState[];
}
export interface WordleState {
  success: boolean;
  reason?: string;
  rows: WordleRow[];
  max_guesses: number;
  guesses_left: number;
  done: boolean;
  won: boolean;
  answer?: string | null;
  // present only on the terminal guess
  reward?: number;
  new_balance?: number;
  audit_id?: string;
}
export function wordleState(): Promise<WordleState> {
  return postTolerant("/games/wordle/state", {}) as unknown as Promise<WordleState>;
}
export function wordleGuess(guess: string): Promise<WordleState> {
  return postTolerant("/games/wordle/guess", { guess }) as unknown as Promise<WordleState>;
}
export interface WordleLbEntry { uid: number; name: string; won: boolean; guesses: number; grid: WordleTileState[][]; }
export function wordleLeaderboard(): Promise<{ success: boolean; date: string; entries: WordleLbEntry[]; avatars: Record<string, string> }> {
  return authedFetch("/games/wordle/leaderboard");
}

// ── Music search (DJ console) ──────────────────────────────────────────────
export type MusicSource = "youtube" | "soundcloud";
export interface MusicSearchResult {
  title: string;
  url: string;
  uploader: string;
  duration: number | null;
  thumbnail: string | null;
  source: MusicSource;
}
export interface MusicSearchResponse {
  results?: MusicSearchResult[];
  query?: string;
  source?: string;
  success?: boolean;
  reason?: string;
}
export function searchMusic(
  query: string,
  source: MusicSource | "both",
  limit = 8,
): Promise<MusicSearchResponse> {
  return postTolerant("/music/search", { query, source, limit }) as unknown as Promise<MusicSearchResponse>;
}

// ── Music queue ──────────────────────────────────────────────────────────
export function musicQueue(query: string, position: "next" | "end"): Promise<InvestResult & { queued?: string }> {
  return postTolerant("/music/queue", { query, position });
}
type MusicMutResult = MusicState & { success: boolean; reason?: string; removed?: string };
export function musicRemove(index: number): Promise<MusicMutResult> {
  return postTolerant("/music/queue/remove", { index }) as unknown as Promise<MusicMutResult>;
}
export function musicMove(from: number, to: number): Promise<MusicMutResult> {
  return postTolerant("/music/queue/move", { from, to }) as unknown as Promise<MusicMutResult>;
}

// ── Radio ────────────────────────────────────────────────────────────────
export interface RadioStation {
  key: string;
  name: string;
  game: string;
  genre: string;
  custom: boolean;
  /** Track count for imported playlist stations; null for single-mix ones. */
  track_count: number | null;
}
export function getRadioStations(): Promise<{ stations: RadioStation[]; games: string[] }> {
  return authedFetch(`/radio/stations`);
}
type RadioTuneResult = MusicState & {
  success: boolean; reason?: string; station?: string; station_key?: string; already?: boolean;
};
/** Tune a station by key or name — pulls the bot into your voice channel. */
export function radioTune(station: string): Promise<RadioTuneResult> {
  return postTolerant("/radio/tune", { station }) as unknown as Promise<RadioTuneResult>;
}
export function radioOff(): Promise<RadioTuneResult> {
  return postTolerant("/radio/off", {}) as unknown as Promise<RadioTuneResult>;
}

// ── Forfeit an in-progress single-player hand ──────────────────────────────
// (blackjack/mines/highlow/videopoker/xtreme). Settles the held stake as a
// loss server-side; idempotent when there's no active hand.
export function forfeitGame(game: string): Promise<{ success: boolean; forfeited?: boolean; committed?: number; reason?: string }> {
  return postTolerant("/games/forfeit", { game }) as unknown as Promise<{ success: boolean; forfeited?: boolean; committed?: number; reason?: string }>;
}

// ── Admin ──────────────────────────────────────────────────────────────────
function adminQuery(extra = ""): string {
  const s = getSession();
  const parts = [s.mock ? `as_user=${s.userId}` : "", extra].filter(Boolean);
  return parts.length ? `?${parts.join("&")}` : "";
}
export function adminWhoami(): Promise<{ is_admin: boolean }> {
  return authedFetch(`/admin/whoami${adminQuery()}`);
}
export interface AuditEntry {
  audit_id: string; user_id: number; game: string; outcome: string;
  amount_delta: number; timestamp?: string; username?: string; display_name?: string; invalidated?: boolean;
}
export function adminAudit(limit = 25, filterUser = ""): Promise<{ entries: AuditEntry[] }> {
  const extra = [`limit=${limit}`, filterUser ? `user_id=${filterUser}` : ""].filter(Boolean).join("&");
  return authedFetch(`/admin/audit${adminQuery(extra)}`);
}
export function adminRefund(auditId: string, reason: string): Promise<InvestResult> {
  const s = getSession();
  return postTolerant("/admin/refund", { audit_id: auditId, reason, ...(s.mock ? { as_user: s.userId } : {}) });
}

export function adminResetCooldown(kind: string, scope: "user" | "all", targetId?: string): Promise<{ success: boolean; affected?: number; reason?: string }> {
  const s = getSession();
  return postTolerant("/admin/reset-cooldown", {
    kind, scope, ...(targetId ? { target_id: targetId } : {}), ...(s.mock ? { as_user: s.userId } : {}),
  }) as unknown as Promise<{ success: boolean; affected?: number; reason?: string }>;
}
export interface ClosedGame { game: string; user_id: number; refunded: number }
export function adminCloseGames(targetId?: string): Promise<{ success: boolean; closed: ClosedGame[] }> {
  const s = getSession();
  return postTolerant("/admin/close-games", {
    ...(targetId ? { target_id: targetId } : {}), ...(s.mock ? { as_user: s.userId } : {}),
  }) as unknown as Promise<{ success: boolean; closed: ClosedGame[] }>;
}
export interface KilledTable { game: string; action: "closed" | "reset_orphan"; connections: number }
export function adminCloseMultiplayer(): Promise<{
  success: boolean; report: KilledTable[]; connections_closed: number; tables_reset: number;
}> {
  const s = getSession();
  return postTolerant("/admin/close-multiplayer", {
    ...(s.mock ? { as_user: s.userId } : {}),
  }) as unknown as Promise<{ success: boolean; report: KilledTable[]; connections_closed: number; tables_reset: number }>;
}

export interface ServiceHealth {
  api_ok: boolean; commit: string; hostname: string; docker: boolean; os: string;
  python: string; uptime_seconds: number | null; host_ram: string;
  ollama: { healthy: boolean; model_loaded: boolean | null };
  music_connected: boolean;
  active_games: Record<string, number>;
}
export function adminHealth(): Promise<ServiceHealth> {
  return authedFetch(`/admin/health${adminQuery()}`);
}
// ── Client build version (drives the "update available" toast) ─────────────
export interface ClientVersion {
  version: string;
  built_at: string | null;
}
export function getVersion(): Promise<ClientVersion> {
  return authedFetch(`/version`);
}

// ── About the Bot (public — bot version + lines of code) ───────────────────
export interface AboutInfo {
  version: string;
  commit: string | null;
  branch: string | null;
  built_at: string | null;
  loc: { total: number; files: number; by_language: Record<string, number> };
  python: string;
  uptime_seconds: number | null;
}
export function getAbout(): Promise<AboutInfo> {
  return authedFetch(`/about`);
}

// ── Steam linking (powers the Custom Wheel shared-games feature) ──
export interface SteamLink {
  steam_id: string | null;
  linked: boolean;
  configured: boolean;
  name?: string;
  avatar?: string;
  profile_url?: string;
  public?: boolean;
  success?: boolean;
  reason?: string;
}

export function getSteamLink(): Promise<SteamLink> {
  const s = getSession();
  const q = s.mock ? `?user_id=${encodeURIComponent(s.userId)}` : "";
  return authedFetch(`/steam/link${q}`);
}

export async function linkSteam(input: string): Promise<SteamLink> {
  const session = getSession();
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (!session.mock) headers["Authorization"] = `Bearer ${session.accessToken}`;
  const res = await fetch(`/api/steam/link`, {
    method: "POST", headers,
    body: JSON.stringify({ input, ...bodyUser() }),
  });
  return res.json().catch(() => ({
    steam_id: null, linked: false, configured: false, success: false, reason: `HTTP ${res.status}`,
  }));
}

export async function unlinkSteam(): Promise<{ success: boolean }> {
  const session = getSession();
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (!session.mock) headers["Authorization"] = `Bearer ${session.accessToken}`;
  const res = await fetch(`/api/steam/unlink`, {
    method: "POST", headers,
    body: JSON.stringify({ ...bodyUser() }),
  });
  return res.json().catch(() => ({ success: false }));
}

export function adminAiLoad(): Promise<{ success: boolean }> {
  const s = getSession();
  return postTolerant("/admin/aiload", { ...(s.mock ? { as_user: s.userId } : {}) }) as unknown as Promise<{ success: boolean }>;
}

export interface BugReport {
  id: string; user_id: number; username: string; text: string;
  context: string | null; ts: number; resolved: boolean;
}
export function submitBugReport(text: string, context?: string): Promise<{ success: boolean; id?: string; reason?: string }> {
  return postTolerant("/bugreport", { text, context: context ?? "" }) as unknown as Promise<{ success: boolean; id?: string; reason?: string }>;
}
export function adminBugReports(): Promise<{ reports: BugReport[] }> {
  return authedFetch(`/admin/bugreports${adminQuery()}`);
}
export function adminResolveBug(id: string, resolved: boolean): Promise<{ success: boolean }> {
  const s = getSession();
  return postTolerant("/admin/bugreports/resolve", { id, resolved, ...(s.mock ? { as_user: s.userId } : {}) }) as unknown as Promise<{ success: boolean }>;
}

export interface GameToggle { key: string; name: string; enabled: boolean; activity: boolean }
export function adminGames(): Promise<{ games: GameToggle[] }> {
  return authedFetch(`/admin/games${adminQuery()}`);
}
export function adminSetGame(game: string, enabled: boolean): Promise<{ success: boolean; reason?: string }> {
  const s = getSession();
  return postTolerant("/admin/games/set", { game, enabled, ...(s.mock ? { as_user: s.userId } : {}) }) as unknown as Promise<{ success: boolean; reason?: string }>;
}

// ── Pets ───────────────────────────────────────────────────────────────────
export interface PetItem {
  pet_id: string; name: string; emoji: string; type: string; level: number;
  xp: number; xp_to_next: number; stats: { hp: number; attack: number; defense: number; speed: number };
  is_active: boolean; is_shiny: boolean; wins: number; losses: number;
}
export function getMyPets(userId: string): Promise<{ active_pet_id: string | null; pets: PetItem[] }> {
  return authedFetch(`/pets/mine/${userId}`);
}
export interface Species {
  id: string; name: string; emoji: string; type: string; rarity: string;
  base_stats: { hp: number; attack: number; defense: number; speed: number }; description: string;
}
export function getBestiary(): Promise<{ species: Species[] }> {
  return authedFetch(`/pets/bestiary`);
}
export interface BattleTurn { side: string; attacker: string; move: string; dmg: number; mult: number; a_hp: number; b_hp: number }
export interface PetBattleResult {
  success: boolean; reason?: string; won: boolean; log: BattleTurn[];
  you: { name: string; emoji: string; level: number; xp: number; xp_to_next: number; leveled_up: boolean };
  npc: { name: string; emoji: string; level: number };
  reward: number; pet_xp: number; new_balance: number; audit_id?: string;
}
export function petBattle(): Promise<PetBattleResult> {
  return postTolerant("/pets/battle", {}) as unknown as Promise<PetBattleResult>;
}

// ── RPG Quests ─────────────────────────────────────────────────────────────
export interface QuestChoice {
  label: string;
  next_node: string;
  req: { stat: string; val: number } | null;
  locked: boolean;
}
export interface QuestNode {
  success: boolean;
  reason?: string;
  on_cooldown?: boolean;
  remaining_seconds?: number;
  title?: string;
  node?: string;
  text?: string;
  choices?: QuestChoice[];
  stats?: Record<string, number>;
  result?: {
    outcome: string; bucks_delta: number; rpg_xp: number; is_evil: boolean;
    item: string | null; leveled_up: boolean; new_level: number; new_balance: number;
  };
}
export function questStart(): Promise<QuestNode> {
  return postTolerant("/quests/start", {}) as Promise<QuestNode>;
}
export function questChoose(nextNode: string): Promise<QuestNode> {
  return postTolerant("/quests/choose", { next_node: nextNode }) as Promise<QuestNode>;
}

export interface DailyResult {
  success: boolean;
  reward?: number;
  new_balance?: number;
  tier_name?: string;
  remaining_seconds?: number;
}
export function claimDaily(): Promise<DailyResult> {
  return postTolerant("/economy/daily", {}) as Promise<DailyResult>;
}

export interface DailyStatus { claimable: boolean; remaining_seconds: number; next_reset: number }
export function getDailyStatus(userId: string): Promise<DailyStatus> {
  return authedFetch(`/economy/daily/${userId}`);
}

export function getPortfolio(userId: string): Promise<Portfolio> {
  return authedFetch(`/economy/portfolio/${userId}`);
}

export function deposit(amount: number): Promise<BankResult> {
  return authedFetch(`/economy/bank/deposit`, {
    method: "POST",
    body: JSON.stringify({ amount, ...bodyUser() }),
  });
}

export function withdraw(amount: number): Promise<BankResult> {
  return authedFetch(`/economy/bank/withdraw`, {
    method: "POST",
    body: JSON.stringify({ amount, ...bodyUser() }),
  });
}

// ── driving sim ──────────────────────────────────────────────────────────
export interface LapResult {
  accepted: boolean;
  improved: boolean;
  best_ms: number;
}

export interface LapRow {
  user_id: number;
  username: string;
  best_ms: number;
}

export function submitLap(track: string, timeMs: number): Promise<LapResult> {
  return authedFetch(`/drive/score`, {
    method: "POST",
    body: JSON.stringify({ track, time_ms: Math.round(timeMs), ...bodyUser() }),
  });
}

export function getLeaderboard(track: string): Promise<{ track: string; leaderboard: LapRow[] }> {
  return authedFetch(`/drive/leaderboard?track=${encodeURIComponent(track)}`);
}

// ── investments (bank-funded writes) ──────────────────────────────────────
export interface InvestResult {
  success: boolean;
  reason?: string;
  [k: string]: unknown;
}

async function postTolerant(path: string, body: Record<string, unknown>): Promise<InvestResult> {
  const session = getSession();
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (!session.mock) headers["Authorization"] = `Bearer ${session.accessToken}`;
  const res = await fetch(`/api${path}`, {
    method: "POST",
    headers,
    body: JSON.stringify({ ...body, ...bodyUser() }),
  });
  return res.json().catch(() => ({ success: false, reason: `HTTP ${res.status}` }));
}

export function buyStock(ticker: string, shares: number): Promise<InvestResult> {
  return postTolerant("/economy/invest/stock/buy", { ticker, shares });
}

export function sellStock(positionId: string): Promise<InvestResult> {
  return postTolerant("/economy/invest/stock/sell", { position_id: positionId });
}

export function buyBond(bondType: string, amount: number): Promise<InvestResult> {
  return postTolerant("/economy/invest/bond", { bond_type: bondType, amount });
}

export function buyCommodity(asset: string, amount: number): Promise<InvestResult> {
  return postTolerant("/economy/invest/commodity/buy", { asset, amount });
}

export function sellCommodity(positionId: string): Promise<InvestResult> {
  return postTolerant("/economy/invest/commodity/sell", { position_id: positionId });
}

export interface TickerOpt {
  value: string;
  label: string;
}

export function searchTickers(kind: "stock" | "commodity", q = ""): Promise<{ tickers: TickerOpt[] }> {
  return authedFetch(`/economy/tickers?kind=${kind}&q=${encodeURIComponent(q)}`);
}

// ── coinflip (server-authoritative) ──────────────────────────────────────
export interface CoinflipResult {
  success: boolean;
  reason?: string;
  choice: "heads" | "tails";
  result: "heads" | "tails";
  won: boolean;
  bet: number;
  payout: number;
  net: number;
  new_balance: number;
  audit_id?: string;
}

/** Pull a surfaceable transaction id from any result shape. */
export function txnId(res: Record<string, unknown>): string | null {
  return (res.audit_id || res.tx_id || res.position_id || res.bond_id || null) as string | null;
}

/**
 * Suffix to append to a win message when today's daily-challenge bonus paid
 * out. The server attaches `challenge_bonus` (already folded into
 * `new_balance`) when the game is the featured one and the player won.
 */
export function challengeBonusText(res: unknown): string {
  const bonus = (res as { challenge_bonus?: number } | null)?.challenge_bonus;
  return typeof bonus === "number" && bonus > 0
    ? ` · ⭐ +${bonus.toLocaleString()} challenge bonus`
    : "";
}

// ── War / Baccarat / Roulette / Keno / Plinko / Mines ─────────────────────
export function warPlay(bet: number): Promise<InvestResult> {
  return postTolerant("/games/war/play", { bet });
}
export function baccaratPlay(bet: number, side: string): Promise<InvestResult> {
  return postTolerant("/games/baccarat/play", { bet, side });
}
export function roulettePlay(bet: number, betType: string, value?: number | null): Promise<InvestResult> {
  return postTolerant("/games/roulette/play", { bet, bet_type: betType, value });
}
export function kenoPlay(bet: number, picks: number[]): Promise<InvestResult> {
  return postTolerant("/games/keno/play", { bet, picks });
}
export function plinkoPlay(bet: number, risk: string = "medium"): Promise<InvestResult> {
  return postTolerant("/games/plinko/play", { bet, risk });
}
export function crapsRoll(bets: Record<string, number>): Promise<InvestResult> {
  return postTolerant("/games/craps/roll", { bets });
}

export interface ScratchTier {
  key: string; game_type: string; min_bet: number; max_bet: number;
  win_chance: number; theme: string; grid_size: number; wilds: number;
}
export function getScratchTiers(): Promise<{ tiers: ScratchTier[] }> {
  return authedFetch(`/games/scratch/tiers`);
}
export function scratchPlay(tier: string, bet: number): Promise<InvestResult> {
  return postTolerant("/games/scratch/play", { tier, bet });
}
export function minesDeal(bet: number, mines: number): Promise<InvestResult> {
  return postTolerant("/games/mines/deal", { bet, mines });
}
export function minesReveal(idx: number): Promise<InvestResult> {
  return postTolerant("/games/mines/reveal", { idx });
}
export function minesCashout(): Promise<InvestResult> {
  return postTolerant("/games/mines/cashout", {});
}

// ── Horse Race ───────────────────────────────────────────────────────────
export interface Horse {
  id: number;
  name: string;
  emoji: string;
  odds: number;
  weight: number;
}
export function getHorses(): Promise<{ horses: Horse[] }> {
  return authedFetch("/games/horserace/horses");
}
export function runRace(bet: number, pick: number): Promise<InvestResult> {
  return postTolerant("/games/horserace/run", { bet, pick });
}

// ── Blackjack / Slots / High-Low ──────────────────────────────────────────
export function bjDeal(bet: number): Promise<InvestResult> {
  return postTolerant("/games/blackjack/deal", { bet });
}
export function bjAction(action: string): Promise<InvestResult> {
  return postTolerant("/games/blackjack/action", { action });
}
export function slotsSpin(bet: number): Promise<InvestResult> {
  return postTolerant("/games/slots/spin", { bet });
}
export function hlDeal(bet: number): Promise<InvestResult> {
  return postTolerant("/games/highlow/deal", { bet });
}
export function hlGuess(direction: "higher" | "lower"): Promise<InvestResult> {
  return postTolerant("/games/highlow/guess", { direction });
}

// ── Video Poker ────────────────────────────────────────────────────────────
export function vpDeal(bet: number, variant: string = "jacks"): Promise<InvestResult> {
  return postTolerant("/games/videopoker/deal", { bet, variant });
}

export function vpDraw(holds: boolean[]): Promise<InvestResult> {
  return postTolerant("/games/videopoker/draw", { holds });
}

/** Double-or-Nothing after a win. action: "start" | "pick" | "collect". */
export function vpDouble(action: string, index?: number): Promise<InvestResult> {
  return postTolerant("/games/videopoker/double", { action, ...(index != null ? { index } : {}) });
}

// ── Xtreme Hold'em ─────────────────────────────────────────────────────────
export interface XthSideBets { trips?: number; hcb?: number; spades?: number; spin?: number }
export function xthDeal(ante: number, side: XthSideBets = {}, tips = false): Promise<InvestResult> {
  return postTolerant("/games/xtreme/deal", {
    ante,
    tips,
    trips: side.trips ?? 0,
    hcb: side.hcb ?? 0,
    spades: side.spades ?? 0,
    spin: side.spin ?? 0,
  });
}

export function xthAction(decision: string): Promise<InvestResult> {
  return postTolerant("/games/xtreme/action", { decision });
}

// ── AI Assistant ──────────────────────────────────────────────────────────
export interface AssistantChatResult {
  success: boolean;
  reply: string;
  bot_name: string;
  reason?: string;
}
export function assistantChat(message: string, mode: "roast" | "ask"): Promise<AssistantChatResult> {
  return postTolerant("/assistant/chat", { message, mode }) as unknown as Promise<AssistantChatResult>;
}
export function assistantForget(): Promise<{ success: boolean; reason?: string }> {
  return postTolerant("/assistant/forget", {}) as unknown as Promise<{ success: boolean; reason?: string }>;
}

// ── Overwatch (read-only info proxies over the shared OverfastAPI cache) ────
export interface OWAbility { name: string; description?: string; video?: { link?: { mp4?: string } } }
export interface OWHero {
  key: string; name: string; role: "tank" | "damage" | "support" | string;
  portrait?: string; description?: string;
}
export interface OWHeroDetail extends OWHero {
  hitpoints?: { health?: number; armor?: number; shields?: number; total?: number };
  abilities?: OWAbility[];
  story?: { summary?: string; media?: { link?: string } };
}
export interface OWStatRow { hero: string; role?: string; pickrate?: number; winrate?: number }
export interface OWRole { key: string; name: string; description?: string }
export interface OWGamemode { key: string; name: string; description?: string; screenshot?: string }
export interface OWMap { key: string; name: string; location?: string; country_code?: string; gamemodes?: string[]; screenshot?: string }
export interface OWCounterPick { hero: string; reason?: string }
export interface OWCounters {
  role?: string;
  countered_by?: { hard?: OWCounterPick[]; soft?: OWCounterPick[] };
  counters?: { hard?: OWCounterPick[]; soft?: OWCounterPick[] };
  synergies?: OWCounterPick[];
}
export interface OWPlayerSearchResult { player_id: string; username: string; is_public?: boolean }
export interface OWRank { division?: string; tier?: number }
export interface OWPlayerSummary {
  username?: string; avatar?: string; namecard?: string; title?: string;
  endorsement?: { level?: number; frame?: string };
  competitive?: Record<string, Record<string, OWRank> | undefined> | null;
}
export interface OWRoleStats { games_played?: number; games_won?: number; games_lost?: number; winrate?: number; kda?: number; time_played?: number }
export interface OWPlayerStats {
  general?: OWRoleStats;
  roles?: Record<string, OWRoleStats>;
  heroes?: Record<string, OWRoleStats>;
}

export function owHeroes(role?: string): Promise<OWHero[]> {
  return authedFetch(`/overwatch/heroes${role ? `?role=${encodeURIComponent(role)}` : ""}`);
}
export function owHero(key: string): Promise<{ hero: OWHeroDetail; counters: OWCounters | null; stats: OWStatRow | null }> {
  return authedFetch(`/overwatch/hero/${encodeURIComponent(key)}`);
}
export interface OWStatsResult { platform: string; gamemode: string; region: string; role: string | null; division: string | null; stats: OWStatRow[] }
export function owStats(opts: { platform?: string; gamemode?: string; region?: string; role?: string; division?: string } = {}): Promise<OWStatsResult> {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(opts)) if (v) p.set(k, v);
  const qs = p.toString();
  return authedFetch(`/overwatch/stats${qs ? `?${qs}` : ""}`);
}
export function owRoles(): Promise<OWRole[]> { return authedFetch(`/overwatch/roles`); }
export function owGamemodes(): Promise<OWGamemode[]> { return authedFetch(`/overwatch/gamemodes`); }
export function owMaps(gamemode?: string): Promise<OWMap[]> {
  return authedFetch(`/overwatch/maps${gamemode ? `?gamemode=${encodeURIComponent(gamemode)}` : ""}`);
}
export function owCounters(key: string): Promise<{ hero: string; counters: OWCounters; meta?: Record<string, unknown> }> {
  return authedFetch(`/overwatch/counters/${encodeURIComponent(key)}`);
}
export function owPlayerSearch(name: string): Promise<{ results: OWPlayerSearchResult[] }> {
  return authedFetch(`/overwatch/player/search?name=${encodeURIComponent(name)}`);
}
export function owPlayerSummary(playerId: string): Promise<OWPlayerSummary> {
  return authedFetch(`/overwatch/player/${encodeURIComponent(playerId)}/summary`);
}
export function owPlayerStats(playerId: string, gamemode = "competitive"): Promise<OWPlayerStats> {
  return authedFetch(`/overwatch/player/${encodeURIComponent(playerId)}/stats?gamemode=${encodeURIComponent(gamemode)}`);
}

// ── Overwatch ability quiz (Bucks payout, mirrors Trivia) ───────────────────
export interface OWQuizQuestion { success: boolean; reason?: string; ability: { name: string; description: string }; hero_portrait?: string; options: string[]; reward_min: number; reward_max: number; on_cooldown?: boolean; remaining_seconds?: number; cooldown_seconds?: number }
export interface OWQuizResult { success: boolean; reason?: string; correct: boolean; correct_answer: string; reward: number; buff?: BuffInfo | null; new_balance: number; audit_id?: string; on_cooldown?: boolean; remaining_seconds?: number }
export function owQuizStart(): Promise<OWQuizQuestion> { return postTolerant("/overwatch/quiz/start", {}) as unknown as Promise<OWQuizQuestion>; }
export function owQuizAnswer(answer: string): Promise<OWQuizResult> { return postTolerant("/overwatch/quiz/answer", { answer }) as unknown as Promise<OWQuizResult>; }

// ── Fortnite (read-only proxies over Fortnite-API.com) ──────────────────────
export interface FNCosmetic { name?: string; rarity?: { value?: string; displayValue?: string }; images?: { icon?: string; featured?: string } }
export interface FNShopEntry {
  regularPrice?: number;
  finalPrice?: number;
  devName?: string;
  banner?: { value?: string } | null;
  newDisplayAsset?: { renderImages?: { image?: string }[] } | null;
  brItems?: FNCosmetic[];
  tracks?: { title?: string; artist?: string; albumArt?: string }[];
  sortPriority?: number;
}
export interface FNShop { date?: string; vbuckIcon?: string; entries: FNShopEntry[] }
export interface FNMotd { id?: string; title?: string; body?: string; image?: string; tileImage?: string }
export interface FNNews { br?: { image?: string; motds?: FNMotd[] } | null }
export interface FNPoi { id?: string; name?: string; location?: { x?: number; y?: number; z?: number } }
export interface FNMap { images?: { blank?: string; pois?: string }; pois?: FNPoi[] }

export function fnShop(): Promise<FNShop> { return authedFetch(`/fortnite/shop`); }
export function fnNews(): Promise<FNNews> { return authedFetch(`/fortnite/news`); }
export function fnMap(): Promise<FNMap> { return authedFetch(`/fortnite/map`); }

// ── Fortnite cosmetics quiz (Bucks payout, mirrors the OW quiz) ─────────────
export interface FNQuizQuestion { success: boolean; reason?: string; image?: string; options: string[]; reward_min: number; reward_max: number; on_cooldown?: boolean; remaining_seconds?: number; cooldown_seconds?: number }
export interface FNQuizResult { success: boolean; reason?: string; correct: boolean; correct_answer: string; reward: number; buff?: BuffInfo | null; new_balance: number; audit_id?: string; on_cooldown?: boolean; remaining_seconds?: number }
export function fnQuizStart(): Promise<FNQuizQuestion> { return postTolerant("/fortnite/quiz/start", {}) as unknown as Promise<FNQuizQuestion>; }
export function fnQuizAnswer(answer: string): Promise<FNQuizResult> { return postTolerant("/fortnite/quiz/answer", { answer }) as unknown as Promise<FNQuizResult>; }

export async function coinflip(choice: "heads" | "tails", bet: number): Promise<CoinflipResult> {
  const session = getSession();
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (!session.mock) headers["Authorization"] = `Bearer ${session.accessToken}`;
  const res = await fetch("/api/games/coinflip", {
    method: "POST",
    headers,
    body: JSON.stringify({ choice, bet, ...bodyUser() }),
  });
  // The bot returns JSON for both success and the 402 insufficient-funds case.
  return res.json().catch(() => ({ success: false, reason: `HTTP ${res.status}` })) as Promise<CoinflipResult>;
}
