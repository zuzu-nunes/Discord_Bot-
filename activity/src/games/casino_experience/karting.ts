// Apex Indoor Karting — drivable multi-level track. Layout inspired by
// real double-deck indoor tracks: a ground oval hugging the venue walls, a
// climb up the west side to an elevated inner deck, and a descent lane that
// dives back UNDER the deck to rejoin the start straight (one over/under).
//
// Handling is a point-mass arcade model (no physics lib): thrust + forward
// drag + lateral grip damping + velocity→facing realign, with a virtual
// analog stick smoothing digital keys — the PolyTrack / Shopify-Drive recipe
// scaled to our world units. The kart is spline-constrained: each step snaps
// to the nearest track sample (warm-started), takes its height from the
// ribbon, and clamps lateral offset at the rails.
import * as THREE from "three";
import { markShared } from "./sharedResources";

// Venue interior: x[85,155] z[-267,-100] (72 x 169 x 18 hall — v4: deepened
// and raised a storey for a THREE-level circuit). Keep-outs: bathroom
// x[84,91] z[-117,-107], entrance/reception z>-107 x[94,117], grandstand
// z<-259 x[104,140]. Levels: ground y0, mid deck y6, top deck y11.
//
// Every constraint below is enforced by trackGeometry.test.ts — corner radius
// vs ribbon width (a corner tighter than the ribbon folds through itself),
// grade, hall containment, keep-outs, and over/under clearance. Edit the
// points, run that test; do not eyeball it. The v3 layout looked fine and was
// violating four of those rules at once.
const TRACK_POINTS: [number, number, number][] = [
  // ── GROUND (y0): start/finish, then the long east straight running south.
  //    Sample 0 (the start line and gantry) sits here. The straight runs due
  //    south so it doubles as the hairpin's exit tangent — Catmull-Rom takes
  //    its tangent from the neighbouring points, so an exit that drifts even a
  //    couple of units off-axis drags the arc tighter than its own circle.
  [150, 0, -134], [150, 0, -162], [150, 0, -190], [148.5, 0, -214], [146, 0, -232],
  // SE sweeper into the south straight (grandstand seats behind it at z<-259)
  [139, 0, -247], [127, 0, -254], [114, 0, -254], [102, 0, -249],
  // SW hairpin — deliberately wide (r≈13) so the ribbon never pinches
  [94, 0, -238], [91, 0, -222],
  // long west straight running north up the wall
  [91, 0, -200], [91, 0, -178], [92, 0, -158], [95, 0, -140],
  // ── INFIELD (y0): the technical section. Weaves through the middle of the
  //    hall, passing UNDER both decks — the tight, brake-and-turn part of the
  //    lap that the old flat-out layout had nowhere to put.
  [102, 0, -128], [112, 0, -126], [121, 0, -132], [123, 0, -147], [122, 0, -157],
  [113, 0, -164], [104, 0, -170], [100, 0, -182], [104, 0, -194], [114, 0, -198],
  [124, 0, -194], [130, 0, -184],
  // ── CLIMB 1 (y0 → 6): north up the middle-east ──
  [133, 1.4, -170], [134, 3.4, -153], [130, 5.4, -138], [122, 6.0, -130],
  // ── MID DECK (y6): a 180° across the north end, then the long run south
  //    down the centre-west, flying over the infield and the west straight.
  //    The turn is a true circle (centre x=110 z=-118, r=10, every 45°) and it
  //    spends the WHOLE north bay to get that radius. It can, because at y6 it
  //    passes clean over the reception floor — a hairpin's radius is set by the
  //    room it is given, and squeezing this one into the near half of the bay
  //    produced r=4.1 against a 3.4 ribbon.
  [120, 6.0, -118], [117.07, 6.0, -110.93], [110, 6.0, -108],
  [102.93, 6.0, -110.93], [100, 6.0, -118],
  [100, 6.0, -132], [100, 6.0, -146], [101, 6.0, -162], [104, 6.0, -180], [108, 6.0, -198],
  // ── CLIMB 2 (y6 → 11): continues south, curving east over the south end ──
  [112, 7.4, -216], [116, 9.0, -232], [124, 10.4, -244], [135, 11.0, -248],
  // ── TOP DECK (y11 → 3): the high line, running the full length back north
  //    while shedding height the whole way. Deliberately NOT a flat deck with
  //    a plunge at the end: dropping 11u inside the cramped north bay forced a
  //    31% grade and a corner tighter than the ribbon. Spread over ~120u it's
  //    a ~7% downhill you gain speed on, and the geometry stays legal.
  [143, 10.6, -240], [145, 9.6, -224], [144, 8.4, -204], [144, 7.2, -184],
  [144, 6.0, -164], [142, 4.8, -146], [140, 3.6, -136], [133, 2.4, -126],
  // ── NORTH HAIRPIN: the last of the height, and the only 180° on the lap.
  //    Points sit ON a circle (centre x=141 z=-114, r=9, one every 45°) rather
  //    than merely near one, and the segments either side run along its
  //    tangents. A hairpin is radius-limited by the room it turns in, so it is
  //    centred as far WEST as the exit allows: pulling the centre to x=141 lets
  //    the exit reach x=150 and buys r=9 instead of the 5.4 a centre at x=143
  //    permits. At 5.4 the curve came out near 3.4 — the ribbon half-width,
  //    i.e. an inside edge folded through itself.
  [132, 1.4, -114], [134.64, 0.9, -107.64], [141, 0.5, -105],
  [147.36, 0.15, -107.64], [150, 0, -114],
];

export const TRACK_HALF_W = 3.4; // ribbon half-width (room to race side-by-side)
const RAIL_LIMIT = TRACK_HALF_W - 0.62; // kart-center lateral clamp
// Sample density ~2.3/u over the v4 loop — the collision walk warm-starts a
// ±28 sample window, which must comfortably exceed one substep of travel.
const SAMPLES = 1900;

export interface TrackSample {
  x: number; y: number; z: number;
  tx: number; tz: number; // horizontal tangent (normalized)
  sx: number; sz: number; // horizontal side vector (left of travel)
  hw: number;             // local ribbon half-width (narrows at tight corners)
  bank: number;           // roll about the tangent, radians; +ve lifts the OUTSIDE of the turn
}

/** Steepest banking, at the tightest corner. Real indoor kart tracks bank only
 *  slightly; past ~15° the karts look pasted to the wall rather than leaning. */
const MAX_BANK = 0.24; // ~14°

