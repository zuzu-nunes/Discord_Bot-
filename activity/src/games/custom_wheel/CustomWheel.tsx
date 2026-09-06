import { useCallback, useEffect, useRef, useState } from "react";
import type { Session } from "../../discord";
import { useReconnect } from "../../components/useReconnect";
import { ReconnectOverlay } from "../../components/ReconnectOverlay";
import { InviteButton } from "../../components/InviteButton";
import { playSound } from "../../sounds";
import { linkSteam, unlinkSteam } from "../../api";
import { Wheel } from "./Wheel";
import { THEMES, THEME_ORDER } from "./themes";
import type { WheelState, SharedGamesMsg } from "./types";
import "./custom_wheel.css";

// Multiplayer games offered in the "quick add" dropdown, so people can drop a
// game name onto the wheel without typing. Kept as a small static list (display
// names only) rather than importing the Home screen's TILES — that would create
// a CustomWheel -> Home -> App import cycle. Source of truth:
// src/screens/Home.tsx TILES where `players` is "multi" or "both". Keep this in
// sync when multiplayer games are added/renamed/removed.
const MULTIPLAYER_GAMES = [
  "Casino Experience", "Trivia", "Wavelength", "Gin Rummy", "Cribbage", "Risk",
  "Watch Party", "Dogbowl", "Orbital Golf", "Liar's Dice", "Battleship",
  "Imposter", "Codenames", "The Gauntlet", "Wrestling Ring", "Bucks Royale",
  "Hide & Hunt", "Poker Sit-n-Go", "Pet Tournament", "Live Derby",
  "Texas Hold'em", "Xtreme Hold'em",
] as const;

// Mirrors WHEEL_MAX_ITEMS in cogs/activity_api.py — the server silently drops
// adds past this, so the duplicate button greys out instead of no-opping.
const WHEEL_MAX_ITEMS = 30;

