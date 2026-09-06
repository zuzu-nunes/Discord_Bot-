import Phaser from "phaser";
import { LEVELS, type Level, type Body } from "./levels";
import type { ShotOutcome } from "./types";

export const VIEW_W = 760;
export const VIEW_H = 520;

// Physics constants.
// G=120: at r=150px, mass=22000 → a≈117 px/s². Probes get ~8° deflection when
// passing within 150px of a standard planet — clearly visible in the preview arc.
const G = 120;
const SIM_HZ = 120;          // sub-step rate
const DT = 1 / SIM_HZ;      // seconds per sub-step
const SUBSTEPS = 2;          // sub-steps per 60fps frame
const PROBE_R = 6;           // probe visual + collision radius
const MAX_DRAG = 155;        // px from tee → maps to MAX_POWER
const MAX_POWER = 720;       // px/s
const MIN_POWER = 40;        // px/s; drags shorter than this don't fire
const PREVIEW_STEPS = 220;   // sub-steps for trajectory preview (~1.83 s)
const PREVIEW_DOT_INTERVAL = 8;
const TRAIL_MAX = 48;

// ── Star field (seeded, deterministic) ────────────────────────────────────────
const STARS: { x: number; y: number; r: number; a: number }[] = [];
for (let i = 0; i < 140; i++) {
  const t = (i * 2654435761) >>> 0;
  STARS.push({
    x: (t % VIEW_W),
    y: ((t >> 10) % VIEW_H),
    r: i % 5 === 0 ? 1.5 : 1,
    a: 0.3 + (i % 4) * 0.18,
  });
}

interface Vec2 { x: number; y: number }

export interface SceneCallbacks {
  onShotFired: (angle: number, power: number) => void;
  onShotResult: (outcome: ShotOutcome) => void;
}

type SceneState = "idle" | "aiming" | "flying" | "sinking" | "crashed";

export class OrbitalScene extends Phaser.Scene {
  private level!: Level;
  private levelIdx = 0;
  private canShoot = false;
  private cb?: SceneCallbacks;

  // Probe simulation
  private state: SceneState = "idle";
  private probe: Vec2 & { vx: number; vy: number } = { x: 0, y: 0, vx: 0, vy: 0 };
  private trail: Vec2[] = [];
  private boostedThisShot: Set<number> = new Set();

  // Aim drag
  private isDragging = false;
  private aimAngle = 0;

  // Celebration
  private sinkTimer = 0;
  private crashTimer = 0;
  private pulseT = 0;

  // Graphics layers
  private gBg!: Phaser.GameObjects.Graphics;
  private gBodies!: Phaser.GameObjects.Graphics;
  private gAim!: Phaser.GameObjects.Graphics;
  private gTrail!: Phaser.GameObjects.Graphics;
  private gProbe!: Phaser.GameObjects.Graphics;
  private gGoal!: Phaser.GameObjects.Graphics;

  // Current pointer world position
  private ptrX = 0;
  private ptrY = 0;

  constructor(levelIdx = 0) {
    super({ key: "OrbitalScene" });
    this.levelIdx = levelIdx;
    this.level = LEVELS[levelIdx];
  }

  // ── External API (called by React) ──────────────────────────────────────────

  setCallbacks(cb: SceneCallbacks) {
    this.cb = cb;
  }

  setCanShoot(v: boolean) {
    this.canShoot = v;
    if (!v && this.state === "aiming") {
      this.state = "idle";
      this.isDragging = false;
    }
  }

  loadLevel(idx: number) {
    this.levelIdx = idx;
    this.level = LEVELS[idx];
    this.resetProbe();
    this.drawBackground();
    this.drawBodies();
    this.trail = [];
    this.state = "idle";
    this.boostedThisShot.clear();
  }

  /** Called by React when server confirms a shot (from any player). */
  playbackShot(angle: number, power: number) {
    this.resetProbeVelocity(angle, power);
    this.trail = [];
    this.boostedThisShot.clear();
    this.state = "flying";
  }

