// Vertical circulation: elevator cabs, call/select logic, the arrival chime,
// and the sliding + swinging door animations.
//
// Free functions over CasinoScene rather than methods — see the note on the
// class. `sc` is the scene; `s` is avoided because the bodies already use it.

// ── Elevator system: a real call/dispatch state machine per cab ───────────



import * as THREE from "three";
import { CasinoScene } from "../CasinoScene";
import { DoorHandle } from "../../building";
import { FLOOR_RISE, floorBaseY } from "../../layout";
import { ELEV_DOOR_T, ELEV_DWELL, ELEV_SPEED } from "../CasinoScene";
import { liftFloorTex } from "../overlays";
import { lerpAngle } from "../sceneUtils";

/** Advance each cab (move → open → dwell → close → idle), then reflect the
 *  result on the meshes: cab height, sliding car + landing doors, indicators. */
export function updateElevatorSystem(sc: CasinoScene, dt: number) {
  const now = sc.clock.getElapsedTime();
  for (let i = 0; i < sc.elevators.length; i++) {
    const el = sc.elevators[i];
    const ridden = sc.ridingElevator === i;
    switch (el.phase) {
      case "moving": {
        const target = floorBaseY(el.destFloor);
        const step = ELEV_SPEED * dt;
        if (Math.abs(el.y - target) <= step) { el.y = target; el.atFloor = el.destFloor; el.phase = "opening"; }
        else el.y += Math.sign(target - el.y) * step;
        break;
      }
      case "opening":
        el.door = Math.min(1, el.door + dt / ELEV_DOOR_T);
        if (el.door >= 1) { el.phase = "dwell"; el.dwellUntil = now + ELEV_DWELL; }
        break;
      case "dwell":
        if (el.destFloor !== el.atFloor) el.phase = "closing";   // a new request → go
        else if (ridden) el.dwellUntil = now + ELEV_DWELL;        // hold for the rider
        else if (now >= el.dwellUntil) el.phase = "closing";
        break;
      case "closing":
        el.door = Math.max(0, el.door - dt / ELEV_DOOR_T);
        if (el.door <= 0) el.phase = el.destFloor !== el.atFloor ? "moving" : "idle";
        break;
      case "idle":
        break;
    }
    // Reflect on the meshes.
    el.b.platform.position.setY(el.y);
    const slide = el.door * el.b.leafW;
    el.b.carDoorL.position.x = -el.b.leafW / 2 - slide;
    el.b.carDoorR.position.x = el.b.leafW / 2 + slide;
    const doorsActive = el.phase === "opening" || el.phase === "dwell" || el.phase === "closing";
    for (const ln of el.b.landings) {
      const s = ln.floor === el.atFloor && doorsActive ? slide : 0;
      ln.doorL.position.x = el.cx - el.b.leafW / 2 - s;
      ln.doorR.position.x = el.cx + el.b.leafW / 2 + s;
      const m = ln.indicator.material as THREE.MeshStandardMaterial;
      if (el.phase === "moving") {
        const on = ln.floor === el.destFloor;
        m.emissive.setHex(0xffaa33); m.emissiveIntensity = on ? 0.7 : 0.0;
      } else {
        const on = ln.floor === el.atFloor;
        m.emissive.setHex(0x33ff66); m.emissiveIntensity = on ? 0.8 : 0.0;
      }
    }
    // Live position screens + travel chimes. Audible only near the shaft
    // (or riding), so the dings never carry across the casino.
    const audible = sc.ridingElevator === i
      || (Math.hypot(sc.pos.x - el.cx, sc.pos.z - el.b.spec.minZ) < 15
          && Math.abs(sc.feetY - el.b.platform.position.y) < 7);
    const live = Math.max(0, Math.min(3, Math.round(el.b.platform.position.y / FLOOR_RISE)));
    if (live !== sc.liftLive[i]) {
      sc.liftLive[i] = live;
      const tex = liftFloorTex(live);
      for (const s of sc.liftScreens) if (s.el === i) s.mat.map = tex;
      if (el.phase === "moving" && audible) playLiftDing(sc, false); // blip per floor passed
    }
    if (sc.liftPrevPhase[i] === "moving" && el.phase !== "moving") {
      if (audible) playLiftDing(sc, true); // arrival two-tone
    }
    sc.liftPrevPhase[i] = el.phase;
  }
}

/** Call the cab the UI is pointed at (nearest landing) to the current floor. */
export function elevatorCall(sc: CasinoScene) {
  const el = sc.elevators[sc.uiElevator];
  if (!el || !el.floors.includes(sc.currentFloor)) return;
  el.destFloor = sc.currentFloor;
  if (el.phase === "idle") el.phase = el.atFloor === sc.currentFloor ? "opening" : "moving";
  else if (el.phase === "dwell" && el.atFloor !== sc.currentFloor) el.phase = "closing";
}

/** Select a destination floor from inside the cab. */
export function elevatorSelect(sc: CasinoScene, floor: number) {
  const i = sc.ridingElevator;
  if (i < 0) return;
  const el = sc.elevators[i];
  if (!el.floors.includes(floor) || floor === el.atFloor) return;
  el.destFloor = floor;
  if (el.phase === "dwell") el.phase = "closing";
  else if (el.phase === "idle") el.phase = "moving";
}

