import Phaser from "phaser";

// Top-down endless road-crosser ("Crossy Road" style), drawn entirely with
// Phaser shapes/graphics — no image assets.
//
// The world is a vertical stack of one-tile-tall "lanes". The player hops one
// tile per input (up = forward = +1 row, the scoring direction). Lanes are
// generated procedurally above the player as it advances and recycled below.
// Death is emitted on `game.events` as "death" (distance:number). React submits
// the score and renders the overlay; calling `restart()` reseeds a fresh run.

export const VIEW_W = 560;
export const VIEW_H = 640;
export const TILE = 56; // tile size in px (a lane is one tile tall, cols across)
export const COLS = Math.floor(VIEW_W / TILE); // playable columns
const ROWS_VISIBLE = Math.ceil(VIEW_H / TILE) + 2;

// How far ahead/behind we keep lane data generated relative to the player row.
const LANES_AHEAD = ROWS_VISIBLE + 4;
const LANES_BEHIND = 6;

// The bottom "water creep": the camera floor slowly rises, so dawdling kills you.
const CREEP_ROWS_PER_SEC = 0.18; // floor advances this many rows/sec
const CREEP_RAMP = 0.0006; // creep accelerates slightly with distance

type LaneType = "grass" | "road" | "river" | "track";

interface Obstacle {
  // A moving entity (car / log / train). Position is in world px.
  go: Phaser.GameObjects.Container;
  x: number; // center x (world px)
  w: number; // width px
  speed: number; // px/sec (signed: + = rightward)
  kind: "car" | "log" | "train";
}

interface Lane {
  row: number; // world row index (0 = start, increases forward/up)
  type: LaneType;
  // grass: occupied column set (trees) you cannot hop into.
  trees: Set<number>;
  // road/river: moving obstacles.
  obstacles: Obstacle[];
  speed: number; // base obstacle speed for this lane (signed)
  // track lanes: warning -> train timeline.
  trainTimer: number; // seconds until next state change
  trainState: "idle" | "warning" | "passing";
  // graphics for the lane background strip (recycled).
  bg: Phaser.GameObjects.Rectangle;
  // Static lane decor (trees, road lines, rails) with their vertical offset
  // from the lane center, so they re-derive y as the camera scrolls.
  decor: Array<{ go: Phaser.GameObjects.Components.Transform & Phaser.GameObjects.GameObject; yOff: number }>;
}

const COLORS = {
  grassA: 0x4caf50,
  grassB: 0x43a047,
  road: 0x37474f,
  roadLine: 0xfdd835,
  river: 0x1e88e5,
  riverDeep: 0x1565c0,
  track: 0x6d4c41,
  trackTie: 0x4e342e,
  rail: 0x9e9e9e,
  log: 0x795548,
  tree: 0x2e7d32,
  treeTrunk: 0x5d4037,
};

const CAR_COLORS = [0xe53935, 0xfb8c00, 0x8e24aa, 0x00897b, 0xfdd835, 0x3949ab, 0xec407a, 0x00acc1];

function randCarColor() {
  return CAR_COLORS[Math.floor(Math.random() * CAR_COLORS.length)];
}

export class CrossyScene extends Phaser.Scene {
  private reduceMotion = false;

  private player!: Phaser.GameObjects.Container;
  private playerBody!: Phaser.GameObjects.Rectangle;
  private playerCol = Math.floor(COLS / 2);
  private playerRow = 0; // logical row (max reached forward)
  private playerX = 0; // world px (so the player can ride logs between cols)
  private hopping = false;
  private onLog: Obstacle | null = null;

  private laneByRow = new Map<number, Lane>();
  private topGenerated = 0; // highest row generated

  private creepRow = -8; // the death floor (world row); below this = drowned/gone
  private dead = false;
  private distance = 0; // best forward row reached = score
  private elapsed = 0;

  private swipeStart: { x: number; y: number } | null = null;

  // Night overlay (day-night cycle by distance).
  private nightOverlay!: Phaser.GameObjects.Rectangle;
  private headlightLayer!: Phaser.GameObjects.Graphics;

  constructor() {
    super("crossy");
  }

