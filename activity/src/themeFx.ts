// Canvas-based animated theme backdrops.
//
// The premium "Raining Chips" and "Starfield" themes were originally CSS
// body::after layers — several repeating background-gradients animated across
// the full viewport. Discord's embedded webview re-rasterizes those patterns
// constantly, which lagged the whole activity. This module replaces them with
// ONE small fixed <canvas> drawing a few dozen particles via
// requestAnimationFrame: orders of magnitude cheaper, and the visuals get to
// be much richer (3D-tumbling poker chips, parallax twinkle + shooting stars).
//
// Perf guardrails: device-pixel-ratio capped, particle counts scale with
// viewport area (capped), the loop pauses while the tab is hidden, and
// prefers-reduced-motion renders a single static frame instead of animating.

const DPR_CAP = 1.5;

type FrameFn = (ctx: CanvasRenderingContext2D, w: number, h: number, dt: number, t: number) => void;

interface FxRenderer {
  init(w: number, h: number): void;
  /** Fit existing particles to new bounds WITHOUT reseeding — init() on every
   * resize event makes the whole field teleport mid-drag. */
  resize(w: number, h: number): void;
  frame: FrameFn;
}

/* ── Raining Chips ───────────────────────────────────────────────────── */

interface Chip {
  x: number; y: number; r: number;
  vy: number;            // fall speed px/s
  swayAmp: number; swayFreq: number; swayPhase: number;
  spin: number; vspin: number;      // z-rotation
  tumble: number; vtumble: number;  // x-axis flip (ellipse squash)
  color: [string, string];          // body, dark rim
  alpha: number;
}

// Classic casino chip colorways: [face, rim]
const CHIP_COLORS: [string, string][] = [
  ["#e0b13c", "#9c7a24"], // gold
  ["#d8434b", "#8f2329"], // red
  ["#3d6db8", "#27477a"], // blue
  ["#2f9e54", "#1d6435"], // green
  ["#8a5fd0", "#5a3a8f"], // purple
  ["#2e3240", "#15171f"], // black
];

class ChipsFx implements FxRenderer {
  private chips: Chip[] = [];

  private targetCount(w: number): number {
    return Math.min(26, Math.max(12, Math.round(w / 55)));
  }

  init(w: number, h: number) {
    this.chips = [];
    for (let i = 0; i < this.targetCount(w); i++) this.chips.push(this.spawn(w, h, true));
  }

  resize(w: number, h: number) {
    // Keep every chip where it is (proportionally) — just top up or trim.
    for (const c of this.chips) {
      if (c.x > w) c.x = Math.random() * w;
      if (c.y > h + c.r * 3) c.y = Math.random() * h;
    }
    const target = this.targetCount(w);
    while (this.chips.length < target) this.chips.push(this.spawn(w, h, true));
    if (this.chips.length > target) this.chips.length = target;
  }

  private spawn(w: number, h: number, anywhere: boolean): Chip {
    const depth = 0.35 + Math.random() * 0.65; // 1 = foreground
    const r = 7 + depth * 13;
    return {
      x: Math.random() * w,
      y: anywhere ? Math.random() * h : -r * 2.5,
      r,
      vy: (28 + depth * 52) * (0.85 + Math.random() * 0.3),
      swayAmp: 8 + Math.random() * 18,
      swayFreq: 0.4 + Math.random() * 0.5,
      swayPhase: Math.random() * Math.PI * 2,
      spin: Math.random() * Math.PI * 2,
      vspin: (Math.random() - 0.5) * 1.6,
      tumble: Math.random() * Math.PI * 2,
      vtumble: 0.8 + Math.random() * 1.4,
      color: CHIP_COLORS[(Math.random() * CHIP_COLORS.length) | 0],
      alpha: 0.30 + depth * 0.55,
    };
  }