export class KartTrack {
  samples: TrackSample[] = [];
  constructor() {
    const curve = new THREE.CatmullRomCurve3(
      TRACK_POINTS.map(([x, y, z]) => new THREE.Vector3(x, y, z)), true, "centripetal");
    for (let i = 0; i < SAMPLES; i++) {
      const t = i / SAMPLES;
      const p = curve.getPointAt(t);
      const tan = curve.getTangentAt(t);
      const th = Math.hypot(tan.x, tan.z) || 1;
      const tx = tan.x / th, tz = tan.z / th;
      // Catmull-Rom overshoots slightly between equal-height points — never
      // let the ribbon dip below the venue slab.
      this.samples.push({ x: p.x, y: Math.max(0, p.y), z: p.z, tx, tz, sx: tz, sz: -tx, hw: TRACK_HALF_W, bank: 0 });
    }
    // Curvature-aware width: where the turn radius drops below the ribbon
    // half-width the inner edge would fold over itself (X-shaped rail glitch),
    // so pinch the ribbon to ~85% of the local radius, then smooth the width
    // along the loop so it narrows gradually into hairpins.
    const n = this.samples.length;
    const raw = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      const a = this.samples[(i - 1 + n) % n], b = this.samples[i], c = this.samples[(i + 1) % n];
      const ds = Math.hypot(c.x - a.x, c.z - a.z) / 2 || 1e-6;
      let dth = Math.atan2(c.tx, c.tz) - Math.atan2(a.tx, a.tz);
      while (dth > Math.PI) dth -= 2 * Math.PI;
      while (dth < -Math.PI) dth += 2 * Math.PI;
      const radius = ds / Math.max(Math.abs(dth) / 2, 1e-6);
      raw[i] = Math.min(TRACK_HALF_W, Math.max(1.5, radius * 0.85));
      void b;
    }
    for (let pass = 0; pass < 4; pass++) {
      const prev = raw.slice();
      for (let i = 0; i < n; i++) {
        // min-biased smoothing: a sample never widens past its neighbours+step
        raw[i] = Math.min(prev[i], (prev[(i - 3 + n) % n] + prev[(i + 3) % n]) / 2 + 0.08);
      }
    }
    for (let i = 0; i < n; i++) this.samples[i].hw = raw[i];

    // Banking: roll the ribbon into its corners so the outside edge lifts. The
    // amount follows signed curvature — sharper turn, more bank — then gets
    // smoothed hard along the loop, because an abrupt roll change is a visible
    // crease in the surface and a jolt under the kart. Straights stay flat.
    const bankRaw = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      const a = this.samples[(i - 1 + n) % n], c = this.samples[(i + 1) % n];
      const ds = Math.hypot(c.x - a.x, c.z - a.z) / 2 || 1e-6;
      let dth = Math.atan2(c.tx, c.tz) - Math.atan2(a.tx, a.tz);
      while (dth > Math.PI) dth -= 2 * Math.PI;
      while (dth < -Math.PI) dth += 2 * Math.PI;
      // Curvature signed by turn direction; scaled so a ~6u-radius corner
      // reaches full bank and gentle sweepers barely tilt.
      //
      // NEGATED because (sx,sz) is LEFT of travel: traverse a circle and the
      // outside edge lands on +s exactly when dth is negative, so lifting the
      // outside means banking against the sign of curvature. Getting this
      // backwards banks every corner the wrong way — the karts lean out of the
      // turn — which is why bankLiftsOutsideEdge is a test and not a comment.
      const k = dth / (2 * ds);
      bankRaw[i] = Math.max(-MAX_BANK, Math.min(MAX_BANK, -k * 6 * MAX_BANK / 0.167));
    }
    // Wide smoothing — banking must ease in over several metres, and adjacent
    // samples must agree or the surface creases.
    //
    // This is a CONTIGUOUS box blur on purpose. Averaging each sample with only
    // its i±6 neighbours looks like smoothing but operates on six interleaved
    // subsequences that never mix, so neighbouring samples stay uncorrelated
    // however many passes you run — the surface stayed jagged and some samples
    // even banked opposite to their neighbours.
    const R = 34; // ~15u either side
    for (let pass = 0; pass < 3; pass++) {
      const prev = bankRaw.slice();
      let sum = 0;
      for (let k = -R; k <= R; k++) sum += prev[((k % n) + n) % n];
      for (let i = 0; i < n; i++) {
        bankRaw[i] = sum / (2 * R + 1);
        sum += prev[(i + R + 1) % n] - prev[((i - R) % n + n) % n];
      }
    }
    for (let i = 0; i < n; i++) this.samples[i].bank = bankRaw[i];

    // Banking pivots the cross-section about the CENTRELINE, which drops the
    // inside edge by hw*sin(bank) — up to ~0.8u at full bank. The ground
    // sections only clear the venue slab by 0.14u, so banked corners cut
    // straight through the floor.
    //
    // Lift each sample by exactly that drop. The inside edge then sits back at
    // grade and the outside rides high, which is how a banked corner is
    // actually built: fill on the outside, not a trench on the inside.
    // Straights have bank≈0 and so lift by nothing, which is why this is not a
    // blanket raise — that would leave the straights hovering.
    for (const s of this.samples) s.y += s.hw * Math.abs(Math.sin(s.bank));
  }

  /** Surface height at a lateral offset from the centreline, following the
   *  local banking. The kart rides this rather than the bare centreline y,
   *  otherwise it floats on the low side of a banked corner and sinks into
   *  the high side. */
  surfaceY(s: TrackSample, latOff: number): number {
    return s.y + latOff * Math.sin(s.bank);
  }
  /** Nearest sample index to (x,z); warm-started window search when prev>=0. */
  nearest(x: number, z: number, prev = -1): number {
    const n = this.samples.length;
    let best = 0, bd = Infinity;
    const scan = (from: number, to: number) => {
      for (let k = from; k <= to; k++) {
        const s = this.samples[((k % n) + n) % n];
        const d = (s.x - x) * (s.x - x) + (s.z - z) * (s.z - z);
        if (d < bd) { bd = d; best = ((k % n) + n) % n; }
      }
    };
    if (prev >= 0) scan(prev - 28, prev + 28); else scan(0, n - 1);
    return best;
  }
}

// ── Kart sim (fixed-step point mass) ─────────────────────────────────────────
const STEP = 1 / 60;
const MAX_SPEED = 24;      // u/s (~54 mph feel at avatar scale — v3 bump for the wider track)
const THRUST = 14;         // u/s²
const DRAG_K = 0.58;       // forward drag ∝ speed (equilibrium = MAX_SPEED)
const BRAKE = 22;
const MAX_REVERSE = -3.5;
const LAT_GRIP = 6.5;      // lateral velocity damping /s (lower = driftier)
const REALIGN = 3.0;       // velocity→facing lerp /s
const STICK_RAMP = 8;      // virtual-stick units/s (Shopify Drive)
const YAW_MAX = 2.6;       // rad/s at full stick
// Drift (hold Space/Shift above ~6 u/s): grip and realign collapse so the rear
// steps out, steering gains authority to hold the slide, and a touch of extra
// drag scrubs speed like real tires. visSlide drives the visual body language.
const DRIFT_GRIP = 1.7;
const DRIFT_REALIGN = 0.8;
const DRIFT_YAW_MULT = 1.45;
const DRIFT_DRAG_MULT = 1.35;
const DRIFT_MIN_SPEED = 6;
/** Resolution of the lap-progress timeline used for the live delta. 96 buckets
 *  over an 844u lap is a checkpoint every ~9u — fine enough that the delta moves
 *  continuously rather than ticking. */
