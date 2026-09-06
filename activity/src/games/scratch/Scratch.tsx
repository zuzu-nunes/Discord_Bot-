import { useEffect, useRef, useState } from "react";
import type { Session } from "../../discord";
import { getBalance, getScratchTiers, scratchPlay, challengeBonusText, type ScratchTier } from "../../api";
import { celebrate, flashWin } from "../../effects";
import { playSound, playSoundThrottled } from "../../sounds";
import { BuffBanner, type BuffInfo } from "../../components/BuffBanner";
import "./scratch.css";

interface WinLine { label: string; symbol?: string; mult: number; payout: number; strip?: number; }
interface ScratchResult {
  success: boolean; reason?: string;
  tier: string; game_type: string; grid: string[]; bet: number;
  payout: number; net: number; won: boolean; win_lines: WinLine[];
  win_symbols?: string[]; win_strips?: number[]; lines?: number; all_match?: boolean;
  grid_size: number; new_balance?: number; audit_id?: string; buff?: BuffInfo | null;
}

const TIER_EMOJI: Record<string, string> = {
  bronze: "🥉", silver: "🥈", gold: "🥇", diamond: "💎",
  cosmic: "🚀", ruby: "🔴", emerald: "💚", platinum: "👑",
};
const HIT = "✅";

// 4×4 bingo lines (rows, cols, diagonals) — for highlighting completed lines.
const BINGO_LINES: number[][] = [
  ...[0, 1, 2, 3].map((r) => [0, 1, 2, 3].map((c) => r * 4 + c)),
  ...[0, 1, 2, 3].map((c) => [0, 1, 2, 3].map((r) => r * 4 + c)),
  [0, 5, 10, 15], [3, 6, 9, 12],
];

function winningCells(res: ScratchResult): Set<number> {
  const set = new Set<number>();
  if (res.game_type === "bingo") {
    for (const line of BINGO_LINES) {
      if (line.every((i) => res.grid[i] === HIT)) line.forEach((i) => set.add(i));
    }
  } else if (res.game_type === "quick_rip") {
    for (const strip of res.win_strips ?? []) {
      for (let c = 0; c < 3; c++) set.add(strip * 3 + c);
    }
  } else {
    const syms = new Set(res.win_symbols ?? []);
    res.grid.forEach((s, i) => { if (syms.has(s)) set.add(i); });
  }
  return set;
}