export function CustomWheel({ session, onBack }: { session: Session; onBack: () => void }) {
  const [joined, setJoined] = useState(false);
  const [st, setSt] = useState<WheelState | null>(null);
  const [error, setError] = useState("");
  const [addText, setAddText] = useState("");
  const [proposeText, setProposeText] = useState("");
  const [spinning, setSpinning] = useState(false);
  const [result, setResult] = useState<string | null>(null);
  // Steam (v2).
  const [steamInput, setSteamInput] = useState("");
  const [steamBusy, setSteamBusy] = useState(false);
  const [steamErr, setSteamErr] = useState("");
  const [shared, setShared] = useState<SharedGamesMsg | null>(null);
  const [sharedBusy, setSharedBusy] = useState(false);
  const [excluded, setExcluded] = useState<Set<number>>(new Set());
  // Saved wheels (v4). `armedLoad` is the id of a save awaiting a confirming
  // second click — loading REPLACES the wheel, and there's no undo.
  const [saveName, setSaveName] = useState("");
  const [savedNote, setSavedNote] = useState("");
  const [armedLoad, setArmedLoad] = useState<string | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const lastSpinRef = useRef<number | null>(null);

  const connect = useCallback(() => {
    if (wsRef.current) return;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/wheel`);
    wsRef.current = ws;
    ws.onopen = () => {
      const join: Record<string, unknown> = { type: "join", name: session.username };
      if (session.mock) join.user_id = session.userId;
      else join.token = session.accessToken;
      ws.send(JSON.stringify(join));
      setJoined(true);
    };
    ws.onmessage = (ev) => {
      let data: unknown;
      try { data = JSON.parse(ev.data); } catch { return; }
      rc.onMessage(data);
      const msg = data as WheelState | SharedGamesMsg | { type: "error"; error: string };
      if (msg.type === "error") { setError(msg.error); return; }
      if (msg.type === "shared_games") { setShared(msg); setExcluded(new Set()); setSharedBusy(false); return; }
      if (msg.type === "state") { setError(""); setSt(msg); }
    };
    ws.onclose = () => { wsRef.current = null; if (!rc.onClose()) setJoined(false); };
    ws.onerror = () => setError("Connection error");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session]);

  const rc = useReconnect(() => connect(), () => setJoined(false));

  useEffect(() => {
    return () => {
      rc.markLeaving();
      try { wsRef.current?.send(JSON.stringify({ type: "leave" })); wsRef.current?.close(); } catch { /* ignore */ }
      wsRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // A new spin (by nonce) starts the wheel animation; the Wheel calls back on land.
  // The server clears `spin` when a saved wheel is loaded (the old target indexes
  // the old items), so a null spin also clears the last result banner.
  useEffect(() => {
    const spin = st?.spin;
    if (spin && spin.nonce !== lastSpinRef.current) {
      lastSpinRef.current = spin.nonce;
      setSpinning(true);
      setResult(null);
      playSound("flip");
    } else if (!spin && lastSpinRef.current !== null) {
      lastSpinRef.current = null;
      setSpinning(false);
      setResult(null);
    }
  }, [st?.spin?.nonce]);

  const send = (o: Record<string, unknown>) => {
    try { wsRef.current?.send(JSON.stringify(o)); } catch { /* ignore */ }
  };

  function onSpinEnd(label: string) {
    setSpinning(false);
    setResult(label);
    playSound("win");
  }

  function doAdd() {
    const label = addText.trim();
    if (!label) return;
    send({ type: "add_item", label });
    setAddText("");
  }
  function doPropose() {
    const label = proposeText.trim();
    if (!label) return;
    send({ type: "propose", label });
    setProposeText("");
  }
  // Quick-add a game name: the master adds it straight to the wheel, everyone
  // else routes through the proposal flow (same paths as doAdd / doPropose).
  function quickAddGame(label: string) {
    if (!label) return;
    send({ type: isMaster ? "add_item" : "propose", label });
  }

  // ── Saved wheels (v4) ──
  // Slots are per-player and live on the server, so a wheel survives the lobby
  // emptying, a bot restart, and coming back on another device. Anyone can save
  // (it's a copy into their own slots); only the wheelmaster can load one back.
  function doSave() {
    if (!st || st.items.length === 0) return;
    const name = saveName.trim() || `Wheel of ${st.items.length}`;
    const overwrites = st.saved.some((s) => s.name.toLowerCase() === name.toLowerCase());
    if (!overwrites && st.saved.length >= st.saved_max) {
      setSavedNote(
        `You've used all ${st.saved_max} slots — delete one below, ` +
        `or re-use a saved name to overwrite it.`,
      );
      return;
    }
    send({ type: "save_wheel", name });
    setSaveName("");
    setSavedNote(overwrites ? `Overwrote “${name}”.` : `Saved as “${name}”.`);
  }
  // First click on a save arms it, second click loads — replacing the wheel is
  // destructive and there's no undo. An empty wheel loads straight away.
  function loadSaved(id: string) {
    if (!isMaster) return;
    if (st && st.items.length > 0 && armedLoad !== id) {
      setArmedLoad(id);
      setSavedNote("Click again to replace the current wheel.");
      return;
    }
    send({ type: "load_wheel", id });
    setArmedLoad(null);
    setSavedNote("");
  }
  function deleteSaved(id: string) {
    send({ type: "delete_wheel", id });
    if (armedLoad === id) setArmedLoad(null);
    setSavedNote("");
  }

  // ── Steam (v2) ──
  async function doLinkSteam() {
    const input = steamInput.trim();
    if (!input || steamBusy) return;
    setSteamBusy(true);
    setSteamErr("");
    try {
      const res = await linkSteam(input);
      if (res.linked) {
        setSteamInput("");
        send({ type: "refresh_steam" }); // tell the lobby we're linked now
      } else {
        setSteamErr(res.reason || "Couldn't link that Steam account.");
      }
    } catch {
      setSteamErr("Network error linking Steam.");
    } finally {
      setSteamBusy(false);
    }
  }
  async function doUnlinkSteam() {
    if (steamBusy) return;
    setSteamBusy(true);
    setSteamErr("");
    try {
      await unlinkSteam();
      send({ type: "refresh_steam" });
    } catch {
      setSteamErr("Network error.");
    } finally {
      setSteamBusy(false);
    }
  }
  function loadShared() {
    setSharedBusy(true);
    setShared(null);
    send({ type: "shared_games" });
  }
  function addShared() {
    if (!shared) return;
    const labels = shared.games.filter((g) => !excluded.has(g.appid)).map((g) => g.name);
    if (labels.length) send({ type: "add_items", labels });
    setShared(null);
  }
  function toggleExcluded(appid: number) {
    setExcluded((prev) => {
      const next = new Set(prev);
      if (next.has(appid)) next.delete(appid); else next.add(appid);
      return next;
    });
  }

  // ── Landing / join screen ────────────────────────────────────────────
  if (!joined || !st) {
    return (
      <div className="cw cw-theme-classic">
        <header className="cw-topbar">
          <button onClick={onBack}>← Back</button>
          <span className="cw-title">🎡 Custom Wheel</span>
          <span />
        </header>
        <div className="cw-landing">
          <div className="cw-landing-emoji">🎡</div>
          <h2>Custom Wheel</h2>
          <p className="cw-muted">
            A shared spinning wheel. Whoever opens the room is the <b>wheelmaster</b> —
            they build the wheel and spin it. Everyone else can <b>propose</b> items for
            the wheelmaster to accept or deny.
          </p>
          {error && <p className="cw-error">⚠️ {error}</p>}
          <button className="cw-primary" onClick={connect}>Enter the Wheel Room</button>
        </div>
      </div>
    );
  }

  const isMaster = st.is_master;
  const master = st.players.find((p) => p.pid === st.master);
  const canSpin = isMaster && st.items.length >= 2 && !spinning;
  const atMaxItems = st.items.length >= WHEEL_MAX_ITEMS;
  const palette = THEMES[st.theme] ?? THEMES.classic;

  return (
    <div className={`cw cw-theme-${st.theme}`}>
      <header className="cw-topbar">
        <button onClick={onBack}>← Back</button>
        <span className="cw-title">🎡 Custom Wheel</span>
        <span className="cw-count">👥 {st.players.length}</span>
      </header>

      {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}

      <div className="cw-body">
        {/* ── Wheel + spin ── */}
        <section className="cw-stage">
          <Wheel items={st.items} spin={st.spin} palette={palette} size={560} onSpinEnd={onSpinEnd} />

          {result && !spinning && (
            <div className="cw-result">🏆 <b>{result}</b></div>
          )}

          {isMaster ? (
            <>
              <button className="cw-primary cw-spin" onClick={() => send({ type: "spin" })} disabled={!canSpin}>
                {spinning ? "Spinning…" : st.items.length < 2 ? "Add 2+ items to spin" : "SPIN"}
              </button>
              <button
                className="cw-secondary cw-shuffle"
                onClick={() => send({ type: "shuffle" })}
                disabled={st.items.length < 2 || spinning}
              >
                🔀 Shuffle
              </button>
            </>
          ) : (
            <div className="cw-muted cw-await">
              {spinning ? "Spinning…" : `${master?.name ?? "The wheelmaster"} controls the wheel`}
            </div>
          )}
        </section>

        {/* ── Lobby panel ── */}
        <aside className="cw-panel">
          <div className="cw-players">
            {st.players.map((p) => (
              <span key={p.pid} className={`cw-chip${p.pid === st.master ? " master" : ""}${p.pid === st.you ? " you" : ""}`}>
                {p.pid === st.master ? "👑 " : ""}{p.name}{p.pid === st.you ? " (you)" : ""}
                {isMaster && p.pid !== st.you && (
                  <button
                    className="cw-crown-btn"
                    title={`Make ${p.name} the wheelmaster`}
                    onClick={() => send({ type: "transfer_master", pid: p.pid })}
                  >
                    👑
                  </button>
                )}
              </span>
            ))}
          </div>

          {/* Theme — the wheelmaster picks; it restyles the wheel + lobby for all. */}
          {isMaster ? (
            <div className="cw-themes">
              <div className="cw-section-head">🎨 Theme</div>
              <div className="cw-theme-row">
                {THEME_ORDER.map((t) => (
                  <button
                    key={t}
                    className={`cw-theme-btn${st.theme === t ? " sel" : ""}`}
                    title={THEMES[t].name}
                    onClick={() => send({ type: "set_theme", theme: t })}
                  >
                    <span className="cw-theme-emoji">{THEMES[t].emoji}</span>
                    <span className="cw-theme-dots">
                      {THEMES[t].segments.slice(0, 3).map((c, i) => (
                        <span key={i} style={{ background: c }} />
                      ))}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="cw-muted cw-theme-label">🎨 Theme: {THEMES[st.theme]?.name ?? "Classic"}</div>
          )}

          {/* Saved wheels — your own slots, kept server-side so they survive the
              lobby emptying and bot restarts. Everyone sees only their own. */}
          <div className="cw-section-head">
            💾 Saved wheels <span className="cw-muted">({st.saved.length}/{st.saved_max})</span>
          </div>
          <div className="cw-saved-row">
            {st.saved.length === 0 && (
              <span className="cw-empty">Nothing saved yet — build a wheel and save it below.</span>
            )}
            {st.saved.map((s) => (
              <span key={s.id} className={`cw-saved${armedLoad === s.id ? " armed" : ""}`}>
                <button
                  className="cw-saved-load"
                  disabled={!isMaster}
                  title={
                    isMaster
                      ? `Load “${s.name}” (${s.count} items) — replaces the current wheel`
                      : `${s.name} — ${s.count} items. Only the wheelmaster can load a wheel.`
                  }
                  onClick={() => loadSaved(s.id)}
                >
                  {THEMES[s.theme]?.emoji ?? "🎡"}{" "}
                  {armedLoad === s.id ? "Replace?" : s.name}{" "}
                  <span className="cw-muted">({s.count})</span>
                </button>
                <button
                  className="cw-x cw-saved-x"
                  title={`Delete “${s.name}”`}
                  onClick={() => deleteSaved(s.id)}
                >
                  ✕
                </button>
              </span>
            ))}
          </div>
          {savedNote && <div className="cw-muted cw-saved-note">{savedNote}</div>}
          <div className="cw-input-row">
            <input
              value={saveName}
              maxLength={40}
              placeholder="Name this wheel…"
              onChange={(e) => { setSaveName(e.target.value); setSavedNote(""); }}
              onKeyDown={(e) => { if (e.key === "Enter") doSave(); }}
            />
            <button
              className="cw-secondary"
              onClick={doSave}
              disabled={st.items.length === 0}
              title={st.items.length === 0 ? "Add some items first" : "Save this wheel to your slots"}
            >
              💾 Save
            </button>
          </div>

          {/* Items */}
          <div className="cw-section-head">🎯 Items <span className="cw-muted">({st.items.length})</span></div>
          <ul className="cw-items">
            {st.items.length === 0 && <li className="cw-empty">No items yet — {isMaster ? "add some below." : "the wheelmaster hasn't added any."}</li>}
            {st.items.map((it) => (
              <li key={it.id}>
                <span className="cw-item-label">{it.label}</span>
                {isMaster && (
                  <span className="cw-item-actions">
                    <button
                      className="cw-dup"
                      title={atMaxItems ? `Wheel is full (${WHEEL_MAX_ITEMS} items)` : `Add another "${it.label}"`}
                      disabled={atMaxItems}
                      onClick={() => send({ type: "add_item", label: it.label })}
                    >
                      ＋
                    </button>
                    <button className="cw-x" title="Remove" onClick={() => send({ type: "remove_item", id: it.id })}>✕</button>
                  </span>
                )}
              </li>
            ))}
          </ul>

          {isMaster ? (
            <div className="cw-input-row">
              <input
                value={addText}
                maxLength={60}
                placeholder="Add an item…"
                onChange={(e) => setAddText(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter") doAdd(); }}
              />
              <button className="cw-secondary" onClick={doAdd} disabled={!addText.trim()}>Add</button>
              {st.items.length > 0 && (
                <button className="cw-secondary cw-clear" onClick={() => send({ type: "clear_items" })}>Clear</button>
              )}
            </div>
          ) : (
            <div className="cw-input-row">
              <input
                value={proposeText}
                maxLength={60}
                placeholder="Propose an item…"
                onChange={(e) => setProposeText(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter") doPropose(); }}
              />
              <button className="cw-secondary" onClick={doPropose} disabled={!proposeText.trim()}>Propose</button>
            </div>
          )}

          {/* Quick add a multiplayer game — master adds directly, others propose. */}
          <select
            className="cw-quickadd"
            value=""
            onChange={(e) => { quickAddGame(e.target.value); e.currentTarget.value = ""; }}
          >
            <option value="" disabled>{isMaster ? "🎮 Quick add a game…" : "🎮 Propose a game…"}</option>
            {MULTIPLAYER_GAMES.map((g) => (
              <option key={g} value={g}>{g}</option>
            ))}
          </select>

          {/* Proposals */}
          {(st.proposals.length > 0 || isMaster) && (
            <>
              <div className="cw-section-head">💡 Proposals <span className="cw-muted">({st.proposals.length})</span></div>
              <ul className="cw-proposals">
                {st.proposals.length === 0 && <li className="cw-empty">None pending.</li>}
                {st.proposals.map((p) => (
                  <li key={p.id} className={p.mine ? "mine" : ""}>
                    <span className="cw-item-label">{p.label}</span>
                    <span className="cw-by">{p.by}</span>
                    {isMaster && (
                      <span className="cw-prop-actions">
                        <button className="cw-accept" title="Accept" onClick={() => send({ type: "accept", id: p.id })}>✓</button>
                        <button className="cw-deny" title="Deny" onClick={() => send({ type: "deny", id: p.id })}>✕</button>
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            </>
          )}

          {/* Steam (v2) — link your account + (master) pull shared games */}
          <div className="cw-section-head">🎮 Steam</div>
          {st.you_linked ? (
            <div className="cw-steam-row">
              <span className="cw-steam-ok">✓ Linked</span>
              <button className="cw-secondary" onClick={doUnlinkSteam} disabled={steamBusy}>Unlink</button>
            </div>
          ) : (
            <div className="cw-input-row">
              <input
                value={steamInput}
                placeholder={st.steam_configured ? "SteamID64 / profile URL / name" : "Your SteamID64 (17 digits)"}
                onChange={(e) => setSteamInput(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter") doLinkSteam(); }}
              />
              <button className="cw-secondary" onClick={doLinkSteam} disabled={steamBusy || !steamInput.trim()}>
                {steamBusy ? "…" : "Link"}
              </button>
            </div>
          )}
          {steamErr && <div className="cw-error" style={{ fontSize: 12 }}>⚠️ {steamErr}</div>}
          {isMaster && st.steam_configured && (
            <button className="cw-secondary cw-shared-btn" onClick={loadShared} disabled={sharedBusy}>
              {sharedBusy ? "Finding shared games…" : "🎮 Add shared games"}
            </button>
          )}

          <div className="cw-panel-foot">
            <InviteButton session={session} />
          </div>
        </aside>
      </div>

      {/* Shared-games picker (wheelmaster) — games everyone in the lobby owns */}
      {shared && (
        <div className="cw-modal-veil" onClick={() => setShared(null)}>
          <div className="cw-shared-modal" onClick={(e) => e.stopPropagation()}>
            <h2>🎮 Shared games</h2>
            {!shared.configured ? (
              <p className="cw-muted">Steam isn't configured on this server.</p>
            ) : shared.error ? (
              <p className="cw-error">⚠️ {shared.error}</p>
            ) : shared.games.length === 0 ? (
              <p className="cw-muted">No games are owned by everyone linked yet.</p>
            ) : (
              <>
                <p className="cw-muted">
                  {shared.games.length} game{shared.games.length === 1 ? "" : "s"} owned by all {shared.linked} linked
                  player{shared.linked === 1 ? "" : "s"}. Uncheck any you don't want.
                </p>
                <ul className="cw-shared-list">
                  {shared.games.map((g) => (
                    <li key={g.appid}>
                      <label>
                        <input type="checkbox" checked={!excluded.has(g.appid)} onChange={() => toggleExcluded(g.appid)} />
                        {g.name}
                      </label>
                    </li>
                  ))}
                </ul>
              </>
            )}
            {(shared.private ? shared.private > 0 : false) && (
              <p className="cw-muted cw-shared-note">
                {shared.private} linked player{shared.private === 1 ? "'s library is" : "s' libraries are"} private and were skipped.
              </p>
            )}
            {shared.unlinked && shared.unlinked.length > 0 && (
              <p className="cw-muted cw-shared-note">Not linked: {shared.unlinked.join(", ")}</p>
            )}
            <div className="cw-shared-foot">
              <button className="cw-secondary" onClick={() => setShared(null)}>Close</button>
              {shared.games.length > 0 && (
                <button className="cw-primary" onClick={addShared} disabled={shared.games.length - excluded.size <= 0}>
                  Add {shared.games.length - excluded.size} to wheel
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {error && <p className="cw-error cw-error-float">⚠️ {error}</p>}
    </div>
  );
}