  // ── Phaser lifecycle ────────────────────────────────────────────────────────

  create() {
    this.level = LEVELS[this.levelIdx];

    this.gBg    = this.add.graphics();
    this.gBodies = this.add.graphics();
    this.gGoal  = this.add.graphics();
    this.gAim   = this.add.graphics();
    this.gTrail = this.add.graphics();
    this.gProbe = this.add.graphics();

    this.drawBackground();
    this.drawBodies();
    this.resetProbe();

    this.input.on("pointerdown", this.onDown, this);
    this.input.on("pointermove", this.onMove, this);
    this.input.on("pointerup",   this.onUp,   this);
  }

  update(_time: number, delta: number) {
    this.pulseT += delta / 1000;

    if (this.state === "flying") {
      this.stepPhysics();
    }

    if (this.state === "sinking") {
      this.sinkTimer += delta;
      if (this.sinkTimer > 1200) {
        this.state = "idle";
        this.sinkTimer = 0;
      }
    }

    if (this.state === "crashed") {
      this.crashTimer += delta;
      if (this.crashTimer > 700) {
        this.state = "idle";
        this.crashTimer = 0;
        this.resetProbe();
      }
    }

    this.drawGoal();
    this.drawAim();
    this.drawTrail();
    this.drawProbe();
  }

  // ── Physics ─────────────────────────────────────────────────────────────────

  private stepPhysics() {
    for (let s = 0; s < SUBSTEPS; s++) {
      this.integrateStep();
      const hit = this.checkCollisions();
      if (hit !== null) {
        this.onShotEnd(hit);
        return;
      }
    }
    this.trail.push({ x: this.probe.x, y: this.probe.y });
    if (this.trail.length > TRAIL_MAX) this.trail.shift();
  }

  private integrateStep() {
    let ax = 0, ay = 0;
    for (const body of this.level.bodies) {
      if (body.type === "boost" || body.mass === 0) continue;
      const dx = body.x - this.probe.x;
      const dy = body.y - this.probe.y;
      const r2 = dx * dx + dy * dy;
      if (r2 < 1) continue;
      const r = Math.sqrt(r2);
      const a = G * body.mass / r2;
      ax += a * dx / r;
      ay += a * dy / r;
    }
    this.probe.vx += ax * DT;
    this.probe.vy += ay * DT;
    this.probe.x  += this.probe.vx * DT;
    this.probe.y  += this.probe.vy * DT;
  }

  private checkCollisions(): ShotOutcome | "oob" | null {
    const { x, y } = this.probe;

    // OOB
    if (x < -30 || x > VIEW_W + 30 || y < -30 || y > VIEW_H + 30) {
      return "oob";
    }

    // Goal
    const gdx = this.level.goal.x - x;
    const gdy = this.level.goal.y - y;
    if (Math.sqrt(gdx * gdx + gdy * gdy) < this.level.goalRadius) {
      return "sink";
    }

    // Bodies
    for (let i = 0; i < this.level.bodies.length; i++) {
      const body = this.level.bodies[i];
      const dx = body.x - x;
      const dy = body.y - y;
      const r = Math.sqrt(dx * dx + dy * dy);

      if (body.type === "boost") {
        if (r < body.radius! && !this.boostedThisShot.has(i)) {
          this.boostedThisShot.add(i);
          this.probe.vx += Math.cos(body.boostAngle!) * body.boostStrength!;
          this.probe.vy += Math.sin(body.boostAngle!) * body.boostStrength!;
        }
        continue;
      }

      if (r < body.radius + PROBE_R) {
        return "miss";
      }
    }

    return null;
  }

  private onShotEnd(result: ShotOutcome | "oob") {
    if (result === "sink") {
      this.state = "sinking";
      this.sinkTimer = 0;
      this.cb?.onShotResult("sink");
    } else {
      this.state = "crashed";
      this.crashTimer = 0;
      this.cb?.onShotResult("miss");
    }
  }