export function Scratch({ session, onBack }: { session: Session; onBack: () => void }) {
  const [balance, setBalance] = useState<number | null>(null);
  const [tiers, setTiers] = useState<ScratchTier[]>([]);
  const [tierKey, setTierKey] = useState<string>(() => localStorage.getItem("scratch-tier") || "bronze");
  const [bet, setBet] = useState("100");
  const [phase, setPhase] = useState<"select" | "scratching" | "revealed">("select");
  const [card, setCard] = useState<ScratchResult | null>(null);
  const [msg, setMsg] = useState("Pick a card and a bet, then scratch to win!");
  const [receipt, setReceipt] = useState("");
  const [buff, setBuff] = useState<BuffInfo | null>(null);
  const [busy, setBusy] = useState(false);

  const gridRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const scratching = useRef(false);
  const revealedRef = useRef(false);

  function refresh() {
    getBalance(session.userId).then((b) => setBalance(b.currency)).catch(() => {});
  }
  useEffect(() => {
    refresh();
    getScratchTiers().then((r) => setTiers(r.tiers)).catch(() => {});
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const tier = tiers.find((t) => t.key === tierKey);
  // Prefill the bet with the selected tier's minimum. Depends on `tiers` too, so
  // the preselected tier (restored from localStorage) gets its correct minimum
  // once the async tiers load — otherwise the spinner was stuck at the initial
  // "100" until you clicked away and back.
  useEffect(() => {
    localStorage.setItem("scratch-tier", tierKey);
    if (tier) setBet(String(tier.min_bet));
  }, [tierKey, tiers]); // eslint-disable-line react-hooks/exhaustive-deps

  const betN = parseInt(bet, 10) || 0;
  const betValid = tier ? betN >= tier.min_bet && betN <= tier.max_bet : false;
  const afford = balance === null || betN <= balance;

  async function buy() {
    if (!tier) return;
    if (!betValid) { setMsg(`Bet must be ${tier.min_bet.toLocaleString()}–${tier.max_bet.toLocaleString()}.`); return; }
    if (!afford) { setMsg("❌ Not enough Bucks for that bet."); return; }
    setBusy(true);
    setReceipt(""); setBuff(null);
    playSound("chip");
    try {
      const res = (await scratchPlay(tierKey, betN)) as unknown as ScratchResult;
      if (!res.success) { setMsg(`❌ ${res.reason ?? "failed"}`); setBusy(false); return; }
      setCard(res);
      if (typeof res.new_balance === "number") setBalance(res.new_balance);
      setBuff(res.buff ?? null);
      if (res.audit_id) setReceipt(res.audit_id);
      revealedRef.current = false;
      setPhase("scratching");
      setMsg("Scratch the foil to reveal your card!");
    } catch (e) {
      setMsg(String(e));
    } finally {
      setBusy(false);
    }
  }

  function finishReveal() {
    if (revealedRef.current) return;
    revealedRef.current = true;
    setPhase("revealed");
    const res = card;
    if (!res) return;
    if (res.net > 0) {
      setMsg(`🎉 Winner! +${res.net.toLocaleString()} Bucks${res.all_match ? " · ALL-MATCH JACKPOT!" : ""}${challengeBonusText(res)}`);
      if (res.net >= res.bet * 10 || res.all_match) { flashWin(); playSound("bigwin"); }
      else celebrate(true);
    } else if (res.win_lines.length > 0) {
      setMsg(`Partial match — back ${res.payout.toLocaleString()} (net ${res.net.toLocaleString()}).`);
      playSound("flip");
    } else {
      setMsg("No win this time — try another card!");
      celebrate(false);
    }
  }

  // ── canvas foil: scratch-to-erase ──────────────────────────────────────
  useEffect(() => {
    if (phase !== "scratching") return;
    const canvas = canvasRef.current;
    const grid = gridRef.current;
    if (!canvas || !grid) return;
    const rect = grid.getBoundingClientRect();
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.round(rect.width * dpr);
    canvas.height = Math.round(rect.height * dpr);
    canvas.style.width = `${rect.width}px`;
    canvas.style.height = `${rect.height}px`;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    // Metallic foil.
    const g = ctx.createLinearGradient(0, 0, rect.width, rect.height);
    g.addColorStop(0, "#b9bec9"); g.addColorStop(0.45, "#8a8f98");
    g.addColorStop(0.5, "#dfe3e8"); g.addColorStop(0.55, "#8a8f98");
    g.addColorStop(1, "#9aa0ab");
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, rect.width, rect.height);
    ctx.fillStyle = "rgba(0,0,0,0.28)";
    ctx.font = `800 ${Math.max(16, rect.width * 0.07)}px "gg sans", system-ui, sans-serif`;
    ctx.textAlign = "center"; ctx.textBaseline = "middle";
    ctx.fillText("SCRATCH HERE", rect.width / 2, rect.height / 2);
    ctx.font = `${Math.max(20, rect.width * 0.09)}px serif`;
    ctx.fillText("👆", rect.width / 2, rect.height / 2 + rect.height * 0.16);

    let lastSample = 0;
    let prev: { x: number; y: number } | null = null;
    const radius = Math.max(18, rect.width * 0.07);

    const dab = (x: number, y: number) => {
      ctx.beginPath();
      ctx.arc(x, y, radius, 0, Math.PI * 2);
      ctx.fill();
    };
    const erase = (clientX: number, clientY: number) => {
      const r = canvas.getBoundingClientRect();
      const x = clientX - r.left;
      const y = clientY - r.top;
      ctx.globalCompositeOperation = "destination-out";
      // destination-out removes alpha equal to the SOURCE alpha — the foil-init
      // left fillStyle at rgba(0,0,0,0.28), so without this the foil only dimmed
      // (~28% per pass) and pixels never reached alpha 0, so auto-reveal's
      // coverage check never counted them. Force full-opacity erasing.
      ctx.fillStyle = "#000";
      // Interpolate from the previous point so a fast drag leaves a continuous
      // swath instead of scattered dabs (those gap-specks were what kept the
      // coverage low even when the card looked mostly scratched).
      if (prev) {
        const dx = x - prev.x, dy = y - prev.y;
        const dist = Math.hypot(dx, dy);
        const steps = Math.max(1, Math.ceil(dist / (radius * 0.5)));
        for (let s = 1; s <= steps; s++) dab(prev.x + (dx * s) / steps, prev.y + (dy * s) / steps);
      } else {
        dab(x, y);
      }
      prev = { x, y };
      ctx.globalCompositeOperation = "source-over";
      playSoundThrottled("tick", 70);
      // Throttled coverage check → auto-reveal once ~2/3 is scratched off.
      const now = performance.now();
      if (now - lastSample > 180) {
        lastSample = now;
        const img = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
        let clear = 0, total = 0;
        for (let i = 3; i < img.length; i += 4 * 16) { total++; if (img[i] < 128) clear++; }
        if (total > 0 && clear / total > 0.6) finishReveal();
      }
    };

    const onDown = (e: PointerEvent) => { scratching.current = true; prev = null; canvas.setPointerCapture(e.pointerId); erase(e.clientX, e.clientY); };
    const onMove = (e: PointerEvent) => { if (scratching.current) erase(e.clientX, e.clientY); };
    const onUp = () => { scratching.current = false; prev = null; };
    canvas.addEventListener("pointerdown", onDown);
    canvas.addEventListener("pointermove", onMove);
    canvas.addEventListener("pointerup", onUp);
    canvas.addEventListener("pointerleave", onUp);
    return () => {
      canvas.removeEventListener("pointerdown", onDown);
      canvas.removeEventListener("pointermove", onMove);
      canvas.removeEventListener("pointerup", onUp);
      canvas.removeEventListener("pointerleave", onUp);
    };
  }, [phase]); // eslint-disable-line react-hooks/exhaustive-deps

  const cols = card ? (card.game_type === "bingo" ? 4 : 3) : 3;
  const winCells = card && phase === "revealed" ? winningCells(card) : new Set<number>();

  return (
    <div className="scratch">
      <header className="topbar">
        <button onClick={() => (phase === "scratching" ? finishReveal() : onBack())}>← Back</button>
        <h1>🎫 Scratch Cards</h1>
      </header>

      {phase === "select" ? (
        <>
          <div className="scr-tiers">
            {tiers.map((t) => (
              <button
                key={t.key}
                className={`scr-tier${tierKey === t.key ? " active" : ""}`}
                onClick={() => setTierKey(t.key)}
              >
                <span className="scr-tier-name">{TIER_EMOJI[t.key] ?? "🎫"} {t.key[0].toUpperCase() + t.key.slice(1)}</span>
                <small>{t.theme}</small>
                <small className="scr-tier-bets">{t.min_bet.toLocaleString()}–{t.max_bet.toLocaleString()} · win ~{Math.round(t.win_chance * 100)}%</small>
              </button>
            ))}
          </div>
          <div className="cf-controls">
            <input
              type="number" value={bet} onChange={(e) => setBet(e.target.value)}
              style={{ width: 160, textAlign: "center" }}
              placeholder={tier ? `${tier.min_bet}–${tier.max_bet}` : ""}
            />
            <button disabled={busy || !betValid || !afford} onClick={buy}>
              {!afford ? "Not enough Bucks" : `Buy & Scratch · ${betN.toLocaleString()}`}
            </button>
          </div>
          <p className="cf-msg">{msg}</p>
        </>
      ) : (
        card && (
          <>
            <div className="scr-card-wrap">
              <div className="scr-card" data-game={card.game_type}>
                <div
                  ref={gridRef}
                  className={`scr-grid${phase === "revealed" ? " revealed" : ""}`}
                  style={{ gridTemplateColumns: `repeat(${cols}, 1fr)` }}
                >
                  {card.grid.map((sym, i) => (
                    <span key={i} className={`scr-cell${winCells.has(i) ? " win" : ""}`}>{sym}</span>
                  ))}
                </div>
                {phase === "scratching" && <canvas ref={canvasRef} className="scr-foil" />}
              </div>
            </div>

            <p className="cf-msg">{msg}</p>
            {phase === "revealed" && card.win_lines.length > 0 && (
              <ul className="scr-wins">
                {card.win_lines.map((w, i) => (
                  <li key={i}><span>{w.label}</span><span className="scr-win-mult">{w.mult}×</span><span className="scr-win-pay">+{w.payout.toLocaleString()}</span></li>
                ))}
              </ul>
            )}
            <BuffBanner buff={buff} />
            {receipt && <p className="muted receipt">🧾 Transaction ID {receipt}</p>}

            <div className="cf-actions">
              {phase === "scratching" ? (
                <button onClick={finishReveal}>Reveal All</button>
              ) : (
                <>
                  <button onClick={() => { setPhase("select"); setCard(null); setMsg("Pick a card and a bet, then scratch to win!"); }}>New card</button>
                  <button className="scr-again" disabled={busy || !betValid || !afford} onClick={buy}>Scratch again · {betN.toLocaleString()}</button>
                </>
              )}
            </div>
          </>
        )
      )}
    </div>
  );
}
