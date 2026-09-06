import { useEffect, useState, type ReactNode } from "react";
import type { Session } from "../discord";
import { celebrate } from "../effects";
import { BuffBanner, type BuffInfo } from "../components/BuffBanner";
import {
  fnShop, fnNews, fnMap, fnQuizStart, fnQuizAnswer, proxyImg,
  type FNShop, type FNShopEntry, type FNNews, type FNMap, type FNQuizQuestion,
} from "../api";
import "./fortnite.css";

// Fortnite rarity colors (for shop card accents).
const RARITY_COLOR: Record<string, string> = {
  common: "#9aa0a6", uncommon: "#5bbb2e", rare: "#2f7fe0", epic: "#a44dd6",
  legendary: "#e8932a", mythic: "#f5d442", exotic: "#39d5e0", icon: "#3fc5d6",
  marvel: "#b51c1c", dc: "#1c3fb5", gaminglegends: "#6a4bd6", starwars: "#222",
  slurp: "#1ad0c8", lava: "#d6602a", frozen: "#7fd6ff", shadow: "#444",
};
function rarityColor(r?: string): string { return RARITY_COLOR[(r || "").toLowerCase()] || "var(--accent-theme, #fa9c1e)"; }

/** Best store art for a shop entry: polished render → featured → icon. */
function entryArt(e: FNShopEntry): string | undefined {
  return e.newDisplayAsset?.renderImages?.[0]?.image
    || e.brItems?.[0]?.images?.featured
    || e.brItems?.[0]?.images?.icon
    || e.tracks?.[0]?.albumArt;
}
function entryTitle(e: FNShopEntry): string {
  return e.brItems?.[0]?.name || e.tracks?.[0]?.title || (e.devName || "").replace(/^\[VIRTUAL\][0-9 x]*/, "") || "Item";
}
function entryRarity(e: FNShopEntry): string | undefined { return e.brItems?.[0]?.rarity?.value; }

function Modal({ onClose, children }: { onClose: () => void; children: ReactNode }) {
  return (
    <div className="fn-modal-overlay" onClick={onClose}>
      <div className="fn-modal" onClick={(e) => e.stopPropagation()}>
        <button className="fn-modal-close" onClick={onClose} aria-label="Close">✕</button>
        {children}
      </div>
    </div>
  );
}

type Tab = "shop" | "news" | "map" | "weapons";
const TABS: { id: Tab; label: string }[] = [
  { id: "shop", label: "🛒 Item Shop" },
  { id: "news", label: "📰 News" },
  { id: "map", label: "🗺️ Map" },
  { id: "weapons", label: "🔫 Weapons" },
];

export function Fortnite({ session, onBack, mode = "info" }: { session: Session; onBack: () => void; mode?: "info" | "quiz" }) {
  const [tab, setTab] = useState<Tab>("shop");

  if (mode === "quiz") {
    return (
      <div className="fn bank">
        <header className="topbar">
          <button onClick={onBack}>← Back</button>
          <h1>🧩 Fortnite Quiz</h1>
        </header>
        <QuizTab session={session} />
      </div>
    );
  }

  return (
    <div className="fn bank">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>🛒 Fortnite</h1>
      </header>
      <nav className="fn-tabs">
        {TABS.map((t) => (
          <button key={t.id} className={`fn-tab ${tab === t.id ? "active" : ""}`} onClick={() => setTab(t.id)}>
            {t.label}
          </button>
        ))}
      </nav>
      {tab === "shop" && <ShopTab />}
      {tab === "news" && <NewsTab />}
      {tab === "map" && <MapTab />}
      {tab === "weapons" && <WeaponsTab />}
      <p className="fn-credit">Data powered by <a href="https://fortnite-api.com" target="_blank" rel="noreferrer">Fortnite-API.com</a></p>
    </div>
  );
}

