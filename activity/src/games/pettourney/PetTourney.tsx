import { useEffect, useMemo, useRef, useState } from "react";
import type { Session } from "../../discord";
import type { BattleTurn, PetBattleResult } from "../../api";
import { celebrate } from "../../effects";
import { PetBattle } from "../pets/PetBattle";
import { useWalletSync } from "../../walletSync";
import { useReconnect } from "../../components/useReconnect";
import { ReconnectOverlay } from "../../components/ReconnectOverlay";
import { InviteButton } from "../../components/InviteButton";
import "../pets/pets.css";
import "./pettourney.css";

// ── Wire shapes (mirror cogs/activity_api.py _pt_broadcast_state) ───────────
interface PTSide {
  pid: string;
  name: string;
  pet_name: string;
  emoji: string;
  level: number;
}
interface PTMatch {
  a: PTSide | null;
  b: PTSide | null;
  winner: string | null; // pid of winner, or null if unplayed
  bye: boolean;
}
interface PTLastMatch {
  a: { name: string; pet_name: string; emoji: string; level: number };
  b: { name: string; pet_name: string; emoji: string; level: number };
  winner_pid: string;
  log: BattleTurn[];
  round_no: number;
}
interface PTEntrant {
  pid: string;
  name: string;
  pet: { name: string; emoji: string; level: number };
}
interface PTState {
  you: string;
  phase: "lobby" | "running" | "done";
  entry: number;
  pot: number;
  entrants: PTEntrant[];
  can_start: boolean;
  bracket: PTMatch[][];
  last_match: PTLastMatch | null;
  champion: { pid: string; name: string; pet_name: string } | null;
  your_settle: { net: number; share: number; audit_id?: string } | null;
}

function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    !!window.matchMedia &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

const ROUND_LABEL = (idx: number, total: number): string => {
  const fromEnd = total - 1 - idx;
  if (fromEnd === 0) return "Final";
  if (fromEnd === 1) return "Semifinals";
  if (fromEnd === 2) return "Quarterfinals";
  return `Round ${idx + 1}`;
};

/** Adapt a tournament last_match into the shape PetBattle expects, so the
 * full Pokemon-style battle theatre plays back the per-turn log verbatim.
 * Side "a" maps to PetBattle's "you", side "b" to "npc"; `won` is taken from
 * side-a's perspective (the bracket scene is neutral — no prize text). */
function lastMatchToResult(m: PTLastMatch): PetBattleResult {
  return {
    success: true,
    won: m.winner_pid !== "",
    log: m.log,
    you: {
      name: m.a.pet_name,
      emoji: m.a.emoji,
      level: m.a.level,
      xp: 0,
      xp_to_next: 1,
      leveled_up: false,
    },
    npc: { name: m.b.pet_name, emoji: m.b.emoji, level: m.b.level },
    reward: 0,
    pet_xp: 0,
    new_balance: 0,
  };
}

