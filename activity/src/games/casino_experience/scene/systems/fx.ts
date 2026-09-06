// Ambient effects: fireworks, fire pits, fountains, and the nightclub floor +
// dancers + bartender.
//
// Free functions over CasinoScene rather than methods — see the note on the
// class. `sc` is the scene; `s` is avoided because the bodies already use it.




import * as stripclub from "./stripclub";
import * as THREE from "three";
import { CasinoScene } from "../CasinoScene";
import { animateAvatar, buildAvatar } from "../../avatars";
import { ROOMS } from "../../layout";
import { clearDanceJoints, poseFreestyle } from "../../strippers";
import { NPC_TOP_FLOOR, STRIPPER_IDLE_STYLES } from "../CasinoScene";
import { lerpAngle } from "../sceneUtils";

/** Flicker fire-pit flames + their warm light. Cheap (a handful of pits) and
 *  only the rooftop fires are lit at once, so it costs nothing off-floor. */
/** A few reusable particle bursts that fire occasionally over the distant
 *  skyline (only animated while the player is up on the open rooftop). */
export function setupFireworks(sc: CasinoScene) {
  const N = 60;
  for (let k = 0; k < 3; k++) {
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(N * 3), 3));
    const mat = new THREE.PointsMaterial({ size: 1.5, sizeAttenuation: true, transparent: true, opacity: 0, fog: false, blending: THREE.AdditiveBlending, depthWrite: false });
    const pts = new THREE.Points(geo, mat);
    pts.visible = false; pts.frustumCulled = false; pts.userData.noMerge = true;
    sc.scene.add(pts);
    sc.fireworks.push({ pts, vel: new Float32Array(N * 3), origin: new THREE.Vector3(), t: -1, nextAt: 3 + k * 4, mat });
  }
}

export function stepFireworks(sc: CasinoScene, dt: number) {
  if (!sc.fireworks.length) return;
  sc.fwT += dt;
  const onRoof = sc.currentFloor === NPC_TOP_FLOOR;
  const DUR = 1.9;
  for (const fw of sc.fireworks) {
    const pos = fw.pts.geometry.getAttribute("position") as THREE.BufferAttribute;
    const N = pos.count;
    if (fw.t < 0) {
      if (!onRoof) { fw.nextAt = sc.fwT + 4; continue; } // only burst while it can be seen
      if (sc.fwT < fw.nextAt) continue;
      const a = Math.random() * Math.PI * 2, dist = 110 + Math.random() * 60;
      fw.origin.set(Math.cos(a) * dist, 55 + Math.random() * 42, Math.sin(a) * dist);
      fw.mat.color.setHSL(Math.random(), 0.9, 0.6);
      for (let i = 0; i < N; i++) {
        const u = Math.random() * 2 - 1, th = Math.random() * Math.PI * 2, r = Math.sqrt(1 - u * u), sp = 13 + Math.random() * 9;
        fw.vel[i * 3] = r * Math.cos(th) * sp; fw.vel[i * 3 + 1] = u * sp; fw.vel[i * 3 + 2] = r * Math.sin(th) * sp;
        pos.setXYZ(i, fw.origin.x, fw.origin.y, fw.origin.z);
      }
      pos.needsUpdate = true; fw.pts.visible = true; fw.t = 0;
    } else {
      fw.t += dt; const tt = fw.t;
      for (let i = 0; i < N; i++)
        pos.setXYZ(i, fw.origin.x + fw.vel[i * 3] * tt, fw.origin.y + fw.vel[i * 3 + 1] * tt - 4.5 * tt * tt, fw.origin.z + fw.vel[i * 3 + 2] * tt);
      pos.needsUpdate = true;
      fw.mat.opacity = Math.max(0, 1 - fw.t / DUR);
      fw.mat.size = 1.5 + fw.t * 0.7;
      if (fw.t >= DUR) { fw.t = -1; fw.pts.visible = false; fw.nextAt = sc.fwT + 5 + Math.random() * 11; }
    }
  }
}

