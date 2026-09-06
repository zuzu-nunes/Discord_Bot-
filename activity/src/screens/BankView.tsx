import { useCallback, useEffect, useState } from "react";
import type { Session } from "../discord";
import {
  buyBond,
  buyCommodity,
  buyStock,
  deposit,
  getBalance,
  getNetWorth,
  getPortfolio,
  searchTickers,
  sellCommodity,
  sellStock,
  txnId,
  withdraw,
  type Portfolio,
  type TickerOpt,
} from "../api";

interface Pos {
  position_id: string;
  ticker: string;
  shares?: number;
  units?: number;
  display_name?: string;
}

export function BankView({ session, onBack }: { session: Session; onBack: () => void }) {
  const [netWorth, setNetWorth] = useState<number | null>(null);
  const [wallet, setWallet] = useState<number | null>(null);
  const [portfolio, setPortfolio] = useState<Portfolio | null>(null);
  const [amount, setAmount] = useState("");
  const [ticker, setTicker] = useState("");
  const [shares, setShares] = useState("");
  const [bondType, setBondType] = useState("short");
  const [bondAmount, setBondAmount] = useState("");
  const [commodity, setCommodity] = useState("");
  const [commodityAmount, setCommodityAmount] = useState("");
  const [stockOpts, setStockOpts] = useState<TickerOpt[]>([]);
  const [commodityOpts, setCommodityOpts] = useState<TickerOpt[]>([]);
  const [status, setStatus] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(() => {
    Promise.all([getNetWorth(session.userId), getPortfolio(session.userId), getBalance(session.userId)])
      .then(([nw, pf, bal]) => {
        setNetWorth(nw.net_worth);
        setPortfolio(pf);
        setWallet(bal.currency);
      })
      .catch((e) => setStatus(String(e)));
  }, [session.userId]);

  useEffect(refresh, [refresh]);
  useEffect(() => {
    searchTickers("stock").then((r) => setStockOpts(r.tickers)).catch(() => {});
    searchTickers("commodity").then((r) => setCommodityOpts(r.tickers)).catch(() => {});
  }, []);

  async function run(label: string, fn: () => Promise<{ success: boolean; reason?: string }>) {
    setBusy(true);
    setStatus(null);
    try {
      const res = await fn();
      if (res.success) {
        const id = txnId(res as Record<string, unknown>);
        setStatus(`✅ ${label} ok${id ? ` · 🧾 Transaction ID ${id}` : ""}`);
        refresh();
      } else {
        setStatus(`❌ ${res.reason ?? "failed"}`);
      }
    } catch (e) {
      setStatus(String(e));
    } finally {
      setBusy(false);
    }
  }

  const stocks = (portfolio?.stocks ?? []) as unknown as Pos[];
  const commodities = (portfolio?.commodities ?? []) as unknown as Pos[];

  return (
    <div className="bank">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>🏦 Bank & Investments</h1>
      </header>

      <section className="networth">
        <span className="label">Net Worth</span>
        <span className="big">{netWorth === null ? "…" : `${netWorth.toLocaleString()} Bucks`}</span>
      </section>

      {portfolio && (
        <section className="holdings">
          <Row label="💰 Wallet" value={wallet === null ? "…" : `${wallet.toLocaleString()} Bucks`} />
          <Row label="🏦 Bank balance" value={`${portfolio.bank_balance.toLocaleString()} Bucks`} />
          <Row label="💵 Cash total" value={wallet === null ? "…" : `${(wallet + portfolio.bank_balance).toLocaleString()} Bucks`} />
          <Row label="📜 Bonds" value={`${portfolio.bonds.length} active`} />
          <Row label="📈 Stocks" value={`${portfolio.stocks.length}`} />
          <Row label="🛢️ Commodities" value={`${portfolio.commodities.length}`} />
          <Row label="🪙 Crypto" value={`${portfolio.crypto.length}`} />
          <Row label="📊 Index funds" value={`${portfolio.index_funds.length}`} />
        </section>
      )}

      <h3 className="bank-h">Bank</h3>
      <section className="actions">
        <input type="number" placeholder="Amount" value={amount} onChange={(e) => setAmount(e.target.value)} />
        <button disabled={busy} onClick={() => run("Deposit", () => deposit(parseInt(amount, 10)))}>Deposit</button>
        <button disabled={busy} onClick={() => run("Withdraw", () => withdraw(parseInt(amount, 10)))}>Withdraw</button>
      </section>

      <h3 className="bank-h">📈 Stocks</h3>
      <section className="actions">
        <input list="stock-tickers" placeholder="Ticker" value={ticker} onChange={(e) => setTicker(e.target.value.toUpperCase())} style={{ width: 110 }} />
        <datalist id="stock-tickers">
          {stockOpts.map((o) => (
            <option key={o.value} value={o.value}>{o.label}</option>
          ))}
        </datalist>
        <input type="number" placeholder="Shares" value={shares} onChange={(e) => setShares(e.target.value)} />
        <button disabled={busy} onClick={() => run("Buy stock", () => buyStock(ticker.trim(), parseInt(shares, 10)))}>Buy</button>
      </section>
      <PositionList items={stocks} busy={busy} qty={(p) => `${p.shares}`} onSell={(id) => run("Sell stock", () => sellStock(id))} />

      <h3 className="bank-h">🛢️ Commodities</h3>
      <section className="actions">
        <input list="commodity-list" placeholder="Asset (e.g. gold)" value={commodity} onChange={(e) => setCommodity(e.target.value.toLowerCase())} style={{ width: 140 }} />
        <datalist id="commodity-list">
          {commodityOpts.map((o) => (
            <option key={o.value} value={o.value}>{o.label}</option>
          ))}
        </datalist>
        <input type="number" placeholder="Bucks" value={commodityAmount} onChange={(e) => setCommodityAmount(e.target.value)} />
        <button disabled={busy} onClick={() => run("Buy commodity", () => buyCommodity(commodity.trim(), parseInt(commodityAmount, 10)))}>Buy</button>
      </section>
      <PositionList items={commodities} busy={busy} qty={(p) => `${(p.units ?? 0).toPrecision(4)}`} onSell={(id) => run("Sell commodity", () => sellCommodity(id))} />

      <h3 className="bank-h">📜 Bonds</h3>
      <section className="actions">
        <select value={bondType} onChange={(e) => setBondType(e.target.value)}>
          <option value="short">Short</option>
          <option value="medium">Medium</option>
          <option value="long">Long</option>
        </select>
        <input type="number" placeholder="Amount" value={bondAmount} onChange={(e) => setBondAmount(e.target.value)} />
        <button disabled={busy} onClick={() => run("Buy bond", () => buyBond(bondType, parseInt(bondAmount, 10)))}>Buy bond</button>
      </section>

      {status && <p className="muted">{status}</p>}
      <p className="muted">Stocks/commodities/bonds buy with your bank balance — deposit first if needed.</p>
    </div>
  );
}

function PositionList({
  items,
  busy,
  qty,
  onSell,
}: {
  items: Pos[];
  busy: boolean;
  qty: (p: Pos) => string;
  onSell: (id: string) => void;
}) {
  if (items.length === 0) return null;
  return (
    <ul className="positions">
      {items.map((p) => (
        <li key={p.position_id}>
          <span>
            {p.display_name ?? p.ticker} × {qty(p)} <span className="muted">[{p.position_id}]</span>
          </span>
          <button disabled={busy} onClick={() => onSell(p.position_id)}>Sell</button>
        </li>
      ))}
    </ul>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="row">
      <span>{label}</span>
      <span>{value}</span>
    </div>
  );
}
