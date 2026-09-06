import Phaser from "phaser";

// Aim Trainer — a click/track target range rendered with Phaser shapes (no
// assets). ALL hit detection and scoring happen here on the client for zero
// input latency; React/the server only see the final total (see aimApi.ts).
//
// Two ways to play:
//   • Open  — one chosen scenario, endless, no timer (free practice).
//   • Comp  — three timed 30s rounds (Flick → Tracking → Gridshot), scores
//             summed into one total that gets submitted to the leaderboard.
//
// Scenarios differ by target size, how many are up at once, whether they expire,
// points per hit, and the "kind" of skill they drill.

export const VIEW_W = 900;
export const VIEW_H = 560;

export const ROUND_SECONDS = 30;
const PRE_COUNTDOWN = 3;       // "3·2·1" before each timed round
const HUD_INTERVAL = 0.1;      // throttle React updates to ~10Hz
const MARGIN = 26;             // keep targets off the very edge
const TRACK_PTS_PER_SEC = 95;  // tracking: points while the cursor is on target

export type ScenarioKey =
  | "default" | "flick" | "track" | "gridshot" | "precision" | "speed" | "reflex";

type Kind = "click" | "track" | "reflex";

interface ScenarioCfg {
  label: string;
  emoji: string;
  blurb: string;
  kind: Kind;
  count: number;      // how many targets live at once
  rMin: number;
  rMax: number;
  ttl: number;        // seconds before a target self-destructs (0 = never)
  hitPts: number;
  rtBonus: boolean;   // reward fast reactions on hit
  color: number;
  spawnGap?: number;  // reflex: blank gap before a target appears
}

export const SCENARIOS: Record<ScenarioKey, ScenarioCfg> = {
  default:   { label: "Warmup",    emoji: "🎯", blurb: "Big, friendly targets — find your rhythm.", kind: "click",  count: 1, rMin: 34, rMax: 40, ttl: 0,   hitPts: 80,  rtBonus: true,  color: 0x4fc3f7 },
  flick:     { label: "Flick",     emoji: "⚡", blurb: "One target at a time. Snap to it, fast.",   kind: "click",  count: 1, rMin: 24, rMax: 30, ttl: 0,   hitPts: 100, rtBonus: true,  color: 0xffca28 },
  track:     { label: "Tracking",  emoji: "🛰️", blurb: "Glue your cursor to the drifting target.",  kind: "track",  count: 1, rMin: 30, rMax: 34, ttl: 0,   hitPts: 0,   rtBonus: false, color: 0x66bb6a },
  gridshot:  { label: "Gridshot",  emoji: "🔳", blurb: "A cluster of small targets — clear them.",   kind: "click",  count: 4, rMin: 15, rMax: 19, ttl: 0,   hitPts: 120, rtBonus: false, color: 0xab47bc },
  precision: { label: "Precision", emoji: "🔬", blurb: "Tiny targets. Accuracy over speed.",         kind: "click",  count: 1, rMin: 10, rMax: 13, ttl: 0,   hitPts: 160, rtBonus: true,  color: 0xef5350 },
  speed:     { label: "Speed",     emoji: "💨", blurb: "Targets vanish fast — keep up.",             kind: "click",  count: 3, rMin: 17, rMax: 23, ttl: 1.1, hitPts: 110, rtBonus: false, color: 0xff7043 },
  reflex:    { label: "Reflex",    emoji: "🟢", blurb: "Wait for green, then strike instantly.",     kind: "reflex", count: 1, rMin: 30, rMax: 36, ttl: 0.85, hitPts: 130, rtBonus: true, color: 0x26c6da, spawnGap: 0.9 },
};

// The competitive run: three rounds in this fixed order.
export const COMP_ROUNDS: ScenarioKey[] = ["flick", "track", "gridshot"];

export interface AimHud {
  mode: "open" | "comp";
  scenarioKey: ScenarioKey;
  scenarioLabel: string;
  roundNo: number;        // 1-based in comp, 0 in open
  totalRounds: number;
  betweenRounds: boolean; // pre-round countdown active
  countdown: number;
  timeLeft: number;       // round time left (comp), 0 in open
  score: number;          // running total (comp) / session (open)
  roundScore: number;
  hits: number;
  misses: number;
  accuracy: number;       // 0..1
  bestRtMs: number | null;
  running: boolean;
}

export interface AimRoundResult {
  key: ScenarioKey; label: string; score: number;
  hits: number; misses: number; accuracy: number; bestRtMs: number | null;
}
export interface AimResult { total: number; rounds: AimRoundResult[]; }