/** Drive the React elevator panel: floor-select when riding, call when at a landing. */
export function updateElevatorUI(sc: CasinoScene) {
  let info: { mode: "call" | "ride"; floors: number[]; current: number; dest: number; moving: boolean } | null = null;
  // The UI controls the cab you're riding, else the nearest landing in range.
  let idx = sc.ridingElevator;
  if (idx < 0) {
    let best = 4.5;
    for (let i = 0; i < sc.elevators.length; i++) {
      const el = sc.elevators[i];
      if (!el.floors.includes(sc.currentFloor)) continue;
      const d = Math.hypot(sc.pos.x - el.cx, sc.pos.z - el.b.spec.minZ);
      if (d < best) { best = d; idx = i; }
    }
  }
  sc.uiElevator = idx;
  if (idx >= 0) {
    const el = sc.elevators[idx];
    const common = { floors: el.floors, current: el.atFloor, dest: el.destFloor, moving: el.phase === "moving" };
    info = sc.ridingElevator === idx ? { mode: "ride", ...common } : { mode: "call", ...common };
  }
  const key = info ? `${info.mode}:${info.current}:${info.dest}:${info.moving}` : "";
  if (key !== sc.elevatorUiKey) { sc.elevatorUiKey = key; sc.opts.onElevator?.(info); }
}

/** Soft elevator chime: one blip passing a floor, two-tone on arrival. */
export function playLiftDing(sc: CasinoScene, arrive: boolean) {
  try {
    sc.dingCtx = sc.dingCtx
      || new (window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext)();
    const ac = sc.dingCtx;
    const tone = (freq: number, at: number, dur: number) => {
      const o = ac.createOscillator(), g = ac.createGain();
      o.type = "sine"; o.frequency.value = freq;
      g.gain.setValueAtTime(0.0001, ac.currentTime + at);
      g.gain.exponentialRampToValueAtTime(0.09, ac.currentTime + at + 0.012);
      g.gain.exponentialRampToValueAtTime(0.0001, ac.currentTime + at + dur);
      o.connect(g).connect(ac.destination);
      o.start(ac.currentTime + at); o.stop(ac.currentTime + at + dur + 0.05);
    };
    if (arrive) { tone(880, 0, 0.35); tone(1320, 0.16, 0.45); }
    else tone(1180, 0, 0.28);
  } catch { /* audio blocked until user gesture — fine */ }
}

export function stepDoors(sc: CasinoScene, dt: number) {
  const swing = 1 - Math.pow(0.0009, dt); // ~0.1 / frame
  for (const d of sc.doors) {
    if (d.h.auto) d.target = someoneNearDoor(sc, d.h) ? d.h.open : d.h.closed;
    d.h.pivot.rotation.y = lerpAngle(d.h.pivot.rotation.y, d.target, swing);
  }
}

/** Slide the strip storefront's glass doors apart on approach, together on
 *  departure (no collider — the doorway stays walkable). */
export function stepStripDoors(sc: CasinoScene, dt: number) {
  if (!sc.stripDoors.length) return;
  const ease = 1 - Math.pow(0.0009, dt); // ~0.1 / frame, matches the swing doors
  const R = 4.2;
  for (const d of sc.stripDoors) {
    const target = someoneNearStrip(sc, d.cx, d.cz, d.floor, R) ? 1 : 0;
    d.open += (target - d.open) * ease;
    d.left.position.x = d.lx - d.open * d.shift;
    d.right.position.x = d.rx + d.open * d.shift;
  }
}

/** Local player / NPC / remote near a strip door (all on floor 0)? */
export function someoneNearStrip(sc: CasinoScene, cx: number, cz: number, floor: number, R: number): boolean {
  const test = (x: number, z: number, f: number) => f === floor && Math.hypot(x - cx, z - cz) < R;
  if (test(sc.pos.x, sc.pos.z, sc.currentFloor)) return true;
  for (const rec of sc.remotes.values()) {
    if (test(rec.group.position.x, rec.group.position.z, rec.floor)) return true;
  }
  return false;
}

/** Is the local player / an NPC / a remote close enough to trip an auto door? */
export function someoneNearDoor(sc: CasinoScene, h: DoorHandle): boolean {
  const R = 3.4;
  const test = (x: number, z: number, floor: number) =>
    floor === h.floor && Math.hypot(x - h.cx, z - h.cz) < R;
  if (test(sc.pos.x, sc.pos.z, sc.currentFloor)) return true;
  for (const n of sc.npcs) if (test(n.pos.x, n.pos.z, n.room.floor)) return true;
  for (const rec of sc.remotes.values()) {
    if (test(rec.group.position.x, rec.group.position.z, rec.floor)) return true;
  }
  return false;
}

/** Grab the nearest manual (non-auto) door and toggle it open/closed. */
export function toggleNearestDoor(sc: CasinoScene) {
  let best: { d: { h: DoorHandle; target: number }; dist: number } | null = null;
  for (const d of sc.doors) {
    if (d.h.auto || d.h.floor !== sc.currentFloor) continue;
    const dist = Math.hypot(sc.pos.x - d.h.cx, sc.pos.z - d.h.cz);
    if (dist < 2.9 && (!best || dist < best.dist)) best = { d, dist };
  }
  if (!best) return;
  const { h } = best.d;
  const openNow = Math.abs(best.d.target - h.open) < Math.abs(best.d.target - h.closed);
  best.d.target = openNow ? h.closed : h.open;
}
