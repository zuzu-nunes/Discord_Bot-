import { useEffect, useRef, useState } from "react";
import type { Session } from "../../discord";
import { celebrate } from "../../effects";
import { ChipStack } from "../../components/ChipStack";
import { useWalletSync } from "../../walletSync";
import { useReconnect } from "../../components/useReconnect";
import { ReconnectOverlay } from "../../components/ReconnectOverlay";
import { InviteButton } from "../../components/InviteButton";
import "../../components/cardtable.css";
import "./pokertourney.css";

// ── Card rendering (adapted from PokerRoom: card strings like "Ah", "Td") ──
const SUIT: Record<string, string> = { h: "♥", d: "♦", c: "♣", s: "♠" };
const RED = new Set(["h", "d"]);

function Card({ code }: { code: string }) {
  if (!code || code.length < 2) return <span className="pcard back">🂠</span>;
  const rank = code.slice(0, code.length - 1).replace("T", "10");
  const suit = code[code.length - 1];
  return (
    <span className={`pcard ${RED.has(suit) ? "red" : ""}`}>
      {rank}
      {SUIT[suit] ?? suit}
    </span>
  );
}

// ── Payload shapes ──────────────────────────────────────────────────────
interface PlayerView {
  pid: string;
  name: string;
  stack: number;
  bet: number;
  folded: boolean;
  all_in: boolean;
  in_hand: boolean;
}

interface YourActions {
  to_call: number;
  can_check: boolean;
  min_raise_to: number;
  max_raise_to: number;
  stack: number;
}

interface Tournament {
  level: number;
  blinds: [number, number];
  hands_played: number;
  eliminated: string[];
  champion: string | null;
}

interface Settle {
  net: number;
  share?: number;
  outcome: string;
  audit_id?: string;
}

interface LobbyPlayer {
  pid: string;
  name: string;
}

interface State {
  // lobby-only
  phase: string;
  you: string;
  // lobby
  players: PlayerView[] | LobbyPlayer[];
  can_start?: boolean;
  // in-game (poker_table state_for)
  pot: number;
  board?: string[];
  current_bet?: number;
  to_act?: string | null;
  dealer?: string | null;
  hand_no?: number;
  result?: {
    type: string;
    winners: { pid: string; name: string; amount: number }[];
    board: string[];
    shown: Record<string, string[]>;
  } | null;
  your_hole?: string[];
  your_actions?: YourActions | null;
  // tournament wrapper (only present once a table exists)
  tournament?: Tournament;
  entry: number;
  settle?: Settle | null;
}

const HANDS_PER_LEVEL = 4;