// ── Item Shop ────────────────────────────────────────────────────────────────
function ShopTab() {
  const [shop, setShop] = useState<FNShop | null>(null);
  const [selected, setSelected] = useState<FNShopEntry | null>(null);
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let alive = true;
    fnShop().then((s) => { if (alive) setShop(s); })
      .catch((e) => { if (alive) setErr(String(e)); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, []);

  if (loading) return <div className="fn-pane"><p className="muted">Loading the item shop…</p></div>;
  if (err) return <div className="fn-pane"><p className="fn-err">⚠️ {err}</p></div>;
  const entries = (shop?.entries || []).filter((e) => entryArt(e));

  return (
    <div className="fn-pane">
      {shop?.date && <p className="muted">Rotation for {new Date(shop.date).toLocaleDateString()} · {entries.length} items</p>}
      <div className="fn-shop-grid">
        {entries.map((e, i) => {
          const art = entryArt(e);
          return (
            <button className="fn-shop-card" key={`${e.devName}-${i}`} onClick={() => setSelected(e)}
                    style={{ borderColor: rarityColor(entryRarity(e)) }}>
              {e.banner?.value && <span className="fn-badge">{e.banner.value}</span>}
              {art && <img src={proxyImg(art)} alt={entryTitle(e)} loading="lazy" />}
              <div className="fn-shop-body">
                <div className="fn-shop-name">{entryTitle(e)}</div>
                <div className="fn-price">
                  {shop?.vbuckIcon && <img className="fn-vbuck" src={proxyImg(shop.vbuckIcon)} alt="V-Bucks" />}
                  {(e.finalPrice ?? e.regularPrice ?? 0).toLocaleString()}
                  {e.finalPrice != null && e.regularPrice != null && e.finalPrice < e.regularPrice && (
                    <span className="fn-price-old">{e.regularPrice.toLocaleString()}</span>
                  )}
                </div>
              </div>
            </button>
          );
        })}
      </div>
      {selected && (
        <Modal onClose={() => setSelected(null)}>
          <div className="fn-item-detail">
            {entryArt(selected) && <img src={proxyImg(entryArt(selected))} alt={entryTitle(selected)} />}
            <h2>{entryTitle(selected)}</h2>
            {entryRarity(selected) && <p className="fn-rarity" style={{ color: rarityColor(entryRarity(selected)) }}>
              {selected.brItems?.[0]?.rarity?.displayValue}
            </p>}
            <p className="fn-price fn-price-lg">
              {shop?.vbuckIcon && <img className="fn-vbuck" src={proxyImg(shop.vbuckIcon)} alt="V-Bucks" />}
              {(selected.finalPrice ?? selected.regularPrice ?? 0).toLocaleString()} V-Bucks
            </p>
            {selected.brItems && selected.brItems.length > 1 && (
              <p className="muted">Bundle includes {selected.brItems.length} items.</p>
            )}
            <p className="muted fn-disclaimer">Display only — purchase Fortnite items in-game.</p>
          </div>
        </Modal>
      )}
    </div>
  );
}

// ── News ─────────────────────────────────────────────────────────────────────
function NewsTab() {
  const [news, setNews] = useState<FNNews | null>(null);
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let alive = true;
    fnNews().then((n) => { if (alive) setNews(n); })
      .catch((e) => { if (alive) setErr(String(e)); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, []);

  if (loading) return <div className="fn-pane"><p className="muted">Loading news…</p></div>;
  if (err) return <div className="fn-pane"><p className="fn-err">⚠️ {err}</p></div>;
  const motds = news?.br?.motds || [];
  if (motds.length === 0) return <div className="fn-pane"><p className="muted">No news right now.</p></div>;

  return (
    <div className="fn-pane fn-news">
      {motds.map((m) => (
        <div className="fn-news-card" key={m.id || m.title}>
          {(m.tileImage || m.image) && <img src={proxyImg(m.tileImage || m.image)} alt={m.title} loading="lazy" />}
          <div className="fn-news-body">
            <div className="fn-news-title">{m.title}</div>
            {m.body && <div className="muted">{m.body}</div>}
          </div>
        </div>
      ))}
    </div>
  );
}

// ── Map ──────────────────────────────────────────────────────────────────────
function MapTab() {
  const [map, setMap] = useState<FNMap | null>(null);
  const [showPois, setShowPois] = useState(false);
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let alive = true;
    fnMap().then((m) => { if (alive) setMap(m); })
      .catch((e) => { if (alive) setErr(String(e)); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, []);

  if (loading) return <div className="fn-pane"><p className="muted">Loading the map…</p></div>;
  if (err) return <div className="fn-pane"><p className="fn-err">⚠️ {err}</p></div>;
  const img = map?.images?.pois || map?.images?.blank;
  const pois = (map?.pois || []).filter((p) => p.name).sort((a, b) => (a.name || "").localeCompare(b.name || ""));

  return (
    <div className="fn-pane">
      {img && <img className="fn-map-img" src={proxyImg(img)} alt="Current Fortnite map" />}
      {pois.length > 0 && (
        <>
          <button className="fn-tab" onClick={() => setShowPois((v) => !v)}>
            {showPois ? "Hide" : "Show"} named locations ({pois.length})
          </button>
          {showPois && (
            <div className="fn-poi-grid">
              {pois.map((p) => <span className="fn-poi" key={p.id || p.name}>📍 {p.name}</span>)}
            </div>
          )}
        </>
      )}
    </div>
  );
}

// ── Weapons (link-out — no free API exposes the live loot pool) ──────────────
function WeaponsTab() {
  return (
    <div className="fn-pane fn-weapons">
      <div className="fn-card">
        <h3 className="bank-h">🔫 Current Loot Pool</h3>
        <p className="muted">
          The live list of un-vaulted weapons (and Zero Build's loot pool) isn't available from a free API,
          so it can't be shown here directly. These community trackers stay current with each patch:
        </p>
        <div className="fn-links">
          <a className="fn-link-btn" href="https://fortnite.gg/loot-pool" target="_blank" rel="noreferrer">fortnite.gg — Loot Pool</a>
          <a className="fn-link-btn" href="https://www.gamesradar.com/fortnite-new-weapons-unvaulted/" target="_blank" rel="noreferrer">GamesRadar — Unvaulted Weapons</a>
        </div>
      </div>
    </div>
  );
}

// ── Quiz (name this skin — Bucks payout, mirrors the OW quiz) ────────────────
function QuizTab({ session: _session }: { session: Session }) {
  const [q, setQ] = useState<FNQuizQuestion | null>(null);
  const [answered, setAnswered] = useState<{ correct: boolean; correct_answer: string; reward: number; on_cooldown?: boolean } | null>(null);
  const [buff, setBuff] = useState<BuffInfo | null>(null);
  const [msg, setMsg] = useState("Name the cosmetic from its icon — correct answers pay Bucks + RPG XP.");
  const [busy, setBusy] = useState(false);
  const [cooldown, setCooldown] = useState(0); // seconds until the next payout quiz

  useEffect(() => {
    if (cooldown <= 0) return;
    const id = setInterval(() => setCooldown((c) => Math.max(0, c - 1)), 1000);
    return () => clearInterval(id);
  }, [cooldown]);

  async function start() {
    if (busy || cooldown > 0) return;
    setBusy(true); setAnswered(null); setBuff(null); setMsg("");
    try {
      const res = await fnQuizStart();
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
      const res = await fnQuizAnswer(option);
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
    <div className="fn-pane fn-quiz">
      {q ? (
        <>
          {q.image && <img className="fn-quiz-img" src={proxyImg(q.image)} alt="" />}
          <p className="muted">Name this cosmetic:</p>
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
