import { useEffect, useState } from "react";
import type { Session } from "../../discord";
import { getBalance, vpDeal, vpDraw, vpDouble } from "../../api";
import { celebrate, flashWin } from "../../effects";
import { playSound } from "../../sounds";
import { useBackGuard } from "../../components/useBackGuard";
import { BuffBanner, type BuffInfo } from "../../components/BuffBanner";
import "../../components/cardtable.css";
import "./videopoker.css";

interface VCard { rank: string; suit: string; }
interface VPResult { rank: string; rank_display: string; multiplier: number; payout: number; net: number; variant?: string; }
interface VPState {
  success?: boolean; reason?: string;
  bet: number; variant?: string; drawn: boolean; hand: VCard[];
  new_balance?: number; audit_id?: string; buff?: BuffInfo | null;
  result?: VPResult;
  phase?: string; payout?: number; double_count?: number; max_doubles?: number;
  double?: { dealer: VCard; picks: number };
  double_result?: { outcome: string; dealer: VCard; player: VCard; picked_index: number };
}

const VARIANTS = [
  { key: "jacks", label: "Jacks or Better", blurb: "Pair of Jacks+ pays" },
  { key: "deuces", label: "Deuces Wild", blurb: "All 2s are wild" },
  { key: "bonus", label: "Bonus Poker", blurb: "Big quad bonuses" },
];

// Paytables mirror utils/ServerLeaderboard (display only; server is authoritative).
const PAYTABLES: Record<string, [string, number][]> = {
  jacks: [["Royal Flush", 250], ["Straight Flush", 50], ["Four of a Kind", 25],
    ["Full House", 9], ["Flush", 6], ["Straight", 4], ["Three of a Kind", 3],
    ["Two Pair", 2], ["Jacks or Better", 1]],
  deuces: [["Natural Royal Flush", 250], ["Four Deuces", 200], ["Wild Royal Flush", 25],
    ["Five of a Kind", 15], ["Straight Flush", 9], ["Four of a Kind", 5],
    ["Full House", 3], ["Flush", 2], ["Straight", 2], ["Three of a Kind", 1]],
  bonus: [["Royal Flush", 250], ["Straight Flush", 50], ["Four Aces", 80],
    ["Four 2s, 3s, or 4s", 40], ["Four of a Kind", 25], ["Full House", 8], ["Flush", 5],
    ["Straight", 4], ["Three of a Kind", 3], ["Two Pair", 2], ["Jacks or Better", 1]],
};

function CardFace({ card, faceDown }: { card?: VCard; faceDown?: boolean }) {
  if (faceDown || !card) return <span className="vp-card pcard back">🂠</span>;
  const red = card.suit === "♥" || card.suit === "♦";
  return <span className={`vp-card pcard ${red ? "red" : ""}`}>{card.rank}{card.suit}</span>;
}

