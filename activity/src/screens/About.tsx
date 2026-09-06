import { useEffect, useState } from "react";
import type { Session } from "../discord";
import { getAbout, type AboutInfo } from "../api";

function fmtUptime(secs: number | null): string {
  if (secs === null) return "—";
  const d = Math.floor(secs / 86400);
  const h = Math.floor((secs % 86400) / 3600);
  const m = Math.floor((secs % 3600) / 60);
  return [d ? `${d}d` : "", h ? `${h}h` : "", `${m}m`].filter(Boolean).join(" ") || "0m";
}

// Friendly labels for the source languages the bot counts. Several extensions
// fold into one label (e.g. .js/.mjs/.cjs → JavaScript).
const LANG_LABELS: Record<string, string> = {
  ".py": "🐍 Python", ".pyi": "🐍 Python",
  ".tsx": "⚛️ React (TSX)", ".ts": "🔷 TypeScript",
  ".jsx": "⚛️ React (JSX)", ".js": "🟨 JavaScript",
  ".mjs": "🟨 JavaScript", ".cjs": "🟨 JavaScript",
  ".css": "🎨 CSS", ".scss": "🎨 SCSS", ".html": "🌐 HTML",
  ".sh": "🐚 Shell", ".bash": "🐚 Shell",
};

function mergeLanguages(byLang: Record<string, number>): [string, number][] {
  const merged: Record<string, number> = {};
  for (const [ext, lines] of Object.entries(byLang)) {
    const label = LANG_LABELS[ext] ?? ext;
    merged[label] = (merged[label] ?? 0) + lines;
  }
  return Object.entries(merged).sort((a, b) => b[1] - a[1]);
}

export function About({ session: _session, onBack }: { session: Session; onBack: () => void }) {
  const [info, setInfo] = useState<AboutInfo | null>(null);
  const [err, setErr] = useState("");

  function load() {
    setErr("");
    getAbout().then(setInfo).catch((e) => setErr(String(e)));
  }
  useEffect(load, []); // eslint-disable-line react-hooks/exhaustive-deps

  const langs = info ? mergeLanguages(info.loc.by_language) : [];
  const maxLines = langs.length ? langs[0][1] : 0;

  return (
    <div className="bank">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>ℹ️ About the Bot</h1>
        <button onClick={load}>↻</button>
      </header>

      {err && <p className="muted">⚠️ {err}</p>}
      {!info ? (
        <p className="muted">Loading…</p>
      ) : (
        <>
          <p className="muted">
            Bot Arcade is a homegrown Discord bot — casino games, an economy,
            music, an RPG, and this 3D activity, all built from scratch.
          </p>

          <h3 className="bank-h">Lines of code</h3>
          <p className="loc-hero">
            <span className="loc-total">{info.loc.total.toLocaleString()}</span>
            <span className="muted"> lines across {info.loc.files.toLocaleString()} files</span>
          </p>
          <ul className="kv-list">
            {langs.map(([label, lines]) => (
              <li key={label}>
                <span className="muted">{label}</span>
                <span className="loc-bar-cell">
                  <span
                    className="loc-bar"
                    style={{ width: `${maxLines ? Math.max(6, (lines / maxLines) * 100) : 0}%` }}
                  />
                  <span>{lines.toLocaleString()}</span>
                </span>
              </li>
            ))}
          </ul>

          <h3 className="bank-h">Build</h3>
          <ul className="kv-list">
            <li><span className="muted">Version</span><span>{info.version}</span></li>
            {info.branch && info.branch !== "unknown" && (
              <li><span className="muted">Branch</span><span>{info.branch}</span></li>
            )}
            <li><span className="muted">Python</span><span>{info.python}</span></li>
            <li><span className="muted">Uptime</span><span>{fmtUptime(info.uptime_seconds)}</span></li>
          </ul>
        </>
      )}
    </div>
  );
}