const PROGRESS_BUCKETS = 96;
/** Slipstream: within this distance directly behind a rival, drag drops. */
const DRAFT_RANGE = 11;
const DRAFT_DRAG_CUT = 0.45; // up to 45% less drag in clean air behind someone

export interface KartInput { up: boolean; down: boolean; left: boolean; right: boolean; drift?: boolean }

export class KartSim {
  x: number; z: number; y = 0; yaw: number;
  vx = 0; vz = 0;
  stick = 0;              // smoothed steering [-1,1]
  speed = 0;              // signed forward speed (for HUD/audio)
  drifting = false;       // live drift state (visual body language + HUD)
  // Audio/FX telemetry. Broken out because "is it drifting" is a single bit and
  // the engine note wants continuous values: how much the tyres are actually
  // scrubbing, whether the throttle is down, whether we are pinned on a rail.
  latSlip = 0;            // |lateral velocity| in u/s — tyre scrub, continuous
  railHit = false;        // pinned against a rail this substep (scrape)
  railSide = 0;           // which rail: -1 / +1 in track-side space, 0 = none
  throttle = 0;           // +1 accelerating, -1 braking, 0 coasting
  onLimiter = false;      // wide open against the speed ceiling
  visRoll = 0; visPitch = 0; // body language (visual only)
  trackIdx: number;
  private acc = 0;
  // Render state. The sim advances in fixed 1/60 s substeps, but frames arrive
  // far more often than that — at 165 FPS a substep lands on roughly one frame
  // in three, so drawing the raw sim state holds the kart still for two frames
  // and then jumps it a whole step (~0.4u at top speed). That judder gets WORSE
  // the faster the machine is. So keep the previous substep's pose and draw the
  // interpolated point between the two; rx/ry/rz/ryaw are what the renderer and
  // the camera anchor should use, never x/y/z/yaw.
  private px: number; private pz: number; private py = 0; private pyaw: number;
  rx: number; rz: number; ry = 0; ryaw: number;
  // Lap state: checkpoint sample fractions along the loop (start line at 0).
  private cps = [0.25, 0.5, 0.78];
  private cpHit = [false, false, false];
  private lastFrac = 0;
  lapStartAt: number | null = null;
  lastLapMs: number | null = null;
  onLap?: (ms: number) => void;
  // ── Sector + delta timing ────────────────────────────────────────────────
  // Sector times for the lap in progress, and the best each sector has ever
  // been. A sector is "green" when it beats your best for that sector, which
  // is what makes a scrappy lap still feel like progress.
  sectorMs: (number | null)[] = [null, null, null, null];
  bestSectorMs: (number | null)[] = [null, null, null, null];
  lastSectorIdx = -1;   // most recently completed sector, for the HUD to flash
  lastSectorWasBest = false;
  /** Fired with (sector index, split ms) as each sector closes. The scene
   *  forwards these to the race room so the grid can compare sectors. */
  onSector?: (i: number, splitMs: number) => void;
  /** Elapsed ms at each 1/PROGRESS_BUCKETS of the lap, for the current lap and
   *  for the best lap. Comparing the two at the same point on the track is what
   *  gives a live delta rather than a once-a-lap verdict. */
  private progressMs = new Float32Array(PROGRESS_BUCKETS).fill(-1);
  private bestProgressMs: Float32Array | null = null;
  /** Live delta to the best lap in ms (+ = slower). Null until there's a best. */
  deltaMs: number | null = null;
  // Ghost recording: [tMs, x, z, y, yaw] at ~10 Hz while a lap clock runs.
  // The completed lap's frames land in lastLapRec for the scene to persist
  // when it beats the best (PolyTrack-style replay-by-samples).
  private rec: [number, number, number, number, number][] = [];
  private recAt = 0;
  lastLapRec: [number, number, number, number, number][] | null = null;

  constructor(private track: KartTrack, startIdx: number) {
    const s = track.samples[startIdx];
    this.x = s.x; this.z = s.z; this.y = s.y;
    this.yaw = Math.atan2(s.tx, s.tz); // avatar/kart convention: yaw 0 faces +z
    this.px = this.rx = this.x; this.pz = this.rz = this.z;
    this.py = this.ry = this.y; this.pyaw = this.ryaw = this.yaw;
    this.trackIdx = startIdx;
    this.lastFrac = startIdx / track.samples.length;
  }

  step(dt: number, input: KartInput, nowMs: number) {
    this.acc = Math.min(this.acc + dt, 0.25);
    while (this.acc >= STEP) {
      this.px = this.x; this.pz = this.z; this.py = this.y; this.pyaw = this.yaw;
      this.acc -= STEP;
      this.substep(input, nowMs);
    }
    // Leftover time as a fraction of a step = how far between the last two
    // substeps we are. On frames that consumed no substep this keeps sliding
    // toward the newer pose instead of freezing.
    const a = this.acc / STEP;
    this.rx = this.px + (this.x - this.px) * a;
    this.rz = this.pz + (this.z - this.pz) * a;
    this.ry = this.py + (this.y - this.py) * a;
    let dyaw = (this.yaw - this.pyaw) % (Math.PI * 2); // shortest arc, so the wrap doesn't spin the kart
    if (dyaw > Math.PI) dyaw -= Math.PI * 2;
    if (dyaw < -Math.PI) dyaw += Math.PI * 2;
    this.ryaw = this.pyaw + dyaw * a;
    if (this.lapStartAt !== null && nowMs - this.recAt >= 100 && this.rec.length < 1500) {
      this.recAt = nowMs;
      this.rec.push([Math.round(nowMs - this.lapStartAt), this.x, this.z, this.y, this.yaw]);
    }
  }

