import { useEffect, useMemo, useRef, useState } from "react";
import type { Session } from "../../discord";
import { celebrate } from "../../effects";
import { ChipStack } from "../../components/ChipStack";
import { TERRITORIES } from "./riskmap";
import { WorldMap } from "./WorldMap";
import { Lobby } from "./Lobby";
import { BattleTheatre } from "./BattleTheatre";
import { Victory } from "./Victory";
import { buildColorMap, playerColor } from "./colors";
import type { Battle, GameState, RiskState } from "./types";
import { isLobby } from "./types";
import { useWalletSync } from "../../walletSync";
import { useReconnect } from "../../components/useReconnect";
import { ReconnectOverlay } from "../../components/ReconnectOverlay";
import "./risk.css";

type Amount = 1 | 5 | "all";

const prefersReducedMotion = () =>
  typeof window !== "undefined" &&
  window.matchMedia &&
  window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Idle countdown for the current turn. The server auto-plays an AFK player's
 * turn when this hits 0, so a backgrounded client can't freeze the campaign.
 * `skew` (server_now - clientNow) corrects the player's own clock drift. */
function RkTurnTimer({ deadline, skew }: { deadline: number; skew: number }) {
  const [, tick] = useState(0);
  useEffect(() => {
    const id = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(id);
  }, []);
  const remain = Math.max(0, Math.ceil(deadline - (Date.now() / 1000 + skew)));
  if (remain > 30) return null; // only surface the clock once it matters
  return <span className={`rk-turn-timer ${remain <= 10 ? "danger" : ""}`}>⏳ {remain}s</span>;
}