  // ── Trajectory preview ──────────────────────────────────────────────────────

  private computePreview(angle: number, power: number): Vec2[] {
    const tee = this.level.tee;
    let px = tee.x, py = tee.y;
    let vx = Math.cos(angle) * power;
    let vy = Math.sin(angle) * power;
    const dots: Vec2[] = [];
    const triggered = new Set<number>();

    for (let step = 0; step < PREVIEW_STEPS; step++) {
      // Gravity
      let ax = 0, ay = 0;
      for (const body of this.level.bodies) {
        if (body.type === "boost" || body.mass === 0) continue;
        const dx = body.x - px;
        const dy = body.y - py;
        const r2 = dx * dx + dy * dy;
        if (r2 < 1) continue;
        const r = Math.sqrt(r2);
        const a = G * body.mass / r2;
        ax += a * dx / r;
        ay += a * dy / r;
      }
      vx += ax * DT;
      vy += ay * DT;
      px += vx * DT;
      py += vy * DT;

      // Boosts (one-time)
      for (let i = 0; i < this.level.bodies.length; i++) {
        const body = this.level.bodies[i];
        if (body.type !== "boost" || triggered.has(i)) continue;
        const dx = body.x - px;
        const dy = body.y - py;
        if (Math.sqrt(dx * dx + dy * dy) < body.radius!) {
          triggered.add(i);
          vx += Math.cos(body.boostAngle!) * body.boostStrength!;
          vy += Math.sin(body.boostAngle!) * body.boostStrength!;
        }
      }

      // Stop preview on collision
      for (const body of this.level.bodies) {
        if (body.type === "boost") continue;
        const dx = body.x - px;
        const dy = body.y - py;
        if (Math.sqrt(dx * dx + dy * dy) < body.radius + PROBE_R) {
          return dots;
        }
      }
      if (px < -30 || px > VIEW_W + 30 || py < -30 || py > VIEW_H + 30) break;

      if (step % PREVIEW_DOT_INTERVAL === PREVIEW_DOT_INTERVAL - 1) {
        dots.push({ x: px, y: py });
      }
    }
    return dots;
  }

  // ── Input ───────────────────────────────────────────────────────────────────

  private onDown(ptr: Phaser.Input.Pointer) {
    if (!this.canShoot || this.state !== "idle") return;
    const tee = this.level.tee;
    const dx = ptr.x - tee.x;
    const dy = ptr.y - tee.y;
    if (Math.sqrt(dx * dx + dy * dy) > 70) return;
    this.isDragging = true;
    this.state = "aiming";
  }

  private onMove(ptr: Phaser.Input.Pointer) {
    this.ptrX = ptr.x;
    this.ptrY = ptr.y;
    if (!this.isDragging || this.state !== "aiming") return;
    const tee = this.level.tee;
    this.aimAngle = Math.atan2(ptr.y - tee.y, ptr.x - tee.x);
  }

  private onUp(ptr: Phaser.Input.Pointer) {
    if (!this.isDragging || this.state !== "aiming") return;
    this.isDragging = false;
    const tee = this.level.tee;
    const dx = ptr.x - tee.x;
    const dy = ptr.y - tee.y;
    const dist = Math.min(Math.sqrt(dx * dx + dy * dy), MAX_DRAG);
    const power = (dist / MAX_DRAG) * MAX_POWER;
    if (power < MIN_POWER) {
      this.state = "idle";
      return;
    }
    const angle = Math.atan2(dy, dx);
    this.state = "idle";
    this.cb?.onShotFired(angle, power);
  }

  // ── Reset ───────────────────────────────────────────────────────────────────

  private resetProbe() {
    this.probe = {
      x: this.level.tee.x,
      y: this.level.tee.y,
      vx: 0, vy: 0,
    };
  }

  private resetProbeVelocity(angle: number, power: number) {
    this.probe = {
      x: this.level.tee.x,
      y: this.level.tee.y,
      vx: Math.cos(angle) * power,
      vy: Math.sin(angle) * power,
    };
  }

