import { useEffect, useRef, useState } from "react";
import type { Session } from "../../discord";
import { useWalletSync } from "../../walletSync";
import { useReconnect } from "../../components/useReconnect";
import { ReconnectOverlay } from "../../components/ReconnectOverlay";
import { InviteButton } from "../../components/InviteButton";
import "../../components/cardtable.css";

const SUIT: Record<string, string> = { h: "♥", d: "♦", c: "♣", s: "♠" };
const RED = new Set(["h", "d"]);

function Card({ code }: { code: string }) {
  if (!code || code.length < 2) return <span className="pcard back">🂠</span>;
  const rank = code.slice(0, code.length - 1).replace("T", "10");
  const suit = code[code.length - 1];
  return <span className={`pcard ${RED.has(suit) ? "red" : ""}`}>{rank}{SUIT[suit] ?? suit}</span>;
}

interface PlayerView {
  pid: string; name: string; stack: number; bet: number;
  folded: boolean; all_in: boolean; in_hand: boolean;
}
interface State {
  phase: string; pot: number; board: string[]; current_bet: number;
  to_act: string | null; dealer: string | null; hand_no: number;
  players: PlayerView[]; result: any;
  you: string; your_hole: string[];
  your_actions: null | {
    to_call: number; can_check: boolean; min_raise_to: number; max_raise_to: number; stack: number;
  };
}

export function PokerRoom({ session, onBack }: { session: Session; onBack: () => void }) {
  const [buyin, setBuyin] = useState("1000");
  const [joined, setJoined] = useState(false);
  const [state, setState] = useState<State | null>(null);
  const [error, setError] = useState("");
  const [raiseTo, setRaiseTo] = useState("");
  const syncWallet = useWalletSync();
  const wsRef = useRef<WebSocket | null>(null);

  const rc = useReconnect(() => connect(), () => setJoined(false));

  function send(obj: unknown) {
    wsRef.current?.send(JSON.stringify(obj));
  }

  function connect() {
    if (wsRef.current) return; // one socket per instance — block double-join
    const amt = parseInt(buyin, 10);
    if (!Number.isFinite(amt) || amt <= 0) {
      setError("Enter a positive buy-in.");
      return;
    }
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/poker`);
    wsRef.current = ws;
    ws.onopen = () => {
      const join: Record<string, unknown> = { type: "join", buyin: amt, name: session.username };
      if (session.mock) join.user_id = session.userId;
      else join.token = session.accessToken;
      ws.send(JSON.stringify(join));
      setJoined(true);
    };
    ws.onmessage = (ev) => {
      const data = JSON.parse(ev.data);
      rc.onMessage(data);
      if (data.type === "error") setError(data.error);
      else {
        // Cash table: the buy-in is deducted at join and the stack is cashed out
        // on leave — chips aren't wallet money mid-hand. Refresh once after the
        // buy-in lands; leaving the screen reconciles the cash-out.
        syncWallet(null, "joined");
        setState(data);
      }
    };
    ws.onclose = () => {
      wsRef.current = null;
      if (!rc.onClose()) setJoined(false);
    };
    ws.onerror = () => setError("Connection error");
  }

  useEffect(() => {
    return () => {
      // Cash game: leaving the screen cashes out, so this is an intentional
      // leave — don't let useReconnect treat the imminent close as a drop.
      rc.markLeaving();
      try {
        wsRef.current?.send(JSON.stringify({ type: "leave" }));
        wsRef.current?.close();
      } catch {
        /* ignore */
      }
    };
  }, []);

  if (!joined || !state) {
    return (
      <div className="center">
        <h1>🃏 Texas Hold'em</h1>
        <p className="muted">Buy in with your Bucks. Open a second tab to play another seat.</p>
        <input
          type="number"
          value={buyin}
          onChange={(e) => setBuyin(e.target.value)}
          style={{ width: 160, textAlign: "center" }}
        />
        <div className="cf-actions">
          <button onClick={connect}>Sit down</button>
          <button onClick={onBack}>← Back</button>
        </div>
        {error && <p className="muted">⚠️ {error}</p>}
      </div>
    );
  }

  const act = state.your_actions;
  const canStart = (state.phase === "waiting" || state.phase === "showdown") && state.players.length >= 2;
  // Lobby/waiting room: between hands, before the table is full enough to deal.
  const inLobby = state.phase === "waiting" || state.phase === "showdown";

  return (
    <div className="poker">
      {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
      <header className="topbar">
        <button onClick={onBack}>← Leave</button>
        <h1>🃏 Hold'em</h1>
        <span className="balance">Pot {state.pot.toLocaleString()}</span>
      </header>

      <div className="card-table">
        <div className="card-table__felt">
          <div className="card-table__dealer-arc"><span>HOLD'EM</span></div>
          <div className="card-table__bet-circle" style={{ borderStyle: "solid" }}>
            <span className="bet-label">POT</span>
            <span className="bet-amount">{state.pot.toLocaleString()}</span>
          </div>
          <div className="card-table__row">
            <span className="lbl">Community</span>
            <div className="board">
              {state.board.length === 0 && <span className="muted">— {state.phase.charAt(0).toUpperCase() + state.phase.slice(1)} —</span>}
              {state.board.map((c, i) => (
                <Card key={`${c}-${i}`} code={c} />
              ))}
            </div>
          </div>
        </div>
      </div>

      <div className="seats">
        {state.players.map((p) => (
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
            {p.bet > 0 && <div className="seat-bet">Bet {p.bet}</div>}
            {p.all_in && <div className="muted">ALL-IN</div>}
            {p.folded && <div className="muted">Folded</div>}
          </div>
        ))}
      </div>

      <div className="your-hand">
        Your hand: {state.your_hole.length ? state.your_hole.map((c, i) => <Card key={`${c}-${i}`} code={c} />) : <span className="muted">—</span>}
      </div>

      {state.result && (
        <p className="cf-msg">
          🏆 {state.result.winners.map((w: any) => `${w.name} +${w.amount}`).join(", ")}
          {state.result.type === "showdown" ? " (showdown)" : ""}
        </p>
      )}

      {act ? (
        <div className="cf-actions">
          <button onClick={() => send({ type: "action", action: "fold" })}>Fold</button>
          {act.can_check ? (
            <button onClick={() => send({ type: "action", action: "check" })}>Check</button>
          ) : (
            <button onClick={() => send({ type: "action", action: "call" })}>
              Call {act.to_call}
            </button>
          )}
          <input
            type="number"
            placeholder={`${act.min_raise_to}-${act.max_raise_to}`}
            value={raiseTo}
            onChange={(e) => setRaiseTo(e.target.value)}
            style={{ width: 90 }}
          />
          <button
            onClick={() => {
              send({ type: "action", action: "raise", amount: parseInt(raiseTo, 10) });
              setRaiseTo("");
            }}
          >
            Raise to
          </button>
        </div>
      ) : (
        <p className="muted">{state.to_act ? "Waiting for other players…" : "Hand over."}</p>
      )}

      {canStart && (
        <div className="cf-actions">
          <button onClick={() => send({ type: "start" })}>Deal next hand</button>
        </div>
      )}
      {inLobby && (
        <div className="cf-actions">
          <InviteButton session={session} />
        </div>
      )}
      {error && <p className="muted">⚠️ {error}</p>}
    </div>
  );
}
