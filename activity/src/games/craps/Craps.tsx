import { useEffect, useRef, useState } from "react";
import type { Session } from "../../discord";
import { getBalance, crapsRoll, challengeBonusText } from "../../api";
import { celebrate } from "../../effects";
import { playSound, playSoundThrottled } from "../../sounds";
import { BuffBanner, type BuffInfo } from "../../components/BuffBanner";
import "./craps.css";

// Bet catalogue mirrors utils/craps_game.BET_DEFS (server is authoritative on
// payouts). Laid out across the felt like a real craps table.
const BETS: { key: string; label: string; pays: string; desc: string; cls: string }[] = [
  { key: "under", label: "Under 7", pays: "2×", desc: "Total 2–6", cls: "line" },
  { key: "seven", label: "Lucky 7", pays: "5×", desc: "Total = 7", cls: "line seven" },
  { key: "over", label: "Over 7", pays: "2×", desc: "Total 8–12", cls: "line" },
  { key: "field", label: "Field", pays: "2× · 3×", desc: "2 3 4 9 10 11 12 — 2 & 12 pay 3×", cls: "field" },
  { key: "anycraps", label: "Any Craps", pays: "8×", desc: "2, 3 or 12", cls: "prop" },
  { key: "yo", label: "Yo · 11", pays: "16×", desc: "Total = 11", cls: "prop" },
  { key: "snake", label: "Snake Eyes", pays: "30×", desc: "Double 1s", cls: "prop" },
  { key: "boxcars", label: "Boxcars", pays: "30×", desc: "Double 6s", cls: "prop" },
];

const CHIPS = [100, 1000, 10000, 100000];
const CHIP_COLOR: Record<number, string> = {
  100: "#3d6db8", 1000: "#2f9e54", 10000: "#b84a3d", 100000: "#8a5fd0",
};
const chipLabel = (n: number) => (n >= 1000 ? `${n / 1000}k` : `${n}`);

// Which of the 9 grid cells are inked for each die face (0..8, row-major).
const PIPS: Record<number, number[]> = {
  1: [4], 2: [0, 8], 3: [0, 4, 8], 4: [0, 2, 6, 8],
  5: [0, 2, 4, 6, 8], 6: [0, 2, 3, 5, 6, 8],
};

function Die({ value, rolling }: { value: number; rolling: boolean }) {
  return (
    <div className={`craps-die${rolling ? " rolling" : ""}`} aria-label={`die showing ${value}`}>
      {Array.from({ length: 9 }, (_, i) => (
        <span key={i} className={`pip${PIPS[value]?.includes(i) ? " on" : ""}`} />
      ))}
    </div>
  );
}

interface RollResult {
  type: string; label: string; amount: number;
  multiplier: number; payout: number; won: boolean;
}