export function stepFires(sc: CasinoScene, dt: number) {
  if (!sc.fires.length) return;
  sc.fireT += dt;
  const t = sc.fireT;
  for (const f of sc.fires) {
    const flick = 0.85 + 0.15 * Math.sin(t * 11 + f.phase) + 0.1 * Math.sin(t * 19 + f.phase * 1.7);
    for (let i = 0; i < f.flames.length; i++) {
      const s = flick * (1 + 0.06 * Math.sin(t * 7 + i + f.phase));
      f.flames[i].scale.set(1 + (s - 1) * 0.5, s, 1 + (s - 1) * 0.5);
      f.flames[i].rotation.y = Math.sin(t * 3 + i + f.phase) * 0.3;
    }
    f.light.intensity = f.baseI * (0.78 + 0.34 * flick);
  }
}

export function stepFountains(sc: CasinoScene, dt: number) {
  if (!sc.fountains.length) return;
  sc.fountainT += dt;
  const t = sc.fountainT;
  for (const fn of sc.fountains) {
    // Jets pulse in height (scale along their own length) so the water spurts.
    for (let i = 0; i < fn.jets.length; i++) {
      const bob = 1 + 0.16 * Math.sin(t * 3.2 + i * 0.8 + fn.phase) + 0.06 * Math.sin(t * 6.1 + i);
      const j = fn.jets[i];
      j.scale.y = bob;
      j.scale.x = j.scale.z = 1 - (bob - 1) * 0.3; // thin out as it rises
    }
    // Pools shimmer (each pool slightly out of phase).
    const shimmer = 0.42 + 0.12 * Math.sin(t * 1.8 + fn.phase);
    for (let i = 0; i < fn.water.length; i++) fn.water[i].emissiveIntensity = shimmer + 0.05 * Math.sin(t * 2.3 + i);
    fn.light.intensity = fn.baseI * (0.85 + 0.22 * Math.sin(t * 1.5 + fn.phase));
  }
}

export function stepNightclub(sc: CasinoScene, dt: number) {
  // Beat phase (0→1 per beat, wall-clock synced) — ALWAYS computed (dancers,
  // strippers and the FYA blink read it), even when the visuals below skip.
  const secPerBeat = 60 / sc.nightclubBpm;
  sc.beatPhase = (Date.now() / 1000 % secPerBeat) / secPerBeat;

  // PERF: the annex disco visuals (84 tile materials + 16 cone tints) only
  // matter when the player is anywhere near the club annex (x>44); skip the
  // loops elsewhere — everything is wall-clock/beat-derived, so it re-syncs
  // the instant the player comes back into range.
  if (sc.pos.x < 30 || sc.pos.z < -44) return;

  // Animate disco tiles
  for (const tile of sc.discoTiles) {
    const tilePhase = (sc.beatPhase * Math.PI * 2 + tile.col * 0.4 + tile.row * 0.6);
    const intensity = 0.08 + Math.max(0, Math.sin(tilePhase)) * 1.4;
    tile.mat.emissiveIntensity = intensity;
  }

  // Rotate and recolor spotlight cones on the beat
  const beatPulse = Math.max(0, Math.sin(sc.beatPhase * Math.PI * 2));
  for (let i = 0; i < sc.spotlightCones.length; i++) {
    const cone = sc.spotlightCones[i];
    cone.rotation.y += dt * (i % 2 === 0 ? 0.4 : -0.4);
    const hue = (sc.beatPhase + i * 0.25) % 1.0;
    (cone.material as THREE.MeshStandardMaterial).emissive.setHSL(hue, 1.0, 0.5);
    (cone.material as THREE.MeshStandardMaterial).color.setHSL(hue, 1.0, 0.5);
    (cone.material as THREE.MeshStandardMaterial).emissiveIntensity = 0.8 + beatPulse * 0.6;
  }
}

