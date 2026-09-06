import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import type { Session } from "../../discord";
import { getBalance, roulettePlay, challengeBonusText } from "../../api";
import { celebrate } from "../../effects";
import { playSoundThrottled } from "../../sounds";
import { BuffBanner, type BuffInfo } from "../../components/BuffBanner";

// European single-zero wheel order (clockwise) + colours.
const ORDER = [
  0, 32, 15, 19, 4, 21, 2, 25, 17, 34, 6, 27, 13, 36, 11, 30, 8, 23, 10, 5, 24,
  16, 33, 1, 20, 14, 31, 9, 22, 18, 29, 7, 28, 12, 35, 3, 26,
];
const RED = new Set([1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36]);
const THETA = 360 / ORDER.length;

function colorHex(n: number): string {
  return n === 0 ? "#1f6f3a" : RED.has(n) ? "#c0392b" : "#15171e";
}

const OUTSIDE = [
  { type: "red", label: "Red" }, { type: "black", label: "Black" },
  { type: "even", label: "Even" }, { type: "odd", label: "Odd" },
  { type: "low", label: "1-18" }, { type: "high", label: "19-36" },
  { type: "dozen:1", label: "1st 12" }, { type: "dozen:2", label: "2nd 12" }, { type: "dozen:3", label: "3rd 12" },
];