  frame(ctx: CanvasRenderingContext2D, w: number, h: number, dt: number, t: number) {
    for (let i = 0; i < this.chips.length; i++) {
      const c = this.chips[i];
      c.y += c.vy * dt;
      c.spin += c.vspin * dt;
      c.tumble += c.vtumble * dt;
      if (c.y > h + c.r * 3) this.chips[i] = this.spawn(w, h, false);
      const x = c.x + Math.sin(t * c.swayFreq + c.swayPhase) * c.swayAmp;

      // Ellipse squash simulates the chip flipping toward/away from camera.
      const squash = Math.abs(Math.cos(c.tumble)) * 0.82 + 0.18;
      ctx.save();
      ctx.translate(x, c.y);
      ctx.rotate(c.spin);
      ctx.scale(1, squash);
      ctx.globalAlpha = c.alpha;

      // Body
      ctx.beginPath();
      ctx.arc(0, 0, c.r, 0, Math.PI * 2);
      ctx.fillStyle = c.color[0];
      ctx.fill();
      // Rim
      ctx.lineWidth = Math.max(1.5, c.r * 0.16);
      ctx.strokeStyle = c.color[1];
      ctx.stroke();
      // Edge ticks (the classic 6 white dashes around a poker chip)
      ctx.strokeStyle = "rgba(255,255,255,0.85)";
      ctx.lineWidth = Math.max(1.5, c.r * 0.18);
      for (let k = 0; k < 6; k++) {
        const a0 = (k / 6) * Math.PI * 2 + 0.12;
        ctx.beginPath();
        ctx.arc(0, 0, c.r * 0.92, a0, a0 + 0.42);
        ctx.stroke();
      }
      // Inner ring + face highlight
      ctx.beginPath();
      ctx.arc(0, 0, c.r * 0.58, 0, Math.PI * 2);
      ctx.lineWidth = Math.max(1, c.r * 0.08);
      ctx.strokeStyle = "rgba(255,255,255,0.35)";
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(-c.r * 0.3, -c.r * 0.3, c.r * 0.22, 0, Math.PI * 2);
      ctx.fillStyle = "rgba(255,255,255,0.18)";
      ctx.fill();

      ctx.restore();
    }
    ctx.globalAlpha = 1;
  }
}

/* ── Starfield ───────────────────────────────────────────────────────── */

interface Star {
  x: number; y: number; r: number;
  vx: number; vy: number;          // parallax drift
  baseA: number; twAmp: number; twFreq: number; twPhase: number;
  color: string;
}

interface Shooter {
  x: number; y: number; vx: number; vy: number;
  life: number; maxLife: number;
}

const STAR_COLORS = ["#ffffff", "#ffffff", "#cfe0ff", "#bcd0ff", "#ffe9c4"];

class StarfieldFx implements FxRenderer {
  private stars: Star[] = [];
  private shooter: Shooter | null = null;
  private nextShooter = 4; // seconds until first shooting star

  resize(w: number, h: number) {
    // Existing stars keep drifting; out-of-bounds ones re-wrap naturally in
    // frame(). Just top up / trim toward the new density target.
    const target = Math.min(160, Math.max(70, Math.round((w * h) / 16000)));
    while (this.stars.length > target) this.stars.pop();
    while (this.stars.length < target) this.stars.push(this.makeStar(w, h));
  }

  private makeStar(w: number, h: number): Star {
    const layer = Math.random();                  // 0 = far, 1 = near
    const speed = 1.5 + layer * 7;                // px/s — very slow drift
    return {
      x: Math.random() * w,
      y: Math.random() * h,
      r: 0.5 + layer * 1.4 + (Math.random() < 0.06 ? 0.9 : 0),
      vx: -speed,
      vy: -speed * 0.45,
      baseA: 0.35 + layer * 0.45,
      twAmp: 0.15 + Math.random() * 0.35,
      twFreq: 0.4 + Math.random() * 1.4,
      twPhase: Math.random() * Math.PI * 2,
      color: STAR_COLORS[(Math.random() * STAR_COLORS.length) | 0],
    };
  }

  init(w: number, h: number) {
    const count = Math.min(160, Math.max(70, Math.round((w * h) / 16000)));
    this.stars = [];
    for (let i = 0; i < count; i++) this.stars.push(this.makeStar(w, h));
    this.shooter = null;
  }

