import { useEffect, useState } from "react";
import type { Session } from "../discord";
import { adminAiLoad, adminHealth, type ServiceHealth as Health } from "../api";

function fmtUptime(secs: number | null): string {
  if (secs === null) return "—";
  const d = Math.floor(secs / 86400);
  const h = Math.floor((secs % 86400) / 3600);
  const m = Math.floor((secs % 3600) / 60);
  return [d ? `${d}d` : "", h ? `${h}h` : "", `${m}m`].filter(Boolean).join(" ");
}

function dot(ok: boolean) {
  return <span className={`health-dot ${ok ? "up" : "down"}`} />;
}

export function ServiceHealth({ session: _session, onBack }: { session: Session; onBack: () => void }) {
  const [h, setH] = useState<Health | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [aiMsg, setAiMsg] = useState("");

  function load() {
    setErr("");
    adminHealth().then(setH).catch((e) => setErr(String(e)));
  }
  useEffect(load, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function doAiLoad() {
    setBusy(true);
    setAiMsg("Loading model…");
    try {
      const res = await adminAiLoad();
      setAiMsg(res.success ? "✅ Model loaded into memory (keep-alive 10m)." : "❌ Failed to load model.");
      load();
    } catch (e) {
      setAiMsg(String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="bank">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>🩺 Service Health</h1>
        <button onClick={load}>↻</button>
      </header>

      {err && <p className="muted">⚠️ {err}</p>}
      {!h ? (
        <p className="muted">Loading…</p>
      ) : (
        <>
          <ul className="health-list">
            <li>{dot(h.api_ok)} <span>Activity API</span><span className="muted">{h.api_ok ? "online" : "down"}</span></li>
            <li>{dot(h.ollama.healthy)} <span>Ollama LLM</span><span className="muted">
              {!h.ollama.healthy ? "unreachable" : h.ollama.model_loaded ? "model loaded" : "online · model not loaded"}
            </span></li>
            <li>{dot(h.music_connected)} <span>Music voice</span><span className="muted">{h.music_connected ? "connected" : "idle"}</span></li>
          </ul>

          <h3 className="bank-h">Host</h3>
          <ul className="kv-list">
            <li><span className="muted">Version</span><span>{h.commit}</span></li>
            <li><span className="muted">Hostname</span><span>{h.hostname}</span></li>
            <li><span className="muted">Docker</span><span>{h.docker ? "📦 container" : "🖥️ bare metal"}</span></li>
            <li><span className="muted">OS</span><span>{h.os}</span></li>
            <li><span className="muted">Python</span><span>{h.python}</span></li>
            <li><span className="muted">Uptime</span><span>{fmtUptime(h.uptime_seconds)}</span></li>
            <li><span className="muted">Host RAM</span><span>{h.host_ram}</span></li>
          </ul>

          <h3 className="bank-h">Active games</h3>
          <div className="effect-chips">
            {Object.entries(h.active_games).map(([k, v]) => (
              <span key={k} className="effect-chip neutral"><span className="ec-label">{k}</span><span className="ec-detail">{v}</span></span>
            ))}
          </div>

          <h3 className="bank-h">Actions</h3>
          <section className="actions">
            <button disabled={busy} onClick={doAiLoad}>🤖 Pre-load AI model (aiload)</button>
          </section>
          {aiMsg && <p className="muted">{aiMsg}</p>}
        </>
      )}
    </div>
  );
}
