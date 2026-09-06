import { useEffect, useRef, useState } from "react";
import type { Session } from "../../discord";
import { celebrate } from "../../effects";
import { Avatar } from "../../components/Avatar";
import { useWalletSync } from "../../walletSync";
import { useReconnect } from "../../components/useReconnect";
import { ReconnectOverlay } from "../../components/ReconnectOverlay";
import { InviteButton } from "../../components/InviteButton";
import "./imposter.css";

// ── server payload shapes (utils/imposter_game.py state_for + cog extras) ────
type Phase = "waiting" | "discussion" | "voting" | "last_guess" | "reveal";

interface ImpPlayer {
  pid: string;
  name: string;
  uid: number;
  has_voted: boolean;
}

// your_role is the string "imposter" OR { location, role } for the crew.
type ImpRole = "imposter" | { location: string; role: string } | null;

interface ImpReveal {
  round_no: number;
  imposter_pid: string;
  imposter_name: string | null;
  imposter_uid: number | null;
  location: string | null;
  outcome: string; // imposter_win | crew_win
  reason: string;  // guessed_location | survived_vote | wrong_accusation | caught | failed_guess | imposter_fled
  vote_caller: string | null;
}

// settle_info[pid] from _party_settle_shares.
interface ImpSettle {
  net: number;
  share: number;
  outcome: string;
  audit_id?: string;
}

interface ImpState {
  state: Phase;
  round_no: number;
  you: string;
  players: ImpPlayer[];
  your_role: ImpRole;
  all_locations: string[];
  votes_cast: number;
  can_start: boolean;
  events: string[];
  reveal?: ImpReveal;
  // injected by the cog on top of state_for
  stake: number;
  pot: number;
  settle?: ImpSettle | null;
  spectator?: boolean;     // this connection is a read-only watcher
  spectators?: string[];   // names of everyone watching
  avatars?: Record<string, string>; // uid -> avatar url
}

// ── outcome banner copy, keyed by reason (falls back to outcome) ─────────────
const REASON_BANNER: Record<string, { title: string; sub: string; crewWin: boolean }> = {
  caught: { title: "🚔 The crew caught the spy!", sub: "Accused, cornered, and the last-ditch guess missed.", crewWin: true },
  wrong_accusation: { title: "🤫 The imposter escaped!", sub: "An innocent took the fall — the spy walks free.", crewWin: false },
  survived_vote: { title: "🤫 The imposter survived the vote!", sub: "No one could agree — the spy slips away with the pot.", crewWin: false },
  guessed_location: { title: "🎯 The imposter nailed the location!", sub: "Blew their cover wide open and still cracked it.", crewWin: false },
  failed_guess: { title: "💥 The imposter self-destructed!", sub: "Guessed the location wrong — crew wins by default.", crewWin: true },
  imposter_fled: { title: "🏃 The imposter fled!", sub: "Rage-quit mid-round — the crew claims the pot.", crewWin: true },
};

function bannerFor(rv: ImpReveal): { title: string; sub: string; crewWin: boolean } {
  return (
    REASON_BANNER[rv.reason] ?? {
      title: rv.outcome === "crew_win" ? "🚔 The crew wins!" : "🤫 The imposter wins!",
      sub: "",
      crewWin: rv.outcome === "crew_win",
    }
  );
}

