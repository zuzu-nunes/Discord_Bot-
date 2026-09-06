import { useEffect, useRef, useState } from "react";
import type { Session } from "../../discord";
import { getBalance, plinkoPlay } from "../../api";
import { celebrate } from "../../effects";
import { playSound, playSoundThrottled } from "../../sounds";
import { BuffBanner, type BuffInfo } from "../../components/BuffBanner";

// Risk tables mirror utils/plinko_game.RISK_LEVELS so the board can render its
// buckets before a drop; the server is authoritative and echoes the table back.
const RISK_TABLES: Record<string, number[]> = {
  low: [3, 1.5, 1.2, 1.05, 0.5, 1.05, 1.2, 1.5, 3],
  medium: [8, 2.5, 1.3, 0.8, 0.3, 0.8, 1.3, 2.5, 8],
  high: [22, 4, 1.2, 0.4, 0.2, 0.4, 1.2, 4, 22],
};
const RISK_META: { key: string; label: string; blurb: string }[] = [
  { key: "low", label: "Low", blurb: "Safer · max 3×" },
  { key: "medium", label: "Medium", blurb: "Balanced · max 8×" },
  { key: "high", label: "High", blurb: "Boom or bust · 22×" },
];
const ROWS = 8;
const SEG_MS = 230;       // ms per peg-to-peg hop
const DROP_MS = 260;      // final fall into the bucket
const TRAIL_LEN = 7;

// Bucket colors by multiplier (hot edges → cold centre).
function bucketColor(m: number): [string, string] {
  if (m >= 8) return ["#f2c94c", "#3a2f08"];
  if (m >= 3) return ["#ff9d4d", "#3a2208"];
  if (m >= 1.5) return ["#57f287", "#0c2e18"];
  if (m >= 0.6) return ["#57f287", "#0c2e18"];
  if (m >= 0.5) return ["#4f7cff", "#dfe8ff"];
  return ["#6c7280", "#e3e5e8"];
}

// Compact multiplier label that drops trailing zeros (1.50 -> "1.5", 1.05 -> "1.05").
const fmtMult = (m: number) => (Number.isInteger(m) ? `${m}` : String(+m.toFixed(2)));

interface Geom {
  w: number; h: number;
  cx: number; top: number;
  gap: number; rowGap: number;
  pegR: number; ballR: number;
  bucketY: number; bucketH: number;
}

function geom(w: number): Geom {
  const gap = (w - 28) / 9.6;
  const rowGap = gap * 0.74;
  const top = gap * 1.15;
  const bucketH = gap * 0.82;
  const bucketY = top + ROWS * rowGap + gap * 0.5;
  return {
    w, h: Math.round(bucketY + bucketH + 14),
    cx: w / 2, top, gap, rowGap,
    pegR: Math.max(2.5, gap * 0.115),
    ballR: Math.max(5, gap * 0.27),
    bucketY, bucketH,
  };
}

const pegX = (g: Geom, row: number, i: number) => g.cx + (i - row / 2) * g.gap;
const pegY = (g: Geom, row: number) => g.top + row * g.rowGap;
const slotX = (g: Geom, i: number) => g.cx + (i - ROWS / 2) * g.gap;

const MAX_BALLS = 5;            // how many tokens can fall at once

interface Anim {
  id: number;
  points: { x: number; y: number }[]; // peg-bounce waypoints + bucket end
  start: number;                      // performance.now() at segment 0
  slot: number;
  done: boolean;
  trail: { x: number; y: number }[];  // per-ball comet trail
}

// One landed ball's outcome — accumulated per flurry so every drop in a
// multi-ball batch shows its own net + transaction id, not just the last.
interface BallResult {
  id: number;
  multiplier: number;
  net: number;
  auditId?: string;
  bonus?: number;   // daily-challenge bonus credited on top of net (if any)
}

