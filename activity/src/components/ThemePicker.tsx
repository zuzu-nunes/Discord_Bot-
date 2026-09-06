import { useEffect, useRef, useState } from "react";
import { buyTheme, getInventory, getThemeShop, type ThemeShopItem } from "../api";
import { getSession } from "../discord";
import { setThemeFx } from "../themeFx";

const THEMES = [
  { id: "midnight", label: "🌌 Midnight" },
  { id: "sapphire", label: "💎 Sapphire" },
  { id: "abyss", label: "🌊 Midnight Ocean" },
  { id: "casino", label: "🎰 Casino" },
  { id: "crimson", label: "♦️ Crimson Casino" },
  { id: "vegas", label: "🎲 Vegas Strip" },
  { id: "montecarlo", label: "♠️ Monte Carlo" },
  { id: "sakura", label: "🌸 Sakura Parlour" },
  { id: "lofi", label: "🎧 Lo-Fi Rain" },
  { id: "drift", label: "🌀 Drift (animated)" },
  { id: "synthwave", label: "🌆 Synthwave" },
  { id: "forest", label: "🌲 Forest" },
  { id: "ocean", label: "🐬 Ocean" },
  { id: "sunset", label: "🌇 Sunset" },
  { id: "carbon", label: "⬛ Carbon" },
];

// Premium animated themes are sold as permanent unlocks (inventory items whose
// id doubles as the data-theme value). Listed here so the picker can render
// them locked before ownership loads; the live catalog/price comes from the API.
const PREMIUM_THEME_IDS = [
  "theme_bubbles", "theme_chips", "theme_starfield",
  "theme_aurora", "theme_neon", "theme_prism",
  "theme_inferno", "theme_frost", "theme_fireworks",
];
const DEFAULT_THEME = "midnight";
const PREVIEW_SECONDS = 10;

// Accent swatches. `id: ""` = use the theme's own accent. Each entry sets
// --accent-custom (and a darker hover) on <body>, overriding --accent-theme.
const ACCENTS: { id: string; color: string; hover: string; label: string }[] = [
  { id: "", color: "", hover: "", label: "Theme default" },
  { id: "blurple", color: "#5865f2", hover: "#4752c4", label: "Blurple" },
  { id: "sky", color: "#4f7cff", hover: "#3d63d8", label: "Sky" },
  { id: "teal", color: "#28c2d6", hover: "#20a0b1", label: "Teal" },
  { id: "emerald", color: "#2f9e54", hover: "#268047", label: "Emerald" },
  { id: "gold", color: "#e0a93c", hover: "#c4912f", label: "Gold" },
  { id: "magenta", color: "#ff4fb0", hover: "#e2389c", label: "Magenta" },
  { id: "crimson", color: "#d8434b", hover: "#b9343b", label: "Crimson" },
];

const ACCENT_BY_ID = new Map(ACCENTS.map((a) => [a.id, a]));

// Card-back designs (free) for all card games — applied as body[data-cardback]
// and styled in styles.css (.pcard.back variants).
const CARD_BACKS = [
  { id: "classic", label: "🂠 Classic" },
  { id: "crimson", label: "♦️ Crimson" },
  { id: "royal", label: "♠️ Royal Blue" },
  { id: "emerald", label: "♣️ Emerald" },
  { id: "gold", label: "👑 Gold" },
  { id: "midnight", label: "🌌 Midnight" },
];
const DEFAULT_CARDBACK = "classic";