  frame(ctx: CanvasRenderingContext2D, w: number, h: number, dt: number, t: number) {
    for (const s of this.stars) {
      s.x += s.vx * dt;
      s.y += s.vy * dt;
      if (s.x < -3) s.x += w + 6;
      if (s.y < -3) s.y += h + 6;
      const a = Math.min(1, Math.max(0.08, s.baseA + Math.sin(t * s.twFreq + s.twPhase) * s.twAmp));
      ctx.globalAlpha = a;
      ctx.fillStyle = s.color;
      ctx.beginPath();
      ctx.arc(s.x, s.y, s.r, 0, Math.PI * 2);
      ctx.fill();
      // Cross glint on the handful of bright stars
      if (s.r > 1.7) {
        ctx.globalAlpha = a * 0.45;
        ctx.strokeStyle = s.color;
        ctx.lineWidth = 0.8;
        const g = s.r * 3.4;
        ctx.beginPath();
        ctx.moveTo(s.x - g, s.y); ctx.lineTo(s.x + g, s.y);
        ctx.moveTo(s.x, s.y - g); ctx.lineTo(s.x, s.y + g);
        ctx.stroke();
      }
    }

    // Occasional shooting star
    this.nextShooter -= dt;
    if (!this.shooter && this.nextShooter <= 0) {
      const speed = 380 + Math.random() * 260;
      const ang = Math.PI * (0.12 + Math.random() * 0.14); // shallow down-left
      this.shooter = {
        x: w * (0.25 + Math.random() * 0.7),
        y: h * Math.random() * 0.4,
        vx: -Math.cos(ang) * speed,
        vy: Math.sin(ang) * speed,
        life: 0,
        maxLife: 0.7 + Math.random() * 0.4,
      };
      this.nextShooter = 7 + Math.random() * 9;
    }
    const sh = this.shooter;
    if (sh) {
      sh.life += dt;
      sh.x += sh.vx * dt;
      sh.y += sh.vy * dt;
      if (sh.life >= sh.maxLife) {
        this.shooter = null;
      } else {
        const fade = Math.sin((sh.life / sh.maxLife) * Math.PI); // ease in+out
        const tail = 0.13; // seconds of trail
        const grad = ctx.createLinearGradient(sh.x, sh.y, sh.x - sh.vx * tail, sh.y - sh.vy * tail);
        grad.addColorStop(0, `rgba(255,255,255,${0.9 * fade})`);
        grad.addColorStop(1, "rgba(255,255,255,0)");
        ctx.globalAlpha = 1;
        ctx.strokeStyle = grad;
        ctx.lineWidth = 1.6;
        ctx.beginPath();
        ctx.moveTo(sh.x, sh.y);
        ctx.lineTo(sh.x - sh.vx * tail, sh.y - sh.vy * tail);
        ctx.stroke();
      }
    }
    ctx.globalAlpha = 1;
  }
}

/* ── Inferno (rising embers) ─────────────────────────────────────────── */

interface Ember {
  x: number; y: number; r: number;
  vy: number; swayAmp: number; swayFreq: number; swayPhase: number;
  flickerFreq: number; flickerPhase: number; baseA: number;
  hue: number; // 18 (deep orange) .. 48 (yellow)
}

