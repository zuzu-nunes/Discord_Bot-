// Las Vegas Blvd traffic: the signal cycle, the NPC car fleet (lanes, turns,
// queueing, collisions) and the neon-sign flicker.
//
// Free functions over CasinoScene rather than methods — see the note on the
// class. `sc` is the scene; `s` is avoided because the bodies already use it.




import * as THREE from "three";
import { CasinoScene } from "../CasinoScene";
import { isAnime } from "../../worldStyle";

/** RenderPass that also draws an overlay "label" scene into the SAME target right
 *  after the main scene — so labels share the depth buffer (and stay correctly
 *  occluded by walls) but are NOT part of the scene the GTAO pass reads. Without
 *  this, GTAO renders the transparent label sprites as solid occluders and
 *  blackens a view-dependent box around each one. */
/** Light a traffic-signal lamp + its in-visor corona (module-level so stepTraffic
 *  doesn't rebuild a closure every frame). */
function setLampI(m: THREE.Mesh, on: boolean): void {
  (m.material as THREE.MeshStandardMaterial).emissiveIntensity = on ? 2.0 : 0;
  const glow = m.userData.glow as THREE.MeshBasicMaterial | undefined;
  if (glow) glow.opacity = on ? 0.85 : 0;
}

/** One NPC car. `move` is its approach movement; turn movements (ssLeft/ssRight from
 *  the side street, ebLeft from the boulevard pocket) drive a leg, turn at the corner,
 *  then run the turned leg and reset. Through movements just loop their lane. */
type CarMove = "ebThru" | "ebLeft" | "wbThru" | "ssLeft" | "ssRight";

export interface NpcCar {
  mesh: THREE.Group; lane: string; move: CarMove; axis: "x" | "z"; fixed: number; dir: number;
  stopCoord: number; startProg: number; endProg: number; progress: number;
  turning?: boolean;   // on the post-turn (2nd) leg
  homeFixed?: number;  // the approach lane's fixed coord, to reset turners
  speed?: number;      // per-car cruising speed (varied so platoons disperse over the loop)
  moving?: boolean;    // advanced this frame (so a stopped car at a red light can't run you over)
  // Corner arc: quadratic bezier from the approach leg through the lane
  // intersection onto the turned leg (heading follows the tangent) instead of
  // an instant heading snap at the corner.
  arc?: { t: number; dur: number; p0x: number; p0z: number; cx: number; cz: number; p2x: number; p2z: number } | null;
  wasGo?: boolean;     // last frame's raw signal (rising-edge detect for the launch delay)
  goAt?: number;       // clock time this car actually pulls away after a green (staggered by queue depth)
}

/** Approach progress at which each turn movement reaches its corner and turns
 *  (null = a through movement that never turns). */
const CAR_TURN_AT: Record<CarMove, number | null> = {
  ebThru: null, wbThru: null,
  ssRight: -84.75, // northbound z reaches the near westbound lane → turn west
  ssLeft: -71.25,  // northbound z reaches the far eastbound lane → turn east
  ebLeft: 6,       // eastbound x reaches the outbound lane (x=+6) → turn south
};

