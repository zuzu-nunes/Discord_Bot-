import { useEffect, useState } from "react";
import type { Session } from "../discord";
import { adminAudit, adminCloseGames, adminCloseMultiplayer, adminRefund, adminResetCooldown, type AuditEntry } from "../api";

export function Admin({ session: _session, onBack }: { session: Session; onBack: () => void }) {
  const [entries, setEntries] = useState<AuditEntry[]>([]);
  const [filterUser, setFilterUser] = useState("");
  const [refundId, setRefundId] = useState("");
  const [reason, setReason] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [cdUser, setCdUser] = useState("");
  const [cdKind, setCdKind] = useState("daily");
  const [closeUser, setCloseUser] = useState("");

  async function resetCooldown(scope: "user" | "all") {
    setBusy(true);
    setMsg("");
    try {
      const res = await adminResetCooldown(cdKind, scope, scope === "user" ? cdUser.trim() : undefined);
      setMsg(res.success
        ? (scope === "all" ? `✅ Reset ${cdKind} for ${res.affected ?? 0} users` : `✅ Reset ${cdKind} cooldown`)
        : `❌ ${res.reason ?? "failed"}`);
    } catch (e) {
      setMsg(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function closeGames() {
    setBusy(true);
    setMsg("");
    try {
      const res = await adminCloseGames(closeUser.trim() || undefined);
      const total = res.closed.reduce((s, c) => s + c.refunded, 0);
      setMsg(`✅ Force-closed ${res.closed.length} game(s), refunded ${total.toLocaleString()} Bucks`);
    } catch (e) {
      setMsg(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function killMultiplayer() {
    setBusy(true);
    setMsg("");
    try {
      const res = await adminCloseMultiplayer();
      const games = res.report.map((r) => r.game).join(", ") || "none";
      setMsg(`✅ Closed ${res.connections_closed} connection(s), reset ${res.tables_reset} stuck table(s): ${games}`);
    } catch (e) {
      setMsg(String(e));
    } finally {
      setBusy(false);
    }
  }

  function load() {
    adminAudit(30, filterUser.trim()).then((r) => setEntries(r.entries)).catch((e) => setMsg(String(e)));
  }
  useEffect(load, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function doRefund() {
    if (!refundId.trim()) return;
    setBusy(true);
    setMsg("");
    try {
      const res = await adminRefund(refundId.trim().toUpperCase(), reason);
      if (res.success) {
        setMsg(`✅ Refunded ${refundId.toUpperCase()} (Δ ${(res.refunded_delta as number)?.toLocaleString?.() ?? res.refunded_delta})`);
        setRefundId("");
        setReason("");
        load();
      } else {
        setMsg(`❌ ${res.reason ?? "refund failed"}`);
      }
    } catch (e) {
      setMsg(String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="bank">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>🛠️ Admin</h1>
      </header>

      <h3 className="bank-h">Issue refund</h3>
      <section className="actions">
        <input placeholder="Audit ID" value={refundId} onChange={(e) => setRefundId(e.target.value)} style={{ width: 120 }} />
        <input placeholder="Reason (optional)" value={reason} onChange={(e) => setReason(e.target.value)} />
        <button disabled={busy} onClick={doRefund}>Refund</button>
      </section>
      {msg && <p className="muted">{msg}</p>}

      <h3 className="bank-h">Reset cooldown</h3>
      <section className="actions">
        <select value={cdKind} onChange={(e) => setCdKind(e.target.value)}>
          <option value="daily">Daily</option>
          <option value="quest">Quest</option>
          <option value="transfer">Transfer</option>
          <option value="dispatch">Dispatch</option>
        </select>
        <input placeholder="User ID (for one user)" value={cdUser} onChange={(e) => setCdUser(e.target.value)} />
        <button disabled={busy || !cdUser.trim()} onClick={() => resetCooldown("user")}>Reset user</button>
        <button disabled={busy} onClick={() => resetCooldown("all")}>Reset all</button>
      </section>

      <h3 className="bank-h">Force-close stuck games</h3>
      <section className="actions">
        <input placeholder="User ID (blank = everyone)" value={closeUser} onChange={(e) => setCloseUser(e.target.value)} />
        <button disabled={busy} onClick={closeGames}>Force-close & refund</button>
      </section>
      <p className="muted">Single-player hands above. Multiplayer/open tables (poker, gauntlet, risk, trivia, etc.) below — drops everyone, settling/refunding each as a normal leave, and clears stuck tables.</p>
      <section className="actions">
        <button disabled={busy} onClick={killMultiplayer}>Kill stuck multiplayer tables</button>
      </section>

      <h3 className="bank-h">Recent audit log</h3>
      <section className="actions">
        <input placeholder="Filter by user id" value={filterUser} onChange={(e) => setFilterUser(e.target.value)} />
        <button onClick={load}>Refresh</button>
      </section>
      <ul className="audit-list">
        {entries.map((e) => (
          <li key={e.audit_id} className={e.invalidated ? "voided" : ""}>
            <button className="audit-id" onClick={() => setRefundId(e.audit_id)} title="Click to fill refund">{e.audit_id}</button>
            <span className="muted">{e.game} · {e.outcome}</span>
            <span className={e.amount_delta >= 0 ? "seat-stack" : "muted"}>{e.amount_delta >= 0 ? "+" : ""}{e.amount_delta.toLocaleString()}</span>
            <span className="muted" title={`ID ${e.user_id}`}>{e.display_name || e.username || `u${e.user_id}`}</span>
          </li>
        ))}
        {entries.length === 0 && <p className="muted">No entries.</p>}
      </ul>
    </div>
  );
}
