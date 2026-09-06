import Phaser from "phaser";

// Top-down arcade driving. Tracks are defined as a closed loop of waypoints; the
// track is drawn as a thick "ribbon" stroked along that path (no asset files).
// Lap timing is checkpoint-based: the waypoints are the ordered checkpoints, and
// each return to waypoint 0 (the start/finish line) records a lap, emitted on
// `game.events` as "lap" (ms).

export const TRACK_W = 900;
export const TRACK_H = 600;
const TRACK_WIDTH = 130; // ribbon thickness (px)
const CP_RADIUS = 64; // how close (px) you must get to "hit" a checkpoint

// Driving feel (per second unless noted).
const MAX_FWD = 340;
const MAX_REV = -150;
const ACCEL = 340;
const FRICTION = 220;
const TURN_RATE = 210; // deg/s at full speed
const OFFTRACK_MAX = 110; // top speed when off the asphalt (grass bogs you down)
const ONTRACK_MARGIN = 16; // grace past the asphalt edge before you're "off"

export interface TrackDef {
  key: string;
  name: string;
  waypoints: Array<[number, number]>;
}

function ellipse(cx: number, cy: number, rx: number, ry: number, n: number): Array<[number, number]> {
  const pts: Array<[number, number]> = [];
  for (let i = 0; i < n; i++) {
    const a = (i / n) * Math.PI * 2 - Math.PI / 2;
    pts.push([cx + rx * Math.cos(a), cy + ry * Math.sin(a)]);
  }
  return pts;
}

function roundedRect(cx: number, cy: number, w: number, h: number, r: number): Array<[number, number]> {
  // Clockwise loop with arc'd corners (a few points per corner).
  const pts: Array<[number, number]> = [];
  const corners: Array<[number, number, number]> = [
    [cx + w - r, cy - h + r, -90], // top-right
    [cx + w - r, cy + h - r, 0], // bottom-right
    [cx - w + r, cy + h - r, 90], // bottom-left
    [cx - w + r, cy - h + r, 180], // top-left
  ];
  for (const [ccx, ccy, base] of corners) {
    for (let k = 0; k <= 3; k++) {
      const a = ((base + (k / 3) * 90) * Math.PI) / 180;
      pts.push([ccx + r * Math.cos(a), ccy + r * Math.sin(a)]);
    }
  }
  return pts;
}

export const TRACKS: Record<string, TrackDef> = {
  oval: { key: "oval", name: "Oval", waypoints: ellipse(450, 300, 320, 200, 12) },
  circuit: { key: "circuit", name: "Circuit", waypoints: roundedRect(450, 300, 330, 210, 90) },
};

export class DrivingScene extends Phaser.Scene {
  private trackKey: string;
  private waypoints: Phaser.Math.Vector2[] = [];

  private car!: Phaser.GameObjects.Rectangle;
  private cursors!: Phaser.Types.Input.Keyboard.CursorKeys;
  private wasd!: Record<string, Phaser.Input.Keyboard.Key>;
  private speed = 0;

  private nextIdx = 0;
  private started = false;
  private lapStart = 0;
  private bestMs: number | null = null;

  private hud!: Phaser.GameObjects.Text;
  private cpMarker!: Phaser.GameObjects.Arc;

  constructor(trackKey = "oval") {
    super("driving");
    this.trackKey = trackKey;
  }

  create() {
    const track = TRACKS[this.trackKey] ?? TRACKS.oval;
    this.waypoints = track.waypoints.map(([x, y]) => new Phaser.Math.Vector2(x, y));

    this.physics.world.setBounds(0, 0, TRACK_W, TRACK_H);

    // Grass background + track ribbon stroked along the closed waypoint loop.
    const g = this.add.graphics();
    g.fillStyle(0x1f6f3a, 1).fillRect(0, 0, TRACK_W, TRACK_H);
    // Kerb (slightly wider, lighter) then asphalt on top for a clean edge.
    this.strokeLoop(g, this.waypoints, TRACK_WIDTH + 12, 0xd9d9d9);
    this.strokeLoop(g, this.waypoints, TRACK_WIDTH, 0x3a3f4b);

    const start = this.waypoints[0];
    const after = this.waypoints[1 % this.waypoints.length];
    const startAngle = Phaser.Math.Angle.Between(start.x, start.y, after.x, after.y);

    // Start/finish line, drawn perpendicular to the track direction.
    const perp = startAngle + Math.PI / 2;
    const half = TRACK_WIDTH / 2;
    g.lineStyle(6, 0xffffff, 0.9);
    g.lineBetween(
      start.x - Math.cos(perp) * half,
      start.y - Math.sin(perp) * half,
      start.x + Math.cos(perp) * half,
      start.y + Math.sin(perp) * half
    );

    this.cpMarker = this.add.circle(0, 0, 15, 0xf2c94c, 0.65);

    this.car = this.add.rectangle(start.x, start.y, 34, 18, 0xe63946);
    this.physics.add.existing(this.car);
    (this.car.body as Phaser.Physics.Arcade.Body).setCollideWorldBounds(true);
    this.car.rotation = startAngle;

    this.cursors = this.input.keyboard!.createCursorKeys();
    this.wasd = this.input.keyboard!.addKeys("W,A,S,D") as Record<string, Phaser.Input.Keyboard.Key>;

    this.hud = this.add
      .text(16, 14, "", { fontFamily: "monospace", fontSize: "18px", color: "#ffffff" })
      .setDepth(10);
    this.add
      .text(16, TRACK_H - 26, "↑/W accelerate · ↓/S brake/reverse · ←→/AD steer", {
        fontFamily: "monospace",
        fontSize: "13px",
        color: "#dfe3e8",
      })
      .setDepth(10);

    this.nextIdx = 0;
    this.started = false;
    this.speed = 0;
  }