export function Risk({ session, onBack }: { session: Session; onBack: () => void }) {
  const [stake, setStake] = useState("1000");
  const [joined, setJoined] = useState(false);
  const [state, setState] = useState<RiskState | null>(null);
  const [error, setError] = useState("");

  // Selection / action-bar state.
  const [source, setSource] = useState<string | null>(null);
  const [target, setTarget] = useState<string | null>(null);
  const [placeAmt, setPlaceAmt] = useState<Amount>(1);
  const [dice, setDice] = useState(1);
  const [moveN, setMoveN] = useState(1);
  const [occupyN, setOccupyN] = useState(1);
  const [logOpen, setLogOpen] = useState(true);

  // Battle theatre.
  const [battle, setBattle] = useState<Battle | null>(null);
  const lastBattleRef = useRef<string>("");
  const reduced = useMemo(prefersReducedMotion, []);

  const syncWallet = useWalletSync();
  const wsRef = useRef<WebSocket | null>(null);
  const settledRef = useRef(false);

  const rc = useReconnect(() => connect(), () => setJoined(false));

  function send(obj: unknown) {
    if (state?.spectator) return; // spectators are read-only
    wsRef.current?.send(JSON.stringify(obj));
  }

  function resetSelection() {
    setSource(null);
    setTarget(null);
    setDice(1);
    setMoveN(1);
  }

  function connect(spectate = false) {
    const s = parseInt(stake, 10);
    if (!spectate && (!Number.isFinite(s) || s <= 0)) {
      setError("Enter a positive stake.");
      return;
    }
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/risk`);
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
      const data = JSON.parse(ev.data) as RiskState | { type: "error"; error: string };
      rc.onMessage(data);
      if ("type" in data && data.type === "error") {
        setError(data.error);
        return;
      }
      setError("");
      const next = data as RiskState;
      // Wallet pill: your stake is at risk until the campaign settles. Spectators
      // (and anyone not seated) have nothing on the line.
      if (!isLobby(next)) {
        const settle = next.settle ?? null;
        const seated = !next.spectator && next.players.some((p) => p.pid === next.you);
        syncWallet(
          seated && next.phase !== "gameover" && !settle ? -(next.stake ?? 0) : null,
          settle?.audit_id ?? (next.phase === "gameover" ? "over" : null),
        );
      }
      setState(next);
      if (!isLobby(next)) handleGameUpdate(next);
    };
    ws.onclose = () => {
      wsRef.current = null;
      if (!rc.onClose()) setJoined(false);
    };
    ws.onerror = () => setError("Connection error");
  }

  function handleGameUpdate(next: GameState) {
    // New battle -> play theatre.
    if (next.last_battle) {
      const sig = JSON.stringify(next.last_battle);
      if (sig !== lastBattleRef.current) {
        lastBattleRef.current = sig;
        if (reduced) {
          setBattle(null);
        } else {
          setBattle(next.last_battle);
        }
      }
    }
    // Settle celebration (once).
    if (next.winner && next.settle && !settledRef.current) {
      settledRef.current = true;
      const won = next.settle.outcome === "win";
      celebrate(won ? true : next.settle.net < 0 ? false : null);
    }
    // Clear stale selection when turn / phase changes hands.
    if (!next.your_turn) resetSelection();
  }

  // Auto-dismiss battle theatre.
  useEffect(() => {
    if (!battle) return;
    const t = setTimeout(() => setBattle(null), 1200);
    return () => clearTimeout(t);
  }, [battle]);

  // Leave on unmount.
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
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Occupy slider bounds. Hoisted above the splash/lobby early-returns —
  // hooks must run on every render or React loses its hook ordering the
  // moment the game starts (rules-of-hooks).
  const pendingOccupy = state && !isLobby(state) ? state.pending_occupy : null;
  useEffect(() => {
    if (pendingOccupy) setOccupyN(pendingOccupy.min);
  }, [pendingOccupy?.frm, pendingOccupy?.to, pendingOccupy?.min]);

  function leaveGame() {
    rc.markLeaving();
    try {
      wsRef.current?.send(JSON.stringify({ type: "leave" })); // raw — works for spectators too
      wsRef.current?.close();
    } catch {
      /* ignore */
    }
    onBack();
  }

  // ── pre-join splash ──────────────────────────────────────────────────────
  if (!joined || !state) {
    return (
      <div className="risk-game risk-game--splash">
        <div className="rk-ocean" aria-hidden="true" />
        <div className="rk-vignette" aria-hidden="true" />
        <div className="rk-lobby">
          <div className="rk-lobby-card">
            <div className="rk-title-wrap">
              <h1 className="rk-title">RISK</h1>
              <p className="rk-subtitle">World Conquest</p>
            </div>
            <p className="rk-rules">
              Ante into a winner-take-all campaign. Add AI generals, then conquer the globe — 42 territories,
              6 continents, one victor.
            </p>
            <label className="rk-field">
              Stake (Bucks)
              <input type="number" value={stake} onChange={(e) => setStake(e.target.value)} />
            </label>
            <button className="rk-btn rk-btn--primary rk-start" onClick={() => connect(false)}>
              Enter War Room
            </button>
            <button className="rk-btn rk-btn--ghost" onClick={() => connect(true)}>
              👁 Spectate a campaign
            </button>
            <button className="rk-btn rk-btn--link" onClick={onBack}>
              ← Back
            </button>
            {error && <p className="rk-error">⚠️ {error}</p>}
          </div>
        </div>
      </div>
    );
  }

  // ── lobby ──────────────────────────────────────────────────────────────
  if (isLobby(state)) {
    return (
      <div className="risk-game risk-game--splash">
        {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
        <div className="rk-ocean" aria-hidden="true" />
        <div className="rk-vignette" aria-hidden="true" />
        <Lobby
          state={state}
          session={session}
          onAddAi={() => send({ type: "addai" })}
          onRemoveAi={() => send({ type: "removeai" })}
          onStart={() => send({ type: "start" })}
          onLeave={leaveGame}
        />
        {error && <p className="rk-error rk-error--float">⚠️ {error}</p>}
      </div>
    );
  }

  // ── in-game ─────────────────────────────────────────────────────────────
  const g = state;
  const colorMap = buildColorMap(g.players.map((p) => p.pid));
  const current = g.players.find((p) => p.pid === g.current);
  const yourTurn = g.your_turn;
  const pending = g.pending_occupy;

  // Derive selectable set + dim flag per phase/selection.
  let selectable = new Set<string>();
  let dim = false;

  const myTerr = (slug: string) => g.territories[slug]?.owner === g.you;
  const enemyAdjOf = (slug: string) =>
    TERRITORIES[slug].adj.filter((nb) => g.territories[nb]?.owner !== g.you);

  if (yourTurn && !pending) {
    if (g.phase === "reinforce") {
      selectable = new Set(Object.keys(g.territories).filter(myTerr));
    } else if (g.phase === "attack") {
      if (!source) {
        // sources: own territory with >=2 armies that has an enemy neighbor.
        selectable = new Set(
          Object.keys(g.territories).filter(
            (s) => myTerr(s) && g.territories[s].armies >= 2 && enemyAdjOf(s).length > 0,
          ),
        );
      } else {
        selectable = new Set(enemyAdjOf(source));
        dim = true;
      }
    } else if (g.phase === "fortify") {
      if (!source) {
        selectable = new Set(
          Object.keys(g.territories).filter((s) => myTerr(s) && g.territories[s].armies >= 2),
        );
      } else {
        // connected owned territories (BFS through own land).
        selectable = connectedOwned(g, source);
        dim = true;
      }
    }
  }

  function connectedOwned(gs: GameState, from: string): Set<string> {
    const out = new Set<string>();
    const seen = new Set<string>([from]);
    const stack = [from];
    while (stack.length) {
      const cur = stack.pop()!;
      for (const nb of TERRITORIES[cur].adj) {
        if (seen.has(nb)) continue;
        if (gs.territories[nb]?.owner !== gs.you) continue;
        seen.add(nb);
        out.add(nb);
        stack.push(nb);
      }
    }
    return out;
  }

  function handlePick(slug: string) {
    if (!yourTurn || pending) return;
    if (g.phase === "reinforce") {
      const max = g.your_pool;
      const n = placeAmt === "all" ? max : Math.min(placeAmt, max);
      if (n > 0) send({ type: "place", territory: slug, n });
      return;
    }
    if (g.phase === "attack") {
      if (source === slug) {
        resetSelection();
      } else if (!source) {
        setSource(slug);
        setTarget(null);
      } else {
        setTarget(slug);
        // default dice = min(3, armies-1)
        const cap = Math.min(3, g.territories[source].armies - 1);
        setDice(Math.max(1, cap));
      }
      return;
    }
    if (g.phase === "fortify") {
      if (source === slug) {
        resetSelection();
      } else if (!source) {
        setSource(slug);
        setTarget(null);
      } else {
        setTarget(slug);
        setMoveN(1);
      }
    }
  }

  const phaseLabel =
    g.phase === "reinforce" ? "Reinforce" : g.phase === "attack" ? "Attack" : g.phase === "fortify" ? "Fortify" : "Game Over";

  const flashSlug = battle?.conquered ? battle.to : null;

  return (
    <div className="risk-game">
      {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
      <div className="rk-ocean" aria-hidden="true" />
      <div className="rk-vignette" aria-hidden="true" />

      <WorldMap
        state={g}
        colorMap={colorMap}
        selectable={selectable}
        selectedSource={source}
        selectedTarget={target}
        dimNonInteractive={dim}
        flashSlug={flashSlug}
        onPick={handlePick}
      />

      {/* Top bar */}
      <div className="rk-topbar">
        <div className="rk-phase-chip">
          <span className="rk-phase-name">{phaseLabel}</span>
          <span className="rk-turn">
            <span className="rk-turn-dot" style={{ background: playerColor(current ? colorMap[current.pid] : undefined) }} />
            {current ? (current.is_ai ? "🤖 " : "") + current.name : "—"}
            {yourTurn ? " (you)" : ""}
          </span>
        </div>
        <div className="rk-topbar-center">
          <ChipStack amount={g.pot} horizontal />
          <span className="rk-pot">Pot {g.pot.toLocaleString()}</span>
          {!g.spectator && g.turn_deadline && current && !current.is_ai && (
            <RkTurnTimer deadline={g.turn_deadline} skew={(g.server_now ?? 0) - Date.now() / 1000} />
          )}
        </div>
        <div className="rk-topbar-right">
          {g.spectator && <span className="rk-spectating-chip">👁 Spectating</span>}
          <span className="rk-turncount">Turn {g.turn_count}</span>
          <button className="rk-btn rk-btn--ghost rk-leave" onClick={leaveGame}>
            Leave
          </button>
        </div>
      </div>

      {/* Right rail */}
      <div className="rk-rail">
        <div className="rk-rail-players">
          {g.players.map((p) => (
            <div key={p.pid} className={`rk-rail-player ${p.pid === g.current ? "is-current" : ""} ${!p.alive ? "is-dead" : ""} ${p.left ? "is-left" : ""}`}>
              <span className="rk-rail-swatch" style={{ background: playerColor(colorMap[p.pid]) }} />
              <span className="rk-rail-name">
                {p.left ? "🚪 " : p.is_ai ? "🤖 " : ""}
                {p.name}
                {p.pid === g.you ? " (you)" : ""}
                {p.left ? " (left)" : ""}
              </span>
              <span className="rk-rail-stats">
                {!p.alive ? "☠" : `${p.territories}⬢ ${p.armies}⚔`}
              </span>
            </div>
          ))}
        </div>
        <div className={`rk-log ${logOpen ? "open" : ""}`}>
          <button className="rk-log-toggle" onClick={() => setLogOpen((o) => !o)}>
            Battle Log {logOpen ? "▾" : "▸"}
          </button>
          {logOpen && (
            <ul className="rk-log-list">
              {g.log.slice(-10).map((l, i) => (
                <li key={i}>{l}</li>
              ))}
            </ul>
          )}
        </div>
      </div>

      {/* Bottom action bar */}
      <div className="rk-actionbar">{renderActions()}</div>

      {battle && <BattleTheatre battle={battle} onDone={() => setBattle(null)} reducedMotion={reduced} />}

      {g.phase === "gameover" && g.winner && (
        <Victory
          state={g}
          colorMap={colorMap}
          onBack={leaveGame}
          onPlayAgain={() => send({ type: "back_to_lobby" })}
        />
      )}

      {error && <p className="rk-error rk-error--float">⚠️ {error}</p>}
    </div>
  );

  function renderActions() {
    if (g.phase === "gameover") return null;

    if (g.spectator) {
      return (
        <div className="rk-waiting">
          👁 Spectating — {current ? (current.is_ai ? "🤖 " : "") + current.name : "a general"} is commanding.
        </div>
      );
    }

    if (!yourTurn) {
      return (
        <div className="rk-waiting">
          <span className="rk-spinner" aria-hidden="true" />
          Waiting for {current ? (current.is_ai ? "🤖 " : "") + current.name : "opponent"}…
        </div>
      );
    }

    // Pending occupy (overrides phase UI).
    if (pending) {
      return (
        <div className="rk-act">
          <span className="rk-act-label">
            Occupy {TERRITORIES[pending.to]?.name}
          </span>
          <input
            className="rk-slider"
            type="range"
            min={pending.min}
            max={pending.max}
            value={occupyN}
            onChange={(e) => setOccupyN(parseInt(e.target.value, 10))}
          />
          <span className="rk-act-num">{occupyN}</span>
          <button
            className="rk-btn rk-btn--primary"
            onClick={() => {
              send({ type: "occupy", n: occupyN });
            }}
          >
            Move in
          </button>
        </div>
      );
    }

    if (g.phase === "reinforce") {
      return (
        <div className="rk-act">
          <span className="rk-act-label">Reinforcements: {g.your_pool}</span>
          <div className="rk-stepper">
            {(["1", "5", "all"] as const).map((opt) => {
              const val: Amount = opt === "all" ? "all" : (parseInt(opt, 10) as Amount);
              return (
                <button
                  key={opt}
                  className={`rk-step ${placeAmt === val ? "active" : ""}`}
                  onClick={() => setPlaceAmt(val)}
                >
                  {opt === "all" ? "All" : opt}
                </button>
              );
            })}
          </div>
          <span className="rk-act-hint">Click a glowing territory to deploy.</span>
        </div>
      );
    }

    if (g.phase === "attack") {
      const canAttack = source && target;
      const maxDice = source ? Math.min(3, g.territories[source].armies - 1) : 1;
      return (
        <div className="rk-act">
          {!source && <span className="rk-act-hint">Pick a territory to attack from (2+ armies).</span>}
          {source && !target && (
            <span className="rk-act-hint">From <b>{TERRITORIES[source].name}</b> — pick an adjacent enemy.</span>
          )}
          {canAttack && (
            <>
              <span className="rk-act-label">
                {TERRITORIES[source!].name} → {TERRITORIES[target!].name}
              </span>
              <div className="rk-stepper">
                {[1, 2, 3].map((d) => (
                  <button
                    key={d}
                    className={`rk-step ${dice === d ? "active" : ""}`}
                    disabled={d > maxDice}
                    onClick={() => setDice(d)}
                  >
                    🎲{d}
                  </button>
                ))}
              </div>
              <button
                className="rk-btn rk-btn--danger"
                onClick={() => {
                  send({ type: "attack", frm: source, to: target, dice });
                }}
              >
                ⚔ Attack
              </button>
            </>
          )}
          <button className="rk-btn rk-btn--ghost" onClick={() => send({ type: "end_attack" })}>
            End attacks
          </button>
        </div>
      );
    }

    if (g.phase === "fortify") {
      const canFortify = source && target;
      const maxMove = source ? g.territories[source].armies - 1 : 1;
      return (
        <div className="rk-act">
          {!source && <span className="rk-act-hint">Pick a source territory (2+ armies).</span>}
          {source && !target && (
            <span className="rk-act-hint">From <b>{TERRITORIES[source].name}</b> — pick a connected territory.</span>
          )}
          {canFortify && (
            <>
              <span className="rk-act-label">
                {TERRITORIES[source!].name} → {TERRITORIES[target!].name}
              </span>
              <input
                className="rk-slider"
                type="range"
                min={1}
                max={Math.max(1, maxMove)}
                value={Math.min(moveN, maxMove)}
                onChange={(e) => setMoveN(parseInt(e.target.value, 10))}
              />
              <span className="rk-act-num">{Math.min(moveN, maxMove)}</span>
              <button
                className="rk-btn rk-btn--primary"
                onClick={() => {
                  send({ type: "fortify", frm: source, to: target, n: Math.min(moveN, maxMove) });
                }}
              >
                Fortify
              </button>
            </>
          )}
          <button className="rk-btn rk-btn--ghost" onClick={() => send({ type: "end_turn" })}>
            End turn
          </button>
        </div>
      );
    }
    return null;
  }
}
