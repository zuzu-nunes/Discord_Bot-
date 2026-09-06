import { useEffect, useState } from "react";
import type { Session } from "../discord";
import type { Screen } from "../App";
import { adminWhoami, claimDaily, getDailyStatus, getEffects, getActiveMultiplayer, getDailyChallenge, type Effect, type ActiveGame, type DailyChallenge } from "../api";
import { useLotteryState } from "./useLotteryState";
import { CATEGORIES, TILES, type Tile } from "../gameTiles";

// What a signed-out guest may open (standalone web, "Skip sign-in"). Keep in
// sync with GUEST_SCREENS in App.tsx, which enforces it — this list only decides
// which tiles are worth showing.
const GUEST_TILE_KEYS = new Set<Screen>(["about"]);

// ── Home grid search / filter / sort ─────────────────────────────────────
type HomeFilter = "all" | "solo" | "multi" | "daily" | "utility";
type HomeSort = "featured" | "az" | "za" | "recent";

const FILTER_CHIPS: { id: HomeFilter; label: string }[] = [
  { id: "all", label: "All" },
  { id: "solo", label: "🎮 Singleplayer" },
  { id: "multi", label: "👥 Multiplayer" },
  { id: "daily", label: "📅 Dailies" },
  { id: "utility", label: "🧰 Utilities" },
];

function matchesFilter(t: Tile, f: HomeFilter): boolean {
  if (f === "all") return true;
  if (f === "utility") return t.players === undefined;
  if (f === "daily") return !!t.daily;
  if (f === "solo") return t.players === "solo" || t.players === "both";
  return t.players === "multi" || t.players === "both";
}

function loadLastPlayed(): Record<string, number> {
  try {
    return JSON.parse(localStorage.getItem("home-last-played") || "{}");
  } catch {
    return {};
  }
}

function recordPlay(key: string) {
  const m = loadLastPlayed();
  m[key] = Date.now();
  try {
    localStorage.setItem("home-last-played", JSON.stringify(m));
  } catch {
    /* storage full/blocked — ordering is a nicety */
  }
}

function relTime(expiresAt?: number): string {
  if (!expiresAt) return "";
  const secs = Math.max(0, Math.round(expiresAt - Date.now() / 1000));
  if (secs < 60) return `${secs}s`;
  if (secs < 3600) return `${Math.round(secs / 60)}m`;
  if (secs < 86400) return `${Math.round(secs / 3600)}h`;
  return `${Math.round(secs / 86400)}d`;
}

