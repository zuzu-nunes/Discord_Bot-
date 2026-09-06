import { useCallback, useEffect, useRef, useState } from "react";
import type { Session } from "../../discord";
import { celebrate } from "../../effects";
import { useWalletSync } from "../../walletSync";
import { useReconnect } from "../../components/useReconnect";
import { ReconnectOverlay } from "../../components/ReconnectOverlay";
import { InviteButton } from "../../components/InviteButton";
import { playSound, playSoundThrottled } from "../../sounds";
import { suspendThemeFx } from "../../themeFx";
import { adminWhoami } from "../../api";
import { MarbleScene, type MarbleSnapshot, type Standing } from "./marbleScene";
import "./marble.css";

interface MarblePlayer { pid: string; name: string; wager: number; is_you: boolean; }
interface MarbleResult { pid: string; name: string; place: number; payout: number; net: number; wager: number; }
interface MarbleState {
  phase: "lobby" | "racing" | "over";
  you: string | null;
  spectator?: boolean;
  spectators?: string[];
  players: MarblePlayer[];
  min_players: number;
  max_players: number;
  stake?: number;
  // racing payload (mirrors MarbleSnapshot)
  course?: MarbleSnapshot["course"];
  paths?: Record<string, number[]>;
  finish_times?: Record<string, number>;
  racers?: MarbleSnapshot["racers"];
  start_at?: number;
  duration?: number;
  server_now?: number;
  // results
  order?: string[];
  results?: MarbleResult[];
  settle?: { net: number; place: number; audit_id?: string } | null;
  test?: boolean; // admin bot-only test race (no wager / payout)
}

const MEDAL = ["🥇", "🥈", "🥉"];
const COURSE_BLURB: Record<string, string> = {
  // standard — about a minute of racing
  drops: "a tower of drop shafts",
  bowl: "three spiral bowls",
  twist: "helix after helix",
  gauntlet: "bowls, bumpers, jumps — no let-up",
  crossroads: "five splits — sixteen ways down",
  cascade: "a staircase of five jumps",
  // mega — about two
  odyssey: "the grand tour — everything, three times over",
  spiral: "a corkscrew tower, coil after coil",
  labyrinth: "nine splits — pick a door and pray",
  skyfall: "eight launches and a stack of shafts",
};