export function stepTraffic(sc: CasinoScene, dt: number) {
  if (!sc.signalHeads.length) return;
  const PH = CasinoScene.PHASES;
  const total = PH.reduce((s, p) => s + p.t, 0);
  // Drive the cycle from the SERVER clock (lamps + crossings match everyone); fall
  // back to the local accumulate until the first snapshot arrives.
  if (sc.trafficBaseT != null) sc.trafficT = (sc.trafficBaseT + (sc.clock.getElapsedTime() - sc.trafficBaseAt)) % total;
  else sc.trafficT = (sc.trafficT + dt) % total;
  let acc = 0, phase = PH[0], phaseEnd = PH[0].t;
  for (const p of PH) { acc += p.t; if (sc.trafficT < acc) { phase = p; phaseEnd = acc; break; } }
  // PERF: reuse the scratch state record (no per-frame object/closure allocs).
  const state = sc.trafficStateScratch;
  state.ebThru = phase.eb; state.ebLeft = phase.ebL; state.wbThru = phase.wb;
  state.ssLeft = phase.ssL; state.ssRight = phase.ssR;
  const setI = setLampI;
  const flash1Hz = Math.floor(sc.trafficT * 2) % 2 === 0; // ~1 Hz — SAME phase as the ped don't-walk flash so the FYA + hand blink in sync
  for (const h of sc.signalHeads) {
    const st = state[h.group];
    if (h.group === "ssLeft" || h.group === "ssRight") {
      // Flashing-yellow-arrow style: red, a steady yellow clearance, and a 1 Hz
      // FLASHING yellow arrow in the green position for the permissive go phase.
      setI(h.lamps.red, st === "red");
      setI(h.lamps.yellow, st === "yellow");
      setI(h.lamps.green, st === "green" && flash1Hz);
    } else if (h.group === "ebLeft") {
      // 4-section doghouse: the green BALL stays lit through the protected + permissive
      // movement; the bimodal ARROW lens is tinted green (protected) or yellow (clearing).
      setI(h.lamps.red, st === "red");
      setI(h.lamps.yellow, st === "yellow");
      setI(h.lamps.green, st === "green" || st === "greenArrow" || st === "yellowArrow");
      // Pure hues to match decor's RED/YEL/GRN — the OutputPass ACES curve
      // washes any white-mixed colour toward pastel.
      const arrow = h.lamps.arrow.material as THREE.MeshStandardMaterial;
      const aGlow = h.lamps.arrow.userData.glow as THREE.MeshBasicMaterial | undefined;
      if (st === "greenArrow") { arrow.emissive.setHex(0x00e650); arrow.emissiveIntensity = 2.0; aGlow?.color.setHex(0x00e650); }
      else if (st === "yellowArrow") { arrow.emissive.setHex(0xffa300); arrow.emissiveIntensity = 2.0; aGlow?.color.setHex(0xffa300); }
      else arrow.emissiveIntensity = 0;
      if (aGlow) aGlow.opacity = arrow.emissiveIntensity > 0 ? 0.85 : 0;
    } else {
      for (const key of Object.keys(h.lamps)) setI(h.lamps[key], key === st);
    }
  }
  // Per-movement go flags for the cars.
  sc.ebGo = phase.eb === "green"; sc.wbGo = phase.wb === "green";
  sc.ebLeftProtected = phase.ebL === "greenArrow"; sc.ebLeftPermissive = phase.ebL === "green";
  sc.ssLeftGo = phase.ssL === "green"; sc.ssRightGo = phase.ssR === "green";
  // Ped signals: solid WALK (white man), then a flashing DON'T WALK (orange hand)
  // clearance with a 7-segment COUNTDOWN, then solid DON'T WALK. The hand flash
  // uses the same trafficT phase as the FYA so they blink together.
  const FLASH_SECS = 6;
  const remain = phaseEnd - sc.trafficT;
  for (const p of sc.pedSignals) {
    const active = phase.ped === p.crossing;
    let state: "walk" | "flash" | "dont", count = -1;
    if (active && remain > FLASH_SECS) state = "walk";
    else if (active) { state = "flash"; count = Math.max(0, Math.ceil(remain)); }
    else state = "dont";
    p.apply(state, count, flash1Hz);
  }
}

export function makeCar(color: number): THREE.Group {
  const g = new THREE.Group();
  const body = new THREE.Mesh(new THREE.BoxGeometry(2.0, 0.7, 4.3), new THREE.MeshStandardMaterial({ color, roughness: 0.35, metalness: 0.55 }));
  body.position.y = 0.65; body.castShadow = true; g.add(body);
  const cabin = new THREE.Mesh(new THREE.BoxGeometry(1.7, 0.65, 2.0), new THREE.MeshStandardMaterial({ color: 0x182030, roughness: 0.12, metalness: 0.3 }));
  cabin.position.set(0, 1.3, -0.2); g.add(cabin);
  const tire = new THREE.MeshStandardMaterial({ color: 0x0a0a0a, roughness: 0.85 });
  for (const wx of [-0.95, 0.95]) for (const wz of [1.4, -1.4]) {
    const w = new THREE.Mesh(new THREE.CylinderGeometry(0.4, 0.4, 0.3, 12), tire);
    w.rotation.z = Math.PI / 2; w.position.set(wx, 0.4, wz); g.add(w);
  }
  const head = new THREE.MeshStandardMaterial({ color: 0xfff0c0, emissive: 0xfff0c0, emissiveIntensity: 1.5 });
  const tail = new THREE.MeshStandardMaterial({ color: 0xff2424, emissive: 0xff2424, emissiveIntensity: 1.1 });
  for (const hx of [-0.6, 0.6]) {
    const h = new THREE.Mesh(new THREE.BoxGeometry(0.3, 0.2, 0.08), head); h.position.set(hx, 0.6, 2.16); g.add(h);
    const t = new THREE.Mesh(new THREE.BoxGeometry(0.3, 0.18, 0.08), tail); t.position.set(hx, 0.62, -2.16); g.add(t);
  }
  g.userData.noMerge = true; // matrices kept live via freezeStaticMatrices wake; frustum culling is fine
  return g;
}