export function Roulette({ session, onBack }: { session: Session; onBack: () => void }) {
  const [balance, setBalance] = useState<number | null>(null);
  const [bet, setBet] = useState("100");
  const [straight, setStraight] = useState("");
  const [rotation, setRotation] = useState(0);
  const [spinning, setSpinning] = useState(false);
  const [landed, setLanded] = useState<{ number: number; color: string } | null>(null);
  const [msg, setMsg] = useState("Pick a bet and spin.");
  const [receipt, setReceipt] = useState("");
  const [busy, setBusy] = useState(false);
  const [buff, setBuff] = useState<BuffInfo | null>(null);

  const [ballRot, setBallRot] = useState(0);
  const tickTimers = useRef<number[]>([]);

  // Pockets with thin gold separators between them.
  const gradient = useMemo(
    () =>
      ORDER.map(
        (n, i) =>
          `#b08d2e ${i * THETA}deg ${i * THETA + 0.5}deg, ` +
          `${colorHex(n)} ${i * THETA + 0.5}deg ${(i + 1) * THETA}deg`
      ).join(", "),
    []
  );

  useEffect(() => () => tickTimers.current.forEach((t) => window.clearTimeout(t)), []);

  /** Decelerating pocket-click track roughly matching the 4s ease-out spin. */
  function scheduleTicks() {
    tickTimers.current.forEach((t) => window.clearTimeout(t));
    tickTimers.current = [];
    let t = 0;
    let gap = 50;
    while (t < 3700) {
      tickTimers.current.push(window.setTimeout(() => playSoundThrottled("tick", 25), t));
      t += gap;
      gap *= 1.13; // each click a little later than the last
    }
  }

  function refresh() {
    getBalance(session.userId).then((b) => setBalance(b.currency)).catch(() => {});
  }
  useEffect(refresh, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function spin(betType: string, value?: number) {
    if (busy) return;
    const betN = parseInt(bet, 10);
    if (!Number.isFinite(betN) || betN <= 0) {
      setMsg("❌ Enter a valid bet.");
      return;
    }
    if (balance !== null && betN > balance) {
      setMsg("❌ Insufficient balance — you only have " + balance.toLocaleString() + ".");
      return;
    }
    setBusy(true);
    setReceipt("");
    setBuff(null);
    setLanded(null);
    setMsg("Spinning…");
    let res: { success: boolean; reason?: string; number: number; color: string; outcome: string; net: number; new_balance: number; audit_id?: string; buff?: BuffInfo | null };
    try {
      res = (await roulettePlay(betN, betType, value ?? null)) as unknown as typeof res;
    } catch (e) {
      setBusy(false);
      setMsg(String(e));
      return;
    }
    if (!res.success) {
      setBusy(false);
      setMsg(`❌ ${res.reason ?? "failed"}`);
      return;
    }

    // Spin the wheel so the result pocket lands under the top pointer; the
    // ball orbits the other way and settles at the pointer with it.
    const idx = ORDER.indexOf(res.number);
    const target = (360 - (idx + 0.5) * THETA + 360) % 360;
    setSpinning(true);
    setRotation((prev) => prev - (prev % 360) + 360 * 6 + target);
    setBallRot((prev) => prev - (prev % 360) - 360 * 4);
    scheduleTicks();

    setTimeout(() => {
      setSpinning(false);
      setLanded({ number: res.number, color: res.color });
      setBalance(res.new_balance);
      const sign = res.net > 0 ? "+" : "";
      setMsg(`${res.number} ${res.color} · ${res.outcome.toUpperCase()} · net ${sign}${res.net.toLocaleString()}${challengeBonusText(res)}`);
      setBuff(res.buff ?? null);
      celebrate(res.net > 0 ? true : res.net < 0 ? false : null);
      if (res.audit_id) setReceipt(res.audit_id);
      setBusy(false);
    }, 4200);
  }

  function place(spec: string) {
    const [t, v] = spec.split(":");
    spin(t, v ? parseInt(v, 10) : undefined);
  }

  return (
    <div className="coinflip">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>🎡 Roulette</h1>
      </header>

      <div className="roul-wheel-wrap">
        <div className="roul-pointer" />
        <div
          className="roul-wheel"
          style={{
            background: `conic-gradient(${gradient})`,
            transform: `rotate(${rotation}deg)`,
            transition: spinning ? "transform 4s cubic-bezier(0.15, 0.65, 0.1, 1)" : "none",
          }}
        >
          {ORDER.map((n, i) => (
            <span
              key={n}
              className="roul-num"
              style={{ transform: `rotate(${(i + 0.5) * THETA}deg) translateY(var(--roul-num-r, -104px))` }}
            >
              {n}
            </span>
          ))}
        </div>
        <div
          className="roul-ball-orbit"
          style={{
            transform: `rotate(${ballRot}deg)`,
            transition: spinning ? "transform 4s cubic-bezier(0.15, 0.65, 0.1, 1)" : "none",
          }}
        >
          <span className={`roul-ball ${landed ? "settled" : ""}`} />
        </div>
        <div className="roul-hub" style={{ background: landed ? colorHex(landed.number) : "#2c2f40" }}>
          {landed ? landed.number : "—"}
        </div>
      </div>

      <p className="cf-msg">{msg}</p>
      <BuffBanner buff={buff} />
      {receipt && <p className="muted receipt">🧾 Transaction ID {receipt}</p>}

      <div className="cf-controls">
        <input type="number" value={bet} onChange={(e) => setBet(e.target.value)} style={{ width: 140, textAlign: "center" }} disabled={busy} />
      </div>
      <div className="roul-bets">
        {OUTSIDE.map((b) => (
          <Fragment key={b.type}>
            <button
              className={b.type === "red" ? "roul-bet-red" : b.type === "black" ? "roul-bet-black" : ""}
              disabled={busy}
              onClick={() => place(b.type)}
            >
              {b.label}
            </button>
            {/* Green sits right after Black — a straight bet on the 0 pocket (36×). */}
            {b.type === "black" && (
              <button className="roul-bet-green" disabled={busy} onClick={() => spin("straight", 0)} title="Bet the green 0 (36×)">
                Green
              </button>
            )}
          </Fragment>
        ))}
      </div>
      <div className="cf-actions">
        <input type="number" placeholder="# 0-36" value={straight} onChange={(e) => setStraight(e.target.value)} style={{ width: 90 }} disabled={busy} />
        <button disabled={busy || straight === ""} onClick={() => spin("straight", parseInt(straight, 10))}>Straight (35:1)</button>
      </div>
    </div>
  );
}
