import { useEffect, useState } from "react";
import type { Session } from "../discord";
import { adminBugReports, adminResolveBug, adminWhoami, submitBugReport, type BugReport as Report } from "../api";

export function BugReport({ session: _session, onBack }: { session: Session; onBack: () => void }) {
  const [text, setText] = useState("");
  const [context, setContext] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [isAdmin, setIsAdmin] = useState(false);
  const [reports, setReports] = useState<Report[]>([]);

  function loadReports() {
    adminBugReports().then((r) => setReports(r.reports)).catch(() => {});
  }
  useEffect(() => {
    adminWhoami().then((r) => {
      setIsAdmin(r.is_admin);
      if (r.is_admin) loadReports();
    }).catch(() => {});
  }, []);

  async function submit() {
    if (!text.trim()) return;
    setBusy(true);
    setMsg("");
    try {
      const res = await submitBugReport(text.trim(), context.trim());
      if (res.success) {
        setMsg(`✅ Submitted as ${res.id}. Thanks!`);
        setText("");
        setContext("");
        if (isAdmin) loadReports();
      } else {
        setMsg(`❌ ${res.reason ?? "failed"}`);
      }
    } catch (e) {
      setMsg(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function toggleResolved(r: Report) {
    setReports((rs) => rs.map((x) => (x.id === r.id ? { ...x, resolved: !x.resolved } : x)));
    try {
      await adminResolveBug(r.id, !r.resolved);
    } catch {
      setReports((rs) => rs.map((x) => (x.id === r.id ? { ...x, resolved: r.resolved } : x)));
    }
  }

  return (
    <div className="bank">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>🐞 Report a Bug</h1>
      </header>

      <section className="actions" style={{ flexDirection: "column", alignItems: "stretch" }}>
        <textarea
          placeholder="What went wrong? Steps to reproduce, what you expected…"
          value={text}
          onChange={(e) => setText(e.target.value)}
          rows={4}
          className="bug-text"
        />
        <input placeholder="Where? (optional — e.g. Mines, Bank)" value={context} onChange={(e) => setContext(e.target.value)} />
        <button disabled={busy || !text.trim()} onClick={submit}>Submit report</button>
      </section>
      {msg && <p className="muted">{msg}</p>}

      {isAdmin && (
        <>
          <h3 className="bank-h">Recent reports <button className="mini-btn" onClick={loadReports}>↻</button></h3>
          <ul className="bug-list">
            {reports.map((r) => (
              <li key={r.id} className={r.resolved ? "resolved" : ""}>
                <div className="bug-head">
                  <span className="bug-id">{r.id}</span>
                  <span className="muted">{r.username}</span>
                  <button className={`gt-switch ${r.resolved ? "on" : "off"}`} onClick={() => toggleResolved(r)}>
                    {r.resolved ? "Resolved" : "Open"}
                  </button>
                </div>
                <div className="bug-body">{r.text}</div>
                {r.context && <div className="muted">↳ {r.context}</div>}
              </li>
            ))}
            {reports.length === 0 && <p className="muted">No reports yet.</p>}
          </ul>
        </>
      )}
    </div>
  );
}