/** A few NPC cars looping the boulevard + cross street, obeying the signals. */
export function setupCars(sc: CasinoScene) {
  // Anime turns the boulevard into a pedestrian mall (decor/mall.ts), so there
  // is nothing for a car to drive on. Spawning none leaves `sc.cars` empty,
  // which stepCars and checkCarCollision both already early-return on — the
  // cars were never anything but a local visual, so this is a clean removal
  // with no server side to it.
  if (isAnime()) return;
  const COLORS = [0xcc3333, 0x3355cc, 0x33aa55, 0xdddddd, 0x242424, 0xcc8822, 0x9c3bd0];
  let n = 0;
  const spawn = (lane: string, move: CarMove, axis: "x" | "z", fixed: number, dir: number, yaw: number, stopCoord: number, startProg: number, endProg: number, ps: number[]) => {
    for (const p of ps) {
      const mesh = makeCar(COLORS[n++ % COLORS.length]);
      mesh.rotation.y = yaw; sc.scene.add(mesh);
      const car: NpcCar = { mesh, lane, move, axis, fixed, dir, stopCoord, startProg, endProg, progress: p };
      car.speed = 7.4 + Math.random() * 3.4; // ~7.4–10.8: varied so a platoon released by a red spreads back out
      if (move === "ssLeft" || move === "ssRight" || move === "ebLeft") car.homeFixed = fixed;
      sc.cars.push(car);
    }
  };
  // Boulevard z=-78. Eastbound (+x) on the NORTH half: a THROUGH lane (z=-71.25)
  // and a LEFT-turn pocket (z=-75.75, turns SOUTH onto the side street). Westbound
  // (-x) on the SOUTH half: two through lanes (z=-80.25 / -84.75). progress =
  // coordinate * dir (increasing in travel dir); stopCoord is where the FRONT stops
  // on a red, just shy of the near crosswalk (boulevard x=±11, cross z=-89). Cars
  // are spread evenly across the ~310u loop so traffic flows continuously + queues.
  spawn("eb-thru", "ebThru", "x", -71.25, 1, Math.PI / 2, -13.3, -150, 160, [-150, -98, -47, 5, 57, 108]);
  spawn("eb-left", "ebLeft", "x", -75.75, 1, Math.PI / 2, -13.3, -150, 160, [-120, -60, 0]); // protected/permissive left pocket
  spawn("wb-thru1", "wbThru", "x", -80.25, -1, -Math.PI / 2, 13.3, -160, 150, [-160, -108, -57, -5, 47, 98]);
  spawn("wb-thru2", "wbThru", "x", -84.75, -1, -Math.PI / 2, 13.3, -160, 150, [-134, -82, -31, 21, 73, 124]);
  // Side street northbound (+z): a RIGHT-turn lane (x=-6 → onto westbound) and a
  // LEFT-turn lane (x=0 → onto eastbound), each queueing for its own arrow.
  // Spawn points stay BEHIND the early turn trigger (turnAt - 7) so no car
  // turns on its literal first frame.
  spawn("ss-right", "ssRight", "z", -6, 1, 0, -91.3, -135, -69, [-133, -114, -96]);
  spawn("ss-left", "ssLeft", "z", 0, 1, 0, -91.3, -135, -69, [-126, -107, -88]);
}

