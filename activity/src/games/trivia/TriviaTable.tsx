import { useEffect, useRef, useState } from "react";
import type { Session } from "../../discord";
import { celebrate } from "../../effects";
import { useWalletSync } from "../../walletSync";
import { useReconnect } from "../../components/useReconnect";
import { ReconnectOverlay } from "../../components/ReconnectOverlay";
import { InviteButton } from "../../components/InviteButton";

interface TPlayer { pid: string; name: string; answered: boolean }
interface TState {
  state: string; round: number; you: string; players: TPlayer[]; can_start: boolean;
  answered?: boolean;
  question?: { question: string; options: string[]; category: string; difficulty: string; reward: number };
  result?: { correct_answer: string; results: { pid: string; name: string; answer: string | null; correct: boolean; reward: number }[] };
}

export function TriviaTable({ session, onBack }: { session: Session; onBack: () => void }) {
  const [st, setSt] = useState<TState | null>(null);
  const [error, setError] = useState("");
  const wsRef = useRef<WebSocket | null>(null);
  const lastRound = useRef(-1);
  const syncWallet = useWalletSync();

  const rc = useReconnect(() => connect(), () => setSt(null));

  function send(o: unknown) {
    wsRef.current?.send(JSON.stringify(o));
  }

  function connect() {
    if (wsRef.current) return; // one socket per instance
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/trivia`);
    wsRef.current = ws;
    ws.onopen = () => {
      const join: Record<string, unknown> = { type: "join", name: session.username };
      if (session.mock) join.user_id = session.userId;
      else join.token = session.accessToken;
      ws.send(JSON.stringify(join));
    };
    ws.onmessage = (ev) => {
      const data = JSON.parse(ev.data);
      rc.onMessage(data);
      if (data.type === "error") {
        setError(data.error);
        return;
      }
      setSt(data);
      // Wallet pill: prizes are house-funded and credited each results round —
      // refresh once per scored round, nothing is staked.
      syncWallet(null, data.state === "results" ? `tq-${data.round}` : null);
      if (data.state === "results" && data.result && data.round !== lastRound.current) {
        lastRound.current = data.round;
        const me = data.result.results.find((r: { pid: string }) => r.pid === data.you);
        if (me) celebrate(me.correct ? true : false);
      }
    };
    ws.onclose = () => {
      wsRef.current = null;
      if (!rc.onClose()) setSt(null);
    };
    ws.onerror = () => setError("Connection error");
  }

  useEffect(() => {
    connect();
    return () => {
      rc.markLeaving();
      try {
        wsRef.current?.send(JSON.stringify({ type: "leave" }));
        wsRef.current?.close();
      } catch {
        /* ignore */
      }
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  if (!st) {
    return <div className="center"><h1>❓ Trivia Table</h1><p className="muted">{error || "Joining…"}</p><button onClick={onBack}>← Back</button></div>;
  }

  const q = st.question;

  return (
    <div className="quests">
      {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
      <header className="topbar">
        <button onClick={onBack}>← Leave</button>
        <h1>❓ Everyone Trivia</h1>
        <span className="balance">{st.players.length} players</span>
      </header>

      <div className="seats">
        {st.players.map((p) => (
          <div key={p.pid} className={`seat ${p.answered ? "" : "turn"}`}>
            <div className="seat-name">{p.name}{p.pid === st.you ? " (you)" : ""}</div>
            <div className="muted">{p.answered ? "✓ Answered" : "Thinking…"}</div>
          </div>
        ))}
      </div>

      {st.state === "active" && q && (
        <>
          <p className="muted">{q.category} · {q.difficulty} · {q.reward} Bucks</p>
          <p className="quest-text">{q.question}</p>
          {st.answered ? (
            <p className="cf-msg">Answer locked — waiting for others…</p>
          ) : (
            <div className="quest-choices">
              {q.options.map((o) => (
                <button key={o} className="quest-choice" onClick={() => send({ type: "answer", answer: o })}>{o}</button>
              ))}
            </div>
          )}
        </>
      )}

      {st.state === "results" && st.result && (
        <div className="quest-result">
          <p className="cf-msg">Answer: <b>{st.result.correct_answer}</b></p>
          <ul className="lboard">
            {st.result.results.map((r) => (
              <li key={r.pid}>
                <span className="lb-name">{r.name}</span>
                <span className={r.correct ? "seat-stack" : "muted"}>{r.correct ? `✅ +${r.reward}` : "❌"}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {st.state !== "active" && (
        <div className="cf-actions">
          {st.can_start ? (
            <button onClick={() => send({ type: "start" })}>{st.state === "results" ? "Next question" : "Start"}</button>
          ) : (
            <p className="muted">Waiting for at least 2 players…</p>
          )}
          <InviteButton session={session} />
        </div>
      )}
      {error && <p className="muted">⚠️ {error}</p>}
    </div>
  );
}
