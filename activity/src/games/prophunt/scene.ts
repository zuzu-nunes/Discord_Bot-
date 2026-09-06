import Phaser from "phaser";
import type { PropHuntSnapshot } from "./types";

// Top-down furnished room for Hide & Hunt — but lit like a stealth game.
// During the hunt the room goes DARK: a hunter sweeps a flashlight beam that
// follows the cursor, a prop gets a small vision bubble, and spectators see all.
// Objects only resolve out of the gloom inside the light — and a moving prop
// kicks up a faint disturbance shimmer that bleeds through the dark, so "moving
// is the tell" really bites. Everything is drawn with Phaser shapes (no assets).
//
// Layers (depth): floor 0 · world 1 (walls/furniture/hunters + names) ·
// darkness RT 2 · fx 3 (pings, disturbances, self-highlight — glow through dark).
//
// The server broadcasts ~8Hz; the scene renders 60fps and lerps positions.
// Movement flushes at ~15Hz; a hunter's click resolves to the nearest object.

export const ROOM_W = 1600;
export const ROOM_H = 1040;
export const VIEW_W = 960;
export const VIEW_H = Math.round((VIEW_W * ROOM_H) / ROOM_W);
const SCALE = VIEW_W / ROOM_W;
const INPUT_HZ = 15;
const CLICK_RADIUS = 64;
const BRUSH = 512; // light brush texture size (radius 256)

const FURNITURE: Record<string, number> = {
  crate: 0x9c6b48, barrel: 0xd1772f, chair: 0x6d4c41,
  plant: 0x43a047, lamp: 0xffca28, stool: 0x8a6d4f,
};

interface RPos { x: number; y: number; angle: number; px: number; py: number; }

export class PropHuntScene extends Phaser.Scene {
  private snap: () => PropHuntSnapshot | null;
  private sendInput: (move: [number, number], aim: number | null) => void;
  private sendShoot: (objectId: string) => void;

  private gFloor!: Phaser.GameObjects.Graphics;
  private gWorld!: Phaser.GameObjects.Graphics;
  private gFx!: Phaser.GameObjects.Graphics;
  private dark!: Phaser.GameObjects.RenderTexture;
  private brush!: Phaser.GameObjects.Image;
  private labels: Map<string, Phaser.GameObjects.Text> = new Map();
  private rObj: Map<string, RPos> = new Map();
  private rHun: Map<string, RPos> = new Map();
  private heat: Map<string, number> = new Map();
  private keys!: Record<string, Phaser.Input.Keyboard.Key>;
  private pointer = { x: ROOM_W / 2, y: ROOM_H / 2 };
  private inputAccum = 0;
  private reduced = false;
  private t = 0;

  constructor(
    snap: () => PropHuntSnapshot | null,
    sendInput: (m: [number, number], aim: number | null) => void,
    sendShoot: (id: string) => void,
  ) {
    super("prophunt");
    this.snap = snap;
    this.sendInput = sendInput;
    this.sendShoot = sendShoot;
  }

  create() {
    this.reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    this.gFloor = this.add.graphics().setDepth(0);
    this.gWorld = this.add.graphics().setDepth(1);
    this.makeLightBrush();
    this.dark = this.add.renderTexture(0, 0, VIEW_W, VIEW_H).setOrigin(0, 0).setDepth(2);
    this.brush = this.make.image({ key: "ph-light", x: 0, y: 0, add: false }).setOrigin(0.5);
    this.gFx = this.add.graphics().setDepth(3);
    this.drawFloor();

    const kb = this.input.keyboard!;
    this.keys = {
      w: kb.addKey("W"), a: kb.addKey("A"), s: kb.addKey("S"), d: kb.addKey("D"),
      up: kb.addKey(Phaser.Input.Keyboard.KeyCodes.UP),
      down: kb.addKey(Phaser.Input.Keyboard.KeyCodes.DOWN),
      left: kb.addKey(Phaser.Input.Keyboard.KeyCodes.LEFT),
      right: kb.addKey(Phaser.Input.Keyboard.KeyCodes.RIGHT),
    };
    this.input.on("pointermove", (p: Phaser.Input.Pointer) => { this.pointer = { x: p.x / SCALE, y: p.y / SCALE }; });
    this.input.on("pointerdown", (p: Phaser.Input.Pointer) => { this.pointer = { x: p.x / SCALE, y: p.y / SCALE }; this.onClick(); });
  }