export interface AimSceneConfig {
  mode: "open" | "comp";
  scenario: ScenarioKey;
  onHud: (h: AimHud) => void;
  onFinish: (r: AimResult) => void;
}

interface Target {
  id: number; x: number; y: number; r: number;
  born: number;      // scene time it became clickable
  ttl: number;       // remaining life (0 = immortal)
  pending: number;   // reflex: blank delay before it appears (counts down)
}

export class AimScene extends Phaser.Scene {
  private cfg: AimSceneConfig;
  private g!: Phaser.GameObjects.Graphics;

  private targets: Target[] = [];
  private nextId = 1;
  private pointer = { x: VIEW_W / 2, y: VIEW_H / 2 };
  private t = 0;
  private hudAccum = 0;
  private flash = 0;   // brief red tint on a miss

  // run state
  private phase: "countdown" | "playing" | "done" = "playing";
  private roundIdx = 0;
  private roundElapsed = 0;
  private countdownLeft = 0;
  private spawnTimer = 0;

  // running stats (current round in comp, session in open)
  private score = 0;        // total across finished rounds (comp) / session (open)
  private roundScore = 0;
  private hits = 0;
  private misses = 0;
  private shots = 0;        // clicks that should count toward accuracy
  private bestRtMs: number | null = null;
  private trackOn = 0;      // track: seconds cursor was on target
  private trackTotal = 0;   // track: total seconds elapsed (for accuracy)
  private rounds: AimRoundResult[] = [];

  constructor(cfg: AimSceneConfig) {
    super("aimtrainer");
    this.cfg = cfg;
  }

  private get scenarioKey(): ScenarioKey {
    return this.cfg.mode === "comp" ? COMP_ROUNDS[this.roundIdx] : this.cfg.scenario;
  }
  private get cur(): ScenarioCfg {
    return SCENARIOS[this.scenarioKey];
  }

  create() {
    this.g = this.add.graphics();
    this.input.setDefaultCursor("none");
    this.input.on("pointermove", (p: Phaser.Input.Pointer) => { this.pointer = { x: p.x, y: p.y }; });
    this.input.on("pointerdown", (p: Phaser.Input.Pointer) => { this.pointer = { x: p.x, y: p.y }; this.onClick(); });

    if (this.cfg.mode === "comp") {
      this.beginCountdown();
    } else {
      this.phase = "playing";
      this.resetRoundStats();
      this.fillTargets();
    }
  }

  private resetRoundStats() {
    this.roundScore = 0; this.hits = 0; this.misses = 0; this.shots = 0;
    this.bestRtMs = null; this.trackOn = 0; this.trackTotal = 0;
    this.targets = []; this.spawnTimer = 0;
  }

  private beginCountdown() {
    this.phase = "countdown";
    this.countdownLeft = PRE_COUNTDOWN;
    this.resetRoundStats();
  }

  // ── target spawning ──────────────────────────────────────────────────────
  private spawnPos(r: number, awayFromCursor: boolean): { x: number; y: number } {
    let x = VIEW_W / 2, y = VIEW_H / 2;
    for (let i = 0; i < 24; i++) {
      x = MARGIN + r + Math.random() * (VIEW_W - 2 * (MARGIN + r));
      y = MARGIN + r + Math.random() * (VIEW_H - 2 * (MARGIN + r));
      const farCursor = !awayFromCursor || Math.hypot(x - this.pointer.x, y - this.pointer.y) > 180;
      const farOthers = this.targets.every((t) => Math.hypot(x - t.x, y - t.y) > t.r + r + 14);
      if (farCursor && farOthers) break;
    }
    return { x, y };
  }

  private spawnTarget(): Target {
    const c = this.cur;
    const r = c.rMin + Math.random() * (c.rMax - c.rMin);
    const { x, y } = this.spawnPos(r, c.kind !== "track" && c.count <= 2);
    const pending = c.kind === "reflex" ? (c.spawnGap ?? 0.8) + Math.random() * 0.6 : 0;
    return { id: this.nextId++, x, y, r, born: this.t + pending, ttl: c.ttl, pending };
  }

  private fillTargets() {
    while (this.targets.length < this.cur.count) this.targets.push(this.spawnTarget());
  }

