import { useEffect, useMemo, useRef, useState } from "react";
import type { Session } from "../../discord";
import { getBalance } from "../../api";
import { celebrate } from "../../effects";
import { ChipStack } from "../../components/ChipStack";
import { useWalletSync } from "../../walletSync";
import { useReconnect } from "../../components/useReconnect";
import { ReconnectOverlay } from "../../components/ReconnectOverlay";
import "./derby.css";

function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    !!window.matchMedia &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

interface DerbyHorse {
  id: number;
  name: string;
  emoji: string;
  odds: number;
}
interface Bettor {
  pid: string;
  name: string;
  horse: number;
  amount: number;
}
interface ResultRow {
  name: string;
  horse: number;
  amount: number;
  payout: number;
  net: number;
}
interface Settle {
  net: number;
  payout: number;
  outcome: string;
  audit_id?: string;
}
interface LastRace {
  winner_id: number;
  winner_name: string;
  finish_order: number[];
  results: ResultRow[];
  refunded: boolean;
  settles: Record<string, Settle>;
}
interface DerbyState {
  phase: "betting" | "results";
  horses: DerbyHorse[];
  pools: Record<string, number>;
  total_pool: number;
  bettors: Bettor[];
  can_race: boolean;
  race_no: number;
  last_race: LastRace | null;
  watchers: number;
  you: string;
  your_bet: { uid: number; name: string; horse: number; amount: number } | null;
  your_settle: Settle | null;
}

interface Lane {
  pct: number;
  dur: number;
}

const RACE_MS = 3000;

