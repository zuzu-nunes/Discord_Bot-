import { useEffect, useState } from "react";
import type { Session } from "../discord";
import {
  buyBuff, consumeItem, getBuffShop, getFullShop, getInventory, purchaseItem,
  type InvItem, type ShopItem,
} from "../api";

type Tab = "buffs" | "shop" | "inv";

export function Shop({ session, onBack }: { session: Session; onBack: () => void }) {
  const [tab, setTab] = useState<Tab>("buffs");
  const [buffs, setBuffs] = useState<ShopItem[]>([]);
  const [items, setItems] = useState<ShopItem[]>([]);
  const [inv, setInv] = useState<InvItem[]>([]);
  const [target, setTarget] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    getBuffShop().then((r) => setBuffs(r.items)).catch(() => {});
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (tab === "shop" && items.length === 0) getFullShop().then((r) => setItems(r.items)).catch(() => {});
    if (tab === "inv") getInventory(session.userId).then((r) => setInv(r.inventory)).catch(() => {});
  }, [tab]); // eslint-disable-line react-hooks/exhaustive-deps

  async function run(label: string, fn: () => Promise<{ success: boolean; reason?: string; new_balance?: number }>) {
    setBusy(true);
    setMsg("");
    try {
      const res = await fn();
      setMsg(res.success ? `✅ ${label}` : `❌ ${res.reason ?? "failed"}`);
      if (res.success) {
        // wallet pill picks up new_balance via the api.ts broadcast
        if (tab === "inv") getInventory(session.userId).then((r) => setInv(r.inventory)).catch(() => {});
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
        <h1>🛒 Shop</h1>
      </header>
      <div className="track-picker" style={{ padding: "0 20px" }}>
        <button className={tab === "buffs" ? "active" : ""} onClick={() => setTab("buffs")}>Quick Buffs</button>
        <button className={tab === "shop" ? "active" : ""} onClick={() => setTab("shop")}>Full Shop</button>
        <button className={tab === "inv" ? "active" : ""} onClick={() => setTab("inv")}>Inventory</button>
      </div>

      {(tab === "buffs" || tab === "inv") && (
        <section className="actions">
          <input placeholder="Target user id (for curse)" value={target} onChange={(e) => setTarget(e.target.value)} />
        </section>
      )}

      {tab === "buffs" && (
        <ul className="shop-list">
          {buffs.map((it) => (
            <li key={it.id}>
              <span><b>{it.name}</b> <span className="muted">{it.cost.toLocaleString()} · {it.desc}</span></span>
              <button disabled={busy} onClick={() => run(`Bought ${it.name}`, () => buyBuff(it.id, it.target ? target.trim() : undefined))}>Buy &amp; activate</button>
            </li>
          ))}
        </ul>
      )}

      {tab === "shop" && (
        <ul className="shop-list">
          {items.map((it) => (
            <li key={it.id}>
              <span><b>{it.name}</b> <span className="muted">{it.cost.toLocaleString()}</span><br /><span className="muted">{it.desc}</span></span>
              <button disabled={busy} onClick={() => run(`Bought ${it.name}`, () => purchaseItem(it.id, 1))}>Buy</button>
            </li>
          ))}
        </ul>
      )}

      {tab === "inv" && (
        inv.length === 0 ? <p className="muted">Your bag is empty.</p> : (
          <ul className="shop-list">
            {inv.map((it) => (
              <li key={it.id}>
                <span><b>{it.name}</b> <span className="muted">×{it.count}</span></span>
                <button disabled={busy} onClick={() => run(`Used ${it.name}`, () => consumeItem(it.id, target.trim() || undefined))}>Use</button>
              </li>
            ))}
          </ul>
        )
      )}

      {msg && <p className="muted">{msg}</p>}
      <p className="muted">Some items (renames, timeouts, @-targets) must be used with the bot's <code>!use</code>.</p>
    </div>
  );
}
