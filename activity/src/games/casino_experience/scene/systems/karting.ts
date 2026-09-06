// Apex go-karts: mounting, the ride loop, ghost karts and race state.
//
// Free functions over CasinoScene rather than methods — see the note on the
// class. `sc` is the scene; `s` is avoided because the bodies already use it.

// ── Apex go-karts ──────────────────────────────────────────────────────────



import * as stripclub from "./stripclub";
import * as THREE from "three";
import { CasinoScene } from "../CasinoScene";
import { animateAvatar } from "../../avatars";
import { kartWorld } from "../../decor";
import { startKartAudio, stopKartAudio, updateKartAudio, updateKartRivals } from "../../kartAudio";
import { KART_PITS, KartSim, makeGhostKart } from "../../karting";
import { KartFx } from "../../kartFx";
import { SeatedParts } from "../CasinoScene";
import { lerpAngle } from "../sceneUtils";

/** Hop into the pit kart the player is standing next to (E prompt). The kart
 *  teleports to a grid slot just behind the start line, arcade-style. */
export function mountKart(sc: CasinoScene): boolean {
  if (sc.kartSim || !kartWorld) return false;
  // At the pits you take the kart you're standing by; at reception you're
  // issued one. Either way the kart teleports to a grid slot, so renting from
  // the desk doesn't mean walking the length of the circuit first.
  const idx = sc.nearKartIdx >= 0 ? sc.nearKartIdx : sc.nearKartDesk ? 0 : -1;
  if (idx < 0) return false;
  sc.kartIdx = idx;
  sc.kartMesh = kartWorld.pitKarts[sc.kartIdx];
  sc.kartMesh.rotation.order = "YXZ";
  const n = kartWorld.track.samples.length;
  const start = (n - 10 - sc.kartIdx * 10) % n;
  sc.kartSim = new KartSim(kartWorld.track, start);
  sc.kartSim.onLap = (ms) => onKartLapDone(sc, ms);
  sc.kartSim.onSector = (i, ms) => reportSector(sc, i, ms);
  startKartAudio();
  sc.sitting = null;
  sc.nearKartIdx = -1;
  sc.nearKartDesk = false;
  sc.opts.onNearKart?.(false, false);
  return true;
}

/** Step out: player + kart both return to the pit bay (dismounting on the
 *  elevated deck would otherwise strand a walker at ribbon height). */
export function dismountKart(sc: CasinoScene) {
  if (!sc.kartSim || !sc.kartMesh) return;
  const pit = KART_PITS[sc.kartIdx];
  sc.kartMesh.position.set(pit.x, 0.14, pit.z);
  sc.kartMesh.rotation.set(0, pit.ry, 0);
  sc.pos.set(pit.x, 0, pit.z + 1.8);
  sc.posY = 0; sc.feetY = 0; sc.currentFloor = 0;
  sc.vel.x = 0; sc.vel.z = 0;
  sc.kartSim = null; sc.kartMesh = null; sc.kartIdx = -1;
  sc.kartFx?.reset(); // clear smoke/skids so the next ride starts on clean tarmac
  // Hand the camera back at its walking FOV — nothing else in the scene touches
  // fov, so a speed-widened camera would otherwise follow you out of the kart.
  sc.camera.fov = 62;
  sc.camera.updateProjectionMatrix();
  stopKartAudio();
  if (sc.ghostMesh) { sc.ghostMesh.visible = false; sc.ghostPtr = 0; }
  if (sc.racing || sc.racePhase !== "none") sc.opts.sendFloor?.({ type: "race_leave" });
  sc.racePhase = "none"; sc.raceLocked = false; sc.racing = false;
  stripclub.resetLocalPose(sc);
  sc.opts.onKart?.(null);
}

export function isKarting(sc: CasinoScene): boolean { return sc.kartSim !== null; }

/** Apply the race block from each snapshot. Grids our kart when our entry's
 *  countdown begins, releases the input hold at GO, and clears state after. */
export function applyRace(sc: CasinoScene, race: { state: string; entrants: { pid: string; slot: number }[] } | null | undefined) {
  const mine = race?.entrants.find((e) => e.pid === sc.myPid);
  if (!race || !mine || !sc.kartSim || !kartWorld) {
    sc.racePhase = "none"; sc.raceLocked = false; sc.racing = false;
    return;
  }
  if (race.state === "counting" && sc.racePhase !== "counting") {
    // Teleport to our grid slot behind the start line and hold there.
    const n = kartWorld.track.samples.length;
    sc.kartSim = new KartSim(kartWorld.track, (n - 10 - mine.slot * 10) % n);
    sc.kartSim.onLap = (ms) => onKartLapDone(sc, ms);
    sc.kartSim.onSector = (i, ms) => reportSector(sc, i, ms);
    sc.racePhase = "counting"; sc.raceLocked = true; sc.racing = false;
  } else if (race.state === "running" && sc.racePhase === "counting") {
    sc.racePhase = "running"; sc.raceLocked = false; sc.racing = true;
    sc.kartSim.lapStartAt = performance.now(); // lap 1 clock starts at GO
  } else if (race.state === "results") {
    sc.racePhase = "none"; sc.raceLocked = false; sc.racing = false;
  }
}

