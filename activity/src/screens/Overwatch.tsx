import { useEffect, useState, type ReactNode } from "react";
import type { Session } from "../discord";
import { celebrate } from "../effects";
import { BuffBanner, type BuffInfo } from "../components/BuffBanner";
import {
  owHeroes, owHero, owStats, owMaps, owCounters, owPlayerSearch,
  owPlayerSummary, owPlayerStats, owQuizStart, owQuizAnswer, proxyImg,
  type OWHero, type OWHeroDetail, type OWStatRow, type OWCounters,
  type OWMap, type OWPlayerSearchResult, type OWPlayerSummary, type OWPlayerStats,
  type OWQuizQuestion,
} from "../api";
import "./overwatch.css";

// ── shared helpers (ported from utils/overwatch_constants.py) ───────────────
const ROLE_COLOR: Record<string, string> = {
  tank: "#5A8FE1", damage: "#E6443D", support: "#13A549",
};
const ROLE_EMOJI: Record<string, string> = { tank: "🛡️", damage: "⚔️", support: "❤️" };
function roleColor(role?: string): string { return ROLE_COLOR[(role || "").toLowerCase()] || "#FA9C1E"; }
function winrateColor(wr?: number): string {
  if (wr == null) return "var(--text-dim, #888)";
  if (wr >= 55) return "#2ECC71";
  if (wr >= 50) return "#F1C40F";
  return "#E74C3C";
}
function fmtPct(v?: number): string { return v == null ? "—" : `${v.toFixed(1)}%`; }
/** Capitalize the first letter for display (e.g. "control" -> "Control"). */
function cap(s?: string): string { return s ? s.charAt(0).toUpperCase() + s.slice(1) : ""; }
function capList(list?: string[]): string { return (list || []).map(cap).join(" · "); }
function fmtTime(seconds?: number): string {
  if (!seconds) return "0m";
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m`;
  return `${seconds}s`;
}
function countryFlag(code?: string): string {
  if (!code || code.length !== 2) return "🗺️";
  const base = 0x1f1e6;
  return String.fromCodePoint(...[...code.toUpperCase()].map((c) => base + (c.charCodeAt(0) - 65)));
}
/** Horizontal stat bar (pick/win rate) — width scaled to `max`. */
function StatBar({ value, max = 100, color }: { value?: number; max?: number; color?: string }) {
  const pct = Math.max(0, Math.min(100, ((value ?? 0) / max) * 100));
  return (
    <div className="ow-bar">
      <div className="ow-bar-fill" style={{ width: `${pct}%`, background: color || "var(--accent-theme)" }} />
    </div>
  );
}

/** Lightweight modal overlay (click backdrop or ✕ to close). */
function Modal({ onClose, children }: { onClose: () => void; children: ReactNode }) {
  return (
    <div className="ow-modal-overlay" onClick={onClose}>
      <div className="ow-modal" onClick={(e) => e.stopPropagation()}>
        <button className="ow-modal-close" onClick={onClose} aria-label="Close">✕</button>
        {children}
      </div>
    </div>
  );
}

type Tab = "heroes" | "meta" | "maps" | "players" | "counters";
const TABS: { id: Tab; label: string }[] = [
  { id: "heroes", label: "🦸 Heroes" },
  { id: "meta", label: "📊 Meta" },
  { id: "maps", label: "🗺️ Maps" },
  { id: "players", label: "🎮 Players" },
  { id: "counters", label: "⚔️ Counters" },
];

export function Overwatch({ session, onBack, mode = "info" }: { session: Session; onBack: () => void; mode?: "info" | "quiz" }) {
  const [tab, setTab] = useState<Tab>("heroes");

  if (mode === "quiz") {
    return (
      <div className="ow bank">
        <header className="topbar">
          <button onClick={onBack}>← Back</button>
          <h1>🎯 Overwatch Quiz</h1>
        </header>
        <QuizTab session={session} />
      </div>
    );
  }

  return (
    <div className="ow bank">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>🎯 Overwatch</h1>
      </header>
      <nav className="ow-tabs">
        {TABS.map((t) => (
          <button key={t.id} className={`ow-tab ${tab === t.id ? "active" : ""}`} onClick={() => setTab(t.id)}>
            {t.label}
          </button>
        ))}
      </nav>
      {tab === "heroes" && <HeroesTab />}
      {tab === "meta" && <MetaTab />}
      {tab === "maps" && <MapsTab />}
      {tab === "players" && <PlayersTab />}
      {tab === "counters" && <CountersTab />}
    </div>
  );
}

// ── Heroes ──────────────────────────────────────────────────────────────────
type HeroSort = "az" | "za" | "role";
const HERO_SORTS: [HeroSort, string][] = [["az", "A → Z"], ["za", "Z → A"], ["role", "By role"]];

function HeroCard({ hero, onClick }: { hero: OWHero; onClick: () => void }) {
  return (
    <button className="ow-hero-card" onClick={onClick} style={{ borderColor: roleColor(hero.role) }}>
      {hero.portrait && <img src={proxyImg(hero.portrait)} alt={hero.name} loading="lazy" />}
      <span className="ow-hero-name">{hero.name}</span>
      <span className="ow-hero-role" style={{ color: roleColor(hero.role) }}>
        {ROLE_EMOJI[hero.role] || ""} {cap(hero.role)}
      </span>
    </button>
  );
}

function HeroesTab() {
  const [role, setRole] = useState<string>("");
  const [sort, setSort] = useState<HeroSort>("az");
  const [heroes, setHeroes] = useState<OWHero[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setErr("");
    owHeroes(role || undefined)
      .then((h) => { if (alive) setHeroes(h); })
      .catch((e) => { if (alive) setErr(String(e)); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [role]);

  const byName = (a: OWHero, b: OWHero) => a.name.localeCompare(b.name);
  const sorted = [...heroes].sort(byName);
  if (sort === "za") sorted.reverse();
  // "By role" only makes sense when not already filtered to one role.
  const grouped = sort === "role" && !role;

  return (
    <div className="ow-pane">
      <div className="ow-chips">
        {["", "tank", "damage", "support"].map((r) => (
          <button key={r || "all"} className={`ow-chip ${role === r ? "active" : ""}`} onClick={() => setRole(r)}>
            {r ? `${ROLE_EMOJI[r]} ${cap(r)}` : "All"}
          </button>
        ))}
        <label className="ow-select ow-sort">
          <span>Sort</span>
          <select value={sort} onChange={(e) => setSort(e.target.value as HeroSort)}>
            {HERO_SORTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </label>
      </div>
      {loading && <p className="muted">Loading heroes…</p>}
      {err && <p className="ow-err">⚠️ {err}</p>}
      {grouped ? (
        ROLES.map((rk) => {
          const inRole = heroes.filter((h) => (h.role || "").toLowerCase() === rk).sort(byName);
          if (inRole.length === 0) return null;
          return (
            <div key={rk}>
              <h3 className="bank-h" style={{ color: roleColor(rk) }}>{ROLE_EMOJI[rk]} {cap(rk)}</h3>
              <div className="ow-hero-grid">
                {inRole.map((h) => <HeroCard key={h.key} hero={h} onClick={() => setSelected(h.key)} />)}
              </div>
            </div>
          );
        })
      ) : (
        <div className="ow-hero-grid">
          {sorted.map((h) => <HeroCard key={h.key} hero={h} onClick={() => setSelected(h.key)} />)}
        </div>
      )}
      {selected && <HeroDetailModal heroKey={selected} onClose={() => setSelected(null)} />}
    </div>
  );
}

function HeroDetailModal({ heroKey, onClose }: { heroKey: string; onClose: () => void }) {
  const [data, setData] = useState<{ hero: OWHeroDetail; counters: OWCounters | null; stats: OWStatRow | null } | null>(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    let alive = true;
    setData(null); setErr("");
    owHero(heroKey).then((d) => { if (alive) setData(d); }).catch((e) => { if (alive) setErr(String(e)); });
    return () => { alive = false; };
  }, [heroKey]);

  return (
    <Modal onClose={onClose}>
      {err && <p className="ow-err">⚠️ {err}</p>}
      {!err && !data && <p className="muted">Loading…</p>}
      {data && (() => {
        const { hero, counters, stats } = data;
        const hp = hero.hitpoints;
        return (
          <div className="ow-detail">
            <div className="ow-detail-head" style={{ borderColor: roleColor(hero.role) }}>
              {hero.portrait && <img className="ow-detail-portrait" src={proxyImg(hero.portrait)} alt={hero.name} />}
              <div>
                <h2>{hero.name}</h2>
                <p className="ow-hero-role" style={{ color: roleColor(hero.role) }}>{ROLE_EMOJI[hero.role] || ""} {cap(hero.role)}</p>
                {hp && <p className="muted ow-hp">❤️ {hp.health ?? 0} · 🛡️ {hp.armor ?? 0} · 🔵 {hp.shields ?? 0} = <b>{hp.total ?? 0}</b></p>}
              </div>
            </div>

            {hero.description && <p className="ow-desc">{hero.description}</p>}

            {stats && (
              <div className="ow-card">
                <h3 className="bank-h">Live Meta (PC · Comp · Americas)</h3>
                <div className="ow-statline"><span>Pick rate</span><StatBar value={stats.pickrate} max={15} /><b>{fmtPct(stats.pickrate)}</b></div>
                <div className="ow-statline"><span>Win rate</span><StatBar value={stats.winrate} color={winrateColor(stats.winrate)} /><b style={{ color: winrateColor(stats.winrate) }}>{fmtPct(stats.winrate)}</b></div>
              </div>
            )}

            {hero.abilities && hero.abilities.length > 0 && (
              <div className="ow-card">
                <h3 className="bank-h">Abilities</h3>
                {hero.abilities.map((a) => (
                  <div className="ow-ability" key={a.name}>
                    <div className="ow-ability-name">{a.name}{a.video?.link?.mp4 && <a href={a.video.link.mp4} target="_blank" rel="noreferrer"> ▶ demo</a>}</div>
                    {a.description && <div className="muted">{a.description}</div>}
                  </div>
                ))}
              </div>
            )}

            {counters && <CounterBlock counters={counters} />}

            {hero.story?.summary && (
              <div className="ow-card">
                <h3 className="bank-h">Lore</h3>
                <p className="muted">{hero.story.summary}</p>
                {hero.story.media?.link && <a href={hero.story.media.link} target="_blank" rel="noreferrer">Origin story ▶</a>}
              </div>
            )}
          </div>
        );
      })()}
    </Modal>
  );
}

// ── Meta ────────────────────────────────────────────────────────────────────
const PLATFORMS = [["pc", "PC"], ["console", "Console"]];
const MODES = [["competitive", "Competitive"], ["quickplay", "Quickplay"]];
const REGIONS = [["americas", "Americas"], ["europe", "Europe"], ["asia", "Asia"]];
const DIVISIONS = [["", "All ranks"], ["bronze", "Bronze"], ["silver", "Silver"], ["gold", "Gold"], ["platinum", "Platinum"], ["diamond", "Diamond"], ["master", "Master"], ["grandmaster", "Grandmaster"]];
const ROLES = ["tank", "damage", "support"];

function MetaTab() {
  const [platform, setPlatform] = useState("pc");
  const [gamemode, setGamemode] = useState("competitive");
  const [region, setRegion] = useState("americas");
  const [division, setDivision] = useState("");
  // Stats rows from OverFast don't carry a role, so we fetch each role
  // separately (same as the !owmeta command) and key the results by role.
  const [byRole, setByRole] = useState<Record<string, OWStatRow[]>>({});
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(true);

  const compPc = gamemode === "competitive" && platform === "pc";

  useEffect(() => {
    let alive = true;
    setLoading(true); setErr("");
    Promise.all(ROLES.map((role) =>
      owStats({ platform, gamemode, region, role, division: compPc ? division : undefined })
        .then((r) => [role, r.stats || []] as const)
    ))
      .then((pairs) => { if (alive) setByRole(Object.fromEntries(pairs)); })
      .catch((e) => { if (alive) setErr(String(e)); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [platform, gamemode, region, division, compPc]);

  return (
    <div className="ow-pane">
      <div className="ow-selectors">
        <Select label="Platform" value={platform} onChange={setPlatform} options={PLATFORMS} />
        <Select label="Mode" value={gamemode} onChange={setGamemode} options={MODES} />
        <Select label="Region" value={region} onChange={setRegion} options={REGIONS} />
        {compPc && <Select label="Rank" value={division} onChange={setDivision} options={DIVISIONS} />}
      </div>
      {loading && <p className="muted">Loading meta…</p>}
      {err && <p className="ow-err">⚠️ {err}</p>}
      {!loading && !err && ROLES.map((role) => {
        const roleRows = byRole[role] || [];
        if (roleRows.length === 0) return null;
        const byPick = [...roleRows].sort((a, b) => (b.pickrate ?? 0) - (a.pickrate ?? 0)).slice(0, 5);
        const byWin = [...roleRows].sort((a, b) => (b.winrate ?? 0) - (a.winrate ?? 0)).slice(0, 5);
        return (
          <div className="ow-card" key={role} style={{ borderLeftColor: roleColor(role) }}>
            <h3 className="bank-h" style={{ color: roleColor(role) }}>{ROLE_EMOJI[role]} {cap(role)}</h3>
            <div className="ow-meta-cols">
              <div>
                <div className="ow-meta-h">🔥 Top Pick Rate</div>
                {byPick.map((r) => (
                  <div className="ow-statline" key={r.hero}><span>{cap(r.hero)}</span><StatBar value={r.pickrate} max={15} /><b>{fmtPct(r.pickrate)}</b></div>
                ))}
              </div>
              <div>
                <div className="ow-meta-h">🏆 Top Win Rate</div>
                {byWin.map((r) => (
                  <div className="ow-statline" key={r.hero}><span>{cap(r.hero)}</span><StatBar value={r.winrate} color={winrateColor(r.winrate)} /><b style={{ color: winrateColor(r.winrate) }}>{fmtPct(r.winrate)}</b></div>
                ))}
              </div>
            </div>
          </div>
        );
      })}
      {!loading && !err && Object.values(byRole).every((r) => r.length === 0) && (
        <p className="muted">No stats available for this filter combination.</p>
      )}
    </div>
  );
}

function Select({ label, value, onChange, options }: { label: string; value: string; onChange: (v: string) => void; options: string[][] }) {
  return (
    <label className="ow-select">
      <span>{label}</span>
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
    </label>
  );
}

// ── Maps ────────────────────────────────────────────────────────────────────
function MapsTab() {
  const [maps, setMaps] = useState<OWMap[]>([]);
  const [selected, setSelected] = useState<OWMap | null>(null);
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let alive = true;
    owMaps().then((m) => { if (alive) setMaps(m); })
      .catch((e) => { if (alive) setErr(String(e)); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, []);

  if (loading) return <div className="ow-pane"><p className="muted">Loading maps…</p></div>;
  if (err) return <div className="ow-pane"><p className="ow-err">⚠️ {err}</p></div>;
  return (
    <div className="ow-pane ow-map-grid">
      {maps.map((m) => (
        <button className="ow-map-card" key={m.key} onClick={() => setSelected(m)}>
          {m.screenshot && <img src={proxyImg(m.screenshot)} alt={m.name} loading="lazy" />}
          <div className="ow-map-body">
            <div className="ow-map-name">{countryFlag(m.country_code)} {m.name}</div>
            <div className="muted">{m.location}</div>
            {m.gamemodes && m.gamemodes.length > 0 && <div className="ow-map-modes">{capList(m.gamemodes)}</div>}
          </div>
        </button>
      ))}
      {selected && (
        <Modal onClose={() => setSelected(null)}>
          <div className="ow-map-detail">
            {selected.screenshot && <img src={proxyImg(selected.screenshot)} alt={selected.name} />}
            <h2>{countryFlag(selected.country_code)} {selected.name}</h2>
            {selected.location && <p className="muted">📍 {selected.location}</p>}
            {selected.gamemodes && selected.gamemodes.length > 0 && (
              <p><b>Modes:</b> {capList(selected.gamemodes)}</p>
            )}
          </div>
        </Modal>
      )}
    </div>
  );
}

// ── Players ─────────────────────────────────────────────────────────────────
function PlayersTab() {
  const [name, setName] = useState("");
  const [results, setResults] = useState<OWPlayerSearchResult[] | null>(null);
  const [playerId, setPlayerId] = useState<string | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  async function search() {
    const q = name.trim();
    if (!q) return;
    setBusy(true); setErr(""); setResults(null); setPlayerId(null);
    try {
      // A full BattleTag (Name#1234 / Name-1234) can skip the search step.
      if (/[#-]\d+$/.test(q)) { setPlayerId(q.replace("#", "-")); return; }
      const res = await owPlayerSearch(q);
      setResults(res.results || []);
    } catch (e) { setErr(String(e)); }
    finally { setBusy(false); }
  }

  if (playerId) return <PlayerProfile playerId={playerId} onBack={() => setPlayerId(null)} />;

  return (
    <div className="ow-pane">
      <div className="ow-search">
        <input placeholder="BattleTag (e.g. Player#1234)" value={name}
               onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === "Enter" && search()} />
        <button disabled={busy} onClick={search}>Search</button>
      </div>
      <p className="muted">Tip: paste the full <code>Name#1234</code> to jump straight to a profile.</p>
      {err && <p className="ow-err">⚠️ {err}</p>}
      {results && results.length === 0 && <p className="muted">No players found. Try the full BattleTag.</p>}
      {results && results.map((r) => (
        <button key={r.player_id} className="ow-result" onClick={() => setPlayerId(r.player_id)}>
          <span>{r.username}</span>
          <span className="muted">{r.is_public ? "🌐 public" : "🔒 private"}</span>
        </button>
      ))}
    </div>
  );
}

function PlayerProfile({ playerId, onBack }: { playerId: string; onBack: () => void }) {
  const [summary, setSummary] = useState<OWPlayerSummary | null>(null);
  const [stats, setStats] = useState<OWPlayerStats | null>(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    let alive = true;
    setErr("");
    owPlayerSummary(playerId).then((s) => { if (alive) setSummary(s); }).catch((e) => { if (alive) setErr(String(e)); });
    owPlayerStats(playerId).then((s) => { if (alive) setStats(s); }).catch(() => { /* stats may be private */ });
    return () => { alive = false; };
  }, [playerId]);

  if (err) return <div className="ow-pane"><button className="ow-chip" onClick={onBack}>← Search</button><p className="ow-err">⚠️ {err}</p><p className="muted">Profile may be private. Set your career profile to public in Overwatch.</p></div>;
  if (!summary) return <div className="ow-pane"><button className="ow-chip" onClick={onBack}>← Search</button><p className="muted">Loading profile…</p></div>;

  const topHeroes = stats?.heroes
    ? Object.entries(stats.heroes).sort((a, b) => (b[1].time_played ?? 0) - (a[1].time_played ?? 0)).slice(0, 5)
    : [];

  return (
    <div className="ow-pane">
      <button className="ow-chip" onClick={onBack}>← Search</button>
      <div className="ow-profile-head" style={summary.namecard ? { backgroundImage: `url(${summary.namecard})` } : undefined}>
        {summary.avatar && <img className="ow-avatar" src={proxyImg(summary.avatar)} alt={summary.username} />}
        <div className="ow-profile-meta">
          <h2>{summary.username}</h2>
          {summary.title && <p className="muted">{summary.title}</p>}
          {summary.endorsement?.level != null && <p>⭐ Endorsement {summary.endorsement.level}</p>}
        </div>
      </div>

      {summary.competitive && (
        <div className="ow-card">
          <h3 className="bank-h">Competitive Ranks</h3>
          {Object.entries(summary.competitive).map(([plat, roles]) => {
            if (!roles || typeof roles !== "object") return null;
            const rankRows = Object.entries(roles).filter(([, v]) => v && typeof v === "object" && "division" in (v as object));
            if (rankRows.length === 0) return null;
            return (
              <div key={plat} className="ow-ranks">
                <div className="ow-meta-h">{plat.toUpperCase()}</div>
                {rankRows.map(([roleKey, rank]) => {
                  const r = rank as { division?: string; tier?: number };
                  return (
                    <div className="ow-statline" key={roleKey}>
                      <span style={{ color: roleColor(roleKey) }}>{ROLE_EMOJI[roleKey] || ""} {cap(roleKey)}</span>
                      <span>{r.division ? `${cap(r.division)} ${r.tier ?? ""}` : "—"}</span>
                    </div>
                  );
                })}
              </div>
            );
          })}
        </div>
      )}

      {stats?.general && (
        <div className="ow-card">
          <h3 className="bank-h">Overall (Competitive)</h3>
          <p className="muted">
            {stats.general.games_played ?? 0} games · {fmtPct(stats.general.winrate)} WR · {(stats.general.kda ?? 0).toFixed(2)} KDA · {fmtTime(stats.general.time_played ? stats.general.time_played / 1000 : 0)}
          </p>
        </div>
      )}

      {topHeroes.length > 0 && (
        <div className="ow-card">
          <h3 className="bank-h">Most Played Heroes</h3>
          {topHeroes.map(([hero, s]) => (
            <div className="ow-statline" key={hero}>
              <span>{cap(hero)}</span>
              <span className="muted">{fmtTime(s.time_played ? s.time_played / 1000 : 0)} · {fmtPct(s.winrate)}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// ── Counters ────────────────────────────────────────────────────────────────
function CounterBlock({ counters }: { counters: OWCounters }) {
  const renderList = (picks?: { hero: string; reason?: string }[], emoji = "") =>
    (picks || []).map((p) => (
      <div className="ow-counter-row" key={p.hero}>
        <b>{emoji} {cap(p.hero)}</b>{p.reason && <span className="muted"> — {p.reason}</span>}
      </div>
    ));
  return (
    <div className="ow-card">
      <h3 className="bank-h">Counter Intelligence</h3>
      {(counters.countered_by?.hard?.length || counters.countered_by?.soft?.length) ? (
        <div className="ow-counter-group">
          <div className="ow-meta-h">🛑 Countered By</div>
          {renderList(counters.countered_by?.hard, "🔴")}
          {renderList(counters.countered_by?.soft, "🟠")}
        </div>
      ) : null}
      {(counters.counters?.hard?.length || counters.counters?.soft?.length) ? (
        <div className="ow-counter-group">
          <div className="ow-meta-h">💪 Strong Against</div>
          {renderList(counters.counters?.hard, "🟢")}
          {renderList(counters.counters?.soft, "🟡")}
        </div>
      ) : null}
      {counters.synergies && counters.synergies.length > 0 && (
        <div className="ow-counter-group">
          <div className="ow-meta-h">🤝 Synergies</div>
          {renderList(counters.synergies, "🤝")}
        </div>
      )}
    </div>
  );
}

function CountersTab() {
  const [heroes, setHeroes] = useState<OWHero[]>([]);
  const [key, setKey] = useState("");
  const [data, setData] = useState<OWCounters | null>(null);
  const [err, setErr] = useState("");

  useEffect(() => { owHeroes().then(setHeroes).catch((e) => setErr(String(e))); }, []);
  useEffect(() => {
    if (!key) { setData(null); return; }
    let alive = true;
    setErr("");
    owCounters(key).then((d) => { if (alive) setData(d.counters); }).catch((e) => { if (alive) { setData(null); setErr(String(e)); } });
    return () => { alive = false; };
  }, [key]);

  return (
    <div className="ow-pane">
      <label className="ow-select ow-select-wide">
        <span>Pick a hero</span>
        <select value={key} onChange={(e) => setKey(e.target.value)}>
          <option value="">— choose —</option>
          {heroes.map((h) => <option key={h.key} value={h.key}>{h.name}</option>)}
        </select>
      </label>
      {err && <p className="ow-err">⚠️ {err}</p>}
      {key && !data && !err && <p className="muted">No counter data for that hero yet.</p>}
      {data && <CounterBlock counters={data} />}
    </div>
  );
}

// ── Quiz (mirrors Trivia solo: Bucks payout + buff banner) ──────────────────
function QuizTab({ session: _session }: { session: Session }) {
  const [q, setQ] = useState<OWQuizQuestion | null>(null);
  const [answered, setAnswered] = useState<{ correct: boolean; correct_answer: string; reward: number; on_cooldown?: boolean } | null>(null);
  const [buff, setBuff] = useState<BuffInfo | null>(null);
  const [msg, setMsg] = useState("Guess which hero owns the ability — correct answers pay Bucks + RPG XP.");
  const [busy, setBusy] = useState(false);
  const [cooldown, setCooldown] = useState(0); // seconds until the next payout quiz

  // Tick the payout cooldown down to 0 so the Start button re-enables itself.
  useEffect(() => {
    if (cooldown <= 0) return;
    const id = setInterval(() => setCooldown((c) => Math.max(0, c - 1)), 1000);
    return () => clearInterval(id);
  }, [cooldown]);

  async function start() {
    if (busy || cooldown > 0) return;
    setBusy(true); setAnswered(null); setBuff(null); setMsg("");
    try {
      const res = await owQuizStart();
      if (res.on_cooldown) {
        setQ(null); setCooldown(res.remaining_seconds ?? 0);
        setMsg(`⏳ Hang on — next quiz in ${res.remaining_seconds ?? 0}s.`);
      } else if (!res.success) { setQ(null); setMsg(`❌ ${res.reason ?? "Could not start a quiz."}`); }
      else setQ(res);
    } catch (e) { setQ(null); setMsg(String(e)); }
    finally { setBusy(false); }
  }

  async function answer(option: string) {
    if (busy || answered) return;
    setBusy(true);
    try {
      const res = await owQuizAnswer(option);
      if (!res.success || typeof res.correct_answer !== "string") {
        setQ(null); setMsg(`❌ ${res.reason ?? "That quiz expired — start a new one."}`); return;
      }
      setAnswered({ correct: res.correct, correct_answer: res.correct_answer, reward: res.reward, on_cooldown: res.on_cooldown });
      setBuff(res.buff ?? null);
      if (res.correct && res.on_cooldown) { setCooldown(res.remaining_seconds ?? 0); setMsg(`✅ Correct! Payout cooling down — next reward in ${res.remaining_seconds ?? 0}s.`); }
      else if (res.correct) setMsg(`✅ Correct! +${res.reward} Bucks`);
      else setMsg(`❌ Wrong — it was “${res.correct_answer}”.`);
      celebrate(res.correct && !res.on_cooldown);
    } catch (e) { setMsg(String(e)); }
    finally { setBusy(false); }
  }

  return (
    <div className="ow-pane ow-quiz">
      {q ? (
        <>
          {q.hero_portrait && <img className="ow-quiz-portrait" src={proxyImg(q.hero_portrait)} alt="" />}
          <p className="muted">Which hero has this ability?</p>
          <h2 className="ow-quiz-ability">{q.ability.name}</h2>
          {q.ability.description && <p className="ow-desc">{q.ability.description}</p>}
          <div className="quest-choices">
            {q.options.map((o) => {
              const cls = answered
                ? o === answered.correct_answer ? "quest-choice correct-ans" : "quest-choice"
                : "quest-choice";
              return <button key={o} className={cls} disabled={busy || !!answered} onClick={() => answer(o)}>{o}</button>;
            })}
          </div>
        </>
      ) : (
        <p className="cf-msg">{msg}</p>
      )}

      {(answered || !q) && (
        <>
          {answered && <p className="cf-msg">{msg}</p>}
          {answered && <BuffBanner buff={buff} />}
          <div className="cf-actions"><button disabled={busy || cooldown > 0} onClick={start}>{cooldown > 0 ? `Next quiz in ${cooldown}s` : q ? "Next question" : "Start quiz"}</button></div>
        </>
      )}
    </div>
  );
}