  private makeLightBrush() {
    if (this.textures.exists("ph-light")) return;
    const cv = this.textures.createCanvas("ph-light", BRUSH, BRUSH);
    if (!cv) return;
    const ctx = cv.getContext();
    const g = ctx.createRadialGradient(BRUSH / 2, BRUSH / 2, 0, BRUSH / 2, BRUSH / 2, BRUSH / 2);
    g.addColorStop(0, "rgba(255,255,255,1)");
    g.addColorStop(0.55, "rgba(255,255,255,0.85)");
    g.addColorStop(1, "rgba(255,255,255,0)");
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, BRUSH, BRUSH);
    cv.refresh();
  }

  private drawFloor() {
    const g = this.gFloor;
    g.clear();
    g.fillStyle(0x1a1f2b, 1).fillRect(0, 0, VIEW_W, VIEW_H);
    // a couple of "rugs" / zone tints for furnished feel
    g.fillStyle(0x232a3a, 0.6).fillRoundedRect(VIEW_W * 0.08, VIEW_H * 0.12, VIEW_W * 0.3, VIEW_H * 0.3, 14);
    g.fillStyle(0x2a2233, 0.5).fillRoundedRect(VIEW_W * 0.6, VIEW_H * 0.55, VIEW_W * 0.3, VIEW_H * 0.32, 14);
    g.lineStyle(1, 0x222838, 1);
    for (let x = 60 * SCALE; x < VIEW_W; x += 60 * SCALE) g.lineBetween(x, 0, x, VIEW_H);
    for (let y = 60 * SCALE; y < VIEW_H; y += 60 * SCALE) g.lineBetween(0, y, VIEW_W, y);
    g.lineStyle(3, 0x3c4760, 1).strokeRect(1.5, 1.5, VIEW_W - 3, VIEW_H - 3);
  }

  private onClick() {
    const s = this.snap();
    if (!s || s.your_team !== "hunter" || s.phase !== "hunting" || s.you_out || s.spectator) return;
    let best: string | null = null, bd = CLICK_RADIUS * CLICK_RADIUS;
    for (const o of s.objects) {
      const d = (o[1] - this.pointer.x) ** 2 + (o[2] - this.pointer.y) ** 2;
      if (d < bd) { bd = d; best = o[0]; }
    }
    if (best) this.sendShoot(best);
  }

  update(_t: number, deltaMs: number) {
    const s = this.snap();
    if (!s) return;
    this.t += deltaMs / 1000;
    const dt = Math.min(deltaMs / 1000, 0.05);
    const k = this.reduced ? 1 : Math.min(1, dt * 14);

    // Lerp objects, track per-object movement "heat" for the disturbance tell.
    const seenObj = new Set<string>();
    for (const o of s.objects) {
      seenObj.add(o[0]);
      let r = this.rObj.get(o[0]);
      if (!r) { r = { x: o[1], y: o[2], angle: 0, px: o[1], py: o[2] }; this.rObj.set(o[0], r); }
      r.px = r.x; r.py = r.y;
      r.x += (o[1] - r.x) * k;
      r.y += (o[2] - r.y) * k;
      const moved = Math.hypot(r.x - r.px, r.y - r.py) / (dt || 0.016); // units/sec
      const h = (this.heat.get(o[0]) ?? 0) * 0.9 + (moved > 14 ? Math.min(0.4, moved / 200) : 0);
      this.heat.set(o[0], Math.min(1, h));
    }
    for (const id of [...this.rObj.keys()]) if (!seenObj.has(id)) { this.rObj.delete(id); this.heat.delete(id); }

    const seenHun = new Set<string>();
    for (const h of s.hunters) {
      seenHun.add(h.pid);
      let r = this.rHun.get(h.pid);
      if (!r) { r = { x: h.x, y: h.y, angle: h.angle, px: h.x, py: h.y }; this.rHun.set(h.pid, r); }
      r.x += (h.x - r.x) * k;
      r.y += (h.y - r.y) * k;
      r.angle = lerpAngle(r.angle, h.angle, k);
    }
    for (const id of [...this.rHun.keys()]) if (!seenHun.has(id)) this.rHun.delete(id);

    this.drawWorld(s);
    this.drawDarkness(s);
    this.drawFx(s);

    this.inputAccum += deltaMs;
    if (this.inputAccum >= 1000 / INPUT_HZ) { this.inputAccum = 0; this.flushInput(s); }
  }

  private myPos(s: PropHuntSnapshot): { x: number; y: number } | null {
    if (s.your_team === "hunter") {
      const r = s.you ? this.rHun.get(s.you) : null;
      return r ? { x: r.x, y: r.y } : null;
    }
    if (s.your_object_id) {
      const r = this.rObj.get(s.your_object_id);
      return r ? { x: r.x, y: r.y } : null;
    }
    return null;
  }

  private flushInput(s: PropHuntSnapshot) {
    if (s.spectator || s.you_out) return;
    let mx = 0, my = 0;
    if (this.keys.a.isDown || this.keys.left.isDown) mx -= 1;
    if (this.keys.d.isDown || this.keys.right.isDown) mx += 1;
    if (this.keys.w.isDown || this.keys.up.isDown) my -= 1;
    if (this.keys.s.isDown || this.keys.down.isDown) my += 1;
    const mag = Math.hypot(mx, my) || 1;
    let aim: number | null = null;
    if (s.your_team === "hunter") {
      const me = this.myPos(s);
      if (me) aim = Math.atan2(this.pointer.y - me.y, this.pointer.x - me.x);
    }
    this.sendInput([mx / mag, my / mag], aim);
  }

  // ── rendering ──────────────────────────────────────────────────────────
  private label(key: string, text: string): Phaser.GameObjects.Text {
    let tt = this.labels.get(key);
    if (!tt) {
      tt = this.add.text(0, 0, text, {
        fontFamily: "system-ui, sans-serif", fontSize: "11px", color: "#e7edf7",
      }).setOrigin(0.5, 1).setDepth(1);
      this.labels.set(key, tt);
    }
    return tt;
  }

  private drawWorld(s: PropHuntSnapshot) {
    const g = this.gWorld;
    g.clear();
    const used = new Set<string>();

    for (const w of s.room.walls) {
      g.fillStyle(0x2a3142, 1).fillRect(w[0] * SCALE, w[1] * SCALE, w[2] * SCALE, w[3] * SCALE);
      g.lineStyle(1.5, 0x445070, 1).strokeRect(w[0] * SCALE, w[1] * SCALE, w[2] * SCALE, w[3] * SCALE);
    }

    for (const o of s.objects) {
      const r = this.rObj.get(o[0])!;
      this.drawFurniture(g, r.x * SCALE, r.y * SCALE, o[3]);
    }

    const R = 18 * SCALE;
    for (const h of s.hunters) {
      const r = this.rHun.get(h.pid)!;
      const x = r.x * SCALE, y = r.y * SCALE;
      const lab = this.label("h" + h.pid, h.name);
      used.add("h" + h.pid);
      if (!h.alive) { g.fillStyle(0x4a3030, 0.5).fillCircle(x, y, R); lab.setVisible(false); continue; }
      const me = h.pid === s.you;
      g.lineStyle(4, 0xef5350, 0.9);
      g.lineBetween(x, y, x + Math.cos(r.angle) * (R + 8), y + Math.sin(r.angle) * (R + 8));
      g.fillStyle(me ? 0xff8a80 : 0xe53935, 1).fillCircle(x, y, R);
      g.lineStyle(me ? 3 : 1.5, me ? 0xffffff : 0x2a0e0e, 1).strokeCircle(x, y, R);
      const hp = Math.max(0, Math.min(100, h.hp));
      g.fillStyle(0x000000, 0.5).fillRect(x - R, y - R - 8, R * 2, 4);
      g.fillStyle(hp > 30 ? 0x66bb6a : 0xef5350, 1).fillRect(x - R, y - R - 8, R * 2 * (hp / 100), 4);
      lab.setVisible(true).setPosition(x, y - R - 10);
    }
    for (const [key, tt] of this.labels) if (!used.has(key)) tt.setVisible(false);
  }

  private drawDarkness(s: PropHuntSnapshot) {
    this.dark.clear();
    // Spectators always see the lit room.
    if (s.spectator) return;
    // Hunters are blind during the hide phase: full blackout (the server has
    // already stripped the room contents, this just seals the view). The prep
    // overlay in PropHunt.tsx sits on top. Props keep the lights on so they can
    // choose a hiding spot.
    if (s.phase === "hiding" && s.your_team === "hunter") {
      this.dark.fill(0x04060d, 1);
      return;
    }
    // Lights-on for setup (as a prop), breaks, and results.
    if (s.phase !== "hunting") return;
    this.dark.fill(0x04060d, 0.9);
    const me = this.myPos(s);
    if (!me) { this.dark.fill(0x04060d, 0.12); return; }
    const mx = me.x * SCALE, my = me.y * SCALE;
    if (s.your_team === "hunter") {
      // Flashlight beam following the cursor + a faint self glow.
      const aim = Math.atan2(this.pointer.y - me.y, this.pointer.x - me.x);
      this.erase(mx, my, 95 * SCALE);                 // ambient bubble at the hunter
      for (let i = 0; i < 6; i++) {
        const d = (40 + i * 64) * SCALE;
        const rr = (118 - i * 13) * SCALE;
        this.erase(mx + Math.cos(aim) * d, my + Math.sin(aim) * d, rr);
      }
    } else {
      // Prop: a modest vision bubble — you can see your immediate surroundings.
      this.erase(mx, my, 165 * SCALE);
    }
    // Taunt pings briefly light their spot for everyone (the forced reveal).
    for (const p of s.pings) this.erase(p[0] * SCALE, p[1] * SCALE, 90 * SCALE * (p[2] / 3));
  }

  private erase(x: number, y: number, radius: number) {
    this.brush.setPosition(x, y).setScale((radius * 2) / BRUSH);
    this.dark.erase(this.brush);
  }

  private drawFx(s: PropHuntSnapshot) {
    const g = this.gFx;
    g.clear();
    // Disturbance shimmer — a moving object kicks up dust that bleeds through
    // the dark, even at the edge of the light. The hunter's core skill cue.
    for (const o of s.objects) {
      const h = this.heat.get(o[0]) ?? 0;
      if (h > 0.06) {
        const r = this.rObj.get(o[0])!;
        const x = r.x * SCALE, y = r.y * SCALE;
        const pulse = 8 + (1 - (this.t % 1)) * 10;
        g.lineStyle(2, 0xfff1b0, Math.min(0.5, h)).strokeCircle(x, y, pulse);
        g.fillStyle(0xfff1b0, Math.min(0.25, h * 0.5)).fillCircle(x, y, 3);
      }
    }
    // Your own disguise marker (only you get your_object_id).
    if (s.your_object_id) {
      const r = this.rObj.get(s.your_object_id);
      if (r) g.lineStyle(2, 0x57f287, 0.9).strokeCircle(r.x * SCALE, r.y * SCALE, 22 * SCALE + Math.sin(this.t * 4) * 2);
    }
    // Taunt rings
    for (const p of s.pings) {
      const tt = p[2] / 3;
      g.lineStyle(2.5, 0xffd54f, Math.max(0, tt)).strokeCircle(p[0] * SCALE, p[1] * SCALE, (1 - tt) * 70 + 12);
    }
    // Found bursts
    for (const f of s.found_fx) {
      const x = f[0] * SCALE, y = f[1] * SCALE;
      g.lineStyle(3, 0xff5252, 0.9);
      g.lineBetween(x - 12, y - 12, x + 12, y + 12);
      g.lineBetween(x - 12, y + 12, x + 12, y - 12);
    }
  }

  private drawFurniture(g: Phaser.GameObjects.Graphics, x: number, y: number, kind: string) {
    const col = FURNITURE[kind] ?? 0x9c6b48;
    const r = 19 * SCALE;
    g.fillStyle(0x000000, 0.28).fillEllipse(x, y + r * 0.7, r * 2.1, r * 0.8); // soft drop shadow
    switch (kind) {
      case "barrel":
        g.fillStyle(col, 1).fillCircle(x, y, r);
        g.lineStyle(2, 0x5d3a18, 0.9).strokeCircle(x, y, r);
        g.lineBetween(x - r, y, x + r, y);
        g.fillStyle(0xffffff, 0.12).fillCircle(x - r * 0.3, y - r * 0.3, r * 0.4);
        break;
      case "plant":
        g.fillStyle(0x6d4c41, 1).fillRoundedRect(x - r * 0.6, y, r * 1.2, r * 0.85, 3);
        g.fillStyle(col, 1).fillCircle(x, y - r * 0.35, r * 0.85);
        g.fillStyle(0x66bb6a, 0.8).fillCircle(x - r * 0.4, y - r * 0.5, r * 0.4);
        break;
      case "lamp":
        g.fillStyle(0x4e4a3a, 1).fillRect(x - 2, y, 4, r);
        g.fillStyle(col, 0.95).fillTriangle(x - r * 0.75, y, x + r * 0.75, y, x, y - r);
        g.fillStyle(0xfff7cc, 0.5).fillTriangle(x - r * 0.4, y - r * 0.2, x + r * 0.4, y - r * 0.2, x, y - r * 0.8);
        break;
      case "chair":
        g.fillStyle(col, 1).fillRoundedRect(x - r * 0.8, y - r * 0.4, r * 1.6, r * 1.2, 3);
        g.fillStyle(0x4e342e, 1).fillRoundedRect(x - r * 0.8, y - r * 0.85, r * 1.6, r * 0.4, 2);
        break;
      case "stool":
        g.fillStyle(col, 1).fillCircle(x, y, r * 0.85);
        g.lineStyle(1.5, 0x4e342e, 1).strokeCircle(x, y, r * 0.85);
        g.fillStyle(0xffffff, 0.1).fillCircle(x - r * 0.25, y - r * 0.25, r * 0.35);
        break;
      default: // crate
        g.fillStyle(col, 1).fillRoundedRect(x - r, y - r, r * 2, r * 2, 3);
        g.lineStyle(2, 0x5d4037, 1).strokeRoundedRect(x - r, y - r, r * 2, r * 2, 3);
        g.lineBetween(x - r, y - r, x + r, y + r);
        g.lineBetween(x + r, y - r, x - r, y + r);
        break;
    }
  }
}

function lerpAngle(a: number, b: number, t: number): number {
  let d = b - a;
  while (d > Math.PI) d -= Math.PI * 2;
  while (d < -Math.PI) d += Math.PI * 2;
  return a + d * t;
}
