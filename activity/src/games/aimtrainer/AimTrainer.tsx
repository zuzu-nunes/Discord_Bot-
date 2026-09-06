import { useEffect, useRef, useState } from "react";
import Phaser from "phaser";
import type { Session } from "../../discord";
import { suspendThemeFx } from "../../themeFx";
import { celebrate } from "../../effects";
import { playSound } from "../../sounds";
import { requestWalletRefresh } from "../../api";
import { Avatar } from "../../components/Avatar";
import {
  AimScene, SCENARIOS, COMP_ROUNDS, VIEW_W, VIEW_H,
  type ScenarioKey, type AimHud, type AimResult,
} from "./scene";
import { submitAimScore, getAimLeaderboard, type AimRow, type AimScoreResult } from "./aimApi";
import "./aimtrainer.css";

// Open-mode practice menu order. Competitive always runs COMP_ROUNDS.
const OPEN_ORDER: ScenarioKey[] = ["default", "flick", "track", "gridshot", "precision", "speed", "reflex"];

type Mode = "open" | "comp";

function pct(a: number): string { return `${Math.round(a * 100)}%`; }
function rt(ms: number | null): string { return ms == null ? "—" : `${ms}ms`; }

export function AimTrainer({ session, onBack }: { session: Session; onBack: () => void }) {
  const [screen, setScreen] = useState<"menu" | "play">("menu");
  const [mode, setMode] = useState<Mode>("open");
  const [scenario, setScenario] = useState<ScenarioKey>("default");
  const [runKey, setRunKey] = useState(0);

  const [hud, setHud] = useState<AimHud | null>(null);
  const [result, setResult] = useState<AimResult | null>(null);
  const [submit, setSubmit] = useState<AimScoreResult | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [board, setBoard] = useState<AimRow[]>([]);

  const containerRef = useRef<HTMLDivElement>(null);
  const hudRef = useRef<AimHud | null>(null);
  const submittedRef = useRef(false);

  function refreshBoard() {
    getAimLeaderboard(session).then(setBoard).catch(() => {});
  }
  useEffect(refreshBoard, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Build / rebuild the Phaser game whenever a run (re)starts.
  useEffect(() => {
    if (screen !== "play" || !containerRef.current) return;
    suspendThemeFx(true);
    setResult(null);
    setSubmit(null);
    submittedRef.current = false;

    const scene = new AimScene({
      mode,
      scenario,
      onHud: (h) => { hudRef.current = h; setHud(h); },
      onFinish: (r) => finishComp(r),
    });
    const game = new Phaser.Game({
      type: Phaser.AUTO,
      parent: containerRef.current,
      width: VIEW_W,
      height: VIEW_H,
      backgroundColor: "#12151d",
      scale: { mode: Phaser.Scale.FIT, autoCenter: Phaser.Scale.CENTER_BOTH },
      scene,
    });
    return () => { game.destroy(true); suspendThemeFx(false); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [screen, mode, scenario, runKey]);

  function finishComp(r: AimResult) {
    if (submittedRef.current) return;
    submittedRef.current = true;
    setResult(r);
    setSubmitting(true);
    playSound("bigwin");
    submitAimScore(session, r.total)
      .then((res) => {
        setSubmit(res);
        celebrate(res.improved ? true : null);
        if (res.reward > 0) requestWalletRefresh();
        refreshBoard();
      })
      .catch(() => setSubmit(null))
      .finally(() => setSubmitting(false));
  }

  function startOpen(k: ScenarioKey) { setMode("open"); setScenario(k); setRunKey((n) => n + 1); setScreen("play"); }
  function startComp() { setMode("comp"); setRunKey((n) => n + 1); setScreen("play"); }
  function switchScenario(k: ScenarioKey) { setScenario(k); setRunKey((n) => n + 1); }
  function leaveToMenu() { setScreen("menu"); setHud(null); setResult(null); setSubmit(null); refreshBoard(); }

  // ── menu ───────────────────────────────────────────────────────────────
  if (screen === "menu") {
    return (
      <div className="aim">
        <header className="aim-topbar">
          <button onClick={onBack}>← Back</button>
          <h1 className="aim-title">🎯 AIM TRAINER</h1>
          <span />
        </header>

        <div className="aim-menu">
          <div className="aim-modecard aim-comp">
            <div className="aim-modehead"><span className="aim-modeemoji">🏆</span><h2>Competitive</h2></div>
            <p>Three timed rounds — <b>Flick → Tracking → Gridshot</b>, 30s each. Your total feeds the leaderboard and pays Bucks.</p>
            <div className="aim-roundpips">
              {COMP_ROUNDS.map((k, i) => (
                <span key={k} className="aim-pip">{i + 1}. {SCENARIOS[k].emoji} {SCENARIOS[k].label}</span>
              ))}
            </div>
            <button className="aim-primary" onClick={startComp}>▶ Start competitive run</button>
          </div>

          <div className="aim-modecard">
            <div className="aim-modehead"><span className="aim-modeemoji">🎯</span><h2>Open practice</h2></div>
            <p>No clock, no pressure. Pick a scenario and warm up — flip between them anytime. <i>Practice runs don't pay or post scores.</i></p>
            <div className="aim-scengrid">
              {OPEN_ORDER.map((k) => (
                <button key={k} className="aim-scencard" onClick={() => startOpen(k)}>
                  <span className="aim-scenemoji">{SCENARIOS[k].emoji}</span>
                  <span className="aim-scenname">{SCENARIOS[k].label}</span>
                  <span className="aim-scenblurb">{SCENARIOS[k].blurb}</span>
                </button>
              ))}
            </div>
          </div>
        </div>

        <div className="aim-board">
          <h3>🏆 Top competitive scores</h3>
          {board.length === 0 ? (
            <p className="muted">No scores yet — be the first.</p>
          ) : (
            <ol className="aim-ranks">
              {board.slice(0, 10).map((r, i) => (
                <li key={r.user_id} className={String(r.user_id) === session.userId ? "me" : ""}>
                  <span className="rank">#{i + 1}</span>
                  <Avatar name={r.username} size={20} />
                  <span className="who">{r.username}</span>
                  <span className="score">{r.best.toLocaleString()}</span>
                </li>
              ))}
            </ol>
          )}
        </div>
      </div>
    );
  }

  // ── play ───────────────────────────────────────────────────────────────
  const comp = mode === "comp";
  const done = !!result;
  return (
    <div className="aim">
      <header className="aim-topbar">
        <button onClick={leaveToMenu}>← Menu</button>
        <h1 className="aim-title aim-title-sm">
          {comp ? "🏆 Competitive" : `${SCENARIOS[scenario].emoji} ${SCENARIOS[scenario].label}`}
        </h1>
        <span className="aim-hud-score">{hud ? hud.score.toLocaleString() : 0}</span>
      </header>

      {/* live stat strip */}
      <div className="aim-statstrip">
        {comp ? (
          <>
            <span>Round <b>{hud?.roundNo ?? 1}/{hud?.totalRounds ?? COMP_ROUNDS.length}</b></span>
            <span>⏱ <b>{hud ? Math.ceil(hud.timeLeft) : 30}s</b></span>
          </>
        ) : (
          <span>Practice · no timer</span>
        )}
        <span>🎯 <b>{hud ? pct(hud.accuracy) : "—"}</b></span>
        <span>✅ <b>{hud?.hits ?? 0}</b></span>
        {SCENARIOS[hud?.scenarioKey ?? scenario].kind !== "track" && <span>⚡ <b>{rt(hud?.bestRtMs ?? null)}</b></span>}
      </div>

      <div className="aim-stage">
        <div ref={containerRef} className="aim-canvas" />

        {/* pre-round countdown (comp) */}
        {comp && !done && hud?.betweenRounds && (
          <div className="aim-overlay aim-countdown">
            <div className="aim-next">Next: {SCENARIOS[hud.scenarioKey].emoji} {SCENARIOS[hud.scenarioKey].label}</div>
            <div className="aim-countnum">{hud.countdown || "GO!"}</div>
            <p className="muted">{SCENARIOS[hud.scenarioKey].blurb}</p>
          </div>
        )}

        {/* results (comp) */}
        {done && (
          <div className="aim-overlay" role="dialog" aria-label="Run complete">
            <div className="aim-result">
              <h2>🎯 Run complete</h2>
              <div className="aim-total">{result!.total.toLocaleString()} <span>pts</span></div>
              <ul className="aim-breakdown">
                {result!.rounds.map((rd, i) => (
                  <li key={i}>
                    <span className="lbl">{SCENARIOS[rd.key].emoji} {rd.label}</span>
                    <span className="val">{rd.score.toLocaleString()}</span>
                    <span className="sub">{pct(rd.accuracy)} acc{rd.bestRtMs != null ? ` · ${rd.bestRtMs}ms` : ""}</span>
                  </li>
                ))}
              </ul>
              {submitting ? (
                <p className="muted">Banking your score…</p>
              ) : submit ? (
                <p className={submit.reward > 0 ? "aim-reward" : "muted"}>
                  {submit.reward > 0 ? `+${submit.reward.toLocaleString()} Bucks 🧾` : "Daily Bucks cap reached — score still counts!"}
                  {submit.improved && <b> · New personal best!</b>}
                  {!submit.improved && submit.best ? ` · Best ${submit.best.toLocaleString()}` : ""}
                </p>
              ) : (
                <p className="muted">Couldn't reach the server — score not saved.</p>
              )}
              <div className="aim-actions">
                <button className="aim-primary" onClick={startComp}>↻ Run again</button>
                <button onClick={leaveToMenu}>Menu</button>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* open-mode scenario switcher */}
      {!comp && (
        <div className="aim-switcher">
          {OPEN_ORDER.map((k) => (
            <button key={k} className={`aim-switch ${k === scenario ? "on" : ""}`}
              title={SCENARIOS[k].blurb} onClick={() => switchScenario(k)}>
              {SCENARIOS[k].emoji} {SCENARIOS[k].label}
            </button>
          ))}
        </div>
      )}
      <p className="aim-help">
        {SCENARIOS[hud?.scenarioKey ?? scenario].kind === "track"
          ? "Keep your crosshair inside the ring to bank points."
          : "Click the targets as fast and accurately as you can."}
      </p>
    </div>
  );
}