  private substep(input: KartInput, nowMs: number) {
    // Virtual analog stick: digital keys ramp toward ±1 for gamepad-like feel.
    const target = (input.left ? -1 : 0) + (input.right ? 1 : 0);
    const d = target - this.stick;
    const maxD = STICK_RAMP * STEP;
    this.stick += Math.abs(d) <= maxD ? d : Math.sign(d) * maxD;

    const fx = Math.sin(this.yaw), fz = Math.cos(this.yaw); // forward (+z at yaw 0)
    let fwd = this.vx * fx + this.vz * fz;                  // signed forward speed
    let lat = this.vx * -fz + this.vz * fx;                 // lateral (right of travel)

    const drifting = !!input.drift && Math.abs(fwd) > DRIFT_MIN_SPEED;
    this.drifting = drifting;

    // Thrust / brake / drag on the forward component.
    if (input.up) fwd += THRUST * STEP;
    if (input.down) fwd -= (fwd > 0.3 ? BRAKE : THRUST * 0.6) * STEP;
    // Drag, less whatever the slipstream is worth. Cutting drag rather than
    // adding thrust is what makes a tow feel right: it raises your terminal
    // speed while you're tucked in, so you carry the run PAST the kart you were
    // following instead of getting a shove and losing it again.
    const dragMul = (drifting ? DRIFT_DRAG_MULT : 1) * (1 - DRAFT_DRAG_CUT * this.draft);
    fwd -= DRAG_K * dragMul * fwd * STEP;
    const preClamp = fwd;
    fwd = Math.min(Math.max(fwd, MAX_REVERSE), MAX_SPEED);
    // Telemetry for the engine note: throttle position, and whether we're wide
    // open against the ceiling (the sound of bouncing off a rev limiter).
    this.throttle = input.up ? 1 : input.down ? -1 : 0;
    this.onLimiter = !!input.up && preClamp >= MAX_SPEED - 0.01;
    // Lateral grip: damp sideways slide (this constant IS the drift feel).
    lat -= (drifting ? DRIFT_GRIP : LAT_GRIP) * lat * STEP;
    this.latSlip = Math.abs(lat);

    // Speed-scaled steering: none at standstill, backwards when reversing.
    const authority = Math.min(Math.abs(fwd) / 3, 1) * (1 - 0.3 * Math.abs(fwd) / MAX_SPEED)
      * (drifting ? DRIFT_YAW_MULT : 1);
    this.yaw -= this.stick * YAW_MAX * authority * Math.sign(fwd || 1) * STEP;
    // Track-forward constraint (Shopify Drive): facing can never leave ±66° of
    // the track tangent, so the kart can't park nose-first into a rail — the
    // wall-normal cancel would otherwise eat all thrust. Plus a gentle rental-
    // kart steering assist that eases the nose along the corridor when the
    // player isn't actively steering, so hands-off driving follows the track.
    const sNow = this.track.samples[this.trackIdx];
    const trackYaw = Math.atan2(sNow.tx, sNow.tz);
    let off = this.yaw - trackYaw;
    while (off > Math.PI) off -= 2 * Math.PI;
    while (off < -Math.PI) off += 2 * Math.PI;
    if (Math.abs(this.stick) < 0.2) {
      off *= 1 - Math.min(1, 1.6 * STEP * Math.min(Math.abs(fwd) / 5, 1));
    }
    const MAX_OFF = 1.15;
    off = Math.min(Math.max(off, -MAX_OFF), MAX_OFF);
    this.yaw = trackYaw + off;

    // Recompose velocity, then realign it toward facing (drift recovery).
    const nfx = Math.sin(this.yaw), nfz = Math.cos(this.yaw);
    this.vx = nfx * fwd + -nfz * lat;
    this.vz = nfz * fwd + nfx * lat;
    const a = Math.min((drifting ? DRIFT_REALIGN : REALIGN) * STEP, 1);
    this.vx += (nfx * fwd - this.vx) * a;
    this.vz += (nfz * fwd - this.vz) * a;

    this.x += this.vx * STEP;
    this.z += this.vz * STEP;

    // Track constraint: snap height + clamp at the rails (per-sample width —
    // the ribbon pinches at tight corners).
    this.trackIdx = this.track.nearest(this.x, this.z, this.trackIdx);
    const s = this.track.samples[this.trackIdx];
    const railLimit = s.hw - (TRACK_HALF_W - RAIL_LIMIT);
    const offX = this.x - s.x, offZ = this.z - s.z;
    let latOff = offX * s.sx + offZ * s.sz;
    this.railHit = Math.abs(latOff) > railLimit;
    this.railSide = this.railHit ? Math.sign(latOff) : 0;
    if (Math.abs(latOff) > railLimit) {
      const over = latOff - Math.sign(latOff) * railLimit;
      this.x -= over * s.sx; this.z -= over * s.sz;
      // Collide-and-slide: redirect the velocity along the wall (track
      // tangent), keeping its magnitude minus a small rub. Deleting the
      // wall-normal component instead parks the kart nose-first.
      const outward = this.vx * s.sx + this.vz * s.sz;
      if (Math.sign(outward) === Math.sign(latOff)) {
        const along = this.vx * s.tx + this.vz * s.tz;
        // 0.999/substep ≈ 6%/s while pinned — rails guide rather than punish.
        const mag = Math.hypot(this.vx, this.vz) * 0.999;
        const dir = Math.sign(along) || 1;
        this.vx = s.tx * dir * mag;
        this.vz = s.tz * dir * mag;
      }
      latOff = Math.sign(latOff) * railLimit;
    }
    // Ride the banked surface, not the bare centreline, so the kart neither
    // floats on the low side of a corner nor sinks into the high side.
    this.y = this.track.surfaceY(s, latOff);
    this.speed = fwd;

    // Body language: roll from stick×speed (amplified in a drift) PLUS the
    // track's own banking, so the kart leans with the surface it is sitting on.
    // Pitch from slope.
    // + bank, because rotation.z rolls about the forward axis lifting the left
    // side, which is the same side the bank raises.
    const rollT = -this.stick * Math.min(Math.abs(fwd) / MAX_SPEED, 1) * (drifting ? 0.19 : 0.10)
      + s.bank;
    const ahead = this.track.samples[(this.trackIdx + 4) % this.track.samples.length];
    const pitchT = Math.atan2(ahead.y - s.y, 1.6) * 0.7;
    this.visRoll += (rollT - this.visRoll) * 0.12;
    this.visPitch += (pitchT - this.visPitch) * 0.12;

    // Lap / checkpoint bookkeeping from loop progress.
    const frac = this.trackIdx / this.track.samples.length;
    const elapsed = this.lapStartAt !== null ? nowMs - this.lapStartAt : 0;
    for (let c = 0; c < this.cps.length; c++) {
      if (!this.cpHit[c] && this.lastFrac < this.cps[c] && frac >= this.cps[c]) {
        this.cpHit[c] = true;
        this.closeSector(c, elapsed);
      }
    }

    // Stamp the progress timeline for every bucket boundary crossed this step,
    // so the delta below can ask "how long had the best lap taken by here".
    if (this.lapStartAt !== null && frac > this.lastFrac) {
      const from = Math.ceil(this.lastFrac * PROGRESS_BUCKETS);
      const to = Math.floor(frac * PROGRESS_BUCKETS);
      for (let b = from; b <= to && b < PROGRESS_BUCKETS; b++) {
        if (b >= 0 && this.progressMs[b] < 0) this.progressMs[b] = elapsed;
      }
    }
    // Live delta: elapsed now, minus what the best lap had taken at this exact
    // point on the track. Interpolated between buckets so it slides.
    if (this.bestProgressMs && this.lapStartAt !== null) {
      const fb = frac * PROGRESS_BUCKETS;
      const i0 = Math.max(0, Math.min(PROGRESS_BUCKETS - 1, Math.floor(fb)));
      const i1 = Math.min(PROGRESS_BUCKETS - 1, i0 + 1);
      const a0 = this.bestProgressMs[i0], a1 = this.bestProgressMs[i1];
      if (a0 >= 0 && a1 >= 0) {
        const ref = a0 + (a1 - a0) * (fb - i0);
        this.deltaMs = elapsed - ref;
      }
    }

    if (frac < 0.12 && this.lastFrac > 0.88) { // crossed the start line forward
      if (this.cpHit.every(Boolean) && this.lapStartAt !== null) {
        this.lastLapMs = nowMs - this.lapStartAt;
        this.closeSector(this.cps.length, this.lastLapMs); // final sector
        this.lastLapRec = this.rec.length > 4 ? this.rec : null; // completed lap's ghost frames
        // A new best lap becomes the reference the delta is measured against.
        if (this.bestProgressMs === null || this.lastLapMs < this.bestLapMs) {
          this.bestLapMs = this.lastLapMs;
          this.bestProgressMs = this.progressMs.slice();
        }
        this.onLap?.(this.lastLapMs);
      }
      this.lapStartAt = nowMs;
      this.rec = []; this.recAt = 0;
      this.cpHit.fill(false);
      this.sectorMs = [null, null, null, null];
      this.progressMs.fill(-1);
      this.deltaMs = null;
    }
    this.lastFrac = frac;
  }

