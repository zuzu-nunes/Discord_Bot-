import { useEffect, useState } from "react";
import type { Session } from "../discord";
import { buyTickets, getBalance } from "../api";
import { celebrate, flashWin } from "../effects";
import { playSound } from "../sounds";
import { useLotteryState } from "./useLotteryState";
import "./lottery.css";

const QUICK = [1, 5, 10, 25, 100];

function fmtCountdown(secs: number): string {
  const s = Math.max(0, Math.floor(secs));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  if (h > 0) return `${h}h ${m}m ${String(sec).padStart(2, "0")}s`;
  if (m > 0) return `${m}m ${String(sec).padStart(2, "0")}s`;
  return `${sec}s`;
}

export function Lottery({ session, onBack }: { session: Session; onBack: () => void }) {
  const [balance, setBalance] = useState<number | null>(null);
  const [amount, setAmount] = useState("1");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);

  // Polls the pot and owns the countdown tick — other players buying and the
  // nightly draw both move the jackpot while this screen is open.
  const { state: st, now, refresh: refreshLottery } = useLotteryState(session.userId);

  function refresh() {
    refreshLottery().catch((e) => setMsg(String(e)));
    getBalance(session.userId).then((b) => setBalance(b.currency)).catch(() => {});
  }
  useEffect(() => {
    getBalance(session.userId).then((b) => setBalance(b.currency)).catch(() => {});
  }, [session.userId]);

  // `ticket_price` is already the promo price; `base_ticket_price` is the
  // struck-through "was" figure.
  const price = st?.ticket_price ?? 0;
  const basePrice = st?.base_ticket_price ?? price;
  const discounted = !!st?.discount_active && basePrice > price;
  const count = Math.max(0, parseInt(amount, 10) || 0);
  const cost = price * count;
  const afford = balance === null || cost <= balance;
  const afterBalance = balance !== null ? balance - cost : null;

  // Real jackpot odds: every ticket is an independent 1-in-N shot at an exact
  // match, so n tickets give 1 - (1 - 1/N)^n. (The old formula scaled your
  // *share* of all tickets by a dead legacy constant, which made the number
  // independent of how many you bought and up to 3,333x too good.)
  const boosted = st?.lotto_boost ? 10 : 1;
  const myAfter = (st?.my_count ?? 0) + count * boosted;
  const numberSpace = st?.number_space ?? 10000000;
  // The nightly per-player cap. Enforced server-side — this only lets the UI
  // stop you before you spend, and say why.
  const maxTickets = st?.max_tickets ?? 0;
  const allowance = st?.my_allowance ?? maxTickets;
  const picksWanted = count * boosted;
  const overCap = maxTickets > 0 && picksWanted > allowance;
  const digits = st?.digits ?? 7;
  const winP = myAfter > 0 ? 1 - (1 - 1 / numberSpace) ** myAfter : 0;
  const winPct = winP * 100;
  const oneIn = winP > 0 ? Math.round(1 / winP) : 0;
  // What players should actually watch: the guaranteed-payout countdown.
  const rolloversLeft = Math.max(
    0, (st?.must_win_rollovers ?? 10) - (st?.rollover_count ?? 0),
  );

  const drawLeft = st?.next_draw ? st.next_draw - now / 1000 : null;

  async function buy() {
    if (count <= 0) { setMsg("Enter how many tickets to buy."); return; }
    if (!afford) { setMsg("❌ Not enough Bucks for that many tickets."); return; }
    if (overCap) {
      setMsg(
        `❌ Nightly cap is ${maxTickets.toLocaleString()} tickets per player — you can be issued `
        + `${allowance.toLocaleString()} more tonight`
        + (boosted > 1 ? ", and your 10× multiplier makes each ticket 10 Quick Picks." : "."),
      );
      return;
    }
    setBusy(true);
    playSound("chip");
    try {
      const res = (await buyTickets(count)) as {
        success: boolean; reason?: string; tickets?: string[]; ticket_multiplier?: number; new_balance?: number;
      };
      if (!res.success) { setMsg(`❌ ${res.reason ?? "failed"}`); return; }
      const boosted = res.ticket_multiplier && res.ticket_multiplier > 1;
      setMsg(`🎟️ Bought ${count} ticket${count > 1 ? "s" : ""}${boosted ? ` — ×${res.ticket_multiplier} BOOST applied!` : ""}`);
      if (boosted) { flashWin(); playSound("bigwin"); } else celebrate(true);
      if (typeof res.new_balance === "number") setBalance(res.new_balance);
      refresh();
    } catch (e) {
      setMsg(String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="lottery">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>🎟️ Mega Lottery</h1>
      </header>

      {/* ── jackpot hero ── */}
      <section className="lotto-hero">
        <div className="lotto-hero-glow" aria-hidden="true" />
        <span className="lotto-hero-label">💰 Current Jackpot</span>
        <span className="lotto-hero-pot">{st ? st.pot.toLocaleString() : "…"}</span>
        <span className="lotto-hero-sub">Bot Bucks</span>
        <div className="lotto-draw">
          {drawLeft != null && drawLeft > 0
            ? <>🕗 Draws in <b>{fmtCountdown(drawLeft)}</b>{st?.draw_display ? ` · ${st.draw_display}` : ""}</>
            : st?.draw_display ? <>🕗 Drawn nightly at <b>{st.draw_display}</b></> : "🕗 Drawn nightly"}
        </div>
      </section>

      {st?.must_win && (
        <div className="lotto-mustwin">🔥 <b>MUST-BE-WON tonight!</b> The jackpot is guaranteed to pay out — buy in for a near-free shot.</div>
      )}

      {/* ── promotions ── */}
      {st?.free_ticket_draw && (
        <div className="lotto-promo free">
          🎁 <b>FREE TICKET SUNDAY</b> —{" "}
          {st.free_ticket_granted
            ? <>your free Quick Pick is already entered. Nothing to claim.</>
            : <>everyone gets a free Quick Pick before tonight's draw, entered automatically.</>}
        </div>
      )}

      {discounted && (
        <div className="lotto-promo half">
          🏷️ <b>Half-price {new Date().toLocaleDateString(undefined, { weekday: "long" })}</b> — tickets are{" "}
          {price.toLocaleString()} instead of {basePrice.toLocaleString()} Bucks, and prizes still pay
          out at the full ticket price.
        </div>
      )}

      {st?.lotto_boost && (
        <div className="lotto-boost">🍀 Lucky Charm armed — your next ticket purchase counts <b>10×</b>!</div>
      )}

      {/* ── buy panel ── */}
      <section className="lotto-buy">
        <div className="lotto-quick">
          {QUICK.map((q) => (
            <button key={q} className={`lotto-chip${count === q ? " active" : ""}`} disabled={busy} onClick={() => setAmount(String(q))}>
              {q}
            </button>
          ))}
        </div>
        <div className="lotto-count">
          <button className="lotto-step" disabled={busy || count <= 1} onClick={() => setAmount(String(Math.max(1, count - 1)))}>−</button>
          <input
            type="number" min={1} value={amount}
            onChange={(e) => setAmount(e.target.value)}
            aria-label="Number of tickets"
          />
          <button className="lotto-step" disabled={busy} onClick={() => setAmount(String(count + 1))}>+</button>
        </div>

        <div className="lotto-cost">
          <div className="lotto-cost-row">
            <span>
              {count} ×{" "}
              {discounted && <s className="lotto-was">{basePrice.toLocaleString()}</s>}{" "}
              {price.toLocaleString()}
            </span>
            <span className={`lotto-total${afford ? "" : " over"}`}>{cost.toLocaleString()} Bucks</span>
          </div>
          {afterBalance !== null && (
            <div className="lotto-cost-after">
              Balance after: <b className={afterBalance < 0 ? "over" : ""}>{afterBalance.toLocaleString()}</b>
            </div>
          )}
          <div className="lotto-odds">
            🎯 Jackpot chance with {myAfter} ticket{myAfter !== 1 ? "s" : ""}:{" "}
            <b>{winPct > 0 ? `${winPct.toFixed(3)}% (1 in ${oneIn.toLocaleString()})` : "—"}</b>
          </div>
          <div className="lotto-odds lotto-odds-sub">
            Partial matches pay every night — and the pot is guaranteed to pay out
            in <b>{rolloversLeft}</b> more rollover{rolloversLeft !== 1 ? "s" : ""}.
          </div>
        </div>

        <button className="lotto-buy-btn" disabled={busy || count <= 0 || !afford || overCap} onClick={buy}>
          {busy ? "Buying…" : !afford ? "Not enough Bucks" : overCap ? "Over tonight's ticket cap"
            : `Buy ${count} ticket${count !== 1 ? "s" : ""} · ${cost.toLocaleString()}`}
        </button>
        {msg && <p className="lotto-msg">{msg}</p>}
      </section>

      {/* ── how prizes work ── */}
      <section className="lotto-prizes">
        <h3>🏆 How you win</h3>
        <p className="muted">A number is drawn every night — match the <b>trailing digits</b> for a prize (no need to hit them all):</p>
        <ul className="lotto-prize-list">
          {Object.entries(st?.consolation_prizes ?? {})
            .map(([d, mult]) => [parseInt(d, 10), mult] as const)
            .sort((a, b) => a[0] - b[0])
            .map(([depth, mult]) => (
              <li key={depth}>
                <span>{depth === 1 ? "Last digit" : `Last ${depth} digits`}</span>
                <span>{mult}×</span>
              </li>
            ))}
          <li className="jackpot">
            <span>All {digits} — JACKPOT</span><span>the pot 💰</span>
          </li>
        </ul>
        <p className="muted lotto-prize-note">Partial-match wins are paid automatically and you'll get a DM. Roughly 1 in 9 tickets wins something!</p>
        {maxTickets > 0 && (
          <p className="muted lotto-prize-note">
            Everyone is limited to <b>{maxTickets.toLocaleString()}</b> tickets a night, so nobody can
            buy their way to a guaranteed jackpot. You have <b>{allowance.toLocaleString()}</b> left tonight.
          </p>
        )}
      </section>

      {/* ── my tickets ── */}
      <section className="lotto-mine">
        <h3>
          🎫 Your tickets {st ? `(${st.my_count})` : ""}
          {!!st?.my_free_count && (
            <span className="lotto-free-badge">🎁 {st.my_free_count} free</span>
          )}
        </h3>
        {st && st.my_tickets.length > 0 ? (
          <div className="lotto-tickets">
            {st.my_tickets.map((t, i) => (
              <span key={`${t}-${i}`} className="lotto-ticket">{t}</span>
            ))}
            {st.my_count > st.my_tickets.length && (
              <span className="lotto-ticket more">+{(st.my_count - st.my_tickets.length).toLocaleString()} more</span>
            )}
          </div>
        ) : (
          <p className="muted lotto-empty">No tickets yet — grab a few above. The jackpot hits roughly once a month!</p>
        )}
      </section>
    </div>
  );
}