export function Craps({ session, onBack }: { session: Session; onBack: () => void }) {
  const [balance, setBalance] = useState<number | null>(null);
  const [chip, setChip] = useState(CHIPS[0]);
  const [bets, setBets] = useState<Record<string, number>>({});
  const [dice, setDice] = useState<[number, number]>([1, 1]);
  const [rolling, setRolling] = useState(false);
  const [msg, setMsg] = useState("Place your chips and roll the bones!");
  const [results, setResults] = useState<RollResult[] | null>(null);
  const [winSet, setWinSet] = useState<Set<string>>(new Set());
  const [receipt, setReceipt] = useState("");
  const [buff, setBuff] = useState<BuffInfo | null>(null);
  const cycleRef = useRef<number | null>(null);

  function refresh() {
    getBalance(session.userId).then((b) => setBalance(b.currency)).catch(() => {});
  }
  useEffect(() => {
    refresh();
    return () => { if (cycleRef.current) window.clearInterval(cycleRef.current); };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const total = Object.values(bets).reduce((a, b) => a + b, 0);

  function place(key: string) {
    if (rolling) return;
    if (balance !== null && total + chip > balance) {
      setMsg("❌ Not enough Bucks for that chip.");
      return;
    }
    setResults(null);
    setWinSet(new Set());
    setBets((b) => ({ ...b, [key]: (b[key] ?? 0) + chip }));
    playSound("chip");
  }

  function clearSpot(key: string, e: React.MouseEvent) {
    e.stopPropagation();
    if (rolling) return;
    setBets((b) => {
      const n = { ...b };
      delete n[key];
      return n;
    });
    playSoundThrottled("tick", 60);
  }

  function clearAll() {
    if (rolling) return;
    setBets({});
    setResults(null);
    setWinSet(new Set());
  }

  async function roll() {
    if (rolling || total === 0) {
      if (total === 0) setMsg("Place at least one bet first.");
      return;
    }
    setRolling(true);
    setReceipt("");
    setBuff(null);
    setResults(null);
    setWinSet(new Set());
    setMsg("Rolling…");
    playSound("chip");
    // Tumble the dice locally until the server result lands.
    cycleRef.current = window.setInterval(() => {
      setDice([1 + Math.floor(Math.random() * 6), 1 + Math.floor(Math.random() * 6)] as [number, number]);
      playSoundThrottled("tick", 90);
    }, 80);

    try {
      const res = (await crapsRoll(bets)) as unknown as {
        success: boolean; reason?: string; dice: [number, number]; total: number;
        results: RollResult[]; wagered: number; payout: number; net: number;
        new_balance: number; audit_id?: string; buff?: BuffInfo | null;
      };
      if (cycleRef.current) { window.clearInterval(cycleRef.current); cycleRef.current = null; }
      if (!res.success) {
        setRolling(false);
        setMsg(`❌ ${res.reason ?? "failed"}`);
        return;
      }
      // Brief settle so the tumbling reads as a real throw.
      await new Promise((r) => setTimeout(r, 350));
      setDice(res.dice);
      playSound("flip");
      await new Promise((r) => setTimeout(r, 250));
      setRolling(false);
      setBalance(res.new_balance);
      setResults(res.results);
      setWinSet(new Set(res.results.filter((r) => r.won).map((r) => r.type)));
      const sign = res.net > 0 ? "+" : "";
      const hit = res.results.filter((r) => r.won).length;
      setMsg(`🎲 ${res.dice[0]} + ${res.dice[1]} = ${res.total} · ${hit ? `${hit} hit${hit > 1 ? "s" : ""}` : "no hits"} · net ${sign}${res.net.toLocaleString()}${challengeBonusText(res)}`);
      const big = res.results.some((r) => r.won && r.multiplier >= 8);
      if (big) playSound("bigwin");
      else celebrate(res.net > 0 ? true : res.net < 0 ? false : null);
      setBuff(res.buff ?? null);
      if (res.audit_id) setReceipt(res.audit_id);
    } catch (e) {
      if (cycleRef.current) { window.clearInterval(cycleRef.current); cycleRef.current = null; }
      setRolling(false);
      setMsg(String(e));
    }
  }

  return (
    <div className="craps">
      <header className="topbar">
        <button onClick={onBack}>← Back</button>
        <h1>🎲 Craps</h1>
      </header>

      <div className="craps-dice">
        <Die value={dice[0]} rolling={rolling} />
        <Die value={dice[1]} rolling={rolling} />
      </div>

      <p className="cf-msg">{msg}</p>

      <div className="craps-felt">
        {BETS.map((b) => {
          const amt = bets[b.key] ?? 0;
          const won = winSet.has(b.key);
          const settled = results !== null;
          return (
            <button
              key={b.key}
              className={`craps-spot ${b.cls}${amt ? " has-bet" : ""}${won ? " win" : settled && amt ? " lose" : ""}`}
              onClick={() => place(b.key)}
              disabled={rolling}
            >
              <span className="craps-spot-label">{b.label}</span>
              <span className="craps-spot-pays">{b.pays}</span>
              <span className="craps-spot-desc">{b.desc}</span>
              {amt > 0 && (
                <span className="craps-spot-chip" onClick={(e) => clearSpot(b.key, e)} title="Clear this bet">
                  {amt.toLocaleString()}
                </span>
              )}
            </button>
          );
        })}
      </div>

      <BuffBanner buff={buff} />
      {receipt && <p className="muted receipt">🧾 Transaction ID {receipt}</p>}

      <div className="craps-controls">
        <div className="craps-chips">
          {CHIPS.map((c) => (
            <button
              key={c}
              className={`craps-chip${chip === c ? " active" : ""}`}
              style={{ background: CHIP_COLOR[c] }}
              onClick={() => setChip(c)}
              disabled={rolling}
            >
              {chipLabel(c)}
            </button>
          ))}
        </div>
        <div className="craps-actions">
          <span className="craps-total">Wager: <b>{total.toLocaleString()}</b></span>
          <button className="craps-clear" onClick={clearAll} disabled={rolling || total === 0}>Clear</button>
          <button className="craps-roll" onClick={roll} disabled={rolling || total === 0}>
            {rolling ? "Rolling…" : "Roll 🎲"}
          </button>
        </div>
      </div>
    </div>
  );
}
