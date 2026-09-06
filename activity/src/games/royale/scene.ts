import Phaser from "phaser";
import type { RoyaleSnapshot, Intent } from "./types";

// Top-down Bucks Royale arena, drawn with Phaser shapes (no assets). The arena
// is large (≈2200²), so instead of cramming the whole map into the view (which
// made every fighter a ~7px speck you couldn't find), the MAIN camera follows
// YOU, zoomed in — you're always centred and big. A second MINIMAP camera in the
// corner shows the whole arena for situational awareness. Geometry is drawn in
// WORLD units; the cameras handle zoom/scroll.
//
// The server broadcasts ~8Hz; the scene renders at 60fps and lerps each fighter
// toward its latest server position. Input flushes at ~20Hz.

export const VIEW = 760;          // canvas px (square)
const VIEW_SPAN = 1100;           // world units visible across the main view
const MINI = 168;                 // minimap size (px)
const INPUT_HZ = 20;

const COLORS = [
  0x4fc3f7, 0xff7043, 0xba68c8, 0x9ccc65, 0xffd54f, 0xf06292,
  0x4db6ac, 0xff8a65, 0x7986cb, 0xa1887f, 0x4dd0e1, 0xaed581,
  0xfff176, 0xe57373,
];

interface Rendered { x: number; y: number; angle: number; }

export class RoyaleScene extends Phaser.Scene {
  private snap: () => RoyaleSnapshot | null;
  private sendInput: (i: Intent) => void;

  private gFloor!: Phaser.GameObjects.Graphics;
  private gStorm!: Phaser.GameObjects.Graphics;
  private gPickups!: Phaser.GameObjects.Graphics;
  private gBullets!: Phaser.GameObjects.Graphics;
  private gPlayers!: Phaser.GameObjects.Graphics;
  private names: Phaser.GameObjects.Text[] = [];
  private mini!: Phaser.Cameras.Scene2D.Camera;
  private hud!: Phaser.Cameras.Scene2D.Camera;
  private gHud!: Phaser.GameObjects.Graphics;

  private rpos: Rendered[] = [];
  private keys!: Record<string, Phaser.Input.Keyboard.Key>;
  private pointerScreen = { x: VIEW / 2, y: VIEW / 4 }; // raw screen px; world is derived each tick
  private firing = false;
  private fireUntil = 0;      // a tap arms firing until this scene-time, so the
                              // shot still goes off when the cooldown next clears
  private dashEdge = false;
  private inputAccum = 0;
  private reduced = false;
  private t = 0;
  private lastSeq = -1;
  private bulletEpoch = 0;   // scene-time when the current snapshot's bullets were authoritative
  private worldW = 2200;
  private worldH = 2200;
  private boundsSet = false;

  constructor(snap: () => RoyaleSnapshot | null, sendInput: (i: Intent) => void) {
    super("royale");
    this.snap = snap;
    this.sendInput = sendInput;
  }

  create() {
    this.reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    this.gFloor = this.add.graphics().setDepth(0);
    this.gStorm = this.add.graphics().setDepth(1);
    this.gPickups = this.add.graphics().setDepth(2);
    this.gBullets = this.add.graphics().setDepth(3);
    this.gPlayers = this.add.graphics().setDepth(4);

    // Minimap camera (top-right): whole arena, zoomed way out.
    this.mini = this.cameras.add(VIEW - MINI - 12, 12, MINI, MINI);
    this.mini.setBackgroundColor(0x0a0d16);
    this.mini.setAlpha(0.92);

    // HUD camera (zoom 1, full view) that renders ONLY the minimap's border
    // frame, fixed on screen and unaffected by the main camera's zoom/scroll.
    this.gHud = this.add.graphics().setScrollFactor(0).setDepth(100);
    this.gHud.fillStyle(0x0a0d16, 0.0);
    this.gHud.lineStyle(3, 0x4fc3f7, 0.9).strokeRoundedRect(VIEW - MINI - 12, 12, MINI, MINI, 6);
    this.gHud.lineStyle(1, 0x0a0d16, 0.9).strokeRoundedRect(VIEW - MINI - 13, 11, MINI + 2, MINI + 2, 7);
    this.hud = this.cameras.add(0, 0, VIEW, VIEW);
    this.hud.transparent = true;
    this.cameras.main.ignore(this.gHud);
    this.mini.ignore(this.gHud);
    this.hud.ignore([this.gFloor, this.gStorm, this.gPickups, this.gBullets, this.gPlayers]);

    const kb = this.input.keyboard!;
    this.keys = {
      w: kb.addKey("W"), a: kb.addKey("A"), s: kb.addKey("S"), d: kb.addKey("D"),
      up: kb.addKey(Phaser.Input.Keyboard.KeyCodes.UP),
      down: kb.addKey(Phaser.Input.Keyboard.KeyCodes.DOWN),
      left: kb.addKey(Phaser.Input.Keyboard.KeyCodes.LEFT),
      right: kb.addKey(Phaser.Input.Keyboard.KeyCodes.RIGHT),
      space: kb.addKey(Phaser.Input.Keyboard.KeyCodes.SPACE),
      shift: kb.addKey(Phaser.Input.Keyboard.KeyCodes.SHIFT),
    };
    kb.on("keydown-SPACE", () => { this.dashEdge = true; });
    kb.on("keydown-SHIFT", () => { this.dashEdge = true; });
    this.input.on("pointermove", (p: Phaser.Input.Pointer) => this.updatePointer(p));
    this.input.on("pointerdown", (p: Phaser.Input.Pointer) => { this.updatePointer(p); this.firing = true; this.fireUntil = this.t + 0.4; });
    this.input.on("pointerup", () => { this.firing = false; });
    this.input.on("gameout", () => { this.firing = false; });
  }