  private bestLapMs = Infinity;

  /** Close sector `i` at `elapsed` ms into the lap, and remember it if it's the
   *  quickest that sector has been. */
  private closeSector(i: number, elapsed: number): void {
    const prior = i === 0 ? 0 : (this.sectorMs[i - 1] ?? 0);
    const cumulative = elapsed;
    const split = cumulative - prior;
    if (split <= 0) return;
    this.sectorMs[i] = cumulative;
    const best = this.bestSectorMs[i];
    const isBest = best === null || split < best;
    if (isBest) this.bestSectorMs[i] = split;
    this.lastSectorIdx = i;
    this.lastSectorWasBest = isBest;
    this.onSector?.(i, split);
  }

  /** Slipstream: cut drag while tucked up behind someone. Set per frame from
   *  the scene, which is the only thing that knows where the rivals are. */
  draft = 0; // 0..1

  /** Recompute the tow from rival positions in world space. Strongest directly
   *  behind and close; nothing alongside, ahead, or at walking pace. */
  updateDraft(rivals: { x: number; z: number }[]): void {
    const fx = Math.sin(this.yaw), fz = Math.cos(this.yaw);
    let best = 0;
    if (this.speed > 6) {
      for (const r of rivals) {
        const dx = r.x - this.x, dz = r.z - this.z;
        const ahead = dx * fx + dz * fz;              // + = in front of us
        if (ahead <= 1.5 || ahead > DRAFT_RANGE) continue;
        const side = Math.abs(dx * fz - dz * fx);     // lateral offset
        if (side > 2.6) continue;                     // not in their wake
        // Falls off with both distance and how far off-line we are.
        const byDist = 1 - (ahead - 1.5) / (DRAFT_RANGE - 1.5);
        const bySide = 1 - side / 2.6;
        best = Math.max(best, byDist * bySide);
      }
    }
    // Ease so ducking in and out of the tow doesn't chatter the speed.
    this.draft += (best - this.draft) * 0.08;
  }
}

// ── Geometry ─────────────────────────────────────────────────────────────────
/** Red/white kerb stripes, repeating every 2u of track. Cached: every curb run
 *  shares one texture (and is tagged shared so disposeGroup leaves it alone). */
let _curbTex: THREE.CanvasTexture | null = null;
function curbTexture(): THREE.CanvasTexture {
  if (_curbTex) return _curbTex;
  const c = document.createElement("canvas");
  c.width = 64; c.height = 8;
  const x = c.getContext("2d")!;
  x.fillStyle = "#d8d8dc"; x.fillRect(0, 0, 64, 8);
  x.fillStyle = "#c8232c"; x.fillRect(0, 0, 32, 8);
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.repeat.set(0.5, 1); // U is in world units → one red+white pair per 2u
  t.colorSpace = THREE.SRGBColorSpace;
  markShared(t);
  _curbTex = t;
  return t;
}

/** Call `fn(from, to)` over [a,b) with every pit opening removed, so a strip is
 *  emitted in whichever runs survive. Gaps are in ascending order and disjoint. */
function outsidePitGap(a: number, b: number, side: number, fn: (from: number, to: number) => void): void {
  let cur = a;
  for (const gap of PIT_GAPS) {
    if (gap.side !== side) continue; // this rail isn't the pit side here
    if (gap.to <= cur || gap.from >= b) continue; // gap is outside this span
    if (gap.from > cur) fn(cur, Math.min(gap.from, b));
    cur = Math.max(cur, gap.to);
  }
  if (cur < b) fn(cur, b);
}

/** Is (x,z) clear of the ribbon, for a prop of radius `pad` rising to `topY`?
 *
 *  One guard for every hand-placed infield prop. Track sections BELOW the prop's
 *  top are what it can collide with — a floor ring only cares about ground-level
 *  ribbon, but a 7u pylon must also miss the decks above it. Props placed by eye
 *  against one spline silently end up inside the next one. */
/** Sample ranges where the OUTER rail is left open — one for the pit ENTRY and
 *  one for the EXIT, with a stretch of rail between them dividing the two. The
 *  ramps in decor/apexVenue.ts are built from the ribbon edge at exactly these
 *  samples, so an opening and its ramp cannot drift apart.
 *
 *  Both sit on the hairpin's west shoulder: travelling this way you pass the
 *  entry first, run down the lane past the garages, and rejoin through the exit.
 *  One opening on its own is a slip road, not a pit lane. */
export const PIT_GAPS = [
  { from: 158, to: 176, side: 1 }, // entry — peel off part way down the straight
  { from: 214, to: 232, side: 1 }, // exit  — rejoin before the SE sweeper
] as const;

/** World position of the ribbon's edge at sample `i` on side `sgn` (-1 / +1),
 *  including banking and the surface's own height offset — i.e. the point you
 *  would actually drive off. Anything that has to MEET the track needs this;
 *  the centreline is 3.4u away and, on a banked corner, up to 0.8u below. */
export function ribbonEdge(track: KartTrack, i: number, sgn: number): THREE.Vector3 {
  const s = track.samples[((i % SAMPLES) + SAMPLES) % SAMPLES];
  const cb = Math.cos(s.bank), sb = Math.sin(s.bank);
  const o = sgn * s.hw;
  return new THREE.Vector3(
    s.x + s.sx * o * cb,
    s.y + o * sb + 0.14 * cb,
    s.z + s.sz * o * cb);
}

/** Outward horizontal direction at sample `i` on side `sgn` — away from the
 *  track, for placing things that abut it. */
export function ribbonOutward(track: KartTrack, i: number, sgn: number): THREE.Vector2 {
  const s = track.samples[((i % SAMPLES) + SAMPLES) % SAMPLES];
  return new THREE.Vector2(s.sx * sgn, s.sz * sgn).normalize();
}

