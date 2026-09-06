import { useState } from "react";
import { HELP } from "../help/helpData";

export function Help({ onBack }: { onBack: () => void }) {
  const [q, setQ] = useState("");
  const ql = q.trim().toLowerCase();

  const sections = HELP.map((s) => ({
    ...s,
    items: s.items.filter(
      (it) => !ql || `${it.name} ${it.desc} ${it.usage ?? ""} ${it.tip ?? ""}`.toLowerCase().includes(ql)
    ),
  })).filter((s) => s.items.length > 0);

  return (
    <div className="help bank">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>❓ Help & Guide</h1>
      </header>

      <section className="actions">
        <input placeholder="Search games & commands…" value={q} onChange={(e) => setQ(e.target.value)} />
      </section>

      {sections.length === 0 && <p className="muted">No matches for “{q}”.</p>}

      {sections.map((s) => (
        <div key={s.title}>
          <h3 className="bank-h">{s.title}</h3>
          <div className="help-list">
            {s.items.map((it) => (
              <div className="help-item" key={s.title + it.name}>
                <div className="help-name">
                  <span>{it.emoji ? `${it.emoji} ` : ""}{it.name}</span>
                  {it.usage && <code className="help-usage">{it.usage}</code>}
                </div>
                <div className="muted help-desc">{it.desc}</div>
                {it.tip && <div className="help-tip">💡 {it.tip}</div>}
              </div>
            ))}
          </div>
        </div>
      ))}
      <p className="muted">Bot commands use the <code>!</code> prefix in your server's channels.</p>
    </div>
  );
}