  private updatePointer(p: Phaser.Input.Pointer) {
    // Store the raw SCREEN position; the world point is re-derived every input
    // tick from the live (scrolling) camera, so aim tracks the cursor on screen
    // instead of drifting toward a stale world point as the camera follows you.
    this.pointerScreen = { x: p.x, y: p.y };
  }

  private setupBounds(s: RoyaleSnapshot) {
    this.worldW = s.arena[0];
    this.worldH = s.arena[1];
    const cam = this.cameras.main;
    cam.setBounds(0, 0, this.worldW, this.worldH);
    cam.setZoom(VIEW / VIEW_SPAN);
    this.mini.setBounds(0, 0, this.worldW, this.worldH);
    this.mini.setZoom(MINI / Math.max(this.worldW, this.worldH));
    this.mini.centerOn(this.worldW / 2, this.worldH / 2);
    this.drawFloor();
    this.boundsSet = true;
  }

  private drawFloor() {
    const g = this.gFloor;
    g.clear();
    g.fillStyle(0x12161f, 1).fillRect(0, 0, this.worldW, this.worldH);
    g.lineStyle(2, 0x1d2533, 1);
    const step = 200;
    for (let i = step; i < this.worldW; i += step) g.lineBetween(i, 0, i, this.worldH);
    for (let i = step; i < this.worldH; i += step) g.lineBetween(0, i, this.worldW, i);
    g.lineStyle(6, 0x2b3a52, 1).strokeRect(0, 0, this.worldW, this.worldH);
  }

  update(_time: number, deltaMs: number) {
    const s = this.snap();
    if (!s) return;
    if (!this.boundsSet) this.setupBounds(s);
    this.t += deltaMs / 1000;
    const dt = Math.min(deltaMs / 1000, 0.05);
    // Reset the bullet extrapolation clock each time a fresh snapshot lands.
    if (s.seq !== this.lastSeq) { this.lastSeq = s.seq ?? this.lastSeq; this.bulletEpoch = this.t; }

    while (this.rpos.length < s.players.length) {
      const p = s.players[this.rpos.length];
      this.rpos.push({ x: p[0], y: p[1], angle: p[2] });
    }
    const k = this.reduced ? 1 : Math.min(1, dt * 14);
    for (let i = 0; i < s.players.length; i++) {
      const p = s.players[i];
      const r = this.rpos[i];
      r.x += (p[0] - r.x) * k;
      r.y += (p[1] - r.y) * k;
      r.angle = lerpAngle(r.angle, p[2], k);
    }

    // Follow you (or the centre of the map when spectating/dead).
    const me = s.you;
    if (me != null && this.rpos[me]) this.cameras.main.centerOn(this.rpos[me].x, this.rpos[me].y);
    else this.cameras.main.centerOn(this.worldW / 2, this.worldH / 2);

    this.drawStorm(s);
    this.drawPickups(s);
    this.drawBullets(s);
    this.drawPlayers(s);

    this.inputAccum += deltaMs;
    if (this.inputAccum >= 1000 / INPUT_HZ) { this.inputAccum = 0; this.flushInput(s); }
  }

  private flushInput(s: RoyaleSnapshot) {
    const me = s.you;
    const alive = me != null && s.players[me] && s.players[me][5] === 1;
    if (!alive) { this.dashEdge = false; return; }
    let mx = 0, my = 0;
    if (this.keys.a.isDown || this.keys.left.isDown) mx -= 1;
    if (this.keys.d.isDown || this.keys.right.isDown) mx += 1;
    if (this.keys.w.isDown || this.keys.up.isDown) my -= 1;
    if (this.keys.s.isDown || this.keys.down.isDown) my += 1;
    const mag = Math.hypot(mx, my) || 1;
    // Aim from where the player is rendered (camera centre) toward the live
    // cursor, converted to world space with the current camera transform.
    const wp = this.cameras.main.getWorldPoint(this.pointerScreen.x, this.pointerScreen.y);
    const r = this.rpos[me!];
    const aim = Math.atan2(wp.y - r.y, wp.x - r.x);
    this.sendInput({ move: [mx / mag, my / mag], aim, firing: this.firing || this.t < this.fireUntil, dash: this.dashEdge });
    this.dashEdge = false;
  }

