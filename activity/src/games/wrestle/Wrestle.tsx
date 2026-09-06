import { useEffect, useRef, useState } from "react";
import type { Session } from "../../discord";
import { celebrate } from "../../effects";
import { playSound } from "../../sounds";
import { Avatar } from "../../components/Avatar";
import { useWalletSync } from "../../walletSync";
import { useReconnect } from "../../components/useReconnect";
import { ReconnectOverlay } from "../../components/ReconnectOverlay";
import { InviteButton } from "../../components/InviteButton";
import "./wrestle.css";

type Move = "strike" | "block" | "grapple";

interface Fighter { pid: string; name: string; uid: number | null; hp: number; max_hp: number; chosen: boolean; }
interface LastRound { round_no: number; moves: Record<string, Move>; damage: Record<string, number>; hp: Record<string, number>; note: string; }
interface QueueRow { name: string; wins: number; }
interface Standing { pid: string; name: string; uid: number | null; wins: number; }

interface WState {
  you: string;
  state: "idle" | "fighting" | "post";
  phase: "idle" | "choosing" | "over";
  round_no: number;
  fighters: Fighter[];
  your_move: Move | null;
  you_are_fighter: boolean;
  last: LastRound | null;
  winner: string | null;
  loser: string | null;
  ko: boolean;
  your_role: "fighter" | "queued" | "spectator";
  queue: QueueRow[];
  queue_pos?: number;
  standings: Standing[];
  round_deadline?: number | null;
  next_at?: number | null;
  server_now?: number;
  avatars?: Record<string, string>;
  spectator?: boolean;
  buy_in: number;
  pot: number;
  settle?: { net: number; outcome: string; audit_id?: string } | null;
}

const MOVES: { id: Move; emoji: string; label: string }[] = [
  { id: "strike", emoji: "👊", label: "Strike" },
  { id: "block", emoji: "🛡️", label: "Block" },
  { id: "grapple", emoji: "🤼", label: "Grapple" },
];
const MOVE_EMOJI: Record<Move, string> = { strike: "👊", block: "🛡️", grapple: "🤼" };