export function VideoPoker({ session, onBack }: { session: Session; onBack: () => void }) {
  const [balance, setBalance] = useState<number | null>(null);
  const [bet, setBet] = useState("100");
  const [variant, setVariant] = useState<string>(() => localStorage.getItem("vp-variant") || "jacks");
  const [game, setGame] = useState<VPState | null>(null);
  const [holds, setHolds] = useState<boolean[]>([false, false, false, false, false]);
  const [msg, setMsg] = useState("Pick a variant, set your bet, and deal.");
  const [receipt, setReceipt] = useState<string>("");
  const [buff, setBuff] = useState<BuffInfo | null>(null);
  const [busy, setBusy] = useState(false);

  function refreshBalance() {
    getBalance(session.userId).then((b) => setBalance(b.currency)).catch(() => {});
  }
  useEffect(refreshBalance, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { localStorage.setItem("vp-variant", variant); }, [variant]);

  const phase = game?.phase;
  const dealt = game && !game.drawn;
  const offering = phase === "double_offer";
  const picking = phase === "double_pick";

  async function deal() {
    const betN = parseInt(bet, 10);
    if (!Number.isFinite(betN) || betN <= 0) { setMsg("❌ Enter a valid bet."); return; }
    if (balance !== null && betN > balance) { setMsg("❌ Insufficient balance — you only have " + balance.toLocaleString() + "."); return; }
    setBusy(true); setMsg(""); setReceipt(""); setBuff(null);
    setHolds([false, false, false, false, false]);
    try {
      const res = (await vpDeal(betN, variant)) as unknown as VPState;
      if (!res.success) setMsg(`❌ ${res.reason ?? "failed"}`);
      else { setGame(res); setMsg("Tap cards to HOLD, then Draw."); playSound("deal"); }
    } catch (e) { setMsg(String(e)); } finally { setBusy(false); }
  }

  function toggleHold(i: number) {
    if (!game || game.drawn || busy) return;
    playSound("click");
    setHolds((h) => h.map((v, j) => (j === i ? !v : v)));
  }

  async function draw() {
    setBusy(true);
    try {
      const res = (await vpDraw(holds)) as unknown as VPState;
      if (!res.success) { setMsg(`❌ ${res.reason ?? "failed"}`); return; }
      setGame(res);
      if (typeof res.new_balance === "number") setBalance(res.new_balance);
      setBuff(res.buff ?? null);
      if (res.result) {
        const r = res.result;
        const sign = r.net > 0 ? "+" : "";
        // Celebrate the win NOW (confetti + win sound) regardless of whether a
        // Double-or-Nothing is then offered — the win deserves feedback at the
        // moment it lands, not only on collect.
        celebrate(r.net > 0 ? true : r.net < 0 ? false : null);
        if (res.phase === "double_offer") {
          setMsg(`${r.rank_display} — won ${r.payout.toLocaleString()}! Double or collect?`);
        } else {
          setMsg(`${r.rank_display} — net ${sign}${r.net.toLocaleString()}`);
        }
        if (res.audit_id) setReceipt(res.audit_id);
      }
    } catch (e) { setMsg(String(e)); } finally { setBusy(false); }
  }

  async function doDouble(action: string, index?: number) {
    setBusy(true);
    try {
      const res = (await vpDouble(action, index)) as unknown as VPState;
      if (!res.success) { setMsg(`❌ ${res.reason ?? "failed"}`); return; }
      setGame(res);
      if (typeof res.new_balance === "number") setBalance(res.new_balance);
      if (res.audit_id) setReceipt(res.audit_id);
      if (action === "start") { setMsg("Pick a card higher than the dealer's!"); playSound("flip"); }
      else if (action === "collect") {
        // The win was already celebrated on the draw — collecting just banks it.
        setMsg(`💰 Collected ${(res.payout ?? 0).toLocaleString()}!`);
        playSound("chip");
      }
      else if (action === "pick" && res.double_result) {
        const o = res.double_result.outcome;
        if (o === "win") {
          setMsg(res.phase === "done"
            ? `🎉 Doubled! Banked ${(res.payout ?? 0).toLocaleString()}.`
            : `🎉 Won! Up to ${(res.payout ?? 0).toLocaleString()} — go again?`);
          flashWin(); playSound("bigwin"); // confetti + fanfare (not the plain win sound)
        } else if (o === "loss") {
          setMsg("💀 Busted the double — winnings lost.");
          celebrate(false); // red flash + lose sound
        } else {
          setMsg(`🤝 Tie — winnings stay at ${(res.payout ?? 0).toLocaleString()}.`);
          playSound("tick");
        }
      }
    } catch (e) { setMsg(String(e)); } finally { setBusy(false); }
  }

  const { requestBack, dialog } = useBackGuard({
    inProgress: !!dealt, onBack, game: "videopoker", committed: game?.bet,
  });

  const activeVariant = game?.variant ?? variant;

  return (
    <div className="coinflip vp">
      {dialog}
      <header className="topbar">
        <button onClick={requestBack}>← Back</button>
        <h1>🃏 Video Poker</h1>
      </header>

      <div className="card-table">
        <div className="card-table__felt">
          <div className="card-table__label">
            {VARIANTS.find((v) => v.key === activeVariant)?.label.toUpperCase() ?? "VIDEO POKER"}
          </div>

          {/* main 5-card hand (hidden during the double pick/reveal) */}
          {game && !picking && !game.double_result && (
            <div className="vp-hand">
              {game.hand.map((c, i) => {
                const red = c.suit === "♥" || c.suit === "♦";
                return (
                  <button
                    key={`${c.rank}${c.suit}-${i}`}
                    className={`vp-card pcard ${red ? "red" : ""} ${holds[i] ? "held" : ""}`}
                    onClick={() => toggleHold(i)}
                    disabled={game.drawn}
                  >
                    <span>{c.rank}{c.suit}</span>
                    {holds[i] && !game.drawn && <small>HOLD</small>}
                  </button>
                );
              })}
            </div>
          )}

          {/* double-or-nothing pick: dealer face up, 4 face-down to choose */}
          {picking && game && game.double && (
            <div className="vp-double">
              <div className="vp-double-dealer">
                <div className="lbl">DEALER</div>
                <CardFace card={game.double.dealer} />
              </div>
              <div className="vp-double-picks">
                <div className="lbl">PICK ONE — BEAT IT TO DOUBLE</div>
                <div className="vp-double-row">
                  {[1, 2, 3, 4].map((i) => (
                    <button key={i} className="vp-card pcard back vp-pick" disabled={busy} onClick={() => doDouble("pick", i)}>🂠</button>
                  ))}
                </div>
              </div>
            </div>
          )}

          {/* reveal of a resolved double pick */}
          {game?.double_result && (
            <div className="vp-double-reveal">
              <div><div className="lbl">DEALER</div><CardFace card={game.double_result.dealer} /></div>
              <div className="vp-vs">vs</div>
              <div><div className="lbl">YOU</div><CardFace card={game.double_result.player} /></div>
            </div>
          )}

          <p className="card-table__result">{msg}</p>
        </div>
      </div>

      <BuffBanner buff={buff} />
      {receipt && <p className="muted receipt">🧾 Transaction ID {receipt}</p>}

      {/* ── action bar ── */}
      {offering ? (
        <div className="cf-actions">
          <button className="vp-double-btn" disabled={busy} onClick={() => doDouble("start")}>
            🎲 Double or Nothing ({(game?.payout ?? 0).toLocaleString()})
          </button>
          <button disabled={busy} onClick={() => doDouble("collect")}>Collect 💰</button>
        </div>
      ) : picking ? (
        <div className="cf-actions">
          <button disabled={busy} onClick={() => doDouble("collect")}>Collect 💰</button>
        </div>
      ) : dealt ? (
        <div className="cf-actions">
          <button disabled={busy} onClick={draw}>Draw</button>
        </div>
      ) : (
        <>
          <div className="vp-variants">
            {VARIANTS.map((v) => (
              <button
                key={v.key}
                className={`vp-variant${variant === v.key ? " active" : ""}`}
                disabled={busy}
                onClick={() => setVariant(v.key)}
              >
                <span className="vp-variant-label">{v.label}</span>
                <small>{v.blurb}</small>
              </button>
            ))}
          </div>
          <div className="cf-controls">
            <input type="number" value={bet} onChange={(e) => setBet(e.target.value)} style={{ width: 160, textAlign: "center" }} />
            <button disabled={busy} onClick={deal}>{game ? "New hand" : "Deal"}</button>
          </div>
        </>
      )}

      {/* paytable for the active variant */}
      {!picking && !offering && (
        <div className="vp-paytable">
          <div className="vp-paytable-title">{VARIANTS.find((v) => v.key === activeVariant)?.label} — pays (× bet)</div>
          <ul>
            {(PAYTABLES[activeVariant] ?? []).map(([name, mult]) => {
              const hit = game?.result && game.result.rank_display === name && game.result.multiplier > 0;
              return (
                <li key={name} className={hit ? "hit" : ""}>
                  <span>{name}</span><span>{mult}×</span>
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}