  private strokeLoop(g: Phaser.GameObjects.Graphics, pts: Phaser.Math.Vector2[], width: number, color: number) {
    g.lineStyle(width, color, 1);
    g.beginPath();
    g.moveTo(pts[0].x, pts[0].y);
    for (let i = 1; i < pts.length; i++) g.lineTo(pts[i].x, pts[i].y);
    g.closePath();
    g.strokePath();
    // Round off the joints/ends so the ribbon doesn't show sharp miters.
    for (const p of pts) g.fillStyle(color, 1).fillCircle(p.x, p.y, width / 2);
  }

  setBest(ms: number | null) {
    this.bestMs = ms;
  }

  /** Shortest distance from a point to the closed waypoint loop (the track centerline). */
  private distToTrack(x: number, y: number): number {
    let best = Infinity;
    const n = this.waypoints.length;
    for (let i = 0; i < n; i++) {
      const a = this.waypoints[i];
      const b = this.waypoints[(i + 1) % n];
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const len2 = dx * dx + dy * dy || 1;
      let t = ((x - a.x) * dx + (y - a.y) * dy) / len2;
      t = Phaser.Math.Clamp(t, 0, 1);
      const px = a.x + t * dx;
      const py = a.y + t * dy;
      best = Math.min(best, Math.hypot(x - px, y - py));
    }
    return best;
  }

  private onTrack(x: number, y: number): boolean {
    return this.distToTrack(x, y) <= TRACK_WIDTH / 2 + ONTRACK_MARGIN;
  }

  private fmt(ms: number): string {
    // Phaser times are fractional ms — round to whole ms so the HUD shows
    // at most 3 decimal places (12.345s, never 12.345.6789s).
    const whole = Math.max(0, Math.round(ms));
    return `${Math.floor(whole / 1000)}.${String(whole % 1000).padStart(3, "0")}s`;
  }

  update(time: number, deltaMs: number) {
    const dt = deltaMs / 1000;
    const up = this.cursors.up?.isDown || this.wasd.W.isDown;
    const down = this.cursors.down?.isDown || this.wasd.S.isDown;
    const left = this.cursors.left?.isDown || this.wasd.A.isDown;
    const right = this.cursors.right?.isDown || this.wasd.D.isDown;

    if (up) this.speed += ACCEL * dt;
    else if (down) this.speed -= ACCEL * dt;
    else {
      const drop = FRICTION * dt;
      if (this.speed > drop) this.speed -= drop;
      else if (this.speed < -drop) this.speed += drop;
      else this.speed = 0;
    }
    this.speed = Phaser.Math.Clamp(this.speed, MAX_REV, MAX_FWD);

    // Off the asphalt: bog down to grass speed so the car stays near the track
    // (you can still clip the kerb, but not free-roam the screen).
    const offTrack = !this.onTrack(this.car.x, this.car.y);
    if (offTrack) {
      this.speed = Phaser.Math.Clamp(this.speed, -OFFTRACK_MAX, OFFTRACK_MAX);
    }
    this.car.fillColor = offTrack ? 0xb05a2a : 0xe63946;

    const speedFactor = Phaser.Math.Clamp(Math.abs(this.speed) / 50, 0, 1);
    const dir = this.speed >= 0 ? 1 : -1;
    const turn = Phaser.Math.DegToRad(TURN_RATE) * dt * speedFactor * dir;
    if (left) this.car.rotation -= turn;
    if (right) this.car.rotation += turn;

    const body = this.car.body as Phaser.Physics.Arcade.Body;
    this.physics.velocityFromRotation(this.car.rotation, this.speed, body.velocity);

    const cp = this.waypoints[this.nextIdx];
    this.cpMarker.setPosition(cp.x, cp.y);
    if (Phaser.Math.Distance.Between(this.car.x, this.car.y, cp.x, cp.y) < CP_RADIUS) {
      if (this.nextIdx === 0) {
        if (this.started) {
          const lap = time - this.lapStart;
          this.game.events.emit("lap", lap);
          if (this.bestMs === null || lap < this.bestMs) this.bestMs = lap;
        }
        this.started = true;
        this.lapStart = time;
      }
      this.nextIdx = (this.nextIdx + 1) % this.waypoints.length;
    }

    const cur = this.started ? this.fmt(time - this.lapStart) : "—";
    const best = this.bestMs === null ? "—" : this.fmt(this.bestMs);
    this.hud.setText(
      `LAP ${cur}    BEST ${best}\nCP ${this.nextIdx}/${this.waypoints.length}   ${Math.round(
        Math.abs(this.speed)
      )} px/s${offTrack ? "   ⚠ OFF TRACK" : ""}`
    );
  }
}