  // ── input ─────────────────────────────────────────────────────────────────
  private onClick() {
    if (this.phase !== "playing") return;
    const c = this.cur;
    if (c.kind === "track") return; // tracking is hover-scored, clicks ignored
    let best: Target | null = null, bd = Infinity;
    for (const t of this.targets) {
      if (t.pending > 0) continue; // not visible yet (reflex blank)
      const d = Math.hypot(this.pointer.x - t.x, this.pointer.y - t.y);
      if (d <= t.r && d < bd) { bd = d; best = t; }
    }
    this.shots++;
    if (best) {
      this.hits++;
      let pts = c.hitPts;
      if (c.rtBonus) {
        const rt = (this.t - best.born) * 1000;
        if (this.bestRtMs == null || rt < this.bestRtMs) this.bestRtMs = Math.round(rt);
        pts += Math.max(0, Math.round((700 - rt) / 6));
      }
      // smaller target → richer reward (precision payoff)
      pts = Math.round(pts * (1 + (c.rMax - best.r) / c.rMax * 0.4));
      this.addScore(pts);
      this.popTarget(best);
    } else {
      this.misses++;
      this.flash = 0.18;
    }
  }

  private popTarget(t: Target) {
    this.targets = this.targets.filter((o) => o.id !== t.id);
    this.fillTargets();
  }

  private addScore(p: number) {
    this.roundScore += p;
    if (this.cfg.mode === "open") this.score += p;
  }

  // ── loop ────────────────────────────────────────────────────────────────
  update(_time: number, deltaMs: number) {
    const dt = Math.min(deltaMs / 1000, 0.05);
    this.t += dt;
    if (this.flash > 0) this.flash = Math.max(0, this.flash - dt);

    if (this.phase === "countdown") {
      this.countdownLeft -= dt;
      if (this.countdownLeft <= 0) { this.phase = "playing"; this.fillTargets(); }
    } else if (this.phase === "playing") {
      this.stepPlay(dt);
    }

    this.draw();

    this.hudAccum += dt;
    if (this.hudAccum >= HUD_INTERVAL) { this.hudAccum = 0; this.emitHud(); }
  }

  private stepPlay(dt: number) {
    const c = this.cur;

    if (c.kind === "track") {
      this.stepTrack(dt);
    } else {
      // age out reflex pre-delay & ttl; expired visible targets count as misses.
      const survivors: Target[] = [];
      for (const t of this.targets) {
        if (t.pending > 0) { t.pending -= dt; survivors.push(t); continue; }
        if (t.ttl > 0) {
          t.ttl -= dt;
          if (t.ttl <= 0) { this.misses++; this.shots++; this.flash = 0.12; continue; }
        }
        survivors.push(t);
      }
      this.targets = survivors;
      // speed: stagger spawns so they don't all pop at once; others top up instantly.
      if (c.ttl > 0) {
        this.spawnTimer -= dt;
        if (this.targets.length < c.count && this.spawnTimer <= 0) {
          this.targets.push(this.spawnTarget());
          this.spawnTimer = 0.35;
        }
      } else {
        this.fillTargets();
      }
    }

    if (this.cfg.mode === "comp") {
      this.roundElapsed += dt;
      if (this.roundElapsed >= ROUND_SECONDS) this.finishRound();
    }
  }

  private stepTrack(dt: number) {
    if (this.targets.length === 0) this.targets.push(this.spawnTarget());
    const t = this.targets[0];
    // smooth wander: nudge toward a roaming heading, bounce off the walls.
    const tt = t as Target & { vx?: number; vy?: number; hx?: number; hy?: number };
    if (tt.vx === undefined) {
      const a = Math.random() * Math.PI * 2;
      tt.vx = Math.cos(a); tt.vy = Math.sin(a);
    }
    // occasionally re-roll heading for unpredictable drift
    if (Math.random() < dt * 0.8) {
      const a = Math.atan2(tt.vy!, tt.vx!) + (Math.random() - 0.5) * 1.6;
      tt.vx = Math.cos(a); tt.vy = Math.sin(a);
    }
    const speed = 210;
    t.x += tt.vx! * speed * dt;
    t.y += tt.vy! * speed * dt;
    if (t.x < MARGIN + t.r) { t.x = MARGIN + t.r; tt.vx = Math.abs(tt.vx!); }
    if (t.x > VIEW_W - MARGIN - t.r) { t.x = VIEW_W - MARGIN - t.r; tt.vx = -Math.abs(tt.vx!); }
    if (t.y < MARGIN + t.r) { t.y = MARGIN + t.r; tt.vy = Math.abs(tt.vy!); }
    if (t.y > VIEW_H - MARGIN - t.r) { t.y = VIEW_H - MARGIN - t.r; tt.vy = -Math.abs(tt.vy!); }

    this.trackTotal += dt;
    const on = Math.hypot(this.pointer.x - t.x, this.pointer.y - t.y) <= t.r * 1.12;
    if (on) {
      this.trackOn += dt;
      this.addScore(TRACK_PTS_PER_SEC * dt);
    }
  }