export function spawnDancers(sc: CasinoScene) {
  // Animated dance-move NPCs on the CLUB ANNEX ground-level (club0) disco
  // floor — they moved out of the back room along with the animated tiles
  // (that room belongs to the wrestling ring). Clear of the static arms-up
  // dancers, the DJ stage collider (x>=60) and the bar (z>5).
  const room = ROOMS.find((r) => r.id === "club0");
  if (!room) return;
  const configs: Array<{ x: number; z: number; danceId: string; look: Partial<import("../../types").AvatarLook> }> = [
    { x: 53, z: -13, danceId: "two_step",  look: { skin: 3, hair: 2, shirt: 5, pants: 1, hat: 0 } },
    { x: 56.5, z: -11.5, danceId: "hands_up", look: { skin: 6, hair: 5, shirt: 1, pants: 3, hat: 0 } },
    { x: 59, z: -14, danceId: "shuffle",   look: { skin: 1, hair: 6, shirt: 7, pants: 4, hat: 2 } },
    { x: 54.5, z: -20.5, danceId: "vogue", look: { skin: 4, hair: 3, shirt: 4, pants: 2, hat: 0 } },
    { x: 57.5, z: -27, danceId: "robot",   look: { skin: 2, hair: 7, shirt: 0, pants: 0, hat: 3 } },
  ];
  for (let i = 0; i < configs.length; i++) {
    const c = configs[i];
    const group = buildAvatar(c.look);
    group.position.set(c.x, 0, c.z);
    group.rotation.y = Math.PI / 2; // face the DJ stage on the east wall
    // Marked so mergeStaticAvatars leaves them alone: these spawn INSIDE
    // buildWorld, before the cullDetail sweep, so they land in the same list as
    // the static decor avatars despite being animated every frame.
    group.userData.animatedAvatar = true;
    sc.scene.add(group);
    sc.dancerNpcs.push({ group, phase: i * 1.3, danceId: c.danceId });
  }
}

export function stepDancers(sc: CasinoScene, dt: number) {
  if (sc.currentFloor !== 0) return; // nightclub dancers live on floor 0 — frozen invisible poses resume seamlessly
  for (const d of sc.dancerNpcs) {
    d.phase += dt * 4;
    d.group.position.y = Math.abs(Math.sin(d.phase * 2)) * 0.05;
    animateAvatar(d.group, d.phase, false, d.danceId, sc.beatPhase);
  }
}

/** Set the player's current dance style (null to stop). Included in every pose broadcast. */
export function setDance(sc: CasinoScene, danceId: string | null) { sc.currentDance = danceId; }

/** Set the nightclub BPM so animations sync to the current track. */
export function setNightclubBpm(sc: CasinoScene, bpm: number) { sc.nightclubBpm = bpm; }

// Behind-bar roam box (counter back ≈41.35 → back-bar front ≈43.4; bar z[-145,-135]).
export function bartenderPickTarget(): { x: number; z: number } {
  return { x: 41.7 + Math.random() * 1.5, z: -143.5 + Math.random() * 7 };
}

/** Roam/idle/dance the nude bartender behind the strip-club bar. Allocation-light. */
export function stepBartender(sc: CasinoScene, dt: number) {
  const b = sc.bartender;
  if (!b) return;
  b.group.visible = sc.currentFloor === 0; // strip club is on the ground floor
  if (!b.group.visible) return;
  const now = sc.clock.getElapsedTime();
  if (now > b.until) {
    if (b.dancing) { b.dancing = false; b.target = bartenderPickTarget(); b.until = now + 4 + Math.random() * 5; }
    else if (Math.random() < 0.4) { // break into a dance facing the patrons
      b.dancing = true; b.style = STRIPPER_IDLE_STYLES[(Math.random() * STRIPPER_IDLE_STYLES.length) | 0];
      b.until = now + 5 + Math.random() * 5;
    } else { b.target = bartenderPickTarget(); b.until = now + 3 + Math.random() * 4; }
  }
  let moving = false;
  if (!b.dancing) {
    const dx = b.target.x - b.pos.x, dz = b.target.z - b.pos.z, d = Math.hypot(dx, dz);
    if (d > 0.25) {
      const sp = 1.3;
      b.pos.x += (dx / d) * sp * dt; b.pos.z += (dz / d) * sp * dt;
      b.ry = lerpAngle(b.ry, Math.atan2(dx, dz), 0.18);
      moving = true;
    } else b.ry = lerpAngle(b.ry, -Math.PI / 2, 0.12); // settle facing the patrons
  } else b.ry = lerpAngle(b.ry, -Math.PI / 2, 0.12); // dance facing the patrons
  b.moving = moving;
  b.phase += dt * (b.dancing ? 2.2 : moving ? 9 : 2.0);
  const bob = moving ? Math.abs(Math.sin(b.phase)) * 0.06 : 0;
  b.group.position.set(b.pos.x, bob, b.pos.z);
  b.group.rotation.y = b.ry;
  stripclub.stepJiggle(b.jiggle, b.phase, now, dt, b.dancing ? 0.85 : 0.1); // hard while dancing
  if (b.dancing) poseFreestyle(b.group, b.phase, sc.beatPhase, 1, b.style);
  else { clearDanceJoints(b.group); animateAvatar(b.group, b.phase, moving); }
}