  private drawStorm(s: RoyaleSnapshot) {
    const g = this.gStorm;
    g.clear();
    const { cx, cy, r } = s.storm;
    g.fillStyle(0x7b1fa2, 0.12).fillRect(0, 0, this.worldW, this.worldH);
    g.fillStyle(0x12161f, 1).fillCircle(cx, cy, r);
    g.lineStyle(6, 0xce93d8, 0.95).strokeCircle(cx, cy, r);
    g.lineStyle(18, 0x7b1fa2, 0.16).strokeCircle(cx, cy, r);
  }

  private drawPickups(s: RoyaleSnapshot) {
    const g = this.gPickups;
    g.clear();
    for (const pk of s.pickups) {
      const x = pk[1], y = pk[2];
      const heal = pk[3] === "heal";
      g.fillStyle(heal ? 0x66bb6a : 0xffb300, 0.95);
      g.fillRoundedRect(x - 16, y - 16, 32, 32, 6);
      g.lineStyle(3, 0xffffff, 0.7).strokeRoundedRect(x - 16, y - 16, 32, 32, 6);
    }
  }

  private drawBullets(s: RoyaleSnapshot) {
    const g = this.gBullets;
    g.clear();
    // Advance each bullet along its own velocity since the snapshot landed, so a
    // 900u/s round glides instead of teleporting ~110u every 8Hz frame.
    const age = Math.min(0.2, Math.max(0, this.t - this.bulletEpoch));
    const TAIL = 0.03; // seconds of motion-streak behind the bullet
    for (const b of s.bullets) {
      const vx = b[2] ?? 0, vy = b[3] ?? 0;
      const mine = (b[4] ?? -1) === s.you;
      const x = b[0] + vx * age, y = b[1] + vy * age;
      const core = mine ? 0x9fefff : 0xffc777;
      const streak = mine ? 0x66e0ff : 0xff8a50;
      g.lineStyle(4, streak, 0.5);
      g.lineBetween(x - vx * TAIL, y - vy * TAIL, x, y); // streak shows heading
      g.fillStyle(core, 1).fillCircle(x, y, 6);
    }
  }

  private drawPlayers(s: RoyaleSnapshot) {
    const g = this.gPlayers;
    g.clear();
    const R = 24;
    for (let i = 0; i < s.players.length; i++) {
      const p = s.players[i];
      const alive = p[5] === 1;
      const r = this.rpos[i];
      const x = r.x, y = r.y;
      const col = COLORS[i % COLORS.length];
      let nameObj = this.names[i];
      if (!nameObj) {
        nameObj = this.add.text(0, 0, "", {
          fontFamily: "system-ui, sans-serif", fontSize: "18px", color: "#dfe7f3",
          stroke: "#0b0e14", strokeThickness: 3,
        }).setOrigin(0.5, 1).setDepth(5);
        this.names[i] = nameObj;
        this.mini.ignore(nameObj); // keep the minimap clean
        this.hud.ignore(nameObj);  // names belong only to the main view
      }
      if (!alive) {
        nameObj.setVisible(false);
        g.fillStyle(0x37404f, 0.5).fillCircle(x, y, R * 0.8);
        continue;
      }
      const me = i === s.you;
      g.lineStyle(6, col, 0.9);
      g.lineBetween(x, y, x + Math.cos(r.angle) * (R + 12), y + Math.sin(r.angle) * (R + 12));
      g.fillStyle(col, 1).fillCircle(x, y, R);
      g.lineStyle(me ? 5 : 2, me ? 0xffffff : 0x0c0f15, me ? 1 : 0.5).strokeCircle(x, y, R);
      const hp = Math.max(0, Math.min(120, p[3]));
      g.fillStyle(0x000000, 0.5).fillRect(x - R, y - R - 14, R * 2, 6);
      g.fillStyle(hp > 36 ? 0x66bb6a : 0xef5350, 1).fillRect(x - R, y - R - 14, R * 2 * (hp / 120), 6);
      nameObj.setVisible(true).setText(s.names[i] ?? "").setPosition(x, y - R - 16);
      if (me) {
        const bob = Math.sin(this.t * 5) * 6;
        const ty = y - R - 40 + bob;
        g.fillStyle(0xffffff, 0.95);
        g.fillTriangle(x - 13, ty, x + 13, ty, x, ty + 16);
        g.lineStyle(4, 0x4fc3f7, 0.6).strokeCircle(x, y, R + 12 + Math.sin(this.t * 4) * 3);
      }
    }
  }
}

function lerpAngle(a: number, b: number, t: number): number {
  let d = b - a;
  while (d > Math.PI) d -= Math.PI * 2;
  while (d < -Math.PI) d += Math.PI * 2;
  return a + d * t;
}