/** Report a finished sector split to the race room, so the grid can work out
 *  who is quickest through each part of the lap. Only meaningful mid-race. */
export function reportSector(sc: CasinoScene, i: number, ms: number) {
  if (sc.racing) sc.opts.sendFloor?.({ type: "race_sector", i, ms: Math.round(ms) });
}

export function onKartLapDone(sc: CasinoScene, ms: number) {
  if (sc.racing) sc.opts.sendFloor?.({ type: "race_lap", ms: Math.round(ms) });
  const best = sc.kartBestMs === null || ms < sc.kartBestMs;
  if (best) {
    sc.kartBestMs = ms;
    try { localStorage.setItem("ce-kart-best", String(ms)); } catch { /* nicety */ }
    // The new best lap becomes the ghost you race next lap.
    const rec = sc.kartSim?.lastLapRec;
    if (rec) {
      sc.ghostFrames = rec;
      sc.ghostPtr = 0;
      try { localStorage.setItem("ce-kart-ghost", JSON.stringify(rec)); } catch { /* quota — ghost stays session-local */ }
    }
  }
  sc.opts.onKartLap?.(ms, best);
}

/** Replay the best lap as a hologram kart pacing you. Runs from stepKartRide;
 *  hidden during MP races (the grid is crowded enough) and past ghost finish. */
export function stepGhost(sc: CasinoScene) {
  const sim = sc.kartSim;
  if (!sc.ghostLoaded) {
    sc.ghostLoaded = true;
    try {
      const raw = localStorage.getItem("ce-kart-ghost");
      if (raw) sc.ghostFrames = JSON.parse(raw);
    } catch { /* corrupt/absent — no ghost */ }
  }
  const f = sc.ghostFrames;
  const show = !!sim && sim.lapStartAt !== null && sc.racePhase === "none" && !sc.racing && !!f && f.length > 1;
  if (!show) {
    if (sc.ghostMesh) sc.ghostMesh.visible = false;
    sc.ghostPtr = 0;
    return;
  }
  if (!sc.ghostMesh) {
    sc.ghostMesh = makeGhostKart();
    sc.ghostMesh.userData.noMerge = true;
    sc.ghostMesh.rotation.order = "YXZ";
    sc.scene.add(sc.ghostMesh);
  }
  const t = performance.now() - (sim!.lapStartAt as number);
  const frames = f!;
  if (t > frames[frames.length - 1][0]) { sc.ghostMesh.visible = false; return; } // ghost already finished
  while (sc.ghostPtr < frames.length - 2 && frames[sc.ghostPtr + 1][0] <= t) sc.ghostPtr++;
  while (sc.ghostPtr > 0 && frames[sc.ghostPtr][0] > t) sc.ghostPtr--; // lap clock restarted
  const a = frames[sc.ghostPtr], b = frames[Math.min(sc.ghostPtr + 1, frames.length - 1)];
  const u = Math.min(1, Math.max(0, (t - a[0]) / Math.max(1, b[0] - a[0])));
  sc.ghostMesh.visible = true;
  sc.ghostMesh.position.set(
    a[1] + (b[1] - a[1]) * u,
    a[3] + (b[3] - a[3]) * u + 0.14,
    a[2] + (b[2] - a[2]) * u);
  sc.ghostMesh.rotation.set(0, lerpAngle(a[4], b[4], u), 0);
}