export function groundClear(track: KartTrack, x: number, z: number, pad: number, topY = 0.5): boolean {
  return !track.samples.some((s) =>
    s.y < topY + 0.6 && Math.hypot(s.x - x, s.z - z) < s.hw + pad);
}

/** Lateral offset spec: `frac` scales the sample's local half-width and `add`
 *  is a fixed extra — so rails/toppers hug the ribbon as it pinches. */
type Off = [frac: number, add: number];
function ribbonStrip(track: KartTrack, inner: Off, outer: Off, yLo: number, yHi: number,
  mat: THREE.Material, from = 0, to = SAMPLES): THREE.Mesh {
  // Generic quad strip along the track between lateral offsets [inner,outer]
  // and heights [yLo,yHi] (flat strip when yLo===yHi, vertical band otherwise).
  const pos: number[] = [], idx: number[] = [], uv: number[] = [];
  const count = to - from;
  let run = 0; // arc length so far, so U is in world units (stripes stay even)
  let px = 0, pz = 0;
  for (let k = 0; k <= count; k++) {
    const s = track.samples[(from + k) % SAMPLES];
    const oi = inner[0] * s.hw + inner[1], oo = outer[0] * s.hw + outer[1];
    // Banking rolls the whole cross-section about the tangent: a lateral offset
    // moves partly sideways and partly up. Rails and neon toppers inherit it
    // for free because they are just strips at other offsets.
    const cb = Math.cos(s.bank), sb = Math.sin(s.bank);
    pos.push(s.x + s.sx * oi * cb, s.y + oi * sb + yLo * cb, s.z + s.sz * oi * cb,
             s.x + s.sx * oo * cb, s.y + oo * sb + yHi * cb, s.z + s.sz * oo * cb);
    if (k > 0) run += Math.hypot(s.x - px, s.z - pz);
    px = s.x; pz = s.z;
    uv.push(run, 0, run, 1);
    if (k < count) { const b = k * 2; idx.push(b, b + 1, b + 2, b + 1, b + 3, b + 2); }
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  geo.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2));
  geo.setIndex(idx);
  geo.computeVertexNormals();
  // Strip winding flips with travel direction — draw both faces (the surface
  // was invisible from above as front-face-only) and let the shader flip
  // back-face normals for correct top lighting.
  (mat as THREE.MeshStandardMaterial).side = THREE.DoubleSide;
  const m = new THREE.Mesh(geo, mat);
  m.receiveShadow = true;
  return m;
}

export function makeRideKart(color: number): THREE.Group {
  // Mirrors decor.ts makeKart proportions; separate so remote riders and the
  // drivable pit karts share one builder. Forward is +z (nose side).
  const g = new THREE.Group();
  const bodyMat = new THREE.MeshStandardMaterial({ color, roughness: 0.35, metalness: 0.5 });
  const dark = new THREE.MeshStandardMaterial({ color: 0x111114, roughness: 0.8 });
  const body = new THREE.Mesh(new THREE.BoxGeometry(1.0, 0.4, 1.9), bodyMat); body.position.y = 0.36; g.add(body);
  const nose = new THREE.Mesh(new THREE.BoxGeometry(0.72, 0.24, 0.6), bodyMat); nose.position.set(0, 0.32, 1.05); g.add(nose);
  const seat = new THREE.Mesh(new THREE.BoxGeometry(0.56, 0.5, 0.24), dark); seat.position.set(0, 0.72, -0.62); g.add(seat);
  const wheel = new THREE.Mesh(new THREE.TorusGeometry(0.17, 0.035, 6, 14), dark);
  wheel.position.set(0, 0.72, 0.28); wheel.rotation.x = -0.9; g.add(wheel);
  const tire = new THREE.MeshStandardMaterial({ color: 0x0a0a0a, roughness: 0.85 });
  for (const wx of [-0.56, 0.56]) for (const wz of [0.62, -0.62]) {
    const w = new THREE.Mesh(new THREE.CylinderGeometry(0.28, 0.28, 0.22, 10), tire);
    w.rotation.z = Math.PI / 2; w.position.set(wx, 0.28, wz); g.add(w);
  }
  // Baked blob shadow (cheap — no shadow-caster while karts move every frame).
  const blob = new THREE.Mesh(new THREE.CircleGeometry(0.95, 16),
    new THREE.MeshBasicMaterial({ color: 0x000000, transparent: true, opacity: 0.34, depthWrite: false }));
  blob.rotation.x = -Math.PI / 2; blob.position.y = 0.03; g.add(blob);
  return g;
}

/** Translucent hologram kart for best-lap ghost replays (no blob shadow). */
export function makeGhostKart(): THREE.Group {
  const g = makeRideKart(0x59d8ff);
  g.traverse((o) => {
    const m = o as THREE.Mesh;
    if (!m.isMesh) return;
    if ((m.material as THREE.MeshBasicMaterial).isMeshBasicMaterial) { m.visible = false; return; }
    const mat = (m.material as THREE.MeshStandardMaterial).clone();
    mat.transparent = true; mat.opacity = 0.32; mat.depthWrite = false;
    mat.emissive = new THREE.Color(0x2bb8ff); mat.emissiveIntensity = 0.55;
    m.material = mat; // per-ghost clones — disposeGroup frees them
  });
  return g;
}

export const KART_COLORS = [0xff2a2a, 0x2a6bff, 0xffd000, 0x2adb55];

/** Seating offsets, shared by the local rider and by remote riders rebuilt from
 *  a broadcast pose — they MUST agree or everyone sees a different kart height.
 *  The pose broadcasts the sim's surface height y; the driver's own avatar is
 *  seated KART_SEAT_LIFT above that and its kart KART_RIDE_HEIGHT above it, so
 *  from the avatar's origin the kart hangs (LIFT - HEIGHT) down. */
export const KART_RIDE_HEIGHT = 0.14; // kart body above the track surface
export const KART_SEAT_LIFT = 0.32;   // seated avatar origin above the track surface
/** Parked in the pit LANE, lined up in front of the garage bays and facing
 *  SOUTH down the lane toward the exit. Walk up and press E.
 *
 *  Positions are on the lane slab built by decor/apexVenue.ts — keep them in
 *  step with APEX_PIT_LANE there, or the karts float in the aisle. */
/** Apex reception desk (built in decor/strip.ts, keep in step). Renting from
 *  here issues you a kart, which matters now that the pit lane sits ~100u away
 *  down the far side of the circuit — walking to it just to start was a trek. */
export const KART_DESK = { x: 105, z: -101.6, range: 3.6, halfW: 2.5 };

/** Marked pedestrian route from the pit lane back to the front door.
 *
 *  FOUND BY PATHFINDING the hall at 2.6u of headroom, not drawn by hand. A
 *  straight diagonal crosses the racing line three times; this one crosses it
 *  never. It works by running UNDER the elevated sections — north beneath the
 *  descending top deck, then curving west under the mid deck — which is exactly
 *  the space a hand-drawn line ignores because it looks blocked in plan.
 *
 *  Support posts that would stand in it are skipped when the track is built. */