export function Derby({ session, onBack }: { session: Session; onBack: () => void }) {
  const [balance, setBalance] = useState<number | null>(null);
  const [joined, setJoined] = useState(false);
  const [state, setState] = useState<DerbyState | null>(null);
  const [error, setError] = useState("");
  const [pick, setPick] = useState<number | null>(null);
  const [amount, setAmount] = useState("100");
  const [lanes, setLanes] = useState<Record<number, Lane>>({});
  const [animating, setAnimating] = useState(false);
  const [photoFinish, setPhotoFinish] = useState(false);
  const syncWallet = useWalletSync();
  const wsRef = useRef<WebSocket | null>(null);
  const lastRaceShownRef = useRef<number>(-1);
  const timersRef = useRef<number[]>([]);
  const reduced = useMemo(prefersReducedMotion, []);

  function send(obj: unknown) {
    wsRef.current?.send(JSON.stringify(obj));
  }

  function refreshBalance() {
    getBalance(session.userId)
      .then((b) => setBalance(b.currency))
      .catch(() => {});
  }

  function clearTimers() {
    timersRef.current.forEach((t) => clearTimeout(t));
    timersRef.current = [];
  }

  const rc = useReconnect(() => connect(), () => setJoined(false));

  // Connect on mount; mirror Xtreme join conventions (no stake at join).
  function connect() {
    if (wsRef.current) return; // one socket per instance
    refreshBalance();
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/derby`);
    wsRef.current = ws;
    ws.onopen = () => {
      const join: Record<string, unknown> = { type: "join", name: session.username };
      if (session.mock) join.user_id = session.userId;
      else join.token = session.accessToken;
      ws.send(JSON.stringify(join));
      setJoined(true);
    };
    ws.onmessage = (ev) => {
      const data = JSON.parse(ev.data);
      rc.onMessage(data);
      if (data.type === "error") {
        setError(data.error);
        return;
      }
      setError("");
      const st = data as DerbyState;

      // Wallet pill: your placed bet is at risk until the race settles.
      const settle = st.your_settle ?? null;
      const wagered = settle || st.phase === "results" ? 0 : st.your_bet?.amount ?? 0;
      syncWallet(
        wagered ? -wagered : null,
        settle?.audit_id ?? (st.phase === "results" ? "over" : null),
      );

      setState(st);
    };
    ws.onclose = () => {
      wsRef.current = null;
      if (!rc.onClose()) setJoined(false);
    };
    ws.onerror = () => setError("Connection error");
  }

  useEffect(() => {
    connect();
    return () => {
      rc.markLeaving();
      clearTimers();
      try {
        wsRef.current?.send(JSON.stringify({ type: "leave" }));
        wsRef.current?.close();
      } catch {
        /* ignore */
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const horses = state?.horses ?? [];

  // Drive the lane-race animation when a new race result arrives.
  useEffect(() => {
    const lr = state?.last_race;
    if (!lr || state?.phase !== "results") return;
    if (lr === null) return;
    const raceNo = state.race_no;
    if (raceNo === lastRaceShownRef.current) return;
    lastRaceShownRef.current = raceNo;

    refreshBalance();
    const myNet = state.your_settle ? state.your_settle.net : null;

    if (reduced) {
      // Skip animation entirely; snap winner to the line.
      const snap: Record<number, Lane> = {};
      horses.forEach((h) => {
        snap[h.id] = { pct: h.id === lr.winner_id ? 92 : 70, dur: 0 };
      });
      setLanes(snap);
      setAnimating(false);
      if (myNet !== null) celebrate(myNet > 0 ? true : myNet < 0 ? false : null);
      return;
    }

    clearTimers();
    setAnimating(true);
    setPhotoFinish(false);

    // Snap everyone to the start line.
    const start: Record<number, Lane> = {};
    horses.forEach((h) => (start[h.id] = { pct: 0, dur: 0 }));
    setLanes(start);

    // finish_order[0] is the winner; stagger arrival so they finish in order.
    const order = lr.finish_order;
    const n = Math.max(order.length, 1);
    const t1 = window.setTimeout(() => {
      const next: Record<number, Lane> = {};
      horses.forEach((h) => {
        const rank = order.indexOf(h.id);
        const place = rank < 0 ? n : rank;
        // Winner is fastest; trailing horses arrive slightly later & shorter.
        const dur = (RACE_MS / 1000) * (0.7 + (place / n) * 0.3);
        const pct = place === 0 ? 92 : 92 - place * (18 / n);
        next[h.id] = { pct, dur };
      });
      setLanes(next);
    }, 40);
    timersRef.current.push(t1);

    // Photo-finish flash right as the winner crosses.
    const t2 = window.setTimeout(() => setPhotoFinish(true), RACE_MS * 0.7);
    const t3 = window.setTimeout(() => setPhotoFinish(false), RACE_MS * 0.7 + 450);
    timersRef.current.push(t2, t3);

    // Settle UI + celebrate once the race finishes.
    const t4 = window.setTimeout(() => {
      setAnimating(false);
      if (myNet !== null) celebrate(myNet > 0 ? true : myNet < 0 ? false : null);
    }, RACE_MS + 200);
    timersRef.current.push(t4);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state?.race_no, state?.phase]);

  function placeBet() {
    if (pick === null) {
      setError("Pick a horse first.");
      return;
    }
    const amt = parseInt(amount, 10);
    if (!Number.isFinite(amt) || amt <= 0) {
      setError("Enter a positive amount.");
      return;
    }
    if (balance !== null && amt > balance) {
      setError(`Insufficient balance — you only have ${balance.toLocaleString()}.`);
      return;
    }
    setError("");
    send({ type: "bet", horse: pick, amount: amt });
  }

  if (!joined || !state) {
    return (
      <div className="center derby">
        <h1>🏇 Live Derby</h1>
        <p className="muted">Connecting to the paddock…</p>
        <div className="cf-actions">
          <button onClick={onBack}>← Back</button>
        </div>
        {error && <p className="muted">⚠️ {error}</p>}
      </div>
    );
  }

  const bettorsByHorse = (id: number) => state.bettors.filter((b) => b.horse === id);
  const yourBet = state.your_bet;
  const showRace = state.phase === "results" && state.last_race;
  const settle = state.your_settle;

  return (
    <div className="derby">
      {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
      <header className="topbar">
        <button onClick={onBack}>← Leave</button>
        <h1>🏇 Live Derby</h1>
      </header>

      <div className="derby-banner">
        <span className="derby-race-no">Race #{state.race_no}</span>
        <span className="derby-pool">
          <ChipStack amount={state.total_pool} /> Pool {state.total_pool.toLocaleString()}
        </span>
        <span className="derby-watchers" title="Watchers connected">
          👀 {state.watchers}
        </span>
      </div>

      {state.phase === "betting" && (
        <>
          <div className="derby-horses">
            {state.horses.map((h) => {
              const pool = state.pools[String(h.id)] ?? 0;
              const picked = pick === h.id;
              const mine = yourBet?.horse === h.id;
              const backers = bettorsByHorse(h.id);
              return (
                <button
                  key={h.id}
                  type="button"
                  className={`derby-horse ${picked ? "picked" : ""} ${mine ? "mine" : ""}`}
                  disabled={!!yourBet}
                  onClick={() => !yourBet && setPick(h.id)}
                >
                  <div className="derby-horse-head">
                    <span className="derby-horse-emoji">{h.emoji}</span>
                    <span className="derby-horse-name">{h.name}</span>
                    <span className="derby-horse-odds">{h.odds}×</span>
                  </div>
                  <div className="derby-horse-pool">
                    <ChipStack amount={pool} />
                    <span>{pool.toLocaleString()}</span>
                  </div>
                  <div className="derby-backers">
                    {backers.length === 0 ? (
                      <span className="muted">No bets yet</span>
                    ) : (
                      backers.map((b) => (
                        <span key={b.pid} className="derby-backer">
                          {b.name} <small>{b.amount.toLocaleString()}</small>
                        </span>
                      ))
                    )}
                  </div>
                </button>
              );
            })}
          </div>

          {yourBet ? (
            <p className="derby-yourbet">
              ✅ Your bet:{" "}
              {state.horses.find((h) => h.id === yourBet.horse)?.emoji}{" "}
              {state.horses.find((h) => h.id === yourBet.horse)?.name} ·{" "}
              {yourBet.amount.toLocaleString()}
            </p>
          ) : (
            <div className="derby-betform">
              <span className="muted">
                {pick === null
                  ? "Pick a horse above"
                  : `Betting on ${state.horses.find((h) => h.id === pick)?.name}`}
              </span>
              <input
                type="number"
                value={amount}
                onChange={(e) => setAmount(e.target.value)}
                style={{ width: 140, textAlign: "center" }}
              />
              <button disabled={pick === null} onClick={placeBet}>
                Place bet
              </button>
            </div>
          )}

          <div className="cf-actions">
            <button
              className="derby-start"
              disabled={!state.can_race}
              onClick={() => send({ type: "race" })}
            >
              🏁 START RACE
            </button>
          </div>
          {!state.can_race && <p className="muted">Need 2+ bettors to start.</p>}
        </>
      )}

      {showRace && state.last_race && (
        <>
          <div className={`derby-track ${photoFinish ? "photo-finish" : ""}`}>
            {state.horses.map((h) => {
              const lane = lanes[h.id];
              const winner = h.id === state.last_race!.winner_id;
              return (
                <div key={h.id} className={`derby-lane ${winner ? "winner" : ""}`}>
                  <span className="derby-lane-name">
                    {h.emoji} {h.name}
                  </span>
                  <span
                    className="derby-runner"
                    style={{
                      left: `${lane?.pct ?? 0}%`,
                      transition: `left ${lane?.dur ?? 0}s ease-out`,
                    }}
                  >
                    {h.emoji}
                  </span>
                  <span className="derby-finish">🏁</span>
                </div>
              );
            })}
          </div>

          {!animating && (
            <div className="derby-results">
              <div className="derby-winner-banner">
                🏆 {state.last_race.winner_name} wins Race #{state.race_no - 1}!
              </div>

              {state.last_race.refunded && (
                <p className="derby-refund">
                  💸 Nobody picked the winner — all bets refunded.
                </p>
              )}

              <table className="derby-payouts">
                <thead>
                  <tr>
                    <th>Bettor</th>
                    <th>Horse</th>
                    <th>Bet</th>
                    <th>Payout</th>
                    <th>Net</th>
                  </tr>
                </thead>
                <tbody>
                  {state.last_race.results.map((r, i) => {
                    const h = state.horses.find((x) => x.id === r.horse);
                    return (
                      <tr key={i} className={r.net > 0 ? "win" : r.net < 0 ? "loss" : ""}>
                        <td>{r.name}</td>
                        <td>
                          {h?.emoji} {h?.name ?? r.horse}
                        </td>
                        <td>{r.amount.toLocaleString()}</td>
                        <td>{r.payout.toLocaleString()}</td>
                        <td>
                          {r.net > 0 ? "+" : ""}
                          {r.net.toLocaleString()}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>

              {settle && (
                <p className="derby-settle">
                  Your result: {settle.net > 0 ? "+" : ""}
                  {settle.net.toLocaleString()}
                  {settle.audit_id && (
                    <span className="muted"> · 🧾 {settle.audit_id}</span>
                  )}
                </p>
              )}

              <div className="cf-actions">
                <button className="derby-start" onClick={() => send({ type: "again" })}>
                  🔁 New race
                </button>
              </div>
            </div>
          )}
        </>
      )}

      {error && <p className="muted">⚠️ {error}</p>}
    </div>
  );
}