/** Is the local player standing on a marked crosswalk? (cars yield here). */
export function playerInCrosswalk(sc: CasinoScene): boolean {
  const x = sc.pos.x, z = sc.pos.z;
  if (z > -88 && z < -68 && (Math.abs(x + 11) < 2.2 || Math.abs(x - 11) < 2.2)) return true; // boulevard crosswalks (x=±11)
  if (z < -86.5 && z > -91.5 && Math.abs(x) < 9) return true; // cross-street crosswalk (z=-89)
  return false;
}

export function stepCars(sc: CasinoScene, dt: number) {
  if (!sc.cars.length) return;
  const SPEED = 9, LEN = 4.4, GAP = 2.2;
  const nowC = sc.clock.getElapsedTime();
  for (const car of sc.cars) {
    // Mid-corner: follow the bezier arc through the intersection (heading
    // rides the tangent — no more right-angle snap at the corner).
    if (car.arc) {
      const a = car.arc;
      a.t = Math.min(1, a.t + dt / a.dur);
      const u = a.t, v = 1 - u;
      car.mesh.position.set(
        v * v * a.p0x + 2 * v * u * a.cx + u * u * a.p2x, 0,
        v * v * a.p0z + 2 * v * u * a.cz + u * u * a.p2z);
      const tx = v * (a.cx - a.p0x) + u * (a.p2x - a.cx);
      const tz = v * (a.cz - a.p0z) + u * (a.p2z - a.cz);
      if (tx * tx + tz * tz > 1e-6) car.mesh.rotation.y = Math.atan2(tx, tz);
      car.moving = true;
      if (a.t >= 1) car.arc = null;
      continue;
    }
    // Once turning (in/through the intersection) a car always proceeds — it can't
    // stop mid-turn. Otherwise the approach movement obeys its signal: the eb-left
    // pocket goes on the protected arrow, or permissively in a gap in oncoming wb.
    let go = true;
    if (!car.turning) {
      switch (car.move) {
        case "ebThru": go = sc.ebGo; break;
        case "wbThru": go = sc.wbGo; break;
        case "ssLeft": go = sc.ssLeftGo; break;
        case "ssRight": go = sc.ssRightGo; break;
        case "ebLeft": go = sc.ebLeftProtected || (sc.ebLeftPermissive && !wbApproaching(sc)); break;
      }
      // Staggered launch: on the green's rising edge each QUEUED car gets a
      // pull-away delay proportional to its depth behind the stop line, so
      // rows peel off one after another instead of the platoon in unison.
      // Cars still cruising far behind (>25u) launch free — they were never
      // stopped, so a delay would read as a phantom rolling stop.
      if (go && !car.wasGo) {
        const behind = car.stopCoord * car.dir - car.progress;
        car.goAt = behind > 0 && behind < 25
          ? nowC + Math.min(2.6, Math.max(0, (behind - LEN / 2) / (LEN + GAP)) * 0.65)
          : 0;
      }
      car.wasGo = go;
      if (go && nowC < (car.goAt ?? 0)) go = false; // still reacting to the green
    }
    let limit = Infinity;
    if (!go) { const sp = car.stopCoord * car.dir; if (car.progress < sp - 0.05) limit = Math.min(limit, sp - LEN / 2); }
    for (const o of sc.cars) {
      if (o === car || o.lane !== car.lane) continue;
      const ahead = o.progress - car.progress;
      if (ahead > 0) limit = Math.min(limit, car.progress + ahead - (LEN + GAP));
    }
    // Yield to the pedestrian (player) only when they're IN A CROSSWALK ahead of us
    // in our lane (so a turning car doesn't mow you down while you cross legally).
    // Jaywalking elsewhere gets no yield — step in front of moving traffic and you
    // get run over (see checkCarCollision).
    if (sc.feetY < 1.5 && playerInCrosswalk(sc)) {
      const inLane = car.axis === "x" ? Math.abs(sc.pos.z - car.fixed) < 2.0 : Math.abs(sc.pos.x - car.fixed) < 2.0;
      if (inLane) {
        const pedProg = (car.axis === "x" ? sc.pos.x : sc.pos.z) * car.dir;
        const ahead = pedProg - car.progress;
        if (ahead > 0 && ahead < 16) limit = Math.min(limit, car.progress + ahead - (LEN / 2 + 1.6));
      }
    }
    car.progress = Math.max(car.progress, Math.min(car.progress + (car.speed ?? SPEED) * dt, limit));
    // A turn car that reaches its corner switches to the turned leg; a turned car
    // (or a through car) that runs off the end resets / loops.
    const turnAt = car.turning ? null : CAR_TURN_AT[car.move];
    // HARD T-junction containment: a turn-movement car may NEVER pass its
    // corner in a straight line, whatever the flag state — the cross street
    // ends at the boulevard (three-way intersection; straight-on is the
    // casino). The trigger below fires 7u earlier, so this clamp is a
    // failsafe, not the normal path.
    if (turnAt !== null && turnAt !== undefined) car.progress = Math.min(car.progress, turnAt);
    // Trigger 7u BEFORE the corner: the bezier needs a real approach leg
    // (entry at the corner itself degenerates to a straight line — no arc),
    // and `continue` so this frame keeps the entry position (the tail would
    // otherwise teleport the mesh to the arc exit for one frame). Gates:
    // no turning against a red from behind the stop line, and one car per
    // corner at a time (the next queues at the arc entry) so turners never
    // clip through each other mid-intersection.
    if (turnAt !== null && turnAt !== undefined && car.progress >= turnAt - 7) {
      const pastLine = car.progress > car.stopCoord * car.dir;
      const cornerBusy = sc.cars.some((o) => o !== car && o.move === car.move && o.arc && o.arc.t < 0.6);
      if ((go || pastLine) && !cornerBusy) {
        performTurn(car);
      } else {
        car.progress = Math.min(car.progress, turnAt - 7.01); // hold at the arc entry
      }
      continue;
    } else if (car.progress > car.endProg) {
      if (car.turning) resetTurner(car);
      else car.progress -= (car.endProg - car.startProg); // through lane loops
    }
    const p = car.progress * car.dir;
    const nx = car.axis === "x" ? p : car.fixed, nz = car.axis === "x" ? car.fixed : p;
    // Moving = advanced this frame (a teleport on turn/reset is far from the player,
    // so it can't cause a false hit; a car stopped at a red light won't run you over).
    const moved = Math.hypot(nx - car.mesh.position.x, nz - car.mesh.position.z);
    car.moving = moved > 0.02 && moved < 6;
    car.mesh.position.set(nx, 0, nz);
  }
  checkCarCollision(sc);
}