export const PIT_WALKWAY: [number, number][] = [
  [132, -210], [132, -196], [133, -189], [136, -182], [138, -172], [139, -161],
  [139, -147], [136, -140], [129, -133], [122, -126], [115, -121], [108, -114],
  [101, -107], [97, -102],
];
export const WALKWAY_HALF_W = 1.3;

/** Where a support column standing at lateral offset `off` meets the ribbon.
 *
 *  Shares the banking maths with ribbonStrip, so a post lands ON the underside
 *  it is holding up. Posts used to be placed at the centreline's x/z and grown
 *  to the centreline's HEIGHT, but a banked section's surface is up to
 *  hw*sin(bank) — nearly 0.8u — above or below its centreline. So on every
 *  banked corner one row of posts speared through the deck and the other row
 *  stopped short of it, depending which way the corner rolled. */
export function supportPoint(s: TrackSample, off: number): { x: number; y: number; z: number } {
  const cb = Math.cos(s.bank), sb = Math.sin(s.bank);
  return {
    x: s.x + s.sx * off * cb,
    y: s.y + off * sb + 0.14 * cb, // 0.14 = the ribbon surface's own offset
    z: s.z + s.sz * off * cb,
  };
}

/** Distance from (x,z) to the walkway centreline. */
export function distToWalkway(x: number, z: number): number {
  let best = Infinity;
  for (let i = 0; i < PIT_WALKWAY.length - 1; i++) {
    const [ax, az] = PIT_WALKWAY[i], [bx, bz] = PIT_WALKWAY[i + 1];
    const dx = bx - ax, dz = bz - az;
    const len2 = dx * dx + dz * dz || 1e-6;
    const t = Math.max(0, Math.min(1, ((x - ax) * dx + (z - az) * dz) / len2));
    best = Math.min(best, Math.hypot(x - (ax + dx * t), z - (az + dz * t)));
  }
  return best;
}

export const KART_PITS: { x: number; z: number; ry: number }[] = [
  { x: 134, z: -208, ry: Math.PI }, { x: 134, z: -214, ry: Math.PI },
  { x: 134, z: -220, ry: Math.PI }, { x: 134, z: -226, ry: Math.PI },
];

/** Build the multi-level track into the venue group. Static except the pit
 *  karts (tagged noMerge so their matrices stay live for mounting). */