export function stepKartRide(sc: CasinoScene, dt: number) {
  const sim = sc.kartSim!;
  const mesh = sc.kartMesh!;
  // Grid hold: during a race countdown the kart is parked on its slot.
  const locked = sc.raceLocked;
  const inp = sc.kartInputScratch; // GC: no per-frame input literal
  inp.up = !locked && (sc.keys.has("w") || sc.keys.has("arrowup"));
  inp.down = !locked && (sc.keys.has("s") || sc.keys.has("arrowdown"));
  inp.left = !locked && (sc.keys.has("a") || sc.keys.has("arrowleft"));
  inp.right = !locked && (sc.keys.has("d") || sc.keys.has("arrowright"));
  inp.drift = !locked && (sc.keys.has(" ") || sc.keys.has("shift"));
  sim.step(dt, inp, performance.now());
  // rx/ry/rz/ryaw, not x/y/z/yaw — the interpolated render pose. The raw sim
  // state only changes on the frames that consume a fixed substep, which at
  // high framerates is a minority of them.
  mesh.position.set(sim.rx, sim.ry + 0.14, sim.rz);
  mesh.rotation.set(sim.visPitch, sim.ryaw, sim.visRoll);
  // Pin the player to the kart — pose broadcast, camera anchor and floor
  // logic all follow sc.pos/feetY exactly like stepSeated's pin.
  sc.pos.set(sim.rx, 0, sim.rz);
  sc.posY = sim.ry; sc.feetY = sim.ry;
  sc.currentFloor = 0;
  sc.bodyYaw = sim.ryaw; sc.prevBodyYaw = sim.ryaw;
  sc.moving = Math.abs(sim.speed) > 0.5;
  sc.vel.x = 0; sc.vel.z = 0;
  sc.leanPitch = 0; sc.leanRoll = 0;
  // Seat the avatar in the kart (L-sit + arms reaching the wheel).
  sc.avatar.position.set(sim.rx, sim.ry + 0.32, sim.rz);
  sc.avatar.rotation.set(sim.visPitch, sim.ryaw, sim.visRoll);
  sc.phase += dt * 1.2;
  animateAvatar(sc.avatar, sc.phase, false);
  const parts = sc.avatar.userData.parts as (SeatedParts & { leftArm?: THREE.Object3D; rightArm?: THREE.Object3D }) | undefined;
  if (parts) {
    parts.leftLeg.rotation.x = -1.45; parts.rightLeg.rotation.x = -1.45;
    parts.leftKnee.rotation.x = 1.5; parts.rightKnee.rotation.x = 1.5;
    if (parts.leftArm) parts.leftArm.rotation.x = -0.85;
    if (parts.rightArm) parts.rightArm.rotation.x = -0.85;
  }
  stepGhost(sc);
  // Contact FX ride the interpolated render pose, like everything else visual.
  if (!sc.kartFx) { sc.kartFx = new KartFx(); sc.scene.add(sc.kartFx.group); }
  sc.kartFx.update(dt, {
    x: sim.rx, y: sim.ry, z: sim.rz, yaw: sim.ryaw,
    bank: kartWorld?.track.samples[sim.trackIdx].bank ?? 0,
    speedFrac: Math.abs(sim.speed) / 24,
    latSlip: sim.latSlip,
    drifting: sim.drifting,
    railHit: sim.railHit,
    railSide: sim.railSide,
  });
  updateKartAudio({
    speedFrac: Math.abs(sim.speed) / 24,
    throttle: sim.throttle,
    latSlip: sim.latSlip,
    drifting: sim.drifting,
    railHit: sim.railHit,
    onLimiter: sim.onLimiter,
  });
  // Rival engines, in listener space so they pan correctly as you turn.
  const cy = Math.cos(sim.ryaw), sy = Math.sin(sim.ryaw);
  const rel: { right: number; fwd: number; speedFrac: number }[] = [];
  for (const rec of sc.remotes.values()) {
    if (!rec.kartMesh) continue; // kartMesh is what tracks their kart:true pose
    const dx = rec.group.position.x - sim.rx, dz = rec.group.position.z - sim.rz;
    // Avatars face +z at yaw 0, so forward is (sin y, cos y) and right is
    // (cos y, -sin y) — the same basis the kart mesh is oriented with.
    rel.push({ right: dx * cy - dz * sy, fwd: dx * sy + dz * cy, speedFrac: 0.7 });
  }
  updateKartRivals(rel);

  // Slipstream from rival karts (world space — the sim does the cone maths).
  const rivalPos: { x: number; z: number }[] = [];
  for (const rec of sc.remotes.values()) {
    if (rec.kartMesh) rivalPos.push({ x: rec.group.position.x, z: rec.group.position.z });
  }
  sim.updateDraft(rivalPos);

  // Speed FOV: widens with pace and a little more in a tow, so the run down the
  // back straight actually reads as speed instead of just a bigger number.
  const fovT = 62 + 9 * Math.pow(Math.abs(sim.speed) / 24, 1.5) + 3 * sim.draft;
  sc.camera.fov += (fovT - sc.camera.fov) * Math.min(1, dt * 3);
  sc.camera.updateProjectionMatrix();

  // HUD feed at ~5 Hz (speed + live/last/best lap + sectors + delta).
  const now = sc.clock.getElapsedTime();
  if (now > sc.kartHudAt) {
    sc.kartHudAt = now + 0.2;
    sc.opts.onKart?.({
      speed: Math.abs(sim.speed),
      drifting: sim.drifting,
      lapMs: sim.lapStartAt !== null ? performance.now() - sim.lapStartAt : null,
      lastMs: sim.lastLapMs,
      bestMs: sc.kartBestMs,
      deltaMs: sim.deltaMs,
      draft: sim.draft,
      sectorIdx: sim.lastSectorIdx,
      sectorBest: sim.lastSectorWasBest,
      sectors: sim.bestSectorMs.slice(0, 4),
    });
  }
}