  // ── Drawing ─────────────────────────────────────────────────────────────────

  private drawBackground() {
    this.gBg.clear();
    const theme = this.level.theme ?? "default";

    let bgColor: number;
    let starPalette: number[];

    switch (theme) {
      case "nebula":
        bgColor = 0x060010;
        starPalette = [0xdd88ff, 0xff66cc, 0xaa55ff, 0xffffff, 0xff88dd];
        this.gBg.fillStyle(bgColor, 1);
        this.gBg.fillRect(0, 0, VIEW_W, VIEW_H);
        this.gBg.fillStyle(0x330055, 0.25);
        this.gBg.fillCircle(190, 155, 190);
        this.gBg.fillStyle(0x220033, 0.18);
        this.gBg.fillCircle(570, 360, 160);
        this.gBg.fillStyle(0x440066, 0.12);
        this.gBg.fillCircle(390, 290, 230);
        break;
      case "ice":
        bgColor = 0x000a14;
        starPalette = [0x88ddff, 0xccffff, 0x44aacc, 0xffffff, 0xaaeeff];
        this.gBg.fillStyle(bgColor, 1);
        this.gBg.fillRect(0, 0, VIEW_W, VIEW_H);
        this.gBg.fillStyle(0x003355, 0.18);
        this.gBg.fillCircle(175, 210, 170);
        this.gBg.fillStyle(0x004466, 0.12);
        this.gBg.fillCircle(590, 310, 140);
        break;
      case "lava":
        bgColor = 0x0f0100;
        starPalette = [0xff8844, 0xffcc44, 0xff4400, 0xffffff, 0xff6622];
        this.gBg.fillStyle(bgColor, 1);
        this.gBg.fillRect(0, 0, VIEW_W, VIEW_H);
        this.gBg.fillStyle(0x2a0800, 0.28);
        this.gBg.fillCircle(250, 280, 210);
        this.gBg.fillStyle(0x180400, 0.20);
        this.gBg.fillCircle(530, 175, 160);
        break;
      default:
        bgColor = 0x04040f;
        starPalette = [0xffffff];
        this.gBg.fillStyle(bgColor, 1);
        this.gBg.fillRect(0, 0, VIEW_W, VIEW_H);
        break;
    }

    for (const s of STARS) {
      const col = starPalette[Math.floor(s.a * 11) % starPalette.length];
      this.gBg.fillStyle(col, s.a);
      this.gBg.fillCircle(s.x, s.y, s.r);
    }
  }

  private drawBodies() {
    this.gBodies.clear();
    for (const body of this.level.bodies) {
      if (body.type === "planet") {
        this.drawPlanet(body);
      } else if (body.type === "black_hole") {
        this.drawBlackHole(body);
      } else if (body.type === "boost") {
        this.drawBoostRing(body);
      }
    }
    // Tee marker
    const tee = this.level.tee;
    this.gBodies.lineStyle(2, 0xffffff, 0.6);
    this.gBodies.strokeCircle(tee.x, tee.y, 8);
    this.gBodies.fillStyle(0xffffff, 0.5);
    this.gBodies.fillCircle(tee.x, tee.y, 3);
  }

  private drawPlanet(body: Body) {
    // Shadow
    this.gBodies.fillStyle(0x000000, 0.3);
    this.gBodies.fillCircle(body.x + 3, body.y + 4, body.radius);
    // Planet body
    this.gBodies.fillStyle(body.color, 1);
    this.gBodies.fillCircle(body.x, body.y, body.radius);
    // Highlight
    this.gBodies.fillStyle(0xffffff, 0.25);
    this.gBodies.fillCircle(body.x - body.radius * 0.3, body.y - body.radius * 0.3,
      body.radius * 0.35);
    // Rim
    this.gBodies.lineStyle(1.5, 0xffffff, 0.15);
    this.gBodies.strokeCircle(body.x, body.y, body.radius);
  }