export function checkCarCollision(sc: CasinoScene) {
  if (sc.carHitCooldown > 0) { sc.carHitCooldown = Math.max(0, sc.carHitCooldown - 0.05); return; }
  if (sc.playingStation || sc.feetY > 1.5) return; // not while at a game / on an upper level
  const px = sc.pos.x, pz = sc.pos.z, R = 0.5;
  for (const car of sc.cars) {
    if (!car.moving) continue;
    const halfLong = 2.4, halfWide = 1.2;
    const dx = car.axis === "x" ? halfLong : halfWide;
    const dz = car.axis === "x" ? halfWide : halfLong;
    if (Math.abs(px - car.mesh.position.x) < dx + R && Math.abs(pz - car.mesh.position.z) < dz + R) {
      sc.carHitCooldown = 3;        // grace so the respawn can't immediately re-trigger
      sc.opts.onCarHit?.();         // React applies the 5,000 fine + death notice
      sc.respawn();
      return;
    }
  }
}

/** Is a westbound THROUGH car at/approaching the intersection? (the permissive
 *  eb-left must yield to oncoming westbound before turning across it). */
export function wbApproaching(sc: CasinoScene): boolean {
  for (const c of sc.cars) {
    if (c.move !== "wbThru" || c.turning) continue;
    const x = c.mesh.position.x;
    if (x > -14 && x < 30) return true; // in/just-east of the intersection box
  }
  return false;
}

/** A turn car reaches its corner → switch it onto the turned (2nd) leg in place
 *  (position continuous, only the heading snaps). It stays a turner so it resets at
 *  the far end. ss-right → westbound, ss-left → eastbound, eb-left → south outbound. */