export function buildKartTrack(g: THREE.Group): { track: KartTrack; pitKarts: THREE.Group[] } {
  const track = new KartTrack();

  // Near-black glossy surface (env reflections sell the "polished indoor" look).
  const surf = new THREE.MeshStandardMaterial({ color: 0x0c0d11, roughness: 0.32, metalness: 0.12 });
  g.add(ribbonStrip(track, [-1, 0], [1, 0], 0.14, 0.14, surf));
  // Rail bands: red barrier with a black rub strip, per side.
  const railMat = new THREE.MeshStandardMaterial({ color: 0xb61e28, roughness: 0.6 });
  const rubMat = new THREE.MeshStandardMaterial({ color: 0x0c0c10, roughness: 0.85 });
  // Side -1 is the pit side: its rail is emitted in two runs so the pit entry
  // has an actual opening. A ramp that stops against an unbroken barrier reads
  // as a disconnected slab however well its height is matched.
  for (const side of [-1, 1]) {
    const emit = (from: number, to: number) => {
      g.add(ribbonStrip(track, [side, 0], [side, side * 0.12], 0.14, 0.55, railMat, from, to));
      g.add(ribbonStrip(track, [side, side * 0.12], [side, side * 0.2], 0.55, 0.72, rubMat, from, to));
    };
    outsidePitGap(0, SAMPLES, side, emit);
  }
  // Continuous neon rail toppers, color-zoned per quarter (the photo look).
  const zones = [0x35e0ff, 0x59ff7a, 0xf3f6ff, 0xff4bd8];
  for (let q = 0; q < 4; q++) {
    const neon = new THREE.MeshStandardMaterial({
      color: 0x101014, emissive: zones[q], emissiveIntensity: 2.2, roughness: 0.4,
    });
    const from = Math.floor((q * SAMPLES) / 4), to = Math.floor(((q + 1) * SAMPLES) / 4);
    for (const side of [-1, 1]) {
      const emit = (a: number, b: number) =>
        g.add(ribbonStrip(track, [side, side * 0.16 - 0.06], [side, side * 0.16 + 0.06], 0.78, 0.9, neon, a, b));
      outsidePitGap(from, to, side, emit); // topper follows its rail
    }
  }
  // Rumble-strip curbs on the INSIDE of every real corner — the red/white
  // kerbing that makes an apex readable at speed. Built as contiguous runs so
  // each corner is one mesh, textured rather than one box per stripe.
  //
  // Inside is the side the bank does NOT lift: bank>0 raises +s, so inside is
  // -s. That falls straight out of the banking convention rather than being a
  // second thing to get backwards.
  {
    const curbMat = new THREE.MeshStandardMaterial({ map: curbTexture(), roughness: 0.75 });
    let k = 0;
    while (k < SAMPLES) {
      if (Math.abs(track.samples[k].bank) < 0.10) { k++; continue; }
      const sign = -Math.sign(track.samples[k].bank);
      let end = k;
      while (end < SAMPLES && Math.abs(track.samples[end].bank) >= 0.10
        && -Math.sign(track.samples[end].bank) === sign) end++;
      if (end - k > 12) {
        // Sits just inboard of the rail, raised a hair so it reads as kerbing.
        g.add(ribbonStrip(track, [sign * 0.82, 0], [sign * 1.0, 0], 0.17, 0.26, curbMat, k, end));
      }
      k = end;
    }
  }

  // Support pillars under the elevated sections — sparse (every ~10u), and
  // never punching through a LOWER track section passing underneath.
  const postMat = new THREE.MeshStandardMaterial({ color: 0x2a2e36, roughness: 0.7, metalness: 0.35 });
  const postGeo = new THREE.CylinderGeometry(0.16, 0.2, 1, 8);
  const overLowerTrack = (x: number, z: number, y: number): boolean =>
    // ANY lower section within reach — a post spans floor→deck, so even a
    // slightly-lower ribbon would be pierced by it.
    track.samples.some((o) => o.y < y - 0.5 && Math.hypot(o.x - x, o.z - z) < o.hw + 0.7);
  for (let i = 0; i < SAMPLES; i += 26) {
    const s = track.samples[i];
    if (s.y < 1.2) continue;
    for (const dir of [-1, 1]) {
      const side = dir * (s.hw - 1);
      // Meet the ribbon where it ACTUALLY is at this offset, banking included.
      const top = supportPoint(s, side);
      if (top.y < 1.2) continue; // this edge is basically on the deck
      if (overLowerTrack(top.x, top.z, s.y)) continue;
      // ...and never in the pedestrian route out of the pits. The walkway runs
      // under the elevated sections, so a few columns land right in it.
      if (distToWalkway(top.x, top.z) < WALKWAY_HALF_W + 0.9) continue;
      // Stop a hair short so the flat cap never pokes through the tilted
      // underside on the high side of the column.
      const h = top.y - 0.04;
      const p = new THREE.Mesh(postGeo, postMat);
      p.scale.y = h;
      p.position.set(top.x, h / 2, top.z);
      g.add(p);
    }
  }
  // START/FINISH gantry across the east straight (sample 0 is the line).
  const s0 = track.samples[0];
  const gx = s0.x, gz = s0.z;
  const post = new THREE.MeshStandardMaterial({ color: 0x8a8f9a, roughness: 0.35, metalness: 0.8 });
  for (const side of [-1, 1]) {
    const p = new THREE.Mesh(new THREE.BoxGeometry(0.3, 4.4, 0.3), post);
    p.position.set(gx + s0.sx * side * (s0.hw + 0.9), 2.2, gz + s0.sz * side * (s0.hw + 0.9));
    g.add(p);
  }
  const bannerYaw = Math.atan2(s0.tx, s0.tz);
  for (let cx = 0; cx < 12; cx++) for (let cy = 0; cy < 2; cy++) {
    const sq = new THREE.Mesh(new THREE.PlaneGeometry(0.55, 0.4),
      new THREE.MeshStandardMaterial({
        color: (cx + cy) % 2 ? 0xf2f2f2 : 0x0c0c0c,
        emissive: (cx + cy) % 2 ? 0xf2f2f2 : 0x000000, emissiveIntensity: 0.25, side: THREE.DoubleSide,
      }));
    const off = (cx - 5.5) * 0.55;
    sq.position.set(gx + s0.sx * off, 4.0 - cy * 0.4, gz + s0.sz * off);
    sq.rotation.y = bannerYaw;
    g.add(sq);
  }
  // Tyre stacks dressing the ground hairpins. Guarded like the posts: a stack
  // only spawns clear of every ground-level ribbon (stacks are ~2u wide), so
  // future track relayouts can't leave tyres poking through the surface.
  const tyre = new THREE.MeshStandardMaterial({ color: 0x121216, roughness: 0.9 });
  const tyreGeo = new THREE.CylinderGeometry(0.42, 0.42, 0.6, 10);
  for (const [tx, tz] of [[86.5, -196], [86.5, -246], [153, -196], [153, -246],
    [97, -256], [143, -256], [86.5, -128], [153, -136], [118, -172], [108, -186]] as const) {
    if (!groundClear(track, tx, tz, 1.6)) continue;
    for (let i = 0; i < 3; i++) {
      const t = new THREE.Mesh(tyreGeo, tyre);
      t.position.set(tx + (i % 2) * 0.9, 0.3 + Math.floor(i / 2) * 0.6, tz + (i % 2 ? 0.4 : 0));
      g.add(t);
    }
  }
  // ── Infield + facility dressing (all static → merged; emissive, no lights) ──
  // Everything below is placed by hand, so everything below is checked against
  // the ribbon before it is added. The v3 dressing was hand-placed against the
  // v3 spline and several pieces ended up sitting ON the v4 track; a guard is
  // cheaper than re-deriving coordinates every time the layout moves.
  const ringCols = [0x35e0ff, 0xff4bd8, 0x59ff7a, 0xffd23b];
  const ringGeo = new THREE.RingGeometry(1.6, 2.1, 28);
  ([[112, -142], [104, -212], [136, -158], [120, -226], [96, -186], [146, -128],
    [122, -110], [118, -214], [110, -246]] as const).forEach(([rx, rz], i) => {
    if (!groundClear(track, rx, rz, 2.6)) return;
    const r = new THREE.Mesh(ringGeo, new THREE.MeshStandardMaterial({
      color: 0x0c0c10, emissive: ringCols[i % 4], emissiveIntensity: 1.6, side: THREE.DoubleSide,
    }));
    r.rotation.x = -Math.PI / 2; r.position.set(rx, 0.03, rz);
    g.add(r);
  });
  // Tall infield neon pylons (stacked color bands, RPM-style). Height-checked
  // against EVERY level, not just the ground — a 7u pylon under the top deck
  // would spear it.
  // NB: nothing here may sit in the pit lane (x[126,138] z[-236,-204]) — the
  // guard below only knows about the ribbon, not the decor built after it.
  for (const [px2, pz2] of [[112, -142], [136, -158], [120, -226], [96, -186], [118, -196]] as const) {
    if (!groundClear(track, px2, pz2, 1.4, 7.5)) continue;
    const py = new THREE.Mesh(new THREE.BoxGeometry(0.5, 7, 0.5),
      new THREE.MeshStandardMaterial({ color: 0x16181f, roughness: 0.6, metalness: 0.4 }));
    py.position.set(px2, 3.5, pz2); g.add(py);
    for (let b = 0; b < 4; b++) {
      const band = new THREE.Mesh(new THREE.BoxGeometry(0.62, 0.5, 0.62),
        new THREE.MeshStandardMaterial({ color: 0x101014, emissive: ringCols[b], emissiveIntensity: 2.0 }));
      band.position.set(px2, 2 + b * 1.5, pz2); g.add(band);
    }
  }
  // Overhead lighting trusses spanning the hall with alternating color tubes
  // (visual wash — emissive only, so they cost no real lights). Raised to clear
  // the y11 top deck and extended over the full 169u depth.
  const trussMat = new THREE.MeshStandardMaterial({ color: 0x23262e, roughness: 0.6, metalness: 0.5 });
  ([-112, -134, -156, -178, -200, -222, -244] as const).forEach((tz2, ti) => {
    const truss = new THREE.Mesh(new THREE.BoxGeometry(68, 0.5, 0.5), trussMat);
    truss.position.set(120, 16.3, tz2); g.add(truss);
    const tube = new THREE.Mesh(new THREE.BoxGeometry(66, 0.14, 0.2),
      new THREE.MeshStandardMaterial({ color: 0x101014, emissive: ti % 2 ? 0xff4bd8 : 0x35e0ff, emissiveIntensity: 2.4 }));
    tube.position.set(120, 15.95, tz2); g.add(tube);
  });

  // Pit karts (drivable): live matrices, excluded from the static merge.
  const pitKarts = KART_COLORS.map((c, i) => {
    const k = makeRideKart(c);
    k.position.set(KART_PITS[i].x, 0.14, KART_PITS[i].z);
    k.rotation.y = KART_PITS[i].ry;
    k.userData.noMerge = true;
    g.add(k);
    return k;
  });
  return { track, pitKarts };
}

// Dev: this module is a live-instance engine — a hot patch can't swap code
// inside the already-running scene, which leaves MIXED module versions
// (stale loops/sockets/ghost cars). Force a clean full reload instead.
if (import.meta.hot) import.meta.hot.accept(() => { window.location.reload(); });