// Countdown like "3h 12m" / "12m 05s" / "45s" for the daily reset timer.
function fmtCountdown(secs: number): string {
  const s = Math.max(0, Math.floor(secs));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m ${String(sec).padStart(2, "0")}s`;
  return `${sec}s`;
}

export function Home({ session, onNavigate }: { session: Session; onNavigate: (s: Screen) => void }) {
  // Signed-out visitor on the public web build: no identity, so every personal
  // read (balance, effects, daily, admin) would 401. Skip them all and show a
  // pared-back menu instead of a wall of failed requests.
  const guest = !!session.guest;
  const [effects, setEffects] = useState<Effect[]>([]);
  const [daily, setDaily] = useState<string>("");
  const [dailyReady, setDailyReady] = useState(true);
  const [dailyLeft, setDailyLeft] = useState(0); // seconds until next reset
  const [isAdmin, setIsAdmin] = useState(false);
  const [live, setLive] = useState<ActiveGame[]>([]);
  const [challenge, setChallenge] = useState<DailyChallenge | null>(null);

  // Keeps the teaser's pot live and owns the countdown tick. Fetching once on
  // mount left the main menu advertising a jackpot that had already been won.
  const { state: lotto, now } = useLotteryState(session.userId, !guest);

  async function doDaily() {
    if (!dailyReady) return;
    try {
      const res = await claimDaily();
      if (res.success) {
        // wallet pill picks up new_balance via the api.ts broadcast
        setDaily(`🎁 +${(res.reward ?? 0).toLocaleString()} daily claimed!`);
        getDailyStatus(session.userId)
          .then((s) => { setDailyReady(s.claimable); setDailyLeft(s.remaining_seconds); })
          .catch(() => setDailyReady(false));
      } else {
        const s = res.remaining_seconds ?? 0;
        setDailyReady(false);
        setDailyLeft(s);
        setDaily(`Daily already claimed — back in ${fmtCountdown(s)}`);
      }
    } catch (e) {
      setDaily(String(e));
    }
  }

  useEffect(() => {
    if (guest) return;   // no identity — every one of these is a guaranteed 401
    getEffects(session.userId).then((e) => setEffects(e.effects)).catch(() => setEffects([]));
    adminWhoami().then((r) => setIsAdmin(r.is_admin)).catch(() => setIsAdmin(false));
    getDailyStatus(session.userId)
      .then((s) => { setDailyReady(s.claimable); setDailyLeft(s.remaining_seconds); })
      .catch(() => {});
    getDailyChallenge().then(setChallenge).catch(() => {});
  }, [session.userId, guest]);

  // Poll the live multiplayer rooms for the "Now Playing" strip.
  useEffect(() => {
    if (guest) return;
    let alive = true;
    const load = () => getActiveMultiplayer().then((r) => { if (alive) setLive(r.games); }).catch(() => {});
    load();
    const id = window.setInterval(load, 10_000);
    return () => { alive = false; window.clearInterval(id); };
  }, [guest]);

  // Tick the countdown down once a second while the daily is on cooldown.
  useEffect(() => {
    if (dailyReady) return;
    const t = window.setInterval(() => {
      setDailyLeft((s) => {
        if (s <= 1) { setDailyReady(true); window.clearInterval(t); return 0; }
        return s - 1;
      });
    }, 1000);
    return () => window.clearInterval(t);
  }, [dailyReady]);

  // Search / filter / sort over the grid (choices persisted).
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<HomeFilter>(
    () => (localStorage.getItem("home-filter") as HomeFilter) || "all");
  const [sort, setSort] = useState<HomeSort>(
    () => (localStorage.getItem("home-sort") as HomeSort) || "featured");

  function pickFilter(f: HomeFilter) {
    setFilter(f);
    try { localStorage.setItem("home-filter", f); } catch { /* nicety */ }
  }
  function pickSort(s: HomeSort) {
    setSort(s);
    try { localStorage.setItem("home-sort", s); } catch { /* nicety */ }
  }
  function open(key: Screen) {
    recordPlay(key);
    onNavigate(key);
  }

  const allTiles: Tile[] = guest
    ? TILES.filter((t) => GUEST_TILE_KEYS.has(t.key))
    : isAdmin
    ? [...TILES,
        { key: "admin", title: "Admin", emoji: "🛠️", blurb: "Audit log + refunds", cat: "economy" },
        { key: "health", title: "Service Health", emoji: "🩺", blurb: "Host, LLM & API status", cat: "economy" },
        { key: "gamecontrol", title: "Game Control", emoji: "🎛️", blurb: "Enable / disable games", cat: "economy" }]
    : TILES;

  const q = query.trim().toLowerCase();
  const sortTiles = (list: Tile[]): Tile[] => {
    if (sort === "az" || sort === "za") {
      const out = [...list].sort((a, b) => a.title.localeCompare(b.title));
      if (sort === "za") out.reverse();
      return out;
    }
    if (sort === "recent") {
      const last = loadLastPlayed();
      return [...list].sort((a, b) => (last[b.key] ?? 0) - (last[a.key] ?? 0));
    }
    return list; // "featured" — keep the authored order
  };
  const tiles = sortTiles(
    allTiles.filter(
      (t) => matchesFilter(t, filter) &&
        (!q || t.title.toLowerCase().includes(q) || t.blurb.toLowerCase().includes(q))));

  // Default browse view = category shelves. A search or a non-"all" filter
  // collapses to a single flat results grid; the sort applies either way
  // (within each shelf, or across the flat grid).
  const shelfMode = !q && filter === "all";

  const tileBtn = (t: Tile) => (
    <button key={t.key} className="tile" onClick={() => open(t.key)}>
      {t.beta && <span className="tile-beta">BETA</span>}
      <span className="tile-emoji">{t.emoji}</span>
      <span className="tile-title">{t.title}</span>
      <span className="tile-blurb">{t.blurb}</span>
    </button>
  );

  return (
    <div className="home">
      <header className="topbar">
        <span />
        <h1>🎰 Bot Arcade</h1>
        {guest ? <span /> : (
          <button className="daily-btn" onClick={doDaily} disabled={!dailyReady}
            title={dailyReady ? "Claim your daily reward" : "Next daily reset"}>
            {dailyReady ? "🎁 Daily" : `🎁 ${fmtCountdown(dailyLeft)}`}
          </button>
        )}
      </header>
      {daily && <p className="muted daily-msg">{daily}</p>}

      {guest && (
        <section className="guest-notice">
          <h3>👋 You're browsing signed out</h3>
          <p className="muted">
            The arcade runs as a Discord Activity — games, your wallet, the
            leaderboard and everything social need to know who you are. Launch it
            from a voice channel in the server to play.
          </p>
          <p className="muted">Until then, here's what's open to everyone:</p>
        </section>
      )}

      {lotto && (
        <button className={`lotto-teaser${lotto.must_win ? " mustwin" : ""}`} onClick={() => open("lottery")}>
          <span className="lotto-teaser-tag">{lotto.must_win ? "🔥 Must-Be-Won Tonight" : "🎟️ Mega Lottery"}</span>
          <span className="lotto-teaser-pot">{lotto.pot.toLocaleString()} Bucks</span>
          {(lotto.free_ticket_draw || lotto.discount_active) && (
            <span className="lotto-teaser-promos">
              {lotto.free_ticket_draw && <span className="lotto-pill free">🎁 Free Ticket Sunday</span>}
              {lotto.discount_active && <span className="lotto-pill half">🏷️ Half price</span>}
            </span>
          )}
          <span className="lotto-teaser-cta">
            {lotto.next_draw && lotto.next_draw - now / 1000 > 0
              ? `draws in ${fmtCountdown(lotto.next_draw - now / 1000)} →`
              : "tap to play →"}
          </span>
        </button>
      )}

      {live.length > 0 && (
        <section className="nowplaying">
          <h3 className="nowplaying-head"><span className="np-live">🔴 LIVE</span> Now Playing</h3>
          <div className="nowplaying-row">
            {live.map((g) => (
              <button key={g.key} className="np-card" onClick={() => open(g.key as Screen)}>
                <span className="np-emoji">{g.emoji}</span>
                <span className="np-title">{g.title}</span>
                <span className="np-meta">
                  👤 {g.players}
                  {g.spectators > 0 ? ` · 👁 ${g.spectators}` : ""}
                </span>
                <span className="np-cta">{g.spectatable ? "Join / Watch →" : "Join →"}</span>
              </button>
            ))}
          </div>
        </section>
      )}

      {challenge?.game && (
        <button
          className="daily-challenge"
          disabled={!challenge.screen}
          onClick={() => challenge.screen && open(challenge.screen as Screen)}
        >
          <span className="dc-tag">🎯 Daily Challenge</span>
          <span className="dc-game">{challenge.display}</span>
          <span className="dc-cta">
            +{Math.round(((challenge.boost ?? 1.25) - 1) * 100)}% win bonus today
            {challenge.screen ? " · tap to play →" : " · play in chat"}
          </span>
        </button>
      )}

      {/* Search/filter/sort over a single tile is just noise. */}
      {!guest && <div className="home-controls">
        <input
          className="home-search"
          type="search"
          placeholder="🔎 Search games…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          aria-label="Search games"
        />
        <div className="home-chips" role="group" aria-label="Filter games">
          {FILTER_CHIPS.map((c) => (
            <button
              key={c.id}
              className={`home-chip ${filter === c.id ? "active" : ""}`}
              onClick={() => pickFilter(c.id)}
            >
              {c.label}
            </button>
          ))}
        </div>
        <select
          className="home-sort"
          value={sort}
          onChange={(e) => pickSort(e.target.value as HomeSort)}
          aria-label="Sort games"
        >
          <option value="featured">Featured</option>
          <option value="az">A → Z</option>
          <option value="za">Z → A</option>
          <option value="recent">Recently played</option>
        </select>
      </div>}

      {shelfMode ? (
        CATEGORIES.map((c) => {
          const items = sortTiles(allTiles.filter((t) => t.cat === c.id));
          if (items.length === 0) return null;
          return (
            <section key={c.id} className="home-shelf">
              <h3 className="home-shelf-head">{c.label} <span className="home-shelf-count">{items.length}</span></h3>
              <div className="grid">{items.map(tileBtn)}</div>
            </section>
          );
        })
      ) : (
        <div className="grid">{tiles.map(tileBtn)}</div>
      )}
      {!shelfMode && tiles.length === 0 && (
        <p className="muted home-empty">No matches for “{query}” — try a different search or filter.</p>
      )}
      {!guest && <section className="effects">
        <h3>Active effects</h3>
        {effects.length === 0 ? (
          <p className="muted">No active powerups, multipliers, or penalties.</p>
        ) : (
          <div className="effect-chips">
            {effects.map((e, i) => (
              <span key={i} className={`effect-chip ${e.kind}`} title={e.detail}>
                <span className="ec-emoji">{e.emoji}</span>
                <span className="ec-label">{e.label}</span>
                {e.detail && <span className="ec-detail">{e.detail}</span>}
                {e.expires_at ? <span className="ec-time">{relTime(e.expires_at)}</span> : null}
              </span>
            ))}
          </div>
        )}
      </section>}

      <footer className="muted">
        {guest ? "Not signed in — open the activity from Discord to play."
               : `Signed in as ${session.username}`}
      </footer>
    </div>
  );
}