export function performTurn(car: NpcCar) {
  // Arc entry from the LANE math, never mesh.position: a car whose turn
  // triggers on its very first frame still has its mesh at the scene origin
  // (0,0,0) — the middle of the casino hall — and the arc would drive it
  // from inside the building out to the street (the "two cars out of the
  // casino on first load" bug; ss spawns sat past the early trigger).
  const preP = car.progress * car.dir;
  const p0x = car.axis === "x" ? preP : car.fixed;
  const p0z = car.axis === "x" ? car.fixed : preP;
  const oldAxis = car.axis;
  car.turning = true;
  const homeX = car.homeFixed ?? 0;
  if (car.move === "ssRight") {            // → westbound (curb lane), heading west
    car.lane = "wb-thru2"; car.axis = "x"; car.fixed = -84.75; car.dir = -1;
    car.stopCoord = 13.3; car.startProg = -160; car.endProg = 150;
    car.mesh.rotation.y = -Math.PI / 2; car.progress = homeX * -1; // x = homeX (-6) → progress 6
  } else if (car.move === "ssLeft") {      // → eastbound (curb lane), heading east
    car.lane = "eb-thru"; car.axis = "x"; car.fixed = -71.25; car.dir = 1;
    car.stopCoord = -13.3; car.startProg = -150; car.endProg = 160;
    car.mesh.rotation.y = Math.PI / 2; car.progress = homeX * 1;   // x = homeX (0) → progress 0
  } else {                                 // ebLeft → south on the outbound lane
    car.lane = "out"; car.axis = "z"; car.fixed = 6; car.dir = -1;
    car.stopCoord = 999; car.startProg = -200; car.endProg = 150;
    car.mesh.rotation.y = Math.PI; car.progress = homeX * -1;       // z = homeX (-75.75) → progress 75.75
  }
  // Curve through the corner: pull the exit a few units down the new leg and
  // bezier from the entry via the lane intersection (stepCars drives it).
  car.progress += 8;
  const p = car.progress * car.dir;
  const p2x = car.axis === "x" ? p : car.fixed, p2z = car.axis === "x" ? car.fixed : p;
  const cx = oldAxis === "z" ? p0x : p2x;
  const cz = oldAxis === "z" ? p2z : p0z;
  const dur = (Math.hypot(cx - p0x, cz - p0z) + Math.hypot(p2x - cx, p2z - cz)) / (car.speed ?? 9);
  car.arc = { t: 0, dur: Math.max(0.5, dur), p0x, p0z, cx, cz, p2x, p2z };
}

/** A turned car reaches the far end → send it back to its approach lane so the
 *  movement keeps flowing (no random re-roll — each lane has a fixed turn). */
export function resetTurner(car: NpcCar) {
  car.turning = false;
  car.arc = null; // state hygiene — a stale arc would replay at the reset spot
  if (car.move === "ssRight" || car.move === "ssLeft") {
    car.axis = "z"; car.dir = 1; car.fixed = car.homeFixed ?? -6;
    car.lane = car.move === "ssRight" ? "ss-right" : "ss-left";
    car.stopCoord = -91.3; car.startProg = -135; car.endProg = -69;
    car.mesh.rotation.y = 0; car.progress = -135;
  } else { // ebLeft → re-enter the pocket from the west
    car.axis = "x"; car.dir = 1; car.fixed = car.homeFixed ?? -75.75;
    car.lane = "eb-left"; car.stopCoord = -13.3; car.startProg = -150; car.endProg = 160;
    car.mesh.rotation.y = Math.PI / 2; car.progress = -50;
  }
}

/** Subtle neon buzz: the sign sprites flicker between near-full and full bright,
 *  with the occasional faster flutter. Cheap (a handful of signs). */
export function stepNeon(sc: CasinoScene, t: number) {
  for (const n of sc.neonSigns) {
    const buzz = 0.9 + 0.1 * Math.sin(t * 3 + n.phase);
    const flutter = Math.sin(t * 23 + n.phase) > 0.93 ? 0.7 : 1; // brief dropouts
    n.sp.material.opacity = buzz * flutter;
  }
}