export function MarbleRace({ session, onBack }: { session: Session; onBack: () => void }) {
  const [wager, setWager] = useState("100");
  const [joined, setJoined] = useState(false);
  const [st, setSt] = useState<MarbleState | null>(null);
  const [error, setError] = useState("");
  const [countdown, setCountdown] = useState<number | null>(null);
  const [isAdmin, setIsAdmin] = useState(false);
  const [standings, setStandings] = useState<Standing[]>([]);
  const [winner, setWinner] = useState<string | null>(null);
  const [testCourse, setTestCourse] = useState("");   // "" = random
  const [freeCam, setFreeCam] = useState(false);
  const [names, setNames] = useState(true);
  const wsRef = useRef<WebSocket | null>(null);
  const spectateRef = useRef(false);
  const testRef = useRef(false);
  const courseRef = useRef("");
  const settledRef = useRef(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const sceneRef = useRef<MarbleScene | null>(null);
  // Mirrors `freeCam` for the scene-mount effect, which must not re-run
  // (and rebuild the whole track) just because the camera mode changed.
  const freeCamRef = useRef(false);
  const namesRef = useRef(true);
  // start_at of the race the current scene was BUILT for (see the mount effect).
  const builtForRef = useRef<number | null>(null);
  const syncWallet = useWalletSync();

  const rc = useReconnect(() => connect(spectateRef.current, testRef.current), () => setJoined(false));

  function send(o: unknown) {
    if (st?.spectator) return;
    wsRef.current?.send(JSON.stringify(o));
  }

  function connect(spectate = false, test = false) {
    if (wsRef.current) return;
    spectateRef.current = spectate;
    testRef.current = test;
    const a = parseInt(wager, 10);
    if (!spectate && !test && (!Number.isFinite(a) || a < 0)) {
      setError("Enter a wager of 0 or more.");
      return;
    }
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/marble`);
    wsRef.current = ws;
    ws.onopen = () => {
      const join: Record<string, unknown> = { type: "join", name: session.username };
      if (test) { join.test = true; if (courseRef.current) join.course = courseRef.current; }
      else if (spectate) join.spectate = true;
      else join.wager = Math.max(0, a);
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
      const next = data as MarbleState;
      setSt(next);
      // Wallet: your wager is at risk once a race is on, until it settles.
      // Test races never touch the wallet.
      const settle = next.settle ?? null;
      if (!next.test) {
        const seated = !next.spectator && next.you != null;
        syncWallet(
          seated && next.phase === "racing" ? -(next.stake ?? 0) : null,
          settle?.audit_id ?? (next.phase === "over" ? "over" : null),
        );
      }
      if (next.phase === "racing" && st?.phase !== "racing") { setWinner(null); setStandings([]); }
      if (next.phase === "racing") settledRef.current = false;
      if (next.phase === "over" && next.settle && !settledRef.current) {
        settledRef.current = true;
        const n = next.settle.net;
        celebrate(n > 0 ? true : n < 0 ? false : null);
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
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Surface the admin-only TEST button (bot-only simulated race).
  useEffect(() => {
    let alive = true;
    adminWhoami().then((r) => { if (alive) setIsAdmin(!!r.is_admin); }).catch(() => {});
    return () => { alive = false; };
  }, []);

  // Mount / resync the Three.js race scene whenever a race is underway.
  useEffect(() => {
    const racing = (st?.phase === "racing" || st?.phase === "over")
      && st.course && st.paths && st.racers && st.start_at;
    if (!racing || !containerRef.current) {
      if (sceneRef.current) { sceneRef.current.dispose(); sceneRef.current = null; suspendThemeFx(false); }
      builtForRef.current = null;
      return;
    }
    const snap: MarbleSnapshot = {
      course: st.course!, paths: st.paths!, racers: st.racers!,
      finish_times: st.finish_times,
      start_at: st.start_at!, duration: st.duration ?? 0,
      server_now: st.server_now ?? Date.now() / 1000, you: st.you,
    };
    // A NEW RACE MEANS A NEW COURSE. The track mesh, spine, finish gate and
    // marbles are all built once in the constructor, and resync() only swaps the
    // playback data — so reusing the scene across races renders the PREVIOUS
    // course while playing this one's paths, i.e. marbles running down an
    // invisible track. start_at identifies the race; only a same-race update
    // (racing → over) may reuse the scene.
    if (!sceneRef.current || builtForRef.current !== snap.start_at) {
      sceneRef.current?.dispose();
      suspendThemeFx(true);
      sceneRef.current = new MarbleScene(containerRef.current, snap, {
        onStandings: setStandings,
        onWinner: (pid) => { setWinner(pid); playSound("bigwin"); },
        // "water" is a 2.5s running tap — eight of those layered is a mess
        onSplash: () => playSoundThrottled("swish", 200),
      });
      builtForRef.current = snap.start_at;
    } else {
      sceneRef.current.resync(snap);
    }
    sceneRef.current.setFreeCam(freeCamRef.current);
    sceneRef.current.setNames(namesRef.current);
  }, [st?.phase, st?.start_at]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => () => {
    sceneRef.current?.dispose(); sceneRef.current = null;
    builtForRef.current = null; suspendThemeFx(false);
  }, []);

  // Free cam: the director's-cut camera can't please everyone on a course that
  // folds back on itself, so C (or the button) hands it over. Both routes go
  // through here so the button label can't disagree with what the scene is doing.
  const toggleFreeCam = useCallback(() => {
    setFreeCam((on) => {
      const next = !on;
      freeCamRef.current = next;
      sceneRef.current?.setFreeCam(next);
      return next;
    });
  }, []);

  const toggleNames = useCallback(() => {
    setNames((on) => {
      const next = !on;
      namesRef.current = next;
      sceneRef.current?.setNames(next);
      return next;
    });
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      const t = document.activeElement;
      if (t instanceof HTMLInputElement || t instanceof HTMLTextAreaElement || t instanceof HTMLSelectElement) return;
      const k = e.key.toLowerCase();
      if (k === "c") toggleFreeCam();
      else if (k === "n") toggleNames();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [toggleFreeCam, toggleNames]);

  // Pre-race countdown overlay (driven by start_at vs synced server clock).
  useEffect(() => {
    if (st?.phase !== "racing" || !st.start_at) { setCountdown(null); return; }
    const offset = (st.server_now ?? Date.now() / 1000) - Date.now() / 1000;
    const tick = () => {
      const left = Math.ceil(st.start_at! - (Date.now() / 1000 + offset));
      setCountdown(left > 0 ? left : null);
    };
    tick();
    const id = window.setInterval(tick, 200);
    return () => window.clearInterval(id);
  }, [st?.phase, st?.start_at, st?.server_now]);

  // ── pre-join ──────────────────────────────────────────────────────────────
  if (!joined || !st) {
    return (
      <div className="center mr-join">
        <h1>🏁 Marble Race</h1>
        <p className="muted mr-howto">
          Drop your marble down a procedurally-built course — real physics, no script. Routes
          <b> split and rejoin</b>, marbles <b>launch off jumps</b> into open air, and the whole
          field ends up in the splash pool past the finish line.
          With 2-3 racers the winner <b>doubles</b> their wager; with 4+ the winner <b>triples</b> and
          2nd place doubles. Wager 0 to race for fun.
        </p>
        <div className="mr-actions">
          <label className="muted">Wager{" "}
            <input type="number" min={0} value={wager} onChange={(e) => setWager(e.target.value)} style={{ width: 110 }} />
          </label>
        </div>
        <div className="mr-actions">
          <button onClick={() => connect(false)}>🏁 Race</button>
          <button onClick={() => connect(true)}>👁 Spectate</button>
          <button onClick={onBack}>← Back</button>
        </div>
        {error && <p className="muted">⚠️ {error}</p>}
        {isAdmin && (
          <div className="mr-test-bar">
            <select className="mr-course-pick" value={testCourse}
              onChange={(e) => setTestCourse(e.target.value)} title="Course for the test race">
              <option value="">Random course</option>
              <optgroup label="Standard — about a minute">
                <option value="drops">Drops</option>
                <option value="bowl">Bowl</option>
                <option value="twist">Twist</option>
                <option value="gauntlet">Gauntlet</option>
                <option value="crossroads">Crossroads (5 splits)</option>
                <option value="cascade">Cascade (5 jumps)</option>
              </optgroup>
              <optgroup label="Mega — about two minutes">
                <option value="odyssey">Odyssey</option>
                <option value="spiral">Spiral</option>
                <option value="labyrinth">Labyrinth (9 splits)</option>
                <option value="skyfall">Skyfall (8 jumps)</option>
              </optgroup>
            </select>
            <button className="mr-test" title="Admin: simulate a bot-only race"
              onClick={() => { courseRef.current = testCourse; connect(false, true); }}>🧪 TEST</button>
          </div>
        )}
      </div>
    );
  }

  const spectating = !!st.spectator;
  const testing = !!st.test;
  const watchers = st.spectators ?? [];
  const canStart = !spectating && st.players.length >= st.min_players;

  return (
    <div className="mr">
      {rc.reconnecting && <ReconnectOverlay onLeave={onBack} />}

      <header className="topbar">
        <button onClick={onBack}>← Leave</button>
        <h1>🏁 Marble Race</h1>
        <span className="balance">
          {st.phase === "lobby" ? "Lobby" : st.phase === "over" ? "Finish" : (st.course?.type ?? "Racing")}
        </span>
      </header>

      {/* The 3D race canvas (mounted for racing + results) */}
      {(st.phase === "racing" || st.phase === "over") && <div ref={containerRef} className="mr-canvas" />}

      {/* Camera toggle — the auto camera picks its own angles, this hands them over */}
      {(st.phase === "racing" || st.phase === "over") && (
        <>
          <div className="mr-viewbar">
            <button
              className={`mr-camtoggle${freeCam ? " on" : ""}`}
              onClick={toggleFreeCam}
              title={freeCam ? "Back to the auto camera (C)" : "Take the camera yourself (C)"}
            >
              🎥 {freeCam ? "Free cam" : "Auto cam"}
            </button>
            <button
              className={`mr-camtoggle${names ? " on" : ""}`}
              onClick={toggleNames}
              title="Show each marble's name (N)"
            >
              🏷 {names ? "Names" : "No names"}
            </button>
          </div>
          {freeCam && (
            <div className="mr-camhint">
              drag to orbit · scroll to zoom · <b>WASD</b> pan · <b>Q/E</b> height · <b>R</b> re-centre · <b>C</b> auto
            </div>
          )}
        </>
      )}

      {/* Pre-race countdown */}
      {st.phase === "racing" && countdown !== null && (
        <div className="mr-countdown">{countdown === 0 ? "GO!" : countdown}</div>
      )}
      {st.phase === "racing" && countdown === null && (
        <div className="mr-watching">
          {testing ? "🧪 TEST RACE — " : "🏁 They're off! — "}{st.course?.type}
          {st.course?.tier === "mega" && <span className="mr-megatag">MEGA</span>}
          {st.course?.type && COURSE_BLURB[st.course.type] ? ` · ${COURSE_BLURB[st.course.type]}` : ""}
        </div>
      )}

      {/* Live running order — who's actually winning, while it's happening */}
      {(st.phase === "racing" || st.phase === "over") && st.racers && (
        <div className="mr-legend">
          <div className="mr-legend-head">Running order</div>
          {(standings.length ? standings : st.racers.map((r, i) => ({
            pid: r.pid, place: i + 1, progress: 0, finished: false,
          }))).map((row) => {
            const r = st.racers!.find((x) => x.pid === row.pid);
            if (!r) return null;
            return (
              <div key={row.pid} className={`mr-legend-row${row.pid === st.you ? " you" : ""}${row.finished ? " done" : ""}`}>
                <span className="mr-pos">{row.finished ? (MEDAL[row.place - 1] ?? row.place) : row.place}</span>
                <span className="mr-swatch" style={{ background: r.color }} />
                <span className="mr-legend-name">{r.name}{row.pid === st.you ? " (you)" : ""}</span>
                <span className="mr-prog"><i style={{ width: `${Math.round(row.progress * 100)}%`, background: r.color }} /></span>
              </div>
            );
          })}
        </div>
      )}

      {/* The moment the line is broken */}
      {winner && st.racers && st.phase === "racing" && (
        <div className="mr-winner">
          <span className="mr-flag">🏁</span>
          {st.racers.find((r) => r.pid === winner)?.name ?? "?"} takes it!
        </div>
      )}

      {/* ── Lobby ── */}
      {st.phase === "lobby" && (
        <div className="mr-lobby">
          {spectating
            ? <p className="muted">👁 You're spectating — waiting for the next race.</p>
            : <p className="muted">Everyone in the lobby races at once. Start when at least {st.min_players} are in.</p>}

          <div className="mr-roster">
            <div className="mr-roster-head">Racers ({st.players.length}/{st.max_players})</div>
            <ul>
              {st.players.length === 0 && <li className="muted">No racers yet…</li>}
              {st.players.map((p) => (
                <li key={p.pid} className={p.is_you ? "you" : ""}>
                  🔵 {p.name}{p.is_you ? " (you)" : ""}
                  <span className="mr-wager">{p.wager > 0 ? `${p.wager.toLocaleString()} 🪙` : "free"}</span>
                </li>
              ))}
            </ul>
          </div>

          {!spectating && (
            <div className="mr-actions">
              <label className="muted">Your wager{" "}
                <input
                  type="number" min={0} value={wager}
                  onChange={(e) => { setWager(e.target.value); send({ type: "wager", amount: Math.max(0, parseInt(e.target.value, 10) || 0) }); }}
                  style={{ width: 100 }}
                />
              </label>
              <button className="mr-start" disabled={!canStart} onClick={() => { playSound("click"); send({ type: "start" }); }}>
                🏁 Start race
              </button>
            </div>
          )}
          {!spectating && !canStart && <p className="muted">Need at least {st.min_players} racers to start.</p>}
          {watchers.length > 0 && <p className="muted mr-watchers">👁 {watchers.length} watching: {watchers.join(", ")}</p>}
          <div className="mr-actions"><InviteButton session={session} /></div>
        </div>
      )}

      {/* ── Results ── */}
      {st.phase === "over" && st.results && (
        <div className="mr-results">
          <h2>🏁 Finish</h2>
          <ol className="mr-podium">
            {st.results.map((r) => (
              <li key={r.pid} className={r.pid === st.you ? "you" : ""}>
                <span className="mr-place">{MEDAL[r.place - 1] ?? `${r.place}.`}</span>
                <span className="mr-name">{r.name}{r.pid === st.you ? " (you)" : ""}</span>
                <span className={`mr-net ${r.net > 0 ? "win" : r.net < 0 ? "loss" : ""}`}>
                  {r.wager === 0 ? "—" : `${r.net >= 0 ? "+" : ""}${r.net.toLocaleString()}`}
                </span>
              </li>
            ))}
          </ol>
          <div className="mr-actions">
            {testing
              ? <button className="mr-start" onClick={() => send({ type: "test", course: courseRef.current || undefined })}>🧪 Run another test</button>
              : !spectating && <button className="mr-start" onClick={() => send({ type: "back_to_lobby" })}>↩ Race again</button>}
            <button onClick={onBack}>Leave</button>
          </div>
        </div>
      )}

      {error && <p className="muted mr-err">⚠️ {error}</p>}
    </div>
  );
}