class InfernoFx implements FxRenderer {
  private embers: Ember[] = [];
  private targetCount(w: number, h: number) {
    return Math.min(90, Math.max(36, Math.round((w * h) / 26000)));
  }
  init(w: number, h: number) {
    this.embers = [];
    for (let i = 0; i < this.targetCount(w, h); i++) this.embers.push(this.spawn(w, h, true));
  }
  resize(w: number, h: number) {
    const target = this.targetCount(w, h);
    for (const e of this.embers) if (e.x > w) e.x = Math.random() * w;
    while (this.embers.length < target) this.embers.push(this.spawn(w, h, true));
    if (this.embers.length > target) this.embers.length = target;
  }
  private spawn(w: number, h: number, anywhere: boolean): Ember {
    const depth = 0.35 + Math.random() * 0.65;
    return {
      x: Math.random() * w,
      y: anywhere ? Math.random() * h : h + 8 + Math.random() * 20,
      r: 0.8 + depth * 2.2,
      vy: (22 + depth * 46) * (0.8 + Math.random() * 0.4),
      swayAmp: 6 + Math.random() * 16,
      swayFreq: 0.5 + Math.random() * 0.8,
      swayPhase: Math.random() * Math.PI * 2,
      flickerFreq: 4 + Math.random() * 6,
      flickerPhase: Math.random() * Math.PI * 2,
      baseA: 0.3 + depth * 0.5,
      hue: 18 + Math.random() * 30,
    };
  }
  frame(ctx: CanvasRenderingContext2D, w: number, h: number, dt: number, t: number) {
    ctx.globalCompositeOperation = "lighter";
    for (let i = 0; i < this.embers.length; i++) {
      const e = this.embers[i];
      e.y -= e.vy * dt;
      if (e.y < -10) { this.embers[i] = this.spawn(w, h, false); continue; }
      const x = e.x + Math.sin(t * e.swayFreq + e.swayPhase) * e.swayAmp;
      const flick = 0.6 + 0.4 * Math.sin(t * e.flickerFreq + e.flickerPhase);
      const a = e.baseA * flick * Math.min(1, e.y / h + 0.2); // fade as they rise
      const grad = ctx.createRadialGradient(x, e.y, 0, x, e.y, e.r * 4);
      grad.addColorStop(0, `hsla(${e.hue}, 100%, 65%, ${a})`);
      grad.addColorStop(0.5, `hsla(${e.hue - 8}, 100%, 50%, ${a * 0.5})`);
      grad.addColorStop(1, "hsla(0, 100%, 40%, 0)");
      ctx.fillStyle = grad;
      ctx.beginPath();
      ctx.arc(x, e.y, e.r * 4, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.globalCompositeOperation = "source-over";
    ctx.globalAlpha = 1;
  }
}

/* ── Frost (gentle snow) ─────────────────────────────────────────────── */

interface Flake {
  x: number; y: number; r: number;
  vy: number; swayAmp: number; swayFreq: number; swayPhase: number;
  alpha: number; spin: number; vspin: number;
}

class FrostFx implements FxRenderer {
  private flakes: Flake[] = [];
  private targetCount(w: number, h: number) {
    return Math.min(120, Math.max(50, Math.round((w * h) / 18000)));
  }
  init(w: number, h: number) {
    this.flakes = [];
    for (let i = 0; i < this.targetCount(w, h); i++) this.flakes.push(this.spawn(w, h, true));
  }
  resize(w: number, h: number) {
    const target = this.targetCount(w, h);
    for (const f of this.flakes) if (f.x > w) f.x = Math.random() * w;
    while (this.flakes.length < target) this.flakes.push(this.spawn(w, h, true));
    if (this.flakes.length > target) this.flakes.length = target;
  }
  private spawn(w: number, h: number, anywhere: boolean): Flake {
    const depth = 0.3 + Math.random() * 0.7;
    return {
      x: Math.random() * w,
      y: anywhere ? Math.random() * h : -8,
      r: 1 + depth * 2.6,
      vy: (14 + depth * 30) * (0.8 + Math.random() * 0.4),
      swayAmp: 10 + Math.random() * 22,
      swayFreq: 0.3 + Math.random() * 0.5,
      swayPhase: Math.random() * Math.PI * 2,
      alpha: 0.35 + depth * 0.5,
      spin: Math.random() * Math.PI * 2,
      vspin: (Math.random() - 0.5) * 1.2,
    };
  }
  frame(ctx: CanvasRenderingContext2D, w: number, h: number, dt: number, t: number) {
    for (let i = 0; i < this.flakes.length; i++) {
      const f = this.flakes[i];
      f.y += f.vy * dt;
      f.spin += f.vspin * dt;
      if (f.y > h + 8) { this.flakes[i] = this.spawn(w, h, false); continue; }
      const x = f.x + Math.sin(t * f.swayFreq + f.swayPhase) * f.swayAmp;
      ctx.globalAlpha = f.alpha;
      ctx.fillStyle = "#eaf4ff";
      if (f.r > 2.2) {
        // Six-spoke crystal for the larger near flakes.
        ctx.save();
        ctx.translate(x, f.y);
        ctx.rotate(f.spin);
        ctx.strokeStyle = "#eaf4ff";
        ctx.lineWidth = 0.9;
        for (let k = 0; k < 3; k++) {
          const a = (k / 3) * Math.PI;
          ctx.beginPath();
          ctx.moveTo(-Math.cos(a) * f.r * 1.6, -Math.sin(a) * f.r * 1.6);
          ctx.lineTo(Math.cos(a) * f.r * 1.6, Math.sin(a) * f.r * 1.6);
          ctx.stroke();
        }
        ctx.restore();
      } else {
        ctx.beginPath();
        ctx.arc(x, f.y, f.r, 0, Math.PI * 2);
        ctx.fill();
      }
    }
    ctx.globalAlpha = 1;
  }
}

/* ── Fireworks (celebratory bursts) ──────────────────────────────────── */

interface Spark {
  x: number; y: number; vx: number; vy: number;
  life: number; maxLife: number; color: string;
}

const FW_COLORS = ["#ffd24a", "#ff5fa2", "#5fb8ff", "#7dffb0", "#c98aff", "#ff8a4a"];

class FireworksFx implements FxRenderer {
  private sparks: Spark[] = [];
  private next = 0.6;
  init() { this.sparks = []; this.next = 0.6; }
  resize() { /* sparks are transient; nothing to refit */ }
  private burst(w: number, h: number) {
    const cx = w * (0.15 + Math.random() * 0.7);
    const cy = h * (0.12 + Math.random() * 0.4);
    const color = FW_COLORS[(Math.random() * FW_COLORS.length) | 0];
    const n = 28 + ((Math.random() * 22) | 0);
    const speed = 70 + Math.random() * 90;
    for (let i = 0; i < n; i++) {
      const a = (i / n) * Math.PI * 2 + Math.random() * 0.2;
      const s = speed * (0.6 + Math.random() * 0.5);
      this.sparks.push({
        x: cx, y: cy,
        vx: Math.cos(a) * s, vy: Math.sin(a) * s,
        life: 0, maxLife: 1 + Math.random() * 0.7, color,
      });
    }
  }
  frame(ctx: CanvasRenderingContext2D, w: number, h: number, dt: number) {
    this.next -= dt;
    if (this.next <= 0) { this.burst(w, h); this.next = 0.9 + Math.random() * 1.6; }
    ctx.globalCompositeOperation = "lighter";
    for (let i = this.sparks.length - 1; i >= 0; i--) {
      const s = this.sparks[i];
      s.life += dt;
      if (s.life >= s.maxLife) { this.sparks.splice(i, 1); continue; }
      s.vy += 42 * dt;            // gravity
      s.vx *= 1 - 0.6 * dt;       // drag
      s.vy *= 1 - 0.6 * dt;
      s.x += s.vx * dt;
      s.y += s.vy * dt;
      const a = 1 - s.life / s.maxLife;
      ctx.globalAlpha = a;
      ctx.fillStyle = s.color;
      ctx.beginPath();
      ctx.arc(s.x, s.y, 1.8 * a + 0.6, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.globalCompositeOperation = "source-over";
    ctx.globalAlpha = 1;
  }
}

/* ── Sakura (drifting cherry blossom petals) ─────────────────────────── */

interface Petal {
  x: number; y: number; r: number;
  vy: number;                       // fall speed px/s
  swayAmp: number; swayFreq: number; swayPhase: number;
  spin: number; vspin: number;      // in-plane rotation
  flip: number; vflip: number;      // edge-on tumble (x-scale squash)
  color: string;
  alpha: number;
}

// Blossom pinks, palest first. Petals catch the light unevenly, so the field
// reads better with a spread of tints than with one flat pink.
const PETAL_COLORS = ["#ffd7e6", "#ffc2da", "#ffaccd", "#ff97bf", "#f5b8d0"];

class SakuraFx implements FxRenderer {
  private petals: Petal[] = [];

  private targetCount(w: number, h: number) {
    return Math.min(70, Math.max(28, Math.round((w * h) / 24000)));
  }

  init(w: number, h: number) {
    this.petals = [];
    for (let i = 0; i < this.targetCount(w, h); i++) this.petals.push(this.spawn(w, h, true));
  }

  resize(w: number, h: number) {
    for (const p of this.petals) if (p.x > w + 40) p.x = Math.random() * w;
    const target = this.targetCount(w, h);
    while (this.petals.length < target) this.petals.push(this.spawn(w, h, true));
    if (this.petals.length > target) this.petals.length = target;
  }

  private spawn(w: number, h: number, anywhere: boolean): Petal {
    const depth = 0.35 + Math.random() * 0.65; // 1 = foreground
    return {
      // Spawn a little left of frame: petals drift right as they fall, so
      // starting at x=0 leaves a bare stripe down the left edge.
      x: Math.random() * (w + 120) - 60,
      y: anywhere ? Math.random() * h : -20,
      r: 4 + depth * 7,
      vy: (26 + depth * 44) * (0.85 + Math.random() * 0.3),
      swayAmp: 14 + Math.random() * 30,
      swayFreq: 0.25 + Math.random() * 0.4,
      swayPhase: Math.random() * Math.PI * 2,
      spin: Math.random() * Math.PI * 2,
      vspin: (Math.random() - 0.5) * 1.3,
      flip: Math.random() * Math.PI * 2,
      vflip: 0.7 + Math.random() * 1.5,
      color: PETAL_COLORS[(Math.random() * PETAL_COLORS.length) | 0],
      alpha: 0.35 + depth * 0.5,
    };
  }

  /** One petal: a rounded teardrop with the notched tip real sakura petals have,
   *  drawn at the origin along +Y so the caller owns rotation/squash. */
  private petalPath(ctx: CanvasRenderingContext2D, r: number) {
    ctx.beginPath();
    ctx.moveTo(0, -r * 0.9);                                  // stem end
    ctx.bezierCurveTo(r * 0.85, -r * 0.5, r * 0.7, r * 0.6, r * 0.22, r);
    ctx.quadraticCurveTo(0, r * 0.72, -r * 0.22, r);          // the notch at the tip
    ctx.bezierCurveTo(-r * 0.7, r * 0.6, -r * 0.85, -r * 0.5, 0, -r * 0.9);
    ctx.closePath();
  }

  frame(ctx: CanvasRenderingContext2D, w: number, h: number, dt: number, t: number) {
    for (let i = 0; i < this.petals.length; i++) {
      const p = this.petals[i];
      p.y += p.vy * dt;
      // Petals don't fall straight — they slide crosswind while they tumble.
      p.x += p.vy * 0.28 * dt;
      p.spin += p.vspin * dt;
      p.flip += p.vflip * dt;
      if (p.y > h + 20 || p.x > w + 60) { this.petals[i] = this.spawn(w, h, false); continue; }
      const x = p.x + Math.sin(t * p.swayFreq + p.swayPhase) * p.swayAmp;

      // Squashing x simulates the petal turning edge-on to the viewer; a floor
      // keeps it from vanishing entirely at the crossing.
      const edge = Math.abs(Math.cos(p.flip)) * 0.85 + 0.15;
      ctx.save();
      ctx.translate(x, p.y);
      ctx.rotate(p.spin);
      ctx.scale(edge, 1);
      ctx.globalAlpha = p.alpha;
      ctx.fillStyle = p.color;
      this.petalPath(ctx, p.r);
      ctx.fill();
      // Faint centre crease — reads as a fold rather than a flat cutout.
      if (p.r > 7) {
        ctx.globalAlpha = p.alpha * 0.35;
        ctx.strokeStyle = "#c9718f";
        ctx.lineWidth = 0.8;
        ctx.beginPath();
        ctx.moveTo(0, -p.r * 0.7);
        ctx.lineTo(0, p.r * 0.75);
        ctx.stroke();
      }
      ctx.restore();
    }
    ctx.globalAlpha = 1;
  }
}

/* ── Lo-Fi Rain (slanted streaks + a few warm window motes) ──────────── */

interface Drop {
  x: number; y: number;
  len: number; speed: number;
  alpha: number; width: number;
}

interface Mote {
  x: number; y: number; r: number;
  vx: number; vy: number;
  baseA: number; twFreq: number; twPhase: number;
}

// Rain falls at a constant slant; both the streak angle and the per-frame step
// derive from this so the streak always lies exactly along its own motion.
const RAIN_SLANT = 0.26; // dx per dy

class LofiRainFx implements FxRenderer {
  private drops: Drop[] = [];
  private motes: Mote[] = [];

  private dropCount(w: number, h: number) {
    return Math.min(130, Math.max(50, Math.round((w * h) / 14000)));
  }
  private moteCount(w: number, h: number) {
    return Math.min(22, Math.max(8, Math.round((w * h) / 90000)));
  }

  init(w: number, h: number) {
    this.drops = [];
    this.motes = [];
    for (let i = 0; i < this.dropCount(w, h); i++) this.drops.push(this.spawnDrop(w, h, true));
    for (let i = 0; i < this.moteCount(w, h); i++) this.motes.push(this.spawnMote(w, h));
  }

  resize(w: number, h: number) {
    for (const d of this.drops) if (d.x > w + 60) d.x = Math.random() * w;
    const dt = this.dropCount(w, h);
    while (this.drops.length < dt) this.drops.push(this.spawnDrop(w, h, true));
    if (this.drops.length > dt) this.drops.length = dt;
    const mt = this.moteCount(w, h);
    while (this.motes.length < mt) this.motes.push(this.spawnMote(w, h));
    if (this.motes.length > mt) this.motes.length = mt;
  }

  private spawnDrop(w: number, h: number, anywhere: boolean): Drop {
    const depth = 0.3 + Math.random() * 0.7; // 1 = near, falls fast + bright
    return {
      // Slanting right means the top-left corner drains out; overshoot the left
      // edge so the supply keeps up with the drift.
      x: Math.random() * (w + 200) - 200 * RAIN_SLANT * 2,
      y: anywhere ? Math.random() * h : -30,
      len: 10 + depth * 26,
      speed: (420 + depth * 620),
      alpha: 0.10 + depth * 0.26,
      width: 0.7 + depth * 0.9,
    };
  }

  private spawnMote(w: number, h: number): Mote {
    return {
      x: Math.random() * w,
      y: Math.random() * h,
      r: 0.9 + Math.random() * 1.8,
      vx: (Math.random() - 0.5) * 5,
      vy: -(3 + Math.random() * 7),
      baseA: 0.16 + Math.random() * 0.24,
      twFreq: 0.3 + Math.random() * 0.9,
      twPhase: Math.random() * Math.PI * 2,
    };
  }

  frame(ctx: CanvasRenderingContext2D, w: number, h: number, dt: number, t: number) {
    // Rain: one stroked path per depth band would be cheaper still, but at ~130
    // one-segment strokes this is already well under a millisecond.
    ctx.lineCap = "round";
    ctx.strokeStyle = "#bcd6ea";
    for (let i = 0; i < this.drops.length; i++) {
      const d = this.drops[i];
      const step = d.speed * dt;
      d.y += step;
      d.x += step * RAIN_SLANT;
      if (d.y > h + 30) { this.drops[i] = this.spawnDrop(w, h, false); continue; }
      ctx.globalAlpha = d.alpha;
      ctx.lineWidth = d.width;
      ctx.beginPath();
      ctx.moveTo(d.x, d.y);
      ctx.lineTo(d.x - d.len * RAIN_SLANT, d.y - d.len);
      ctx.stroke();
    }

    // A handful of warm lamp-lit motes rising through the room — the one warm
    // note in an otherwise cold palette, and what sells "inside looking out".
    ctx.globalCompositeOperation = "lighter";
    for (const m of this.motes) {
      m.x += m.vx * dt;
      m.y += m.vy * dt;
      if (m.y < -6) { m.y = h + 6; m.x = Math.random() * w; }
      if (m.x < -6) m.x = w + 6;
      if (m.x > w + 6) m.x = -6;
      const a = Math.max(0.04, m.baseA + Math.sin(t * m.twFreq + m.twPhase) * 0.12);
      const grad = ctx.createRadialGradient(m.x, m.y, 0, m.x, m.y, m.r * 5);
      grad.addColorStop(0, `rgba(255, 205, 140, ${a})`);
      grad.addColorStop(1, "rgba(255, 190, 120, 0)");
      ctx.globalAlpha = 1;
      ctx.fillStyle = grad;
      ctx.beginPath();
      ctx.arc(m.x, m.y, m.r * 5, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.globalCompositeOperation = "source-over";
    ctx.globalAlpha = 1;
  }
}

/* ── Engine ──────────────────────────────────────────────────────────── */

const RENDERERS: Record<string, () => FxRenderer> = {
  theme_chips: () => new ChipsFx(),
  theme_starfield: () => new StarfieldFx(),
  theme_inferno: () => new InfernoFx(),
  theme_frost: () => new FrostFx(),
  theme_fireworks: () => new FireworksFx(),
  sakura: () => new SakuraFx(),
  lofi: () => new LofiRainFx(),
};

let canvas: HTMLCanvasElement | null = null;
let ctx: CanvasRenderingContext2D | null = null;
let renderer: FxRenderer | null = null;
let rafId = 0;
let lastTs = 0;
let elapsed = 0;
let currentTheme = "";
let listenersBound = false;
// Heavy games (e.g. Crossy Bucks runs its own Phaser rAF loop) can suspend the
// theme backdrop so two animation loops aren't competing for the frame budget.
let suspended = false;

const reducedMotion = () =>
  typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;

function cssSize(): [number, number] {
  return [window.innerWidth, window.innerHeight];
}

let rendererSeeded = false;

function resize() {
  if (!canvas || !ctx || !renderer) return;
  const dpr = Math.min(DPR_CAP, window.devicePixelRatio || 1);
  const [w, h] = cssSize();
  canvas.width = Math.round(w * dpr);
  canvas.height = Math.round(h * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  // First layout seeds the field; later resizes only re-fit it (reseeding on
  // every resize event made the particles teleport throughout a drag-resize).
  if (rendererSeeded) renderer.resize(w, h);
  else {
    renderer.init(w, h);
    rendererSeeded = true;
  }
  // Keep a static frame painted when the loop won't run (reduced-motion or
  // suspended), so the backdrop still shows instead of going blank.
  if (reducedMotion() || suspended) drawFrame(0);
}

function drawFrame(dt: number) {
  if (!ctx || !canvas || !renderer) return;
  const [w, h] = cssSize();
  ctx.clearRect(0, 0, w, h);
  renderer.frame(ctx, w, h, dt, elapsed);
}

function tick(ts: number) {
  rafId = 0;
  if (!renderer) return;
  const dt = lastTs ? Math.min(0.05, (ts - lastTs) / 1000) : 0.016;
  lastTs = ts;
  elapsed += dt;
  drawFrame(dt);
  rafId = requestAnimationFrame(tick);
}

function startLoop() {
  if (rafId || !renderer || suspended) return;
  if (reducedMotion()) {
    drawFrame(0); // single static frame, no animation
    return;
  }
  lastTs = 0;
  rafId = requestAnimationFrame(tick);
}

function stopLoop() {
  if (rafId) cancelAnimationFrame(rafId);
  rafId = 0;
}

function onVisibility() {
  if (document.hidden) stopLoop();
  else startLoop();
}

/** Pause/resume the theme backdrop loop. Heavy games call suspendThemeFx(true)
 * on mount and suspendThemeFx(false) on unmount so the particle loop isn't
 * stealing frames from the game's own rAF. While suspended the canvas keeps
 * its last frame painted (cheap static backdrop), so nothing visually pops. */
export function suspendThemeFx(on: boolean): void {
  if (suspended === on) return;
  suspended = on;
  if (on) stopLoop();
  else if (!document.hidden) startLoop();
}

function teardown() {
  stopLoop();
  renderer = null;
  if (canvas) canvas.remove();
  canvas = null;
  ctx = null;
}

/** Mount/unmount the canvas backdrop to match the active theme id. */
export function setThemeFx(theme: string): void {
  if (theme === currentTheme) return;
  currentTheme = theme;

  const make = RENDERERS[theme];
  if (!make) {
    teardown();
    return;
  }

  if (!canvas) {
    canvas = document.createElement("canvas");
    canvas.id = "theme-fx";
    // Fixed, behind the app, above the body::before gradient (later sibling
    // at the same negative z-index paints on top).
    canvas.style.cssText =
      "position:fixed;inset:0;z-index:-1;pointer-events:none;display:block;";
    document.body.appendChild(canvas);
    ctx = canvas.getContext("2d");
  }
  if (!listenersBound) {
    window.addEventListener("resize", resize);
    document.addEventListener("visibilitychange", onVisibility);
    listenersBound = true;
  }

  stopLoop();
  elapsed = 0;
  renderer = make();
  rendererSeeded = false;
  resize();
  if (!document.hidden) startLoop();
}