export function PetTourney({ session, onBack }: { session: Session; onBack: () => void }) {
  const reduced = useMemo(prefersReducedMotion, []);
  const [entry, setEntry] = useState("1000");
  const [joined, setJoined] = useState(false);
  const [state, setState] = useState<PTState | null>(null);
  const [error, setError] = useState("");

  // Battle-scene playback control: which last_match we've shown, and whether
  // the scene is currently up.
  const [playing, setPlaying] = useState<PTLastMatch | null>(null);
  const playedRoundRef = useRef<number>(-1);
  const playedWinnerRef = useRef<string>("");
  const syncWallet = useWalletSync();
  const wsRef = useRef<WebSocket | null>(null);
  const settledRef = useRef(false);

  const rc = useReconnect(() => connect(), () => setJoined(false));

  function send(obj: unknown) {
    wsRef.current?.send(JSON.stringify(obj));
  }

  function connect() {
    if (wsRef.current) return; // one socket per instance — block double-join
    const e = parseInt(entry, 10);
    if (!Number.isFinite(e) || e <= 0) {
      setError("Enter a positive entry fee.");
      return;
    }
    setError("");
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/pettourney`);
    wsRef.current = ws;
    ws.onopen = () => {
      const join: Record<string, unknown> = { type: "join", entry: e, name: session.username };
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
      const st = data as PTState;

      // Wallet pill: your entry fee is at risk until the bracket settles.
      const settle = st.your_settle ?? null;
      const entered = st.entrants.some((x) => x.pid === st.you);
      syncWallet(
        entered && st.phase !== "done" && !settle ? -(st.entry ?? 0) : null,
        settle?.audit_id ?? (st.phase === "done" ? "over" : null),
      );

      setState(st);

      // A fresh match result arrived → play it back (unless reduced motion).
      const lm = st.last_match;
      if (
        lm &&
        st.phase !== "lobby" &&
        (lm.round_no !== playedRoundRef.current || lm.winner_pid !== playedWinnerRef.current)
      ) {
        playedRoundRef.current = lm.round_no;
        playedWinnerRef.current = lm.winner_pid;
        if (!reduced) setPlaying(lm);
      }

      // Settle celebration (once).
      if (st.phase === "done" && !settledRef.current) {
        settledRef.current = true;
        const me = st.entrants.find((x) => x.pid === st.you);
        const iWon = !!st.champion && me?.pid === st.champion.pid;
        // Defer to after any final scene finishes; if no scene, celebrate now.
        if (reduced || !st.last_match) celebrate(iWon ? true : st.your_settle && st.your_settle.net < 0 ? false : null);
      }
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
    };
  }, []);

  // ── Pre-join lobby (entry happens at connect) ──────────────────────────────
  if (!joined || !state) {
    return (
      <div className="center pt-prejoin">
        <h1>🏆 Pet Tournament</h1>
        <p className="muted">
          Single-elimination bracket. Your active pet fights — winner takes the pot.
        </p>
        <p className="muted pt-note">⚠️ You need an active pet on the bot to enter.</p>
        <div className="pt-prize-blurb">
          <strong>Prizes:</strong> 3+ pets → champion 70% / runner-up 30%. 2 pets → winner takes all.
        </div>
        <div className="cf-actions">
          <label className="muted">
            Entry fee{" "}
            <input
              type="number"
              value={entry}
              onChange={(e) => setEntry(e.target.value)}
              style={{ width: 110 }}
            />
          </label>
        </div>
        <div className="cf-actions">
          <button onClick={connect}>⚔️ Enter the arena</button>
          <button onClick={onBack}>← Back</button>
        </div>
        {error && <p className="muted">⚠️ {error}</p>}
      </div>
    );
  }

  const me = state.entrants.find((x) => x.pid === state.you);
  const iWon = !!state.champion && me?.pid === state.champion.pid;

  // ── Battle scene overlay (reuses the pets PetBattle theatre) ───────────────
  if (playing) {
    const finishScene = () => {
      setPlaying(null);
      // If the final match just played and we settled, celebrate now.
      if (state.phase === "done" && settledRef.current) {
        celebrate(iWon ? true : state.your_settle && state.your_settle.net < 0 ? false : null);
      }
    };
    return (
      <div className="pt-scene">
        {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
        <div className="pt-scene-banner">
          <button onClick={finishScene}>← Bracket</button>
          <span className="pt-scene-title">
            🏆 {ROUND_LABEL(playing.round_no - 1, state.bracket.length)} ·{" "}
            {playing.a.pet_name} vs {playing.b.pet_name}
          </span>
        </div>
        <PetBattle
          // Keyed so a new match remounts the scene from turn 0.
          key={`pt-${playing.round_no}-${playing.winner_pid}`}
          result={lastMatchToResult(playing)}
          onAgain={finishScene}
          onBack={finishScene}
        />
        <p className="muted pt-scene-hint">Winner inked into the bracket when you return.</p>
      </div>
    );
  }

  // ── Done: champion podium ──────────────────────────────────────────────────
  if (state.phase === "done" && state.champion) {
    const champEntrant = state.entrants.find((e) => e.pid === state.champion!.pid);
    return (
      <div className="pt-done">
        {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
        <header className="topbar">
          <button onClick={onBack}>← Leave</button>
          <h1>🏆 Tournament Complete</h1>
          <span />
        </header>

        <div className="pt-podium">
          <div className="pt-podium-pet">{champEntrant?.pet.emoji ?? "🏆"}</div>
          <div className="pt-podium-crown">👑 CHAMPION</div>
          <div className="pt-podium-name">{state.champion.pet_name}</div>
          <div className="muted">handled by {state.champion.name}</div>
        </div>

        <div className="pt-prizes">
          <h3>Prize Pool · {state.pot.toLocaleString()} Bucks</h3>
          <table className="pt-prize-table">
            <thead>
              <tr>
                <th>Pet</th>
                <th>Handler</th>
                <th>Result</th>
              </tr>
            </thead>
            <tbody>
              {state.entrants.map((e) => {
                const isChamp = e.pid === state.champion!.pid;
                return (
                  <tr key={e.pid} className={isChamp ? "pt-row-champ" : ""}>
                    <td>
                      {e.pet.emoji} {e.pet.name}
                    </td>
                    <td>
                      {e.name}
                      {e.pid === state.you ? " (you)" : ""}
                    </td>
                    <td>{isChamp ? "🏆 Champion" : "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        {state.your_settle && (
          <div className={`pt-settle ${state.your_settle.net >= 0 ? "win" : "lose"}`}>
            <span className="pt-settle-net">
              {iWon ? "🎉 " : ""}Your result: {state.your_settle.net >= 0 ? "+" : ""}
              {state.your_settle.net.toLocaleString()} Bucks
            </span>
            {state.your_settle.audit_id && (
              <span className="pt-settle-audit">🧾 {state.your_settle.audit_id}</span>
            )}
          </div>
        )}

        <div className="cf-actions">
          <button onClick={() => send({ type: "back_to_lobby" })}>↩ Play again (same group)</button>
          <button onClick={onBack}>← Leave</button>
        </div>
      </div>
    );
  }

  // ── Lobby (joined, waiting to start) ───────────────────────────────────────
  if (state.phase === "lobby") {
    return (
      <div className="pt-lobby">
        {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
        <header className="topbar">
          <button onClick={onBack}>← Leave</button>
          <h1>🏆 Pet Tournament</h1>
          <span className="balance">Pot {state.pot.toLocaleString()}</span>
        </header>

        <div className="pt-lobby-meta">
          <span className="pt-chip">Entry {state.entry.toLocaleString()} Bucks</span>
          <span className="pt-chip">
            {state.entrants.length}/8 entrant{state.entrants.length === 1 ? "" : "s"}
          </span>
        </div>
        <p className="muted pt-prize-blurb">
          {state.entrants.length === 2
            ? "Winner takes all (2 entrants)."
            : "Champion 70% · Runner-up 30% of the pot."}
        </p>

        <div className="pt-entrants">
          {state.entrants.map((e) => (
            <div key={e.pid} className={`pt-entrant-card ${e.pid === state.you ? "mine" : ""}`}>
              <div className="pt-entrant-emoji">{e.pet.emoji}</div>
              <div className="pt-entrant-pet">{e.pet.name}</div>
              <div className="pt-entrant-lvl">Lv {e.pet.level}</div>
              <div className="muted pt-entrant-handler">
                {e.name}
                {e.pid === state.you ? " (you)" : ""}
              </div>
            </div>
          ))}
        </div>

        <div className="cf-actions">
          {state.can_start ? (
            <button onClick={() => send({ type: "start" })}>🏁 Start Tournament</button>
          ) : (
            <p className="muted">Need 2–8 pets to start.</p>
          )}
        </div>
        <InviteButton session={session} />
        {error && <p className="muted">⚠️ {error}</p>}
      </div>
    );
  }

  // ── Running: the bracket view ──────────────────────────────────────────────
  const total = state.bracket.length;
  const nextUnplayed = (() => {
    const lastRnd = state.bracket[state.bracket.length - 1];
    return lastRnd ? lastRnd.some((m) => m.winner === null && !m.bye) : false;
  })();

  return (
    <div className="pt-running">
      {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
      <header className="topbar">
        <button onClick={onBack}>← Leave</button>
        <h1>🏆 Bracket</h1>
        <span className="balance">Pot {state.pot.toLocaleString()}</span>
      </header>

      <div className="pt-bracket">
        {state.bracket.map((rnd, ri) => (
          <div key={ri} className="pt-round">
            <div className="pt-round-label">{ROUND_LABEL(ri, total)}</div>
            <div className="pt-round-matches">
              {rnd.map((m, mi) => (
                <MatchCard key={mi} match={m} youPid={state.you} />
              ))}
            </div>
          </div>
        ))}
        {state.champion && (
          <div className="pt-round">
            <div className="pt-round-label">Champion</div>
            <div className="pt-round-matches">
              <div className="pt-match-card pt-champ-card">
                <div className="pt-match-side winner">
                  <span className="pt-side-emoji">🏆</span>
                  <span className="pt-side-name">{state.champion.pet_name}</span>
                </div>
              </div>
            </div>
          </div>
        )}
      </div>

      <div className="cf-actions">
        {nextUnplayed ? (
          <button onClick={() => send({ type: "next_match" })}>▶ Fight next match</button>
        ) : !state.champion ? (
          <p className="muted">Advancing round…</p>
        ) : null}
      </div>
      {error && <p className="muted">⚠️ {error}</p>}
    </div>
  );
}

// ── Single bracket match card ────────────────────────────────────────────────
function MatchCard({ match, youPid }: { match: PTMatch; youPid: string }) {
  const side = (s: PTSide | null, key: string) => {
    if (!s) {
      return (
        <div key={key} className="pt-match-side empty">
          <span className="pt-side-name muted">— bye —</span>
        </div>
      );
    }
    const isWinner = match.winner === s.pid;
    const decided = match.winner !== null;
    const mine = s.pid === youPid;
    const cls = [
      "pt-match-side",
      isWinner ? "winner" : "",
      decided && !isWinner ? "loser" : "",
      mine ? "mine" : "",
    ]
      .filter(Boolean)
      .join(" ");
    return (
      <div key={key} className={cls}>
        <span className="pt-side-emoji">{s.emoji}</span>
        <span className="pt-side-name">{s.pet_name}</span>
        <span className="pt-side-lvl">Lv {s.level}</span>
        {isWinner && <span className="pt-side-advance">▸</span>}
      </div>
    );
  };

  return (
    <div className={`pt-match-card ${match.bye ? "bye" : ""} ${match.winner ? "decided" : ""}`}>
      {side(match.a, "a")}
      {!match.bye && <div className="pt-match-vs">vs</div>}
      {side(match.b, "b")}
      {match.bye && <div className="pt-match-bye-tag">BYE</div>}
    </div>
  );
}