export function Wrestle({ session, onBack }: { session: Session; onBack: () => void }) {
  const [buyin, setBuyin] = useState("100");
  const [joined, setJoined] = useState(false);
  const [asSpectator, setAsSpectator] = useState(false);
  const [st, setSt] = useState<WState | null>(null);
  const [error, setError] = useState("");
  const [nowTick, setNowTick] = useState(0);
  const syncWallet = useWalletSync();
  const wsRef = useRef<WebSocket | null>(null);
  const skewRef = useRef(0);            // serverNow - clientNow (clock-drift fix)
  const lastBoutRef = useRef<string>("");
  const spectateRef = useRef(false);    // preserve spectate flag across reconnect

  const rc = useReconnect(() => connect(spectateRef.current), () => setJoined(false));

  function send(o: unknown) {
    if (st?.spectator) return;
    wsRef.current?.send(JSON.stringify(o));
  }

  function connect(spectate = false) {
    if (wsRef.current) return; // one socket per instance — block double-join
    const a = parseInt(buyin, 10);
    if (!spectate && (!Number.isFinite(a) || a <= 0)) {
      setError("Enter a positive buy-in.");
      return;
    }
    setAsSpectator(spectate);
    spectateRef.current = spectate;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/wrestle`);
    wsRef.current = ws;
    ws.onopen = () => {
      const join: Record<string, unknown> = { type: "join", name: session.username };
      if (spectate) join.spectate = true;
      else join.buyin = a;
      if (session.mock) join.user_id = session.userId;
      else join.token = session.accessToken;
      ws.send(JSON.stringify(join));
      setJoined(true);
    };
    ws.onmessage = (ev) => {
      const data = JSON.parse(ev.data);
      rc.onMessage(data);
      if (data.type === "error") { setError(data.error); return; }
      if (typeof data.server_now === "number") skewRef.current = data.server_now - Date.now() / 1000;
      setError("");
      const next = data as WState;
      // Wallet pill: your buy-in is at risk while a bout is live; the per-bout
      // settle (unique audit id) refreshes the balance the moment it resolves.
      const settle = next.settle ?? null;
      syncWallet(
        next.you_are_fighter && next.state === "fighting" && !settle ? -(next.buy_in ?? 0) : null,
        settle?.audit_id ?? null,
      );
      setSt(next);
      // KO sting + celebration once per finished bout.
      if (next.phase === "over" && next.winner) {
        const key = `${next.winner}-${next.loser}-${next.last?.round_no ?? 0}`;
        if (key !== lastBoutRef.current) {
          lastBoutRef.current = key;
          const iWon = next.you === next.winner;
          const iFought = next.you === next.winner || next.you === next.loser;
          playSound(iWon ? "bigwin" : "flip");
          if (iFought) celebrate(iWon);
        }
      }
    };
    ws.onclose = () => { wsRef.current = null; if (!rc.onClose()) setJoined(false); };
    ws.onerror = () => setError("Connection error");
  }

  useEffect(() => {
    return () => {
      rc.markLeaving();
      try { wsRef.current?.send(JSON.stringify({ type: "leave" })); wsRef.current?.close(); } catch { /* ignore */ }
    };
  }, []);

  // 1s tick so countdowns refresh.
  useEffect(() => {
    const id = setInterval(() => setNowTick((n) => n + 1), 1000);
    return () => clearInterval(id);
  }, []);

  // ── pre-join ──────────────────────────────────────────────────────────────
  if (!joined || !st) {
    return (
      <div className="center wr-lobby">
        <h1 className="wr-title">🤼 WRESTLING RING</h1>
        <p className="muted wr-howto">
          Step into the ring for a 1-v-1 brawl. Each round you and your opponent secretly pick a move —
          they're revealed together:
        </p>
        <ul className="wr-rules">
          <li>👊 <b>Strike</b> beats 🤼 Grapple</li>
          <li>🤼 <b>Grapple</b> beats 🛡️ Block</li>
          <li>🛡️ <b>Block</b> beats 👊 Strike (and counters!)</li>
        </ul>
        <p className="muted">First to drop the other's HP to zero wins. Every bout, both fighters ante the table's shared buy-in and the <b>winner takes the pot</b>. Winner and loser head to the back of the line for the next bout.</p>
        <p className="muted">Joining as <b>{session.username}</b>.</p>
        <div className="wr-actions">
          <label className="muted">Buy-in <input type="number" value={buyin} onChange={(e) => setBuyin(e.target.value)} style={{ width: 100 }} /></label>
        </div>
        <p className="muted wr-buyin-note">The first fighter sets the buy-in; later fighters match it.</p>
        <div className="wr-actions">
          <button className="wr-primary" onClick={() => connect(false)}>Enter the ring</button>
          <button onClick={() => connect(true)}>👁 Spectate</button>
          <button onClick={onBack}>← Back</button>
        </div>
        {error && <p className="muted">⚠️ {error}</p>}
      </div>
    );
  }

  void nowTick; // re-render driver for the timer
  const skew = skewRef.current;
  const remain = st.round_deadline ? Math.max(0, Math.ceil(st.round_deadline - (Date.now() / 1000 + skew))) : 0;
  const nextIn = st.next_at ? Math.max(0, Math.ceil(st.next_at - (Date.now() / 1000 + skew))) : 0;
  const [f0, f1] = st.fighters;
  const youChose = st.your_move != null;
  const canFight = st.your_role === "fighter" && st.phase === "choosing" && !youChose && !st.spectator;
  const last = st.last;
  const av = st.avatars ?? {};

  function FighterCard({ f }: { f: Fighter }) {
    const pct = Math.max(0, Math.min(100, (f.hp / f.max_hp) * 100));
    const lastMove = last && last.moves[f.pid];
    const dmg = last && last.damage[f.pid];
    return (
      <div className={`wr-fighter ${st!.winner === f.pid ? "winner" : ""} ${st!.loser === f.pid && st!.phase === "over" ? "loser" : ""}`}>
        <Avatar url={f.uid != null ? av[String(f.uid)] : undefined} name={f.name} size={48} />
        <div className="wr-fighter-name">{f.name}</div>
        <div className="wr-hpbar"><div className={`wr-hpfill ${pct <= 30 ? "low" : ""}`} style={{ width: `${pct}%` }} /><span className="wr-hpnum">{f.hp}</span></div>
        <div className="wr-fighter-move">
          {st!.phase === "choosing"
            ? (f.chosen ? "🔒 ready" : "…")
            : lastMove ? <span className="wr-revealed">{MOVE_EMOJI[lastMove]} {lastMove}{dmg ? ` · −${dmg}` : ""}</span> : ""}
        </div>
      </div>
    );
  }

  return (
    <div className="wr">
      {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
      <header className="wr-topbar">
        <button onClick={onBack}>← Leave</button>
        <h1 className="wr-title wr-title-sm">🤼 Wrestling Ring</h1>
        <span className="wr-round">
          {st.state === "fighting" ? `💰 Pot ${st.pot.toLocaleString()}` : `Buy-in ${st.buy_in.toLocaleString()}`}
          {" · "}
          {st.state === "fighting" ? `Round ${st.round_no}` : st.state === "post" ? "KO!" : "Ringside"}
        </span>
      </header>

      <div className="wr-stage">
        {st.fighters.length === 2 ? (
          <>
            <div className="wr-ring">
              <FighterCard f={f0} />
              <div className="wr-vs">
                {st.phase === "choosing" ? (
                  <div className={`wr-timer ${remain <= 5 ? "danger" : ""}`}>{remain}s</div>
                ) : (
                  <div className="wr-ko">{st.ko ? "K.O." : "DEC"}</div>
                )}
                <div className="wr-vs-label">VS</div>
              </div>
              <FighterCard f={f1} />
            </div>

            {last && <p className="wr-note">{last.note}</p>}

            {st.phase === "over" && st.winner && (
              <p className="wr-winner-line">
                🏆 <b>{st.fighters.find((f) => f.pid === st.winner)?.name}</b> wins{st.ko ? " by KO" : " by decision"} — takes {st.pot.toLocaleString()}!
                {st.settle && (
                  <span className={st.settle.net >= 0 ? "wr-net-win" : "wr-net-loss"}>
                    {" "}You {st.settle.net >= 0 ? "won" : "lost"} {Math.abs(st.settle.net).toLocaleString()} Bucks.
                  </span>
                )}
                {nextIn > 0 && <span className="muted"> Next bout in {nextIn}s…</span>}
              </p>
            )}

            {st.your_role === "fighter" && st.phase === "choosing" && (
              <div className="wr-moves">
                {MOVES.map((m) => (
                  <button
                    key={m.id}
                    className={`wr-move ${st.your_move === m.id ? "picked" : ""}`}
                    disabled={!canFight}
                    onClick={() => { playSound("click"); send({ type: "move", move: m.id }); }}
                  >
                    <span className="wr-move-emoji">{m.emoji}</span>
                    {m.label}
                  </button>
                ))}
                {youChose && <p className="muted wr-locked">🔒 Locked in {MOVE_EMOJI[st.your_move!]} — waiting for your opponent…</p>}
              </div>
            )}

            {st.your_role === "queued" && (
              <p className="muted wr-waiting">
                🪑 You're up next — #{st.queue_pos} in the queue (buy-in {st.buy_in.toLocaleString()}). Watch the current bout!
                <button className="wr-link" onClick={() => send({ type: "dequeue" })}>Sit out</button>
              </p>
            )}
            {st.your_role === "spectator" && (
              <p className="muted wr-waiting">
                👁 Spectating the ring.
                {!asSpectator && <button className="wr-link" onClick={() => send({ type: "enqueue" })}>Re-enter ring</button>}
              </p>
            )}
          </>
        ) : (
          <div className="wr-empty">
            <p className="muted">🔔 The ring is empty. Waiting for at least two fighters…</p>
            <InviteButton session={session} />
            {st.your_role === "queued" && (
              <p className="muted">You're in the queue (#{st.queue_pos}, buy-in {st.buy_in.toLocaleString()}).
                <button className="wr-link" onClick={() => send({ type: "dequeue" })}>Sit out</button>
              </p>
            )}
            {st.your_role === "spectator" && !asSpectator && (
              <button className="wr-link" onClick={() => send({ type: "enqueue" })}>Re-enter ring</button>
            )}
          </div>
        )}
      </div>

      <div className="wr-side">
        {st.queue.length > 0 && (
          <div className="wr-panel">
            <div className="wr-panel-title">Up next ({st.queue.length})</div>
            <ol className="wr-queue">
              {st.queue.map((q, i) => <li key={i}>{q.name} <span className="muted">· {q.wins}W</span></li>)}
            </ol>
          </div>
        )}
        {st.standings.length > 0 && (
          <div className="wr-panel">
            <div className="wr-panel-title">🏅 Wins</div>
            <ul className="wr-standings">
              {st.standings.map((s) => (
                <li key={s.pid}>
                  <Avatar url={s.uid != null ? av[String(s.uid)] : undefined} name={s.name} size={18} />
                  <span className="wr-st-name">{s.name}</span>
                  <span className="wr-st-wins">{s.wins}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>

      {error && <p className="muted">⚠️ {error}</p>}
    </div>
  );
}