  private drawBlackHole(body: Body) {
    // Event horizon glow (outer ring)
    this.gBodies.lineStyle(6, 0x9900cc, 0.3);
    this.gBodies.strokeCircle(body.x, body.y, body.radius + 10);
    this.gBodies.lineStyle(3, 0xcc00ff, 0.5);
    this.gBodies.strokeCircle(body.x, body.y, body.radius + 5);
    // Core
    this.gBodies.fillStyle(0x000000, 1);
    this.gBodies.fillCircle(body.x, body.y, body.radius);
    this.gBodies.lineStyle(2, 0xaa00ff, 0.8);
    this.gBodies.strokeCircle(body.x, body.y, body.radius);
  }

  private drawBoostRing(body: Body) {
    // Ring
    this.gBodies.lineStyle(3, body.color, 0.9);
    this.gBodies.strokeCircle(body.x, body.y, body.radius);
    // Directional arrow
    if (body.boostAngle !== undefined) {
      const ax = Math.cos(body.boostAngle) * (body.radius - 4);
      const ay = Math.sin(body.boostAngle) * (body.radius - 4);
      this.gBodies.lineStyle(2, body.color, 1);
      this.gBodies.beginPath();
      this.gBodies.moveTo(body.x - ax * 0.5, body.y - ay * 0.5);
      this.gBodies.lineTo(body.x + ax, body.y + ay);
      this.gBodies.strokePath();
      // Arrowhead
      const perp = body.boostAngle + Math.PI / 2;
      const tip = { x: body.x + ax, y: body.y + ay };
      this.gBodies.fillStyle(body.color, 1);
      this.gBodies.fillTriangle(
        tip.x, tip.y,
        tip.x - Math.cos(body.boostAngle) * 7 + Math.cos(perp) * 4,
        tip.y - Math.sin(body.boostAngle) * 7 + Math.sin(perp) * 4,
        tip.x - Math.cos(body.boostAngle) * 7 - Math.cos(perp) * 4,
        tip.y - Math.sin(body.boostAngle) * 7 - Math.sin(perp) * 4,
      );
    }
  }

  private drawGoal() {
    this.gGoal.clear();
    const g = this.level.goal;
    const r = this.level.goalRadius;
    const pulse = 0.5 + 0.5 * Math.sin(this.pulseT * 3.5);

    if (this.state === "sinking") {
      // Celebration flash
      const flash = 0.6 + 0.4 * Math.sin(this.pulseT * 18);
      this.gGoal.lineStyle(4, 0xffffff, flash);
      this.gGoal.strokeCircle(g.x, g.y, r + 8);
      this.gGoal.lineStyle(3, 0x00ff88, 1);
      this.gGoal.strokeCircle(g.x, g.y, r);
      this.gGoal.fillStyle(0x00ff88, 0.3 + 0.2 * flash);
      this.gGoal.fillCircle(g.x, g.y, r);
      // Flag pole
      this.gGoal.lineStyle(2, 0xffffff, 0.9);
      this.gGoal.beginPath();
      this.gGoal.moveTo(g.x, g.y);
      this.gGoal.lineTo(g.x, g.y - 22);
      this.gGoal.strokePath();
      this.gGoal.fillStyle(0xff4444, 1);
      this.gGoal.fillTriangle(g.x, g.y - 22, g.x + 12, g.y - 17, g.x, g.y - 12);
    } else {
      // Normal pulsing goal ring
      this.gGoal.lineStyle(2.5, 0x00ff88, 0.5 + 0.4 * pulse);
      this.gGoal.strokeCircle(g.x, g.y, r);
      this.gGoal.lineStyle(1.5, 0x00ff88, 0.25 + 0.2 * pulse);
      this.gGoal.strokeCircle(g.x, g.y, r + 6);
      this.gGoal.fillStyle(0x00ff88, 0.12 + 0.08 * pulse);
      this.gGoal.fillCircle(g.x, g.y, r);
      // Flag pole
      this.gGoal.lineStyle(1.5, 0xffffff, 0.5);
      this.gGoal.beginPath();
      this.gGoal.moveTo(g.x, g.y);
      this.gGoal.lineTo(g.x, g.y - 22);
      this.gGoal.strokePath();
      this.gGoal.fillStyle(0xff4444, 0.8);
      this.gGoal.fillTriangle(g.x, g.y - 22, g.x + 12, g.y - 17, g.x, g.y - 12);
    }
  }