export function PokerTourney({ session, onBack }: { session: Session; onBack: () => void }) {
  const [entry, setEntry] = useState("1000");
  const [joined, setJoined] = useState(false);
  const [state, setState] = useState<State | null>(null);
  const [error, setError] = useState("");
  const [raiseTo, setRaiseTo] = useState("");
  const [toast, setToast] = useState<string | null>(null);
  const syncWallet = useWalletSync();
  const wsRef = useRef<WebSocket | null>(null);
  const prevElimRef = useRef<string[]>([]);
  const settledRef = useRef(false);
  const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const rc = useReconnect(() => connect(), () => setJoined(false));

  function send(obj: unknown) {
    wsRef.current?.send(JSON.stringify(obj));
  }

  function showToast(msg: string) {
    setToast(msg);
    if (toastTimer.current) clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToast(null), 3500);
  }

  function connect() {
    if (wsRef.current) return; // one socket per instance — block double-join
    const amt = parseInt(entry, 10);
    if (!Number.isFinite(amt) || amt <= 0) {
      setError("Enter a positive entry fee.");
      return;
    }
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/pokertourney`);
    wsRef.current = ws;
    ws.onopen = () => {
      const join: Record<string, unknown> = { type: "join", entry: amt, name: session.username };
      if (session.mock) join.user_id = session.userId;
      else join.token = session.accessToken;
      ws.send(JSON.stringify(join));
      setJoined(true);
    };
    ws.onmessage = (ev) => {
      const data: State = JSON.parse(ev.data);
      rc.onMessage(data);
      if ((data as unknown as { type?: string }).type === "error") {
        setError((data as unknown as { error: string }).error);
        return;
      }
      setError("");

      // Elimination ticker -> toast when a new name busts.
      const elim = data.tournament?.eliminated ?? [];
      const prev = prevElimRef.current;
      const fresh = elim.filter((n) => !prev.includes(n));
      if (fresh.length) showToast(`💀 ${fresh.join(", ")} busted out!`);
      prevElimRef.current = elim;

      // Celebrate once when my settle lands at game over.
      if (data.settle && !settledRef.current) {
        settledRef.current = true;
        const champ = data.tournament?.champion;
        const me = data.players.find((p) => p.pid === data.you);
        const iAmChamp = !!(champ && me && (me as LobbyPlayer).name === champ);
        celebrate(iAmChamp || data.settle.net > 0 ? true : data.settle.net < 0 ? false : null);
      }

      // Wallet pill: your buy-in is at risk until the tournament settles.
      const champ = data.tournament?.champion ?? null;
      const settle = data.settle ?? null;
      const entered = data.players.some((p) => p.pid === data.you);
      syncWallet(
        entered && !champ && !settle ? -(data.entry ?? 0) : null,
        settle?.audit_id ?? (champ ? "over" : null),
      );

      setState(data);
    };
    ws.onclose = () => { wsRef.current = null; if (!rc.onClose()) setJoined(false); };
    ws.onerror = () => setError("Connection error");
  }

  useEffect(() => {
    return () => {
      rc.markLeaving();
      try {
        wsRef.current?.send(JSON.stringify({ type: "leave" }));
        wsRef.current?.close();
      } catch {
        /* ignore */
      }
      if (toastTimer.current) clearTimeout(toastTimer.current);
    };
  }, []);

  // ── Lobby (pre-table) ──────────────────────────────────────────────────
  if (!joined || !state) {
    return (
      <div className="center ptny-lobby">
        <h1>🏆 Sit-n-Go Poker</h1>
        <ul className="ptny-rules">
          <li>Your entry fee buys a fixed 5,000-chip stack.</li>
          <li>Blinds escalate every {HANDS_PER_LEVEL} hands.</li>
          <li>Prize split: 70/30, or 50/30/20 with 5+ entrants.</li>
          <li>Last player with chips is the champion.</li>
        </ul>
        <label className="muted">
          Entry fee{" "}
          <input
            type="number"
            value={entry}
            onChange={(e) => setEntry(e.target.value)}
            style={{ width: 120, textAlign: "center" }}
          />
        </label>
        <div className="cf-actions">
          <button onClick={connect}>Buy in</button>
          <button onClick={onBack}>← Back</button>
        </div>
        {error && <p className="muted">⚠️ {error}</p>}
      </div>
    );
  }

  // ── In-lobby waiting room (joined, no table yet) ───────────────────────
  if (state.phase === "lobby") {
    const players = state.players as LobbyPlayer[];
    return (
      <div className="ptny">
        {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
        <header className="topbar">
          <button onClick={onBack}>← Leave</button>
          <h1>🏆 Sit-n-Go</h1>
          <span className="balance">Pool {state.pot.toLocaleString()}</span>
        </header>

        <div className="center ptny-lobby">
          <p className="muted">
            Entry {state.entry.toLocaleString()} · stack 5,000 · blinds rise every {HANDS_PER_LEVEL} hands.
          </p>
          <div className="ptny-prizepool">
            <ChipStack amount={state.pot} />
            <span>Prize pool {state.pot.toLocaleString()}</span>
          </div>
          <h3>Entrants ({players.length})</h3>
          <ul className="ptny-entrants">
            {players.map((p) => (
              <li key={p.pid} className={p.pid === state.you ? "me" : ""}>
                🪑 {p.name}
                {p.pid === state.you ? " (you)" : ""}
              </li>
            ))}
          </ul>
          <div className="cf-actions">
            <button onClick={() => send({ type: "start" })} disabled={!state.can_start}>
              Start tournament
            </button>
          </div>
          {!state.can_start && <p className="muted">Need at least 2 entrants to start.</p>}
          <InviteButton session={session} />
          {error && <p className="muted">⚠️ {error}</p>}
        </div>
        {toast && <div className="ptny-toast">{toast}</div>}
      </div>
    );
  }

  // ── Game over (champion crowned, settle delivered) ─────────────────────
  const tour = state.tournament;
  if (tour?.champion) {
    const settle = state.settle;
    const me = (state.players as PlayerView[]).find((p) => p.pid === state.you);
    const iAmChamp = !!(me && me.name === tour.champion);
    // Podium order: champion first, then eliminated in reverse (last out = 2nd).
    const podium = [tour.champion, ...[...tour.eliminated].reverse()].slice(0, 3);
    const medals = ["🥇", "🥈", "🥉"];
    return (
      <div className="ptny ptny-gameover">
        {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
        <header className="topbar">
          <button onClick={onBack}>← Leave</button>
          <h1>🏆 Sit-n-Go</h1>
          <span className="balance">Pool {state.pot.toLocaleString()}</span>
        </header>

        <div className="center">
          <div className={`ptny-champ-banner ${iAmChamp ? "you" : ""}`}>
            👑 {tour.champion} wins!
            {iAmChamp && <div className="ptny-champ-sub">That's you — gg.</div>}
          </div>

          <ol className="ptny-podium">
            {podium.map((name, i) => (
              <li key={name} className={`place-${i + 1}`}>
                <span className="medal">{medals[i]}</span>
                <span className="pname">{name}</span>
              </li>
            ))}
          </ol>

          {settle && (
            <div className="ptny-settle">
              <span className={settle.net >= 0 ? "net-up" : "net-down"}>
                {settle.net >= 0 ? "+" : ""}
                {settle.net.toLocaleString()} Bucks
              </span>
              {settle.audit_id && <span className="muted"> 🧾 {settle.audit_id}</span>}
            </div>
          )}
          <div className="cf-actions">
            <button onClick={() => send({ type: "back_to_lobby" })}>↩ Play again (same group)</button>
            <button onClick={onBack}>← Leave</button>
          </div>
        </div>
        {toast && <div className="ptny-toast">{toast}</div>}
      </div>
    );
  }

  // ── Live table ─────────────────────────────────────────────────────────
  const act = state.your_actions;
  const players = state.players as PlayerView[];
  const board = state.board ?? [];
  const showdown = state.phase === "showdown";
  const handsToNext =
    tour != null ? HANDS_PER_LEVEL - (tour.hands_played % HANDS_PER_LEVEL) : 0;
  const [sb, bb] = tour?.blinds ?? [0, 0];

  return (
    <div className="ptny">
      {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
      <header className="topbar">
        <button onClick={onBack}>← Leave</button>
        <h1>🏆 Sit-n-Go</h1>
        <span className="balance">Pot {state.pot.toLocaleString()}</span>
      </header>

      {/* Tournament HUD */}
      {tour && (
        <div className="ptny-hud">
          <span className="ptny-level-badge">
            Level {tour.level + 1} — {sb}/{bb}
          </span>
          <span className="ptny-countdown muted">
            {handsToNext} hand{handsToNext === 1 ? "" : "s"} to next level
          </span>
          <span className="ptny-pool">
            <ChipStack amount={state.pot ? state.entry * (players.length + tour.eliminated.length) : 0} />
            Prize {(state.entry * (players.length + tour.eliminated.length)).toLocaleString()}
          </span>
          {tour.eliminated.length > 0 && (
            <span className="ptny-elim-ticker">💀 {tour.eliminated.join(" · ")}</span>
          )}
        </div>
      )}

      <div className="card-table">
        <div className="card-table__felt">
          <div className="card-table__dealer-arc">
            <span>SIT-N-GO</span>
          </div>
          <div className="card-table__bet-circle" style={{ borderStyle: "solid" }}>
            <span className="bet-label">POT</span>
            <span className="bet-amount">{state.pot.toLocaleString()}</span>
          </div>
          <div className="card-table__row">
            <span className="lbl">Board</span>
            <div className="row-cards">
              {board.length === 0 && <span className="muted">— {state.phase.charAt(0).toUpperCase() + state.phase.slice(1)} —</span>}
              {board.map((c, i) => (
                <Card key={`${c}-${i}`} code={c} />
              ))}
            </div>
          </div>
        </div>
      </div>

      <div className="seats">
        {players.map((p) => (
          <div
            key={p.pid}
            className={`seat ${p.pid === state.to_act ? "turn" : ""} ${p.folded ? "folded" : ""}`}
          >
            <div className="seat-name">
              {p.pid === state.dealer ? "🔘 " : ""}
              {p.name}
              {p.pid === state.you ? " (you)" : ""}
            </div>
            <div className="seat-stack">{p.stack.toLocaleString()}</div>
            {p.bet > 0 && <div className="seat-bet">Bet {p.bet.toLocaleString()}</div>}
            {p.all_in && <div className="muted">ALL-IN</div>}
            {p.folded && <div className="muted">Folded</div>}
            {p.stack <= 0 && !p.in_hand && <div className="muted">💀 Out</div>}
          </div>
        ))}
      </div>

      <div className="your-hand">
        Your hand:{" "}
        {state.your_hole && state.your_hole.length ? (
          state.your_hole.map((c, i) => <Card key={`${c}-${i}`} code={c} />)
        ) : (
          <span className="muted">—</span>
        )}
      </div>

      {state.result && (
        <p className="cf-msg">
          🏆 {state.result.winners.map((w) => `${w.name} +${w.amount.toLocaleString()}`).join(", ")}
          {state.result.type === "showdown" ? " (showdown)" : ""}
        </p>
      )}

      {act ? (
        <div className="cf-actions ptny-actionbar">
          <button onClick={() => send({ type: "action", action: "fold" })}>Fold</button>
          {act.can_check ? (
            <button onClick={() => send({ type: "action", action: "check" })}>Check</button>
          ) : (
            <button onClick={() => send({ type: "action", action: "call" })}>
              Call {act.to_call.toLocaleString()}
            </button>
          )}
          <input
            className="ptny-raise-slider"
            type="range"
            min={act.min_raise_to}
            max={act.max_raise_to}
            value={raiseTo || String(act.min_raise_to)}
            onChange={(e) => setRaiseTo(e.target.value)}
          />
          <input
            type="number"
            placeholder={`${act.min_raise_to}-${act.max_raise_to}`}
            value={raiseTo}
            onChange={(e) => setRaiseTo(e.target.value)}
            style={{ width: 100 }}
          />
          <button
            disabled={act.min_raise_to > act.max_raise_to}
            onClick={() => {
              const amt = parseInt(raiseTo, 10) || act.min_raise_to;
              send({ type: "action", action: "raise", amount: amt });
              setRaiseTo("");
            }}
          >
            Raise to {(parseInt(raiseTo, 10) || act.min_raise_to).toLocaleString()}
          </button>
        </div>
      ) : (
        <p className="muted">{state.to_act ? "Waiting for other players…" : "Hand over."}</p>
      )}

      {showdown && (
        <div className="cf-actions">
          <button onClick={() => send({ type: "deal" })}>Deal next hand</button>
        </div>
      )}
      {error && <p className="muted">⚠️ {error}</p>}
      {toast && <div className="ptny-toast">{toast}</div>}
    </div>
  );
}
