import { useCallback, useEffect, useRef, useState } from "react";
import Phaser from "phaser";
import type { Session } from "../../discord";
import { celebrate } from "../../effects";
import { playSound } from "../../sounds";
import { suspendThemeFx } from "../../themeFx";
import { Avatar } from "../../components/Avatar";
import { RoyaleScene, VIEW } from "./scene";
import {
  type RoyaleState, type RoyaleSnapshot, type RoyaleLobby, type Intent,
  isLobby, WEAPON_NAMES, WEAPON_EMOJI,
} from "./types";
import { useWalletSync } from "../../walletSync";
import { useReconnect } from "../../components/useReconnect";
import { ReconnectOverlay } from "../../components/ReconnectOverlay";
import { InviteButton } from "../../components/InviteButton";
import "./royale.css";

export function Royale({ session, onBack }: { session: Session; onBack: () => void }) {
  const [stake, setStake] = useState("1000");
  const [joined, setJoined] = useState(false);
  const [asSpectator, setAsSpectator] = useState(false);
  const [st, setSt] = useState<RoyaleState | null>(null);
  const [started, setStarted] = useState(false);
  const [error, setError] = useState("");

  const syncWallet = useWalletSync();
  const wsRef = useRef<WebSocket | null>(null);
  const snapRef = useRef<RoyaleSnapshot | null>(null); // fed to the Phaser scene at 60fps
  const containerRef = useRef<HTMLDivElement>(null);
  const overSoundRef = useRef(false);

  const rc = useReconnect(() => connect(asSpectator), () => setJoined(false));

  const sendInput = useCallback((i: Intent) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: "input", move: i.move, aim: i.aim, firing: i.firing, dash: i.dash }));
    }
  }, []);

  function send(o: unknown) {
    if ((st as RoyaleState | null) && (st as RoyaleSnapshot).spectator) return;
    wsRef.current?.send(JSON.stringify(o));
  }

  function connect(spectate = false) {
    if (wsRef.current) return;
    const a = parseInt(stake, 10);
    if (!spectate && (!Number.isFinite(a) || a <= 0)) {
      setError("Enter a positive buy-in.");
      return;
    }
    setAsSpectator(spectate);
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/royale`);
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
      const next = data as RoyaleState;
      if (!isLobby(next)) {
        snapRef.current = next;
        if (!started) setStarted(true);
        if (next.phase === "over" && !overSoundRef.current) {
          overSoundRef.current = true;
          const iWon = next.placement === 1 && !next.you_dead;
          playSound(iWon ? "bigwin" : "flip");
          if (!next.spectator) celebrate(iWon);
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

  // Mount the Phaser arena once the match has begun; keep it alive under the
  // results overlay so the final frame stays visible.
  useEffect(() => {
    if (!started || !containerRef.current) return;
    suspendThemeFx(true);
    const scene = new RoyaleScene(() => snapRef.current, sendInput);
    const game = new Phaser.Game({
      type: Phaser.AUTO,
      parent: containerRef.current,
      width: VIEW,
      height: VIEW,
      backgroundColor: "#12161f",
      scale: { mode: Phaser.Scale.FIT, autoCenter: Phaser.Scale.CENTER_BOTH },
      scene,
    });
    return () => { game.destroy(true); suspendThemeFx(false); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [started]);

  // ── pre-join ────────────────────────────────────────────────────────────
  if (!joined || !st) {
    return (
      <div className="center ro-lobby">
        <h1 className="ro-title">🔫 BUCKS ROYALE</h1>
        <p className="muted ro-howto">
          Drop into the arena with up to <b>20 fighters</b>. Move, aim and blast —
          grab weapon &amp; heal crates, stay inside the closing storm, and be the
          <b> last one standing</b>.
        </p>
        <ul className="ro-rules">
          <li>🕹️ <b>Move</b> WASD / arrows · <b>Aim &amp; fire</b> with the mouse · <b>Dash</b> Space/Shift</li>
          <li>🟣 The <b>storm ring</b> shrinks — outside it you take damage</li>
          <li>📦 Run over crates for <b>SMG / Shotgun / Rifle</b> or a <b>heal</b></li>
          <li>💰 Everyone antes the buy-in; the <b>winner takes the whole pot</b></li>
        </ul>
        <p className="muted">Short on players? Toggle in <b>AI bots</b> to fill the lobby. Bots fight but never take the pot — it goes to the best-finishing human.</p>
        <p className="muted">Joining as <b>{session.username}</b>.</p>
        <div className="ro-actions">
          <label className="muted">Buy-in <input type="number" value={stake} onChange={(e) => setStake(e.target.value)} style={{ width: 110 }} /></label>
        </div>
        <p className="muted ro-buyin-note">The first fighter sets the buy-in; later fighters match it.</p>
        <div className="ro-actions">
          <button className="ro-primary" onClick={() => connect(false)}>Enter the arena</button>
          <button onClick={() => connect(true)}>👁 Spectate</button>
          <button onClick={onBack}>← Back</button>
        </div>
        {error && <p className="muted">⚠️ {error}</p>}
      </div>
    );
  }

  // ── lobby ─────────────────────────────────────────────────────────────
  if (isLobby(st)) {
    const lob = st as RoyaleLobby;
    const av = lob.avatars ?? {};
    const spectating = lob.spectator || asSpectator;
    return (
      <div className="ro-lobby-room">
        {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
        <header className="ro-topbar">
          <button onClick={onBack}>← Leave</button>
          <h1 className="ro-title ro-title-sm">🔫 Bucks Royale</h1>
          <span className="ro-round">Buy-in {lob.stake.toLocaleString()} · {lob.seats.length}/{lob.max_seats}</span>
        </header>
        <div className="ro-lobby-body">
          <p className="muted">Waiting in the drop zone. {spectating ? "You're spectating." : "Grab friends or fill with bots, then drop in."}</p>
          <div className="ro-seatgrid">
            {lob.seats.map((s) => (
              <div key={s.pid} className={`ro-seat ${s.is_ai ? "bot" : ""} ${s.pid === lob.you ? "me" : ""}`}>
                <Avatar url={s.uid != null && s.uid !== 0 ? av[String(s.uid)] : undefined} name={s.name} size={34} />
                <span className="ro-seat-name">{s.name}</span>
              </div>
            ))}
          </div>
          {!spectating && (
            <div className="ro-actions">
              <button onClick={() => send({ type: "addbot" })} disabled={lob.seats.length >= lob.max_seats}>➕ Add bot</button>
              <button onClick={() => send({ type: "removebot" })}>➖ Remove bot</button>
              <button onClick={() => send({ type: "fillbots", count: lob.max_seats })}>🤖 Fill to {lob.max_seats}</button>
              <button className="ro-primary" disabled={!lob.can_start} onClick={() => { playSound("click"); send({ type: "start" }); }}>
                🚀 Drop in
              </button>
            </div>
          )}
          {!lob.can_start && !spectating && <p className="muted">Need at least 2 fighters to drop in.</p>}
          <InviteButton session={session} />
          <p className="muted ro-buyin-note">{lob.human_count} human{lob.human_count === 1 ? "" : "s"} · pot will be {(lob.stake * lob.human_count).toLocaleString()} Bucks (humans only ante).</p>
        </div>
        {error && <p className="muted">⚠️ {error}</p>}
      </div>
    );
  }

  // ── in-match (Phaser arena + HUD) ───────────────────────────────────────
  const snap = st as RoyaleSnapshot;
  const me = snap.you;
  const mine = me != null ? snap.players[me] : null;
  const alive = !!mine && mine[5] === 1;
  const weapon = mine ? WEAPON_NAMES[mine[4]] ?? "Pistol" : "";
  const weaponEmoji = mine ? WEAPON_EMOJI[mine[4]] ?? "🔫" : "";
  const hp = mine ? Math.max(0, Math.round(mine[3])) : 0;
  const over = snap.phase === "over";
  const humanCount = snap.bots.filter((b) => b === 0).length; // real players in the match

  // Final standings (best first) for the results overlay.
  const ranks = over
    ? snap.names.map((name, i) => ({
        name, i, uid: snap.uids[i], bot: snap.bots[i] === 1,
        placement: snap.placements[i] ?? 99, kills: snap.kills[i] ?? 0,
      })).sort((a, b) => a.placement - b.placement)
    : [];
  const av = snap.avatars ?? {};

  return (
    <div className="ro">
      {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}
      <header className="ro-topbar">
        <button onClick={onBack}>← Leave</button>
        <h1 className="ro-title ro-title-sm">🔫 Bucks Royale</h1>
        <span className="ro-round">💰 {(snap.pot ?? 0).toLocaleString()} · 🫧 {snap.alive_count} left</span>
      </header>

      <div className="ro-stage">
        <div ref={containerRef} className="ro-canvas" />

        {!over && (snap.grace_remaining ?? 0) > 0 && (
          <div className="ro-getready">
            <div className="ro-getready-big">GET READY</div>
            <div className="ro-getready-sub">You're centred (▼) · grab loot · drop in {Math.ceil(snap.grace_remaining ?? 0)}…</div>
          </div>
        )}

        {!over && (
          <div className="ro-hud" aria-hidden={over}>
            {snap.spectator ? (
              <div className="ro-hud-pill">👁 Spectating · {snap.human_alive_count} humans left</div>
            ) : alive ? (
              <>
                <div className="ro-hud-pill ro-hp">
                  <div className="ro-hp-bar"><div className={`ro-hp-fill ${hp <= 30 ? "low" : ""}`} style={{ width: `${hp}%` }} /></div>
                  <span>{hp} HP</span>
                </div>
                <div className="ro-hud-pill">{weaponEmoji} {weapon}</div>
              </>
            ) : (
              <div className="ro-hud-pill ro-dead">💀 Eliminated — #{snap.placement ?? "?"}. Spectating…</div>
            )}
          </div>
        )}

        {over && (
          <div className="ro-overlay" role="dialog" aria-label="Match over">
            <div className="ro-result-card">
              <h2>{snap.placement === 1 && !snap.you_dead ? "🏆 Victory Royale!" : "Match over"}</h2>
              {!snap.spectator && (
                <p className="ro-place">
                  You placed <strong>#{snap.placement ?? "—"}</strong> of {snap.names.length}
                  {mine ? ` · ${snap.kills[me!] ?? 0} kills` : ""}.
                </p>
              )}
              {snap.settle && (
                humanCount < 2 ? (
                  <p className="ro-net-practice">Practice win — no Bucks at stake. The pot is live with 2+ human players.</p>
                ) : (
                  <p className={snap.settle.net >= 0 ? "ro-net-win" : "ro-net-loss"}>
                    You {snap.settle.net >= 0 ? "won" : "lost"} {Math.abs(snap.settle.net).toLocaleString()} Bucks.
                  </p>
                )
              )}
              <ol className="ro-ranks">
                {ranks.slice(0, 8).map((r) => (
                  <li key={r.i} className={r.i === me ? "me" : ""}>
                    <span className="rank">#{r.placement}</span>
                    <Avatar url={r.uid != null && r.uid !== 0 ? av[String(r.uid)] : undefined} name={r.name} size={20} />
                    <span className="who">{r.name}</span>
                    <span className="kills">{r.kills} K</span>
                  </li>
                ))}
              </ol>
              <div className="ro-actions">
                {!snap.spectator && (
                  <button className="ro-primary" onClick={() => { playSound("click"); send({ type: "back_to_lobby" }); }}>
                    ↩ Play again (same group)
                  </button>
                )}
                <button onClick={onBack}>Back to games</button>
              </div>
            </div>
          </div>
        )}
      </div>

      {!over && !snap.spectator && (
        <p className="ro-help">WASD/arrows move · mouse aims · click/hold to fire · Space dashes. Stay in the storm circle!</p>
      )}
      {error && <p className="muted">⚠️ {error}</p>}
    </div>
  );
}