export function Plinko({ session, onBack }: { session: Session; onBack: () => void }) {
  const [balance, setBalance] = useState<number | null>(null);
  const [bet, setBet] = useState("100");
  const [risk, setRisk] = useState<string>(() => localStorage.getItem("plinko-risk") || "medium");
  const [msg, setMsg] = useState("Drop a ball!");
  // Per-flurry breakdown: one row per landed ball (multiplier, net, txn id).
  const [results, setResults] = useState<BallResult[]>([]);
  const [buff, setBuff] = useState<BuffInfo | null>(null);
  // Number of balls currently in flight (drives the button; up to MAX_BALLS).
  const [ballsActive, setBallsActive] = useState(0);

  // The bucket table draw() reads — kept in a ref so the rAF loop never closes
  // over a stale risk value. Mirrors the selected risk; server confirms on drop.
  const multsRef = useRef<number[]>(RISK_TABLES[risk] ?? RISK_TABLES.medium);

  const wrapRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const ballsRef = useRef<Anim[]>([]);   // all tokens currently falling
  const ballIdRef = useRef(0);
  // Drops reserved but not yet added to ballsRef (their network round-trip is
  // in flight). Counted toward MAX_BALLS so rapid clicks can't blow past the
  // cap — the ball isn't pushed to ballsRef until after plinkoPlay resolves.
  const pendingRef = useRef(0);
  // The landed slot lives in a ref (not state): the rAF loop would otherwise
  // close over a stale value and erase the highlight on its final frame.
  const resultSlot = useRef<number | null>(null);
  const pegHits = useRef<Map<string, number>>(new Map()); // "row:i" -> hit time
  const bucketHit = useRef<{ slot: number; at: number } | null>(null);
  const rafRef = useRef(0);
  const geomRef = useRef<Geom>(geom(420));

  function refresh() {
    getBalance(session.userId).then((b) => setBalance(b.currency)).catch(() => {});
  }
  useEffect(refresh, []); // eslint-disable-line react-hooks/exhaustive-deps

  /* ── canvas board ──────────────────────────────────────────────────── */

  function draw(now: number) {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return;
    const g = geomRef.current;
    const css = getComputedStyle(document.body);
    const surface3 = css.getPropertyValue("--surface-3").trim() || "#1e1f2a";
    const border = css.getPropertyValue("--border").trim() || "#3a3d4d";
    const accent = css.getPropertyValue("--accent").trim() || "#5865f2";

    ctx.clearRect(0, 0, g.w, g.h);

    // Cabinet: soft vertical gradient + side rails
    const bg = ctx.createLinearGradient(0, 0, 0, g.h);
    bg.addColorStop(0, "rgba(255,255,255,0.05)");
    bg.addColorStop(1, "rgba(0,0,0,0.28)");
    ctx.fillStyle = surface3;
    roundRect(ctx, 1, 1, g.w - 2, g.h - 2, 16);
    ctx.fill();
    ctx.fillStyle = bg;
    roundRect(ctx, 1, 1, g.w - 2, g.h - 2, 16);
    ctx.fill();
    ctx.strokeStyle = border;
    ctx.lineWidth = 1.5;
    roundRect(ctx, 1, 1, g.w - 2, g.h - 2, 16);
    ctx.stroke();

    // Entry chute marker
    ctx.fillStyle = "rgba(255,255,255,0.18)";
    ctx.beginPath();
    ctx.moveTo(g.cx - g.gap * 0.45, 8);
    ctx.lineTo(g.cx + g.gap * 0.45, 8);
    ctx.lineTo(g.cx, g.top - g.ballR * 1.6);
    ctx.closePath();
    ctx.fill();

    // Pegs (metallic, flash on hit)
    for (let row = 0; row <= ROWS; row++) {
      for (let i = 0; i <= row; i++) {
        const x = pegX(g, row, i);
        const y = pegY(g, row);
        const hit = pegHits.current.get(`${row}:${i}`);
        const glow = hit ? Math.max(0, 1 - (now - hit) / 450) : 0;
        if (glow > 0) {
          ctx.globalAlpha = glow * 0.85;
          ctx.fillStyle = accent;
          ctx.beginPath();
          ctx.arc(x, y, g.pegR * (1.6 + glow * 1.4), 0, Math.PI * 2);
          ctx.fill();
          ctx.globalAlpha = 1;
        }
        const grad = ctx.createRadialGradient(x - g.pegR * 0.35, y - g.pegR * 0.35, g.pegR * 0.1, x, y, g.pegR);
        grad.addColorStop(0, "#f4f6fa");
        grad.addColorStop(0.55, "#9aa3b2");
        grad.addColorStop(1, "#4a5160");
        ctx.fillStyle = grad;
        ctx.beginPath();
        ctx.arc(x, y, g.pegR, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    // Buckets
    const MULTS = multsRef.current;
    for (let i = 0; i < MULTS.length; i++) {
      const [bcol, tcol] = bucketColor(MULTS[i]);
      const x = slotX(g, i) - g.gap * 0.46;
      const wdt = g.gap * 0.92;
      const hitInfo = bucketHit.current;
      const flash = hitInfo && hitInfo.slot === i ? Math.max(0, 1 - (now - hitInfo.at) / 900) : 0;
      const isResult = resultSlot.current === i;
      ctx.save();
      if (flash > 0 || isResult) {
        ctx.shadowColor = bcol;
        ctx.shadowBlur = 8 + flash * 18;
      }
      ctx.fillStyle = bcol;
      ctx.globalAlpha = isResult || flash > 0 ? 1 : 0.78;
      roundRect(ctx, x, g.bucketY, wdt, g.bucketH, 6);
      ctx.fill();
      ctx.restore();
      ctx.globalAlpha = 1;
      ctx.fillStyle = tcol;
      ctx.font = `800 ${Math.max(10, g.gap * 0.30)}px "gg sans", system-ui, sans-serif`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(`${fmtMult(MULTS[i])}×`, x + wdt / 2, g.bucketY + g.bucketH / 2 + 1);
    }

    // Balls + trails — render every token in flight, dropping finished ones.
    const survivors: Anim[] = [];
    for (const anim of ballsRef.current) {
      const pos = ballPos(now, anim);
      if (!pos) continue; // finished — let it fall out of the list
      survivors.push(anim);
      anim.trail.push(pos);
      if (anim.trail.length > TRAIL_LEN) anim.trail.shift();
      for (let i = 0; i < anim.trail.length - 1; i++) {
        const p = anim.trail[i];
        const a = ((i + 1) / anim.trail.length) * 0.30;
        ctx.globalAlpha = a;
        ctx.fillStyle = "#ffe08a";
        ctx.beginPath();
        ctx.arc(p.x, p.y, g.ballR * (0.45 + (i / anim.trail.length) * 0.45), 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
      const grad = ctx.createRadialGradient(pos.x - g.ballR * 0.35, pos.y - g.ballR * 0.4, g.ballR * 0.15, pos.x, pos.y, g.ballR);
      grad.addColorStop(0, "#fff3c4");
      grad.addColorStop(0.5, "#f2c94c");
      grad.addColorStop(1, "#a8821c");
      ctx.fillStyle = grad;
      ctx.beginPath();
      ctx.arc(pos.x, pos.y, g.ballR, 0, Math.PI * 2);
      ctx.fill();
    }
    if (survivors.length !== ballsRef.current.length) {
      ballsRef.current = survivors;
      setBallsActive(survivors.length);
      // Board cleared: with several balls in flight the per-ball optimistic
      // setBalance can land an out-of-order (stale) response, so reconcile
      // against the server once nothing is falling or pending.
      if (survivors.length === 0 && pendingRef.current === 0) refresh();
    }
  }

  /** Where is this ball right now? null = it has finished and should be removed. */
  function ballPos(now: number, anim: Anim): { x: number; y: number } | null {
    const g = geomRef.current;
    const pts = anim.points;
    const total = (pts.length - 2) * SEG_MS + DROP_MS;
    let t = now - anim.start;
    if (t >= total) {
      if (!anim.done) {
        anim.done = true;
        bucketHit.current = { slot: anim.slot, at: now };
        playSound("chip");
      }
      // Ball rests in the bucket briefly, then disappears (caller drops it).
      if (t > total + 650) return null;
      const end = pts[pts.length - 1];
      return { x: end.x, y: end.y };
    }
    const isDrop = t >= (pts.length - 2) * SEG_MS;
    const seg = isDrop ? pts.length - 2 : Math.floor(t / SEG_MS);
    const segDur = isDrop ? DROP_MS : SEG_MS;
    const f = (t - seg * SEG_MS) / segDur;
    const a = pts[seg];
    const b = pts[seg + 1];
    // Horizontal ease-out (deflection), vertical ease-in (gravity), with a
    // small hop arc so each bounce reads as a real ricochet off the peg.
    const ex = 1 - (1 - f) * (1 - f);
    const ey = f * f;
    const hop = isDrop ? 0 : Math.sin(Math.PI * f) * g.rowGap * 0.30;
    // Mark the peg we just left as struck (when the segment starts).
    // pts[seg] for seg >= 1 sits on peg(row = seg-1, i).
    if (!isDrop && f < 0.12 && seg > 0) {
      const row = seg - 1;
      const key = `${row}:${Math.round((a.x - g.cx) / g.gap + row / 2)}`;
      if (!pegHits.current.has(key) || now - pegHits.current.get(key)! > 600) {
        pegHits.current.set(key, now);
        playSoundThrottled("tick", 60);
      }
    }
    return { x: a.x + (b.x - a.x) * ex, y: a.y + (b.y - a.y) * ey - hop };
  }

  function loop() {
    draw(performance.now());
    const stillGlowing = [...pegHits.current.values()].some((t) => performance.now() - t < 500)
      || (bucketHit.current && performance.now() - bucketHit.current.at < 1000);
    if (ballsRef.current.length || stillGlowing) {
      rafRef.current = requestAnimationFrame(loop);
    } else {
      rafRef.current = 0;
    }
  }

  function kick() {
    if (!rafRef.current) rafRef.current = requestAnimationFrame(loop);
  }

  // Size the canvas to its container (DPR-aware) and draw the static board.
  useEffect(() => {
    function resize() {
      const wrap = wrapRef.current;
      const canvas = canvasRef.current;
      if (!wrap || !canvas) return;
      const w = Math.min(620, wrap.clientWidth); // CSS caps the wrap; big windows get a big board
      const g = geom(w);
      geomRef.current = g;
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      canvas.width = Math.round(g.w * dpr);
      canvas.height = Math.round(g.h * dpr);
      canvas.style.width = `${g.w}px`;
      canvas.style.height = `${g.h}px`;
      canvas.getContext("2d")?.setTransform(dpr, 0, 0, dpr, 0, 0);
      draw(performance.now());
    }
    resize();
    window.addEventListener("resize", resize);
    return () => {
      window.removeEventListener("resize", resize);
      if (rafRef.current) cancelAnimationFrame(rafRef.current);
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Re-tint/relabel buckets when the risk changes (only while idle — a live
  // drop keeps its table until it lands).
  useEffect(() => {
    multsRef.current = RISK_TABLES[risk] ?? RISK_TABLES.medium;
    localStorage.setItem("plinko-risk", risk);
    if (!ballsRef.current.length) draw(performance.now());
  }, [risk]); // eslint-disable-line react-hooks/exhaustive-deps

  // Summarise landed balls into the status line: one ball shows its own
  // result, a flurry shows the combined count + net. The per-ball breakdown
  // (with transaction ids) is rendered in the results list below.
  useEffect(() => {
    if (!results.length) return;
    const totalNet = results.reduce((s, r) => s + r.net, 0);
    const totalBonus = results.reduce((s, r) => s + (r.bonus ?? 0), 0);
    const bonusTxt = totalBonus > 0 ? ` · ⭐ +${totalBonus.toLocaleString()}` : "";
    if (results.length === 1) {
      const r = results[0];
      setMsg(`${fmtMult(r.multiplier)}× · net ${r.net > 0 ? "+" : ""}${r.net.toLocaleString()}${bonusTxt}`);
    } else {
      setMsg(`${results.length} balls · net ${totalNet > 0 ? "+" : ""}${totalNet.toLocaleString()}${bonusTxt}`);
    }
  }, [results]);

  /* ── game flow ─────────────────────────────────────────────────────── */

  async function drop() {
    // Count in-flight balls AND reserved-but-not-yet-added drops, otherwise
    // rapid clicks each pass this check during their await and overflow the cap.
    if (ballsRef.current.length + pendingRef.current >= MAX_BALLS) return;
    const betN = parseInt(bet, 10);
    if (!Number.isFinite(betN) || betN <= 0) {
      setMsg("❌ Enter a valid bet.");
      return;
    }
    if (balance !== null && betN > balance) {
      setMsg("❌ Insufficient balance — you only have " + balance.toLocaleString() + ".");
      return;
    }
    setMsg("Dropping…");
    // First ball of a new flurry → start a fresh results list.
    if (ballsRef.current.length === 0 && pendingRef.current === 0) setResults([]);
    pendingRef.current += 1;   // hold the slot across the network round-trip
    let added = false;
    try {
      const res = (await plinkoPlay(betN, risk)) as unknown as {
        success: boolean; reason?: string; path: string[]; slot: number; multiplier: number; net: number; new_balance: number; audit_id?: string; buff?: BuffInfo | null; multipliers?: number[]; challenge_bonus?: number;
      };
      if (!res.success) {
        setMsg(`❌ ${res.reason ?? "failed"}`);
        return;
      }
      // Server is authoritative on the payout table — render exactly what it used.
      if (res.multipliers) multsRef.current = res.multipliers;
      playSound("chip");
      // Build the bounce waypoints from the server path, then animate.
      const g = geomRef.current;
      const pts: { x: number; y: number }[] = [{ x: pegX(g, 0, 0), y: pegY(g, 0) - g.ballR * 2.2 }];
      let x = 0;
      pts.push({ x: pegX(g, 0, 0), y: pegY(g, 0) - g.ballR });
      for (let i = 0; i < res.path.length; i++) {
        if (res.path[i] === "R") x += 1;
        pts.push({ x: pegX(g, i + 1, x), y: pegY(g, i + 1) - g.ballR });
      }
      pts.push({ x: slotX(g, res.slot), y: g.bucketY + g.bucketH * 0.45 });
      const anim: Anim = {
        id: ++ballIdRef.current, points: pts, start: performance.now(),
        slot: res.slot, done: false, trail: [],
      };
      ballsRef.current = [...ballsRef.current, anim];
      setBallsActive(ballsRef.current.length);
      added = true;
      pendingRef.current -= 1;   // now tracked in ballsRef — release the reservation
      kick();

      const animTotal = (pts.length - 2) * SEG_MS + DROP_MS;
      await new Promise((r) => setTimeout(r, animTotal + 120));
      resultSlot.current = res.slot;
      setBalance(res.new_balance);
      setResults((rs) => [...rs, {
        id: anim.id, multiplier: res.multiplier, net: res.net,
        auditId: res.audit_id, bonus: res.challenge_bonus,
      }]);
      if (res.multiplier >= 8) playSound("bigwin");
      else celebrate(res.net > 0 ? true : res.net < 0 ? false : null);
      setBuff(res.buff ?? null);
    } catch (e) {
      setMsg(String(e));
    } finally {
      if (!added) pendingRef.current -= 1;   // release on bet-reject / error
    }
  }

  return (
    <div className="coinflip">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>📍 Plinko</h1>
      </header>

      <div className="plinko-risk" role="radiogroup" aria-label="Risk level">
        {RISK_META.map((r) => (
          <button
            key={r.key}
            className={`plinko-risk-btn ${r.key}${risk === r.key ? " active" : ""}`}
            role="radio"
            aria-checked={risk === r.key}
            disabled={ballsActive > 0}
            onClick={() => setRisk(r.key)}
          >
            <span className="plinko-risk-label">{r.label}</span>
            <small>{r.blurb}</small>
          </button>
        ))}
      </div>

      <div className="plinko-board" ref={wrapRef}>
        <canvas ref={canvasRef} />
      </div>

      <p className="cf-msg">{msg}</p>
      <BuffBanner buff={buff} />
      {/* Controls sit ABOVE the results list so a growing flurry of result
          rows never pushes the bet input / Drop button down under your tap. */}
      <div className="cf-controls">
        <input type="number" value={bet} onChange={(e) => setBet(e.target.value)} style={{ width: 160, textAlign: "center" }} />
        <button disabled={ballsActive >= MAX_BALLS} onClick={drop}>
          {ballsActive > 0 ? `Drop (${ballsActive}/${MAX_BALLS})` : "Drop"}
        </button>
      </div>
      {results.length > 0 && (
        <div className="plinko-results">
          {results.map((r) => (
            <div key={r.id} className="plinko-result-row">
              <span className="pr-mult">{fmtMult(r.multiplier)}×</span>
              <span className={`pr-net ${r.net > 0 ? "win" : r.net < 0 ? "loss" : ""}`}>
                net {r.net > 0 ? "+" : ""}{r.net.toLocaleString()}
                {r.bonus ? <span className="pr-bonus"> · ⭐ +{r.bonus.toLocaleString()}</span> : null}
              </span>
              {r.auditId && <span className="pr-id">🧾 {r.auditId}</span>}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function roundRect(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}