  init() {
    this.reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  /** Current run's furthest forward row (the live score). Polled by the HUD. */
  getDistance(): number {
    return this.distance;
  }

  // ── world<->screen helpers ────────────────────────────────────────────────
  // Row 0 sits near the bottom; higher rows are further up the screen. The
  // camera follows the player so the player stays around 65% down the view.
  private cameraRow = 0; // smoothed camera center row

  private rowToScreenY(row: number): number {
    // playerAnchor: where (in screen px) the cameraRow lane center renders.
    const anchorY = VIEW_H * 0.66;
    return anchorY - (row - this.cameraRow) * TILE;
  }

  private colToWorldX(col: number): number {
    const margin = (VIEW_W - COLS * TILE) / 2;
    return margin + col * TILE + TILE / 2;
  }

  create() {
    this.headlightLayer = this.add.graphics();
    this.headlightLayer.setDepth(40).setBlendMode(Phaser.BlendModes.ADD);

    // Player: chunky rounded body + face dot, drawn as a container of shapes.
    this.playerBody = this.add.rectangle(0, 0, TILE * 0.62, TILE * 0.62, 0xffeb3b)
      .setStrokeStyle(3, 0xfbc02d);
    const face = this.add.circle(TILE * 0.12, -TILE * 0.08, 4, 0x222222);
    const face2 = this.add.circle(-TILE * 0.05, -TILE * 0.08, 4, 0x222222);
    const beak = this.add.triangle(TILE * 0.04, TILE * 0.1, 0, 0, 8, 0, 4, 7, 0xff7043);
    this.player = this.add.container(0, 0, [this.playerBody, face2, face, beak]);
    this.player.setDepth(50);

    this.nightOverlay = this.add.rectangle(VIEW_W / 2, VIEW_H / 2, VIEW_W, VIEW_H, 0x0a0a3a, 0)
      .setDepth(60);

    this.input.keyboard!.on("keydown-UP", () => this.tryHop(0, 1));
    this.input.keyboard!.on("keydown-W", () => this.tryHop(0, 1));
    this.input.keyboard!.on("keydown-DOWN", () => this.tryHop(0, -1));
    this.input.keyboard!.on("keydown-S", () => this.tryHop(0, -1));
    this.input.keyboard!.on("keydown-LEFT", () => this.tryHop(-1, 0));
    this.input.keyboard!.on("keydown-A", () => this.tryHop(-1, 0));
    this.input.keyboard!.on("keydown-RIGHT", () => this.tryHop(1, 0));
    this.input.keyboard!.on("keydown-D", () => this.tryHop(1, 0));

    // Tap / swipe input.
    this.input.on("pointerdown", (p: Phaser.Input.Pointer) => {
      this.swipeStart = { x: p.x, y: p.y };
    });
    this.input.on("pointerup", (p: Phaser.Input.Pointer) => {
      if (!this.swipeStart) return;
      const dx = p.x - this.swipeStart.x;
      const dy = p.y - this.swipeStart.y;
      this.swipeStart = null;
      const adx = Math.abs(dx);
      const ady = Math.abs(dy);
      if (adx < 24 && ady < 24) {
        this.tryHop(0, 1); // tap = hop forward
      } else if (adx > ady) {
        this.tryHop(dx > 0 ? 1 : -1, 0);
      } else {
        this.tryHop(0, dy < 0 ? 1 : -1); // swipe up = forward
      }
    });

    this.seed();
  }

  // ── run lifecycle ─────────────────────────────────────────────────────────
  private seed() {
    this.dead = false;
    this.distance = 0;
    this.elapsed = 0;
    this.playerCol = Math.floor(COLS / 2);
    this.playerRow = 0;
    this.playerX = this.colToWorldX(this.playerCol);
    this.cameraRow = 0;
    this.creepRow = -8;
    this.onLog = null;
    this.hopping = false;
    this.swipeStart = null;

    // Undo death-tween residue: die() spins/shrinks/fades the player, and a
    // restart never re-tweened it back — the next run started with a tiny
    // ~invisible chicken (alpha 0.2, scale 0.2). Kill any in-flight tweens
    // (death or hop) and hard-reset the transform + position.
    this.tweens.killTweensOf(this.player);
    this.tweens.killTweensOf(this.playerBody);
    this.player.setAngle(0).setScale(1).setAlpha(1);
    this.playerBody.setScale(1, 1);
    this.player.setPosition(this.playerX, this.rowToScreenY(0));

    for (const lane of this.laneByRow.values()) this.destroyLane(lane);
    this.laneByRow.clear();
    this.topGenerated = -1;

    // Safe grass starting platform around row 0.
    for (let r = -LANES_BEHIND; r <= 3; r++) {
      this.makeLane(r, "grass", true);
    }
    this.topGenerated = 3;
    this.generateAhead();
    this.nightOverlay.setAlpha(0);
  }

  restart() {
    this.seed();
  }

  // ── lane generation ───────────────────────────────────────────────────────
  private pickLaneType(row: number): LaneType {
    // Difficulty ramps with distance: more roads/rivers, denser obstacles.
    const r = Math.random();
    if (row < 4) return "grass";
    // Avoid two rivers back-to-back being impossible: bias by previous lane.
    const prev = this.laneByRow.get(row - 1)?.type;
    if (prev === "river" && r < 0.35) return "grass";
    if (r < 0.30) return "grass";
    if (r < 0.62) return "road";
    if (r < 0.82) return "river";
    if (r < 0.92) return "track";
    return "road";
  }

  private makeLane(row: number, forceType?: LaneType, startSafe = false): Lane {
    const type = forceType ?? this.pickLaneType(row);
    const y = this.rowToScreenY(row);
    const stripe = (row & 1) === 0;
    let bgColor: number;
    if (type === "grass") bgColor = stripe ? COLORS.grassA : COLORS.grassB;
    else if (type === "road") bgColor = COLORS.road;
    else if (type === "river") bgColor = stripe ? COLORS.river : COLORS.riverDeep;
    else bgColor = COLORS.track;

    const bg = this.add.rectangle(VIEW_W / 2, y, VIEW_W, TILE, bgColor).setDepth(0);
    const decor: Lane["decor"] = [];
    const pushDecor = (
      go: Phaser.GameObjects.Components.Transform & Phaser.GameObjects.GameObject,
      yOff: number,
    ) => decor.push({ go, yOff });

    const lane: Lane = {
      row, type, trees: new Set(), obstacles: [], speed: 0,
      trainTimer: 0, trainState: "idle", bg, decor,
    };

    if (type === "grass") {
      // Scatter trees, but never on the player's spawn column on safe lanes.
      if (!startSafe) {
        const count = Math.random() < 0.5 ? 0 : 1 + Math.floor(Math.random() * 2);
        const cols = [...Array(COLS).keys()];
        Phaser.Utils.Array.Shuffle(cols);
        for (let i = 0; i < count; i++) {
          const c = cols[i];
          lane.trees.add(c);
          const tx = this.colToWorldX(c);
          const trunk = this.add.rectangle(tx, y + TILE * 0.18, 8, TILE * 0.3, COLORS.treeTrunk).setDepth(5);
          const crown = this.add.circle(tx, y - TILE * 0.08, TILE * 0.28, COLORS.tree).setDepth(6);
          pushDecor(trunk, TILE * 0.18);
          pushDecor(crown, -TILE * 0.08);
        }
      }
    } else if (type === "road") {
      // Dashed center line (drawn relative to the lane center, yOff = 0).
      const line = this.add.graphics({ x: 0, y }).setDepth(1);
      line.lineStyle(3, COLORS.roadLine, 0.8);
      for (let x = 0; x < VIEW_W; x += 36) line.lineBetween(x, 0, x + 18, 0);
      pushDecor(line, 0);
      lane.speed = this.laneSpeed(row, 60, 140);
      this.spawnVehicles(lane, "car");
    } else if (type === "river") {
      lane.speed = this.laneSpeed(row, 40, 95);
      this.spawnVehicles(lane, "log");
    } else if (type === "track") {
      // Ties + rails (drawn relative to the lane center, yOff = 0).
      const gfx = this.add.graphics({ x: 0, y }).setDepth(1);
      gfx.fillStyle(COLORS.trackTie, 1);
      for (let x = 0; x < VIEW_W; x += 22) gfx.fillRect(x, -TILE * 0.34, 12, TILE * 0.68);
      gfx.lineStyle(4, COLORS.rail, 1);
      gfx.lineBetween(0, -9, VIEW_W, -9);
      gfx.lineBetween(0, 9, VIEW_W, 9);
      pushDecor(gfx, 0);
      lane.trainTimer = 2.2 + Math.random() * 3.5;
      lane.trainState = "idle";
    }

    this.laneByRow.set(row, lane);
    return lane;
  }

  private laneSpeed(row: number, min: number, max: number): number {
    const ramp = Math.min(1.6, 1 + row * 0.004);
    const dir = Math.random() < 0.5 ? -1 : 1;
    return dir * (min + Math.random() * (max - min)) * ramp;
  }

  private spawnVehicles(lane: Lane, kind: "car" | "log") {
    const y = this.rowToScreenY(lane.row);
    const isLog = kind === "log";
    const w = isLog ? TILE * (1.4 + Math.random() * 1.2) : TILE * 0.78;
    const h = isLog ? TILE * 0.66 : TILE * 0.5;
    // Car density ramps with distance: early roads leave a generous 2.8-3.7
    // tile gap to thread, tightening toward ~1.9-2.8 deep in. (Old fixed
    // 1.4-2.4 made the very first road lanes nearly impassable.) Logs keep
    // their tight packing so a river is always crossable.
    const diff = Math.min(1, lane.row / 90);
    const openTiles = isLog ? 0.9 : (2.8 - diff * 0.9) + Math.random() * 0.9;
    const gap = w + TILE * openTiles;
    const count = Math.ceil(VIEW_W / gap) + 1;
    const color = isLog ? COLORS.log : randCarColor();
    for (let i = 0; i < count; i++) {
      const x = i * gap + Math.random() * TILE;
      const body = this.add.rectangle(0, 0, w, h, color);
      const parts: Phaser.GameObjects.GameObject[] = [body];
      if (!isLog) {
        body.setStrokeStyle(2, 0x000000, 0.25);
        // windshield
        parts.push(this.add.rectangle(lane.speed >= 0 ? w * 0.18 : -w * 0.18, 0, w * 0.28, h * 0.6, 0xbbdefb));
      } else {
        // wood grain notches
        parts.push(this.add.rectangle(-w * 0.25, 0, 3, h, 0x5d4037));
        parts.push(this.add.rectangle(w * 0.2, 0, 3, h, 0x5d4037));
      }
      const go = this.add.container(x, y, parts).setDepth(isLog ? 2 : 8);
      lane.obstacles.push({ go, x, w, speed: lane.speed, kind });
    }
  }

  private generateAhead() {
    const target = this.playerRow + LANES_AHEAD;
    while (this.topGenerated < target) {
      this.topGenerated++;
      this.makeLane(this.topGenerated);
    }
    // Recycle lanes far below the creep floor.
    const cutoff = Math.floor(this.creepRow) - LANES_BEHIND;
    for (const [row, lane] of [...this.laneByRow]) {
      if (row < cutoff) {
        this.destroyLane(lane);
        this.laneByRow.delete(row);
      }
    }
  }

  private destroyLane(lane: Lane) {
    lane.bg.destroy();
    for (const d of lane.decor) d.go.destroy();
    for (const o of lane.obstacles) o.go.destroy();
  }

  // ── input / hopping ───────────────────────────────────────────────────────
  private tryHop(dCol: number, dRow: number) {
    if (this.dead || this.hopping) return;
    const targetRow = this.playerRow + dRow;
    if (targetRow < Math.floor(this.creepRow)) return; // can't hop into the void
    let targetCol = this.playerCol + dCol;

    // When riding a log we track world-x; snap to nearest col before a side hop.
    if (this.onLog) {
      this.playerCol = Math.round((this.playerX - this.colToWorldX(0)) / TILE);
      targetCol = this.playerCol + dCol;
    }
    targetCol = Phaser.Math.Clamp(targetCol, 0, COLS - 1);

    // Block hopping into a tree on a grass lane.
    const destLane = this.laneByRow.get(targetRow);
    if (destLane && destLane.type === "grass" && destLane.trees.has(targetCol)) return;

    // Block hopping off the side of the playfield (no movement happened).
    if (dCol !== 0 && targetCol === this.playerCol) {
      // still play a tiny bump squash but no move
      this.squash();
      return;
    }

    this.playerCol = targetCol;
    this.playerRow = targetRow;
    this.onLog = null; // re-evaluated after landing
    this.playerX = this.colToWorldX(targetCol);

    if (this.playerRow > this.distance) {
      this.distance = this.playerRow;
    }
    this.generateAhead();
    this.doHopTween();
  }

  private doHopTween() {
    this.hopping = true;
    const targetY = this.rowToScreenY(this.playerRow);
    const targetX = this.playerX;
    if (this.reduceMotion) {
      this.player.setPosition(targetX, targetY);
      this.hopping = false;
      return;
    }
    // squash on takeoff, stretch midair, land.
    this.tweens.add({
      targets: this.player, x: targetX, y: targetY, duration: 110, ease: "Quad.easeOut",
      onComplete: () => { this.hopping = false; },
    });
    this.tweens.add({
      targets: this.playerBody, scaleY: 1.25, scaleX: 0.8, duration: 55, yoyo: true, ease: "Quad.easeOut",
    });
  }

  private squash() {
    if (this.reduceMotion) return;
    this.tweens.add({ targets: this.playerBody, scaleX: 1.2, scaleY: 0.85, duration: 60, yoyo: true });
  }

  // ── death ─────────────────────────────────────────────────────────────────
  private die(reason: "car" | "water" | "train" | "creep") {
    if (this.dead) return;
    this.dead = true;
    if (!this.reduceMotion) {
      this.cameras.main.shake(220, 0.012);
      this.tweens.add({ targets: this.player, angle: 540, scale: 0.2, alpha: 0.2, duration: 500 });
    }
    void reason;
    this.game.events.emit("death", this.distance);
  }

  // ── main loop ─────────────────────────────────────────────────────────────
  update(_time: number, deltaMs: number) {
    const dt = Math.min(deltaMs / 1000, 0.05);
    if (!this.dead) this.elapsed += dt;

    // Camera smoothly follows the player's row.
    this.cameraRow = Phaser.Math.Linear(this.cameraRow, this.playerRow, this.reduceMotion ? 1 : 0.12);

    // Bottom creep: the death floor rises over time (accelerating slightly).
    if (!this.dead) {
      const rate = CREEP_ROWS_PER_SEC + this.distance * CREEP_RAMP;
      this.creepRow += rate * dt;
      // Never let the floor pass the player without a chance — but if the player
      // dawdles below it, they drown.
      if (this.playerRow < this.creepRow - 0.5) {
        this.die("creep");
      }
    }

    this.layoutWorld(dt);
    this.updateDayNight();
    this.headlightLayer.clear();
    if (this.nightAlpha > 0.25) this.drawHeadlights();
  }

  private nightAlpha = 0;

  private updateDayNight() {
    // Full day-night cycle over distance; loops so long runs see multiple nights.
    const phase = (this.distance / 80) % 1; // 0..1
    // smooth night around phase 0.5
    this.nightAlpha = Math.max(0, Math.sin(phase * Math.PI * 2 - Math.PI / 2)) * 0.55;
    this.nightOverlay.setAlpha(this.nightAlpha);
  }

  private layoutWorld(dt: number) {
    for (const lane of this.laneByRow.values()) {
      const y = this.rowToScreenY(lane.row);
      lane.bg.y = y;
      this.repositionDecor(lane, y);

      // Train state machine on track lanes.
      if (lane.type === "track" && !this.dead) {
        lane.trainTimer -= dt;
        if (lane.trainState === "idle" && lane.trainTimer <= 0) {
          lane.trainState = "warning";
          lane.trainTimer = 1.3;
        } else if (lane.trainState === "warning" && lane.trainTimer <= 0) {
          lane.trainState = "passing";
          this.spawnTrain(lane);
          lane.trainTimer = 1.6;
        } else if (lane.trainState === "passing" && lane.obstacles.length === 0 && lane.trainTimer <= 0) {
          lane.trainState = "idle";
          lane.trainTimer = 3 + Math.random() * 4;
        }
      }

      // Move obstacles.
      for (const o of lane.obstacles) {
        o.x += o.speed * dt;
        // wrap cars/logs; remove finished trains.
        if (o.kind === "train") {
          if ((o.speed > 0 && o.x - o.w / 2 > VIEW_W + 40) || (o.speed < 0 && o.x + o.w / 2 < -40)) {
            o.go.destroy();
            o.x = NaN;
          }
        } else {
          if (o.speed > 0 && o.x - o.w / 2 > VIEW_W) o.x = -o.w / 2 - Math.random() * TILE;
          else if (o.speed < 0 && o.x + o.w / 2 < 0) o.x = VIEW_W + o.w / 2 + Math.random() * TILE;
        }
        if (!Number.isNaN(o.x)) o.go.setPosition(o.x, y);
      }
      lane.obstacles = lane.obstacles.filter((o) => !Number.isNaN(o.x));

      // Track-lane warning blink rendered via bg tint.
      if (lane.type === "track") {
        if (lane.trainState === "warning") {
          lane.bg.setFillStyle(((this.elapsed * 8) | 0) % 2 ? 0xc62828 : COLORS.track);
        } else {
          lane.bg.setFillStyle(COLORS.track);
        }
      }
    }

    this.resolvePlayer(dt);
    if (!this.hopping || this.reduceMotion) {
      // keep player x/y synced to world when riding/standing.
      if (this.onLog) {
        this.player.x = this.playerX;
      }
      this.player.y = this.rowToScreenY(this.playerRow);
    }
  }

  private repositionDecor(lane: Lane, y: number) {
    // Re-derive each decor object's y from the lane's current (scrolled) center
    // plus its captured offset, so static decor scrolls with its lane.
    for (const d of lane.decor) d.go.y = y + d.yOff;
  }

  private resolvePlayer(dt: number) {
    if (this.dead || this.hopping) return;
    const lane = this.laneByRow.get(this.playerRow);
    if (!lane) return;
    const px = this.player.x;
    const half = TILE * 0.3;

    if (lane.type === "road" || lane.type === "track") {
      // Inset hitboxes so a near-miss reads as a miss: the car body is 0.78
      // tiles and the player 0.62, so an exact AABB hit fires the instant the
      // sprites touch — a fast car that visually "just cleared" still clipped.
      // Cars use ~80% of their width + a slim player box for a forgiving grace
      // band; trains keep their full footprint (you don't survive a train).
      const playerHalf = TILE * 0.24;
      for (const o of lane.obstacles) {
        if (Number.isNaN(o.x)) continue;
        const obstacleHalf = o.kind === "train" ? o.w * 0.48 : o.w * 0.40;
        if (Math.abs(o.x - px) < obstacleHalf + playerHalf) {
          this.die(o.kind === "train" ? "train" : "car");
          return;
        }
      }
    } else if (lane.type === "river") {
      // Must be on a log; logs carry you horizontally.
      let riding: Obstacle | null = null;
      for (const o of lane.obstacles) {
        if (Math.abs(o.x - px) < o.w / 2 + half * 0.4) { riding = o; break; }
      }
      if (riding) {
        this.onLog = riding;
        this.playerX += riding.speed * dt;
        // carried off the screen edge = death
        if (this.playerX < 4 || this.playerX > VIEW_W - 4) { this.die("water"); return; }
      } else {
        this.onLog = null;
        this.die("water");
        return;
      }
    } else {
      this.onLog = null;
    }
  }

  private spawnTrain(lane: Lane) {
    const y = this.rowToScreenY(lane.row);
    const dir = Math.random() < 0.5 ? 1 : -1;
    const speed = dir * (520 + Math.random() * 160);
    const w = VIEW_W * 0.85;
    const startX = dir > 0 ? -w / 2 - 20 : VIEW_W + w / 2 + 20;
    const body = this.add.rectangle(0, 0, w, TILE * 0.7, 0x263238).setStrokeStyle(3, 0xffc107);
    const stripe = this.add.rectangle(0, 0, w, 6, 0xffc107);
    const win: Phaser.GameObjects.GameObject[] = [];
    for (let i = -3; i <= 3; i++) win.push(this.add.rectangle(i * (w / 8), -6, w / 14, TILE * 0.22, 0xb3e5fc));
    const go = this.add.container(startX, y, [body, stripe, ...win]).setDepth(9);
    lane.obstacles.push({ go, x: startX, w, speed, kind: "train" });
  }

  // ── night headlights ──────────────────────────────────────────────────────
  private drawHeadlights() {
    const g = this.headlightLayer;
    const a = Phaser.Math.Clamp((this.nightAlpha - 0.25) / 0.3, 0, 1) * 0.5;
    for (const lane of this.laneByRow.values()) {
      if (lane.type !== "road") continue;
      const y = this.rowToScreenY(lane.row);
      if (y < -TILE || y > VIEW_H + TILE) continue;
      for (const o of lane.obstacles) {
        if (Number.isNaN(o.x)) continue;
        const dir = o.speed >= 0 ? 1 : -1;
        const nose = o.x + dir * o.w / 2;
        g.fillStyle(0xfff3b0, a);
        g.beginPath();
        g.moveTo(nose, y - TILE * 0.18);
        g.lineTo(nose + dir * TILE * 1.6, y - TILE * 0.4);
        g.lineTo(nose + dir * TILE * 1.6, y + TILE * 0.4);
        g.lineTo(nose, y + TILE * 0.18);
        g.closePath();
        g.fillPath();
      }
    }
  }
}