export function Imposter({ session, onBack }: { session: Session; onBack: () => void }) {
  const [stake, setStake] = useState("100");
  const [joined, setJoined] = useState(false);
  const [st, setSt] = useState<ImpState | null>(null);
  const [error, setError] = useState("");

  // local UI state
  const [peeking, setPeeking] = useState(false);          // hold-to-peek secret card
  const [pickedLoc, setPickedLoc] = useState<string | null>(null); // imposter's location selection
  const [confirmGuess, setConfirmGuess] = useState(false); // double-confirm modal during discussion

  const wsRef = useRef<WebSocket | null>(null);
  const syncWallet = useWalletSync();
  const lastRevealRound = useRef(-1);
  const spectateRef = useRef(false); // remember join mode so a reconnect rejoins the same way

  const rc = useReconnect(() => connect(spectateRef.current), () => setJoined(false));

  function send(o: unknown) {
    if (st?.spectator) return; // spectators are read-only
    wsRef.current?.send(JSON.stringify(o));
  }

  function connect(spectate = false) {
    if (wsRef.current) return; // one socket per instance — block double-join
    spectateRef.current = spectate;
    const s = parseInt(stake, 10);
    if (!spectate && (!Number.isFinite(s) || s <= 0)) {
      setError("Enter a positive stake.");
      return;
    }
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/imposter`);
    wsRef.current = ws;
    ws.onopen = () => {
      const join: Record<string, unknown> = { type: "join", stake: s, name: session.username };
      if (spectate) join.spectate = true;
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
      const next = data as ImpState;
      const settle = next.settle ?? null;
      syncWallet(
        next.spectator || next.state === "reveal" || settle ? null : -(next.stake ?? 0),
        settle?.audit_id ?? (next.state === "reveal" ? "over" : null),
      );
      setSt(next);

      // Reset per-round local UI when a fresh round opens.
      if (next.state === "discussion") {
        setPickedLoc(null);
        setConfirmGuess(false);
      }
      if (next.state === "reveal") {
        setPeeking(false);
        setConfirmGuess(false);
      }

      // Confetti / flash once per reveal, based on MY settle this round.
      if (next.state === "reveal" && next.reveal && next.reveal.round_no !== lastRevealRound.current) {
        lastRevealRound.current = next.reveal.round_no;
        const me = next.settle;
        if (me) celebrate(me.net > 0 ? true : me.net < 0 ? false : null);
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
      rc.markLeaving();
      try {
        wsRef.current?.send(JSON.stringify({ type: "leave" }));
        wsRef.current?.close();
      } catch {
        /* ignore */
      }
    };
  }, []);

  // ── join screen ───────────────────────────────────────────────────────────
  if (!joined || !st) {
    return (
      <div className="center">
        <h1>🕵️ Imposter</h1>
        <p className="muted imp-howto">
          Everyone knows the secret <b>location</b> — except the <b>imposter</b>.
          Talk it out in voice without giving the place away, then call a vote and
          eject the spy. The imposter wins by surviving the vote, or by secretly
          guessing the location. The pot goes to the winner(s).
        </p>
        <p className="muted">3–8 players · joining as <b>{session.username}</b>.</p>
        <div className="cf-actions">
          <label className="muted">
            Stake{" "}
            <input
              type="number"
              value={stake}
              onChange={(e) => setStake(e.target.value)}
              style={{ width: 100 }}
            />
          </label>
        </div>
        <div className="cf-actions">
          <button onClick={() => connect(false)}>Sit at table</button>
          <button onClick={() => connect(true)}>👁 Spectate</button>
          <button onClick={onBack}>← Back</button>
        </div>
        {error && <p className="muted">⚠️ {error}</p>}
      </div>
    );
  }

  const youId = st.you;
  const spectating = !!st.spectator;
  const role = st.your_role;
  const isImposter = role === "imposter";
  const me = st.players.find((p) => p.pid === youId);
  const youVoted = me?.has_voted ?? false;
  const inRound = st.state === "discussion" || st.state === "voting" || st.state === "last_guess";

  // The reference board of all locations (imposter can use it to guess).
  function LocationBoard({
    selectable,
    onPick,
  }: {
    selectable: boolean;
    onPick?: (loc: string) => void;
  }) {
    return (
      <div className="imp-locgrid" role={selectable ? "listbox" : undefined} aria-label="Possible locations">
        {st!.all_locations.map((loc) => {
          const active = pickedLoc === loc;
          return (
            <button
              key={loc}
              type="button"
              className={`imp-loc ${active ? "active" : ""} ${selectable ? "selectable" : "static"}`}
              disabled={!selectable}
              aria-pressed={selectable ? active : undefined}
              onClick={selectable ? () => onPick?.(loc) : undefined}
            >
              {loc}
            </button>
          );
        })}
      </div>
    );
  }

  return (
    <div className="imp">
      {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
      <header className="topbar">
        <button onClick={onBack}>← Leave</button>
        <h1>🕵️ Imposter</h1>
        <span className="balance">
          {st.state === "waiting" ? "Lobby" : `Round ${st.round_no}`}
        </span>
      </header>

      <div className="imp-potline muted">
        💰 Pot <b>{st.pot.toLocaleString()}</b> · stake {st.stake.toLocaleString()} each
      </div>

      <div className="imp-body">
        <div className="imp-main">
          {spectating && <p className="imp-spectating">👁 You're spectating — read only. Secret cards stay hidden.</p>}
          {!!st.spectators?.length && (
            <p className="imp-watchers muted">👁 {st.spectators.length} watching: {st.spectators.join(", ")}</p>
          )}

          {/* ── WAITING ── */}
          {st.state === "waiting" && (
            <div className="imp-center-block">
              <p className="muted">
                {st.players.length < 3
                  ? `Waiting for players (${st.players.length}/3 minimum)…`
                  : "Ready when you are. One of you will secretly be the imposter."}
              </p>
              {!spectating && (
                <div className="cf-actions">
                  <InviteButton session={session} />
                </div>
              )}
              {st.can_start && !spectating && (
                <button onClick={() => send({ type: "start" })}>Start round</button>
              )}
            </div>
          )}

          {/* ── DISCUSSION (spectator: hidden cards, reference board only) ── */}
          {st.state === "discussion" && spectating && (
            <>
              <p className="muted">🕵️ Players are discussing — their secret cards are hidden from you.</p>
              <div className="imp-board-head muted">Possible locations:</div>
              <LocationBoard selectable={false} />
            </>
          )}

          {/* ── DISCUSSION: secret card + reference board ── */}
          {st.state === "discussion" && !spectating && (
            <>
              <div className={`imp-card ${isImposter ? "imp-card--spy" : "imp-card--crew"} ${peeking ? "peek" : ""}`}>
                <div className="imp-card-inner">
                  {isImposter ? (
                    <>
                      <div className="imp-card-eyebrow">YOUR SECRET CARD</div>
                      <div className="imp-card-title">YOU ARE THE IMPOSTER 🤫</div>
                      <div className="imp-card-sub">Blend in. Don't get caught. Guess the location if you dare.</div>
                    </>
                  ) : (
                    <>
                      <div className="imp-card-eyebrow">YOUR SECRET CARD</div>
                      <div className="imp-card-title">📍 {(role as { location: string }).location}</div>
                      <div className="imp-card-sub">You are the <b>{(role as { role: string }).role}</b></div>
                    </>
                  )}
                </div>
                <button
                  type="button"
                  className="imp-peek-btn"
                  aria-label="Hold to peek at your secret card"
                  onPointerDown={() => setPeeking(true)}
                  onPointerUp={() => setPeeking(false)}
                  onPointerLeave={() => setPeeking(false)}
                  onPointerCancel={() => setPeeking(false)}
                >
                  {peeking ? "👁️ Peeking…" : "👁️ Hold to peek"}
                </button>
              </div>

              <div className="imp-board-head muted">
                {isImposter ? "Pick a location to guess (or stay hidden):" : "Possible locations — for reference:"}
              </div>
              <LocationBoard selectable={isImposter} onPick={(loc) => setPickedLoc(loc)} />

              <div className="cf-actions imp-actions">
                {isImposter && (
                  <button
                    className="imp-danger"
                    disabled={!pickedLoc}
                    onClick={() => setConfirmGuess(true)}
                  >
                    🎯 Guess “{pickedLoc ?? "…"}”
                  </button>
                )}
                <button onClick={() => send({ type: "call_vote" })}>Call a vote 🗳</button>
              </div>
            </>
          )}

          {/* ── VOTING ── */}
          {st.state === "voting" && (
            <>
              <p className="imp-prompt">🗳 Vote out who you think is the imposter.</p>
              <p className="muted">{st.votes_cast}/{st.players.length} votes cast</p>
              {spectating ? (
                <p className="muted">👀 The crew is voting…</p>
              ) : (
                <div className="imp-votegrid">
                  {st.players
                    .filter((p) => p.pid !== youId)
                    .map((p) => (
                      <button
                        key={p.pid}
                        className="imp-votebtn"
                        disabled={youVoted}
                        onClick={() => send({ type: "vote", target: p.pid })}
                      >
                        <span>{p.name}</span>
                        {p.has_voted && <span className="imp-voted">✔ Voted</span>}
                      </button>
                    ))}
                </div>
              )}
              {!spectating && youVoted && <p className="muted">🔒 Your vote is locked. Waiting for the others…</p>}
            </>
          )}

          {/* ── LAST GUESS ── */}
          {st.state === "last_guess" && (
            <>
              <p className="imp-prompt imp-dramatic">The imposter gets one last guess…</p>
              {isImposter ? (
                <>
                  <p className="muted">You were caught — name the location to steal the win.</p>
                  <LocationBoard selectable onPick={(loc) => setPickedLoc(loc)} />
                  <div className="cf-actions imp-actions">
                    <button
                      className="imp-danger"
                      disabled={!pickedLoc}
                      onClick={() => send({ type: "guess", location: pickedLoc })}
                    >
                      🎯 Lock in “{pickedLoc ?? "…"}”
                    </button>
                  </div>
                </>
              ) : (
                <div className="imp-center-block">
                  <div className="imp-suspense" aria-hidden="true">
                    <div className="imp-spinner" />
                  </div>
                  <p className="muted">The imposter is choosing… hold your breath.</p>
                </div>
              )}
            </>
          )}

          {/* ── REVEAL ── */}
          {st.state === "reveal" && st.reveal && (
            <>
              {(() => {
                const b = bannerFor(st.reveal!);
                return (
                  <div className={`imp-banner ${b.crewWin ? "crew" : "spy"}`}>
                    <div className="imp-banner-title">{b.title}</div>
                    {b.sub && <div className="imp-banner-sub">{b.sub}</div>}
                  </div>
                );
              })()}

              <div className="imp-reveal-facts">
                <div className="imp-fact">
                  <span className="imp-fact-lbl">Location</span>
                  <span className="imp-fact-val">📍 {st.reveal.location ?? "—"}</span>
                </div>
                <div className="imp-fact">
                  <span className="imp-fact-lbl">Imposter</span>
                  <span className="imp-fact-val">
                    🕵️ {st.reveal.imposter_name ?? "—"}
                    {st.reveal.imposter_pid === youId ? " (you)" : ""}
                  </span>
                </div>
              </div>

              {st.settle && (
                <div className={`imp-settle ${st.settle.net > 0 ? "win" : st.settle.net < 0 ? "loss" : ""}`}>
                  <span className="imp-settle-lbl">🧾 Your result</span>
                  <span className="imp-settle-net">
                    {st.settle.net > 0 ? "+" : ""}
                    {st.settle.net.toLocaleString()} Bucks
                  </span>
                  {st.settle.share > 0 && (
                    <span className="muted">share {st.settle.share.toLocaleString()}</span>
                  )}
                  {st.settle.audit_id && <span className="muted imp-audit">#{st.settle.audit_id}</span>}
                </div>
              )}

              {!spectating && (
                <div className="cf-actions imp-actions">
                  {st.can_start && (
                    <button onClick={() => send({ type: "start" })}>Next round</button>
                  )}
                  <button onClick={() => send({ type: "back_to_lobby" })}>↩ Play again (same group)</button>
                  <button onClick={onBack}>← Leave</button>
                </div>
              )}
            </>
          )}

          {error && <p className="muted">⚠️ {error}</p>}
        </div>

        {/* ── players strip ── */}
        <aside className="imp-players">
          <h3>Players ({st.players.length})</h3>
          {st.players.map((p) => (
            <div key={p.pid} className={`imp-player ${p.pid === youId ? "you" : ""}`}>
              <span className="imp-p-name">
                <Avatar url={st.avatars?.[String(p.uid)]} name={p.name} size={20} />{" "}
                {p.name}
                {p.pid === youId ? " (you)" : ""}
              </span>
              <span className="imp-p-status">
                {st.state === "voting" ? (p.has_voted ? "✔ Voted" : "Thinking…") : ""}
                {st.state === "reveal" && st.reveal?.imposter_pid === p.pid ? "🕵️ Imposter" : ""}
              </span>
            </div>
          ))}
          {inRound && (
            <div className="imp-events">
              {st.events.slice(-5).map((e, i) => (
                <div key={i} className="imp-event muted">{e}</div>
              ))}
            </div>
          )}
        </aside>
      </div>

      {/* ── double-confirm modal: guessing during discussion ends the game ── */}
      {confirmGuess && pickedLoc && (
        <div className="imp-modal-backdrop" role="dialog" aria-modal="true" aria-label="Confirm location guess">
          <div className="imp-modal">
            <div className="imp-modal-title">Guess “{pickedLoc}”?</div>
            <p className="imp-modal-body">
              This <b>ends the game immediately</b>. Guess right and you steal the
              pot — guess wrong and the crew wins. No going back.
            </p>
            <div className="cf-actions">
              <button
                className="imp-danger"
                onClick={() => {
                  send({ type: "guess", location: pickedLoc });
                  setConfirmGuess(false);
                }}
              >
                🎯 Lock it in
              </button>
              <button onClick={() => setConfirmGuess(false)}>Cancel</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