  private drawAim() {
    this.gAim.clear();
    if (this.state !== "aiming" || !this.isDragging) return;
    const tee = this.level.tee;
    const clampedDist = Math.min(
      Math.sqrt((this.ptrX - tee.x) ** 2 + (this.ptrY - tee.y) ** 2),
      MAX_DRAG
    );
    const power = (clampedDist / MAX_DRAG) * MAX_POWER;
    const powerFrac = power / MAX_POWER;

    // Power ring on tee
    const ringColor = powerFrac < 0.4 ? 0x00ff88 : powerFrac < 0.75 ? 0xffcc00 : 0xff4444;
    this.gAim.lineStyle(2, ringColor, 0.7);
    this.gAim.strokeCircle(tee.x, tee.y, 12);
    this.gAim.lineStyle(2, ringColor, 1);
    this.gAim.strokeCircle(tee.x, tee.y, 12 * powerFrac);

    // Aim arrow (direction of launch)
    const ex = tee.x + Math.cos(this.aimAngle) * (clampedDist * 0.9);
    const ey = tee.y + Math.sin(this.aimAngle) * (clampedDist * 0.9);
    this.gAim.lineStyle(2, 0xffffff, 0.7);
    this.gAim.beginPath();
    this.gAim.moveTo(tee.x, tee.y);
    this.gAim.lineTo(ex, ey);
    this.gAim.strokePath();
    // Arrowhead
    const perp = this.aimAngle + Math.PI / 2;
    this.gAim.fillStyle(0xffffff, 0.8);
    this.gAim.fillTriangle(
      ex, ey,
      ex - Math.cos(this.aimAngle) * 9 + Math.cos(perp) * 4,
      ey - Math.sin(this.aimAngle) * 9 + Math.sin(perp) * 4,
      ex - Math.cos(this.aimAngle) * 9 - Math.cos(perp) * 4,
      ey - Math.sin(this.aimAngle) * 9 - Math.sin(perp) * 4,
    );

    // Preview trajectory dots
    if (power >= MIN_POWER) {
      const dots = this.computePreview(this.aimAngle, power);
      dots.forEach((dot, i) => {
        const a = 0.75 * (1 - i / dots.length);
        this.gAim.fillStyle(0xaaddff, a);
        this.gAim.fillCircle(dot.x, dot.y, 3);
      });
    }
  }

  private drawTrail() {
    this.gTrail.clear();
    const n = this.trail.length;
    for (let i = 0; i < n; i++) {
      const a = (i / n) * 0.7;
      const r = 1.5 + (i / n) * 2;
      this.gTrail.fillStyle(0xaaddff, a);
      this.gTrail.fillCircle(this.trail[i].x, this.trail[i].y, r);
    }
  }

  private drawProbe() {
    this.gProbe.clear();
    if (this.state === "crashed") return;

    const { x, y } = this.state === "sinking"
      ? this.level.goal  // snap to goal on sink
      : this.probe;

    // Glow
    this.gProbe.fillStyle(0x88ccff, 0.2);
    this.gProbe.fillCircle(x, y, PROBE_R + 4);
    // Body
    this.gProbe.fillStyle(0xffffff, 1);
    this.gProbe.fillCircle(x, y, PROBE_R);
    // Shimmer
    this.gProbe.fillStyle(0xaaddff, 0.5);
    this.gProbe.fillCircle(x - 2, y - 2, PROBE_R * 0.45);
  }
}
