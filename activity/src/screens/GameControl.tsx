import { useEffect, useMemo, useState } from "react";
import type { Session } from "../discord";
import { adminGames, adminSetGame, type GameToggle } from "../api";

export function GameControl({ session: _session, onBack }: { session: Session; onBack: () => void }) {
  const [games, setGames] = useState<GameToggle[]>([]);
  const [err, setErr] = useState("");
  const [filter, setFilter] = useState("");
  const [pending, setPending] = useState<string | null>(null);

  function load() {
    setErr("");
    adminGames().then((r) => setGames(r.games)).catch((e) => setErr(String(e)));
  }
  useEffect(load, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function toggle(g: GameToggle) {
    setPending(g.key);
    const next = !g.enabled;
    // Optimistic update; revert on failure.
    setGames((gs) => gs.map((x) => (x.key === g.key ? { ...x, enabled: next } : x)));
    try {
      const res = await adminSetGame(g.key, next);
      if (!res.success) {
        setErr(res.reason ?? "failed");
        setGames((gs) => gs.map((x) => (x.key === g.key ? { ...x, enabled: g.enabled } : x)));
      }
    } catch (e) {
      setErr(String(e));
      setGames((gs) => gs.map((x) => (x.key === g.key ? { ...x, enabled: g.enabled } : x)));
    } finally {
      setPending(null);
    }
  }

  const shown = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return q ? games.filter((g) => g.name.toLowerCase().includes(q) || g.key.includes(q)) : games;
  }, [games, filter]);

  const enabledCount = games.filter((g) => g.enabled).length;

  return (
    <div className="bank">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>🎛️ Game Control</h1>
        <span className="balance">{enabledCount}/{games.length} on</span>
      </header>

      <section className="actions">
        <input placeholder="Filter games" value={filter} onChange={(e) => setFilter(e.target.value)} />
        <button onClick={load}>↻</button>
      </section>
      {err && <p className="muted">⚠️ {err}</p>}

      <ul className="game-toggle-list">
        {shown.map((g) => (
          <li key={g.key} className={g.enabled ? "" : "off"}>
            <span className="gt-name">{g.name}{g.activity ? " " : ""}{g.activity && <span className="gt-tag">Activity</span>}</span>
            <button
              className={`gt-switch ${g.enabled ? "on" : "off"}`}
              disabled={pending === g.key}
              onClick={() => toggle(g)}
            >
              {g.enabled ? "Enabled" : "Disabled"}
            </button>
          </li>
        ))}
        {shown.length === 0 && <p className="muted">No games match.</p>}
      </ul>
    </div>
  );
}