  private roundAccuracy(): number {
    const c = this.cur;
    if (c.kind === "track") return this.trackTotal > 0 ? this.trackOn / this.trackTotal : 0;
    return this.shots > 0 ? this.hits / this.shots : 0;
  }

  private finishRound() {
    const c = this.cur;
    this.score += Math.round(this.roundScore);
    this.rounds.push({
      key: this.scenarioKey, label: c.label, score: Math.round(this.roundScore),
      hits: this.hits, misses: this.misses, accuracy: this.roundAccuracy(), bestRtMs: this.bestRtMs,
    });
    this.roundIdx++;
    this.roundElapsed = 0;
    if (this.roundIdx >= COMP_ROUNDS.length) {
      this.phase = "done";
      this.emitHud();
      this.cfg.onFinish({ total: Math.round(this.score), rounds: this.rounds });
    } else {
      this.beginCountdown();
    }
  }

  private emitHud() {
    const c = this.cur;
    this.cfg.onHud({
      mode: this.cfg.mode,
      scenarioKey: this.scenarioKey,
      scenarioLabel: c.label,
      roundNo: this.cfg.mode === "comp" ? this.roundIdx + 1 : 0,
      totalRounds: COMP_ROUNDS.length,
      betweenRounds: this.phase === "countdown",
      countdown: Math.max(0, Math.ceil(this.countdownLeft)),
      timeLeft: this.cfg.mode === "comp" && this.phase === "playing"
        ? Math.max(0, ROUND_SECONDS - this.roundElapsed) : 0,
      score: Math.round(this.cfg.mode === "comp" ? this.score + this.roundScore : this.score),
      roundScore: Math.round(this.roundScore),
      hits: this.hits,
      misses: this.misses,
      accuracy: this.roundAccuracy(),
      bestRtMs: this.bestRtMs,
      running: this.phase === "playing",
    });
  }

  // ── rendering ─────────────────────────────────────────────────────────────
  private draw() {
    const g = this.g;
    g.clear();
    // arena backdrop
    g.fillStyle(0x12151d, 1).fillRect(0, 0, VIEW_W, VIEW_H);
    g.lineStyle(1, 0x1d2230, 1);
    for (let x = 60; x < VIEW_W; x += 60) g.lineBetween(x, 0, x, VIEW_H);
    for (let y = 60; y < VIEW_H; y += 60) g.lineBetween(0, y, VIEW_W, y);
    if (this.flash > 0) g.fillStyle(0xff4444, this.flash * 0.5).fillRect(0, 0, VIEW_W, VIEW_H);
    g.lineStyle(2, 0x2b3346, 1).strokeRect(1, 1, VIEW_W - 2, VIEW_H - 2);

    if (this.phase === "playing") {
      const col = this.cur.color;
      for (const t of this.targets) {
        if (t.pending > 0) continue; // reflex: still in the blank gap
        // expiry-shrink so ttl targets visibly "tick down"
        const life = t.ttl > 0 && this.cur.ttl > 0 ? Math.max(0.15, t.ttl / this.cur.ttl) : 1;
        const r = t.r * (0.55 + 0.45 * life);
        g.fillStyle(col, 0.18).fillCircle(t.x, t.y, r + 6);
        g.fillStyle(col, 0.95).fillCircle(t.x, t.y, r);
        g.fillStyle(0x0d0f15, 0.9).fillCircle(t.x, t.y, r * 0.5);
        g.fillStyle(col, 1).fillCircle(t.x, t.y, r * 0.22);
        if (this.cur.kind === "track") {
          const on = Math.hypot(this.pointer.x - t.x, this.pointer.y - t.y) <= t.r * 1.12;
          g.lineStyle(3, on ? 0x9ccc65 : 0x445070, 0.9).strokeCircle(t.x, t.y, t.r * 1.12);
        }
      }
    }

    // custom crosshair
    const { x, y } = this.pointer;
    g.lineStyle(2, 0xeaf2ff, 0.9);
    g.lineBetween(x - 11, y, x - 4, y); g.lineBetween(x + 4, y, x + 11, y);
    g.lineBetween(x, y - 11, x, y - 4); g.lineBetween(x, y + 4, x, y + 11);
    g.fillStyle(0xeaf2ff, 0.9).fillCircle(x, y, 1.5);
  }
}