export function ThemePicker() {
  const [theme, setTheme] = useState<string>(() => localStorage.getItem("activity-theme") || DEFAULT_THEME);
  const [accent, setAccent] = useState<string>(() => localStorage.getItem("activity-accent") || "");
  const [cardback, setCardback] = useState<string>(() => localStorage.getItem("activity-cardback") || DEFAULT_CARDBACK);
  const [open, setOpen] = useState(false);
  const [premium, setPremium] = useState<ThemeShopItem[]>([]);
  const [owned, setOwned] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState("");
  // Free try-before-you-buy: temporarily applies a locked premium theme
  // without ever touching the persisted choice. {id, left: seconds remaining}.
  const [preview, setPreview] = useState<{ id: string; left: number } | null>(null);
  const rootRef = useRef<HTMLDivElement | null>(null);

  // Dismiss the menu when clicking/tapping anywhere outside the picker.
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent | TouchEvent) => {
      const root = rootRef.current;
      if (root && e.target instanceof Node && !root.contains(e.target)) setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("touchstart", onDown);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("touchstart", onDown);
    };
  }, [open]);

  // Load the premium catalog + ownership when the menu first opens.
  useEffect(() => {
    if (!open) return;
    getThemeShop().then((r) => setPremium(r.items)).catch(() => {});
    let uid = "";
    try {
      uid = getSession().userId;
    } catch {
      return;
    }
    getInventory(uid)
      .then((r) => setOwned(new Set(r.inventory.filter((i) => i.count > 0).map((i) => i.id))))
      .catch(() => {});
  }, [open]);

  // A running preview wins over the chosen theme on screen, but only the
  // chosen theme is ever persisted.
  useEffect(() => {
    const active = preview?.id ?? theme;
    document.body.dataset.theme = active;
    setThemeFx(active); // canvas backdrops (chips/starfield) live in themeFx.ts
  }, [theme, preview]);
  useEffect(() => {
    localStorage.setItem("activity-theme", theme);
  }, [theme]);

  // Preview countdown: tick once a second, revert when it hits zero.
  useEffect(() => {
    if (!preview) return;
    const id = setInterval(() => {
      setPreview((p) => (p && p.left > 1 ? { ...p, left: p.left - 1 } : null));
    }, 1000);
    return () => clearInterval(id);
  }, [preview !== null]); // eslint-disable-line react-hooks/exhaustive-deps

  // Guard: if a premium theme is selected but we can confirm it's NOT owned,
  // fall back to default. We only downgrade once ownership has actually loaded
  // (a non-empty set) so a failed/slow fetch never strips a legit theme.
  useEffect(() => {
    if (PREMIUM_THEME_IDS.includes(theme) && owned.size > 0 && !owned.has(theme)) {
      setTheme(DEFAULT_THEME);
    }
  }, [owned, theme]);

  // Card back applies globally to every .pcard.back across the card games.
  useEffect(() => {
    document.body.dataset.cardback = cardback;
    localStorage.setItem("activity-cardback", cardback);
  }, [cardback]);

  useEffect(() => {
    const a = ACCENT_BY_ID.get(accent);
    if (a && a.color) {
      document.body.style.setProperty("--accent-custom", a.color);
      document.body.style.setProperty("--accent-custom-hover", a.hover);
    } else {
      document.body.style.removeProperty("--accent-custom");
      document.body.style.removeProperty("--accent-custom-hover");
    }
    localStorage.setItem("activity-accent", accent);
  }, [accent]);

  async function purchase(it: ThemeShopItem) {
    setBusy(it.id);
    setMsg("");
    try {
      const res = await buyTheme(it.id);
      if (res.success) {
        setOwned((prev) => new Set(prev).add(it.id));
        setPreview(null);
        setTheme(it.id); // unlock + apply immediately
        setMsg(`✅ Unlocked ${it.name}`);
      } else {
        setMsg(`❌ ${res.reason ?? "Purchase failed"}`);
      }
    } catch (e) {
      setMsg(`❌ ${String(e)}`);
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="theme-picker" ref={rootRef}>
      {open && (
        <div className="tp-menu">
          <div className="tp-section">Theme</div>
          {THEMES.map((t) => (
            <button
              key={t.id}
              className={t.id === theme ? "active" : ""}
              onClick={() => {
                setPreview(null);
                setTheme(t.id);
              }}
            >
              {t.label}
            </button>
          ))}

          <div className="tp-section">Premium ✨</div>
          {premium.map((t) => {
            const isOwned = owned.has(t.id);
            if (isOwned) {
              return (
                <button
                  key={t.id}
                  className={t.id === theme ? "active" : ""}
                  onClick={() => {
                    setPreview(null);
                    setTheme(t.id);
                  }}
                >
                  {t.name}
                </button>
              );
            }
            const previewing = preview?.id === t.id;
            return (
              <div key={t.id} className={`tp-locked${previewing ? " previewing" : ""}`}>
                <span>🔒 {t.name}</span>
                <button
                  className="tp-try"
                  title={`Preview for ${PREVIEW_SECONDS}s`}
                  onClick={() =>
                    setPreview(previewing ? null : { id: t.id, left: PREVIEW_SECONDS })
                  }
                >
                  {previewing ? `👁 ${preview!.left}s` : "👁 Try"}
                </button>
                <button
                  className="tp-buy"
                  disabled={busy !== null}
                  onClick={() => purchase(t)}
                  title={t.desc}
                >
                  {busy === t.id ? "…" : `Buy · ${t.cost.toLocaleString()}`}
                </button>
              </div>
            );
          })}
          {preview && (
            <div className="tp-msg">
              👁 Previewing — reverts in {preview.left}s. Buy it to keep it!
            </div>
          )}
          {msg && <div className="tp-msg">{msg}</div>}

          <div className="tp-section">Accent</div>
          <div className="tp-swatches">
            {ACCENTS.map((a) => (
              <button
                key={a.id || "default"}
                title={a.label}
                aria-label={a.label}
                className={`tp-swatch${a.id === accent ? " active" : ""}${a.id ? "" : " tp-swatch-auto"}`}
                style={a.color ? { background: a.color } : undefined}
                onClick={() => setAccent(a.id)}
              >
                {a.id ? "" : "✦"}
              </button>
            ))}
          </div>

          <div className="tp-section">Card back</div>
          {CARD_BACKS.map((c) => (
            <button
              key={c.id}
              className={c.id === cardback ? "active" : ""}
              onClick={() => setCardback(c.id)}
            >
              {c.label}
            </button>
          ))}
        </div>
      )}
      <button className="tp-btn" title="Theme & accent" onClick={() => setOpen((o) => !o)}>🎨</button>
    </div>
  );
}
