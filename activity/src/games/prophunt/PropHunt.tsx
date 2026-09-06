import { useCallback, useEffect, useRef, useState } from "react";
import Phaser from "phaser";
import type { Session } from "../../discord";
import { celebrate } from "../../effects";
import { playSound } from "../../sounds";
import { suspendThemeFx } from "../../themeFx";
import { Avatar } from "../../components/Avatar";
import { PropHuntScene, VIEW_W, VIEW_H } from "./scene";
import {
  type PropHuntState, type PropHuntSnapshot, type PropHuntLobby,
  isLobby, KINDS, KIND_EMOJI,
} from "./types";
import { useWalletSync } from "../../walletSync";
import { useReconnect } from "../../components/useReconnect";
import { ReconnectOverlay } from "../../components/ReconnectOverlay";
import { InviteButton } from "../../components/InviteButton";
import "./prophunt.css";

const PHASE_LABEL: Record<string, string> = {
  hiding: "Hiding", hunting: "Hunting", intermission: "Round break", over: "Over",
};

export function PropHunt({ session, onBack }: { session: Session; onBack: () => void }) {
  const [stake, setStake] = useState("1000");
  const [joined, setJoined] = useState(false);
  const [asSpectator, setAsSpectator] = useState(false);
  const [st, setSt] = useState<PropHuntState | null>(null);
  const [started, setStarted] = useState(false);
  const [error, setError] = useState("");
  const [huntFlash, setHuntFlash] = useState(false);
  const prevPhaseRef = useRef<string | null>(null);

  const syncWallet = useWalletSync();
  const wsRef = useRef<WebSocket | null>(null);
  const snapRef = useRef<PropHuntSnapshot | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const overSoundRef = useRef(false);

  const rc = useReconnect(() => connect(asSpectator), () => setJoined(false));

  const sendInput = useCallback((move: [number, number], aim: number | null) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      const msg: Record<string, unknown> = { type: "input", move };
      if (aim != null) msg.aim = aim;
      ws.send(JSON.stringify(msg));
    }
  }, []);
  const sendShoot = useCallback((object_id: string) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) { playSound("click"); ws.send(JSON.stringify({ type: "shoot", object_id })); }
  }, []);

  function send(o: unknown) {
    if ((st as PropHuntSnapshot | null)?.spectator) return;
    wsRef.current?.send(JSON.stringify(o));
  }

  function connect(spectate = false) {
    if (wsRef.current) return;
    const a = parseInt(stake, 10);
    if (!spectate && (!Number.isFinite(a) || a <= 0)) { setError("Enter a positive buy-in."); return; }
    setAsSpectator(spectate);
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/prophunt`);
    wsRef.current = ws;
    ws.onopen = () => {
      const join: Record<string, unknown> = { type: "join", name: session.username };
      if (spectate) join.spectate = true;
      else join.stake = a;
      if (session.mock) join.user_id = session.userId;
      else join.token = session.accessToken;
      ws.send(JSON.stringify(join));
      setJoined(true);
    };
    ws.onmessage = (ev) => {
      const data = JSON.parse(ev.data);
      rc.onMessage(data);
      if (data.type === "error") { setError(data.error); return; }
      setError("");
      const next = data as PropHuntState;
      if (!isLobby(next)) {
        snapRef.current = next;
        if (!started) setStarted(true);
        if (next.phase === "over" && !overSoundRef.current) {
          overSoundRef.current = true;
          const won = next.settle ? next.settle.net > 0 : false;
          playSound(won ? "bigwin" : "flip");
          if (!next.spectator) celebrate(won);
        }
        // Wallet pill: your buy-in is at risk until the match settles. Spectators
        // (you == null / spectator flag) have nothing on the line.
        const settle = next.settle ?? null;
        const seated = !next.spectator && next.you != null;
        syncWallet(
          seated && next.phase !== "over" && !settle ? -(next.stake ?? 0) : null,
          settle?.audit_id ?? (next.phase === "over" ? "over" : null),
        );
      }
      setSt(next);
    };
    ws.onclose = () => { wsRef.current = null; if (!rc.onClose()) setJoined(false); };
    ws.onerror = () => setError("Connection error");
  }

  useEffect(() => {
    return () => {
      rc.markLeaving();
      try { wsRef.current?.send(JSON.stringify({ type: "leave" })); wsRef.current?.close(); } catch { /* ignore */ }
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // "Lights out!" sting when the hide phase ends and the hunt begins.
  const curPhase = st && !isLobby(st) ? (st as PropHuntSnapshot).phase : null;
  useEffect(() => {
    if (curPhase && prevPhaseRef.current === "hiding" && curPhase === "hunting") {
      setHuntFlash(true);
      playSound("flip");
      const t = setTimeout(() => setHuntFlash(false), 1600);
      prevPhaseRef.current = curPhase;
      return () => clearTimeout(t);
    }
    if (curPhase) prevPhaseRef.current = curPhase;
  }, [curPhase]);

  useEffect(() => {
    if (!started || !containerRef.current) return;
    suspendThemeFx(true);
    const scene = new PropHuntScene(() => snapRef.current, sendInput, sendShoot);
    const game = new Phaser.Game({
      type: Phaser.AUTO,
      parent: containerRef.current,
      width: VIEW_W,
      height: VIEW_H,
      backgroundColor: "#171b24",
      scale: { mode: Phaser.Scale.FIT, autoCenter: Phaser.Scale.CENTER_BOTH },
      scene,
    });
    return () => { game.destroy(true); suspendThemeFx(false); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [started]);

  // ── pre-join ────────────────────────────────────────────────────────────
  if (!joined || !st) {
    return (
      <div className="center ph-lobby">
        <h1 className="ph-title">🎭 HIDE &amp; HUNT</h1>
        <p className="muted ph-howto">
          A furnished-room prop hunt. Each round the room splits into two teams —
          and you swap sides next round.
        </p>
        <ul className="ph-rules">
          <li>📦 <b>Props</b> disguise as furniture and hide among the decoys. Move with WASD — but <b>moving is the tell</b>. You're forced to <b>taunt</b> every ~25s, pinging your spot. Score for every second you survive.</li>
          <li>🔫 <b>Hunters</b> roam with HP and click furniture to shoot. Tag a prop to score — but shooting an <b>innocent decoy hurts you</b>. Run out of HP and you're out.</li>
          <li>💰 Everyone antes the buy-in; the pot is <b>split by score</b>, top scorer takes the biggest cut.</li>
        </ul>
        <p className="muted">Need bodies? Add 🤖 bots in the lobby — they play both sides but never take the pot.</p>
        <p className="muted">Joining as <b>{session.username}</b>.</p>
        <div className="ph-actions">
          <label className="muted">Buy-in <input type="number" value={stake} onChange={(e) => setStake(e.target.value)} style={{ width: 110 }} /></label>
        </div>
        <div className="ph-actions">
          <button className="ph-primary" onClick={() => connect(false)}>Join the room</button>
          <button onClick={() => connect(true)}>👁 Spectate</button>
          <button onClick={onBack}>← Back</button>
        </div>
        {error && <p className="muted">⚠️ {error}</p>}
      </div>
    );
  }

  // ── lobby ─────────────────────────────────────────────────────────────
  if (isLobby(st)) {
    const lob = st as PropHuntLobby;
    const av = lob.avatars ?? {};
    const spectating = lob.spectator || asSpectator;
    return (
      <div className="ph-lobby-room">
        {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
        <header className="ph-topbar">
          <button onClick={onBack}>← Leave</button>
          <h1 className="ph-title ph-title-sm">🎭 Hide &amp; Hunt</h1>
          <span className="ph-round">Buy-in {lob.stake.toLocaleString()} · {lob.seats.length}/{lob.max_seats}</span>
        </header>
        <div className="ph-lobby-body">
          <p className="muted">{spectating ? "You're spectating." : "Gather players or add bots, then start. You'll be split into props vs hunters."}</p>
          <div className="ph-seatgrid">
            {lob.seats.map((s) => (
              <div key={s.pid} className={`ph-seat ${s.is_ai ? "bot" : ""} ${s.pid === lob.you ? "me" : ""}`}>
                <Avatar url={s.uid != null && s.uid !== 0 ? av[String(s.uid)] : undefined} name={s.name} size={34} />
                <span className="ph-seat-name">{s.name}</span>
              </div>
            ))}
          </div>
          {!spectating && (
            <div className="ph-actions">
              <button onClick={() => send({ type: "addbot" })} disabled={lob.seats.length >= lob.max_seats}>➕ Add bot</button>
              <button onClick={() => send({ type: "removebot" })}>➖ Remove bot</button>
              <button onClick={() => send({ type: "fillbots", count: lob.max_seats })}>🤖 Fill to {lob.max_seats}</button>
              <button className="ph-primary" disabled={!lob.can_start} onClick={() => { playSound("click"); send({ type: "start" }); }}>
                ▶ Start round
              </button>
            </div>
          )}
          {!lob.can_start && !spectating && <p className="muted">Need at least 2 players to start.</p>}
          <InviteButton session={session} />
          <p className="muted ph-note">{lob.human_count} human{lob.human_count === 1 ? "" : "s"} · pot will be {(lob.stake * lob.human_count).toLocaleString()} Bucks (humans only ante).</p>
        </div>
        {error && <p className="muted">⚠️ {error}</p>}
      </div>
    );
  }

  // ── in-match ───────────────────────────────────────────────────────────
  const snap = st as PropHuntSnapshot;
  const over = snap.phase === "over";
  const team = snap.your_team;
  const out = !!snap.you_out;
  const remain = Math.ceil(snap.phase_remaining ?? 0);
  const av = snap.avatars ?? {};
  const ranks = over ? snap.scores : [];

  return (
    <div className="ph">
      {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
      <header className="ph-topbar">
        <button onClick={onBack}>← Leave</button>
        <h1 className="ph-title ph-title-sm">🎭 Hide &amp; Hunt</h1>
        <span className="ph-round">
          R{snap.round_no}/{snap.total_rounds} · {PHASE_LABEL[snap.phase] ?? snap.phase} {remain > 0 ? `${remain}s` : ""}
          {" · "}💰 {(snap.pot ?? 0).toLocaleString()} · 📦 {snap.found_count}/{snap.prop_count} found
        </span>
      </header>

      <div className="ph-stage">
        <div ref={containerRef} className="ph-canvas" />

        {!over && (
          <div className="ph-hud">
            {snap.spectator ? (
              <div className="ph-hud-pill">👁 Spectating</div>
            ) : out ? (
              <div className="ph-hud-pill ph-out">💀 Out this round — spectating</div>
            ) : team === "prop" ? (
              <>
                <div className="ph-hud-pill ph-prop">📦 PROP · blend in! {snap.your_disguise ? KIND_EMOJI[snap.your_disguise] : ""}</div>
                <div className="ph-hud-pill">⭐ {snap.your_score ?? 0}</div>
              </>
            ) : (
              <>
                <div className="ph-hud-pill ph-hp">
                  <div className="ph-hp-bar"><div className={`ph-hp-fill ${(snap.your_hp ?? 0) <= 30 ? "low" : ""}`} style={{ width: `${snap.your_hp ?? 0}%` }} /></div>
                  <span>{snap.your_hp ?? 0} HP</span>
                </div>
                <div className="ph-hud-pill">🔫 HUNTER · click furniture</div>
              </>
            )}
          </div>
        )}

        {/* Prop disguise picker — free while hiding, cooldown'd mid-hunt */}
        {!over && !out && team === "prop" && (snap.phase === "hiding" || snap.phase === "hunting") && !snap.spectator && (
          <div className="ph-disguise">
            <span className="muted">
              {snap.phase === "hiding"
                ? "Disguise:"
                : (snap.your_disguise_cd ?? 0) > 0 ? `Re-disguise ${Math.ceil(snap.your_disguise_cd ?? 0)}s` : "Morph:"}
            </span>
            {KINDS.map((kk) => (
              <button key={kk} className={`ph-dz ${snap.your_disguise === kk ? "on" : ""}`} title={kk}
                disabled={snap.phase === "hunting" && (snap.your_disguise_cd ?? 0) > 0}
                onClick={() => { playSound("click"); send({ type: "disguise", kind: kk }); }}>
                {KIND_EMOJI[kk]}
              </button>
            ))}
          </div>
        )}

        {/* Hide phase: hunters are sealed out behind the door; props get a hint. */}
        {snap.phase === "hiding" && !over && !snap.spectator && !out && team === "hunter" && (
          <div className="ph-prep" role="status" aria-label="Hunters waiting">
            <div className="ph-prep-eye">🙈</div>
            <h2>Eyes shut, hunter.</h2>
            <p>The props are scrambling for cover behind the door. The lights cut out and the hunt begins in…</p>
            <div className="ph-prep-count">{remain}</div>
            <p className="ph-prep-tip">🔦 Ready your flashlight — watch for furniture that <i>shifts</i>.</p>
          </div>
        )}
        {snap.phase === "hiding" && !over && !snap.spectator && !out && team === "prop" && (
          <div className="ph-prep-hint">🕯️ Pick your spot — the hunters are blind until the lights drop ({remain}s).</div>
        )}

        {huntFlash && (
          <div className={`ph-flash ${team === "hunter" ? "hunter" : "prop"}`}>
            {team === "hunter" ? "🔦 LIGHTS OUT — HUNT!" : "🫥 FREEZE — THEY'RE COMING!"}
          </div>
        )}

        {snap.phase === "intermission" && !over && (
          <div className="ph-banner">Round over — swapping teams… {remain}s</div>
        )}

        {over && (
          <div className="ph-overlay" role="dialog" aria-label="Match over">
            <div className="ph-result-card">
              <h2>🎭 Match over</h2>
              {snap.settle && (
                <p className={snap.settle.net >= 0 ? "ph-net-win" : "ph-net-loss"}>
                  You {snap.settle.net >= 0 ? "won" : "lost"} {Math.abs(snap.settle.net).toLocaleString()} Bucks
                  {snap.settle.outcome === "win" ? " — top score!" : ""}.
                </p>
              )}
              <ol className="ph-ranks">
                {ranks.slice(0, 8).map((r, i) => (
                  <li key={r.pid} className={r.pid === snap.you ? "me" : ""}>
                    <span className="rank">#{i + 1}</span>
                    <Avatar url={r.uid != null && r.uid !== 0 ? av[String(r.uid)] : undefined} name={r.name} size={20} />
                    <span className="who">{r.name}</span>
                    <span className="score">{r.score} pts</span>
                  </li>
                ))}
              </ol>
              <div className="ph-actions">
                {!snap.spectator && (
                  <button className="ph-primary" onClick={() => { playSound("click"); send({ type: "back_to_lobby" }); }}>
                    ↩ Play again (same group)
                  </button>
                )}
                <button onClick={onBack}>← Leave</button>
              </div>
            </div>
          </div>
        )}
      </div>

      {!over && !snap.spectator && (
        <p className="ph-help">
          WASD/arrows move. {team === "hunter"
            ? "🔦 The room's dark — sweep your flashlight (mouse) and watch for furniture that shifts. Click to shoot; wrong guesses cost HP."
            : "Freeze to blend; creeping kicks up a shimmer hunters can spot. Morph into a nearby prop to throw them off."}
        </p>
      )}
      {error && <p className="muted">⚠️ {error}</p>}
    </div>
  );
}
