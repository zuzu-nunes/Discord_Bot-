// Restroom activities: stalls, sinks, dryers, the pee/wash/dry state machine
// and the paper-towel free-throw minigame.
//
// Free functions over CasinoScene rather than methods — see the note on the
// class. `sc` is the scene; `s` is avoided because the bodies already use it.




import * as stripclub from "./stripclub";
import * as THREE from "three";
import { CasinoScene } from "../CasinoScene";
import { SKINS, animateAvatar, maleAnatomy } from "../../avatars";
import { BathroomFixture, BathroomTrash, makeCrumpledTowel } from "../../decor";
import { floorBaseY } from "../../layout";
import { BathroomNear, PEE_GEO, PEE_MAT, PEE_STREAM_GEO, PEE_STREAM_MAT, PEE_UP, SeatedParts } from "../CasinoScene";
import { disposeGroup, lerpAngle } from "../sceneUtils";

/** Ease each stall door toward its target (open when vacant, shut when in use).
 *  Only the current floor's stalls actually move; the rest are off-screen. */
export function stepBathrooms(sc: CasinoScene, dt: number) {
  const k = 1 - Math.pow(0.0007, dt); // ~0.12/frame swing
  for (const st of sc.bathrooms.stalls) {
    if (st.floor !== sc.currentFloor) continue;
    const target = st.occupied ? st.shutAngle : st.openAngle;
    st.pivot.rotation.y = lerpAngle(st.pivot.rotation.y, target, k);
  }
}

/** Latch which bathroom fixture (if any) the player is standing at, by nearest
 *  within reach on the current floor. Drives the React use-stall/wash/dry/towel
 *  prompt. Suppressed mid-activity (you're already busy at one). */
export function updateNearBathroom(sc: CasinoScene) {
  let best: BathroomNear | null = null;
  if (!sc.activity && !sc.toss && !sc.playingStation) {
    let bd = CasinoScene.BATH_RANGE;
    const consider = (x: number, z: number, kind: BathroomNear) => {
      const d = Math.hypot(sc.pos.x - x, sc.pos.z - z);
      if (d < bd) { bd = d; best = kind; }
    };
    for (const st of sc.bathrooms.stalls) if (st.floor === sc.currentFloor && !st.occupied) consider(st.standX, st.standZ, "stall");
    for (const s of sc.bathrooms.sinks) if (s.floor === sc.currentFloor) consider(s.x, s.z, "sink");
    for (const d of sc.bathrooms.dryers) if (d.floor === sc.currentFloor) consider(d.x, d.z, "dryer");
    for (const t of sc.bathrooms.towels) if (t.floor === sc.currentFloor) consider(t.x, t.z, "towel");
  }
  if (best !== sc.nearBathroom) { sc.nearBathroom = best; sc.opts.onNearBathroom?.(best); }
}

/** Walk into a vacant stall, shut the door, and stay put for a few seconds. The
 *  fart SFX is played by the React shell on the same key press. */
export function useStall(sc: CasinoScene): boolean {
  if (sc.activity) return false;
  let idx = -1, bd = CasinoScene.BATH_RANGE;
  for (let i = 0; i < sc.bathrooms.stalls.length; i++) {
    const st = sc.bathrooms.stalls[i];
    if (st.floor !== sc.currentFloor || st.occupied) continue;
    const d = Math.hypot(sc.pos.x - st.standX, sc.pos.z - st.standZ);
    if (d < bd) { bd = d; idx = i; }
  }
  if (idx < 0) return false;
  const st = sc.bathrooms.stalls[idx];
  st.occupied = true;
  startActivity(sc, "stall", st.standX, st.standZ, st.standRy, 6.5, idx, -1, st.bowlX, st.bowlZ);
  return true;
}

/** Stand at the nearest sink and run the water for a couple seconds. */
export function washHands(sc: CasinoScene): boolean {
  if (sc.activity) return false;
  let idx = -1, bd = CasinoScene.BATH_RANGE;
  for (let i = 0; i < sc.bathrooms.sinks.length; i++) {
    const s = sc.bathrooms.sinks[i];
    if (s.floor !== sc.currentFloor) continue;
    const d = Math.hypot(sc.pos.x - s.x, sc.pos.z - s.z);
    if (d < bd) { bd = d; idx = i; }
  }
  if (idx < 0) return false;
  sc.bathrooms.sinks[idx].stream.visible = true;
  const s = sc.bathrooms.sinks[idx];
  startActivity(sc, "sink", s.x, s.z, s.ry, 2.8, -1, idx);
  return true;
}

/** Stand at the nearest hand dryer; spawn the air-blast effect for a couple secs. */
export function useDryer(sc: CasinoScene): boolean {
  if (sc.activity) return false;
  let best: typeof sc.bathrooms.dryers[number] | null = null, bd = CasinoScene.BATH_RANGE;
  for (const d of sc.bathrooms.dryers) {
    if (d.floor !== sc.currentFloor) continue;
    const dist = Math.hypot(sc.pos.x - d.x, sc.pos.z - d.z);
    if (dist < bd) { bd = dist; best = d; }
  }
  if (!best) return false;
  spawnDryerFx(sc, best.x, best.z, floorBaseY(best.floor) + 1.0, best.ry, 2.8);
  startActivity(sc, "dryer", best.x, best.z, best.ry, 2.8, -1, -1);
  return true;
}

export function startActivity(sc: CasinoScene, kind: "stall" | "sink" | "dryer", x: number, z: number, ry: number, sec: number, stallIdx: number, sinkIdx: number, bowlX = 0, bowlZ = 0) {
  const male = (sc.look.gender ?? "male") === "male";
  // For a stall, aim relative to the TRUE bowl position (robust to stall orientation). A male
  // steps up to the bowl and FACES it (pees in); the female sit handles itself in stepActivity.
  if (kind === "stall" && male) {
    const dx = bowlX - x, dz = bowlZ - z, d = Math.hypot(dx, dz) || 1;
    const nx = dx / d, nz = dz / d;
    ry = Math.atan2(nx, nz);               // face the bowl
    // Stand WELL IN FRONT of the bowl (toward the door), facing it — he aims the stream
    // in, he doesn't stand on it. (The authored stand spot sits right over the bowl for
    // the female sit, so step back ~0.55 along the approach axis. Stalls are 2.1+ deep,
    // so there's ~1m of clearance to the door.)
    x = bowlX - nx * 0.55; z = bowlZ - nz * 0.55;
  }
  sc.pos.x = x; sc.pos.z = z;
  sc.vel.x = 0; sc.vel.z = 0;
  sc.bodyYaw = ry; sc.prevBodyYaw = ry; sc.leanPitch = 0; sc.leanRoll = 0;
  const now = sc.clock.getElapsedTime();
  // Grace window: ignore movement input briefly so a key still held from
  // walking up doesn't instantly cancel the activity (which left the stall door
  // never closing). After it, any movement key lets you leave early.
  sc.activity = { kind, until: now + sec, graceUntil: now + 0.9, x, z, ry, stallIdx, sinkIdx, bowlX, bowlZ };
  if (kind === "stall" && male) { setupPee(sc); sc.peeCam = true; } // pull it out + look down
}

/** Pull the pants down + add a soft penis at the groin for a male using a urinal/stall, and
 *  start a pee stream. Restored in-place by endActivity (no avatar rebuild). */
export function setupPee(sc: CasinoScene) {
  const parts = sc.avatar.userData.parts as { torso?: THREE.Object3D; hips?: THREE.Mesh; leftLeg?: THREE.Object3D; rightLeg?: THREE.Object3D } | undefined;
  if (!parts?.torso) return;
  const skinColor = SKINS[sc.look.skin ?? 0]?.color ?? 0xd6a06b;
  const skin = new THREE.MeshStandardMaterial({ color: skinColor, roughness: 0.7, metalness: 0.02 });
  sc.peeRestore = [];
  const recolor = (mesh?: THREE.Mesh) => { if (mesh?.isMesh) { sc.peeRestore!.push({ mesh, mat: mesh.material }); mesh.material = skin; } };
  recolor(parts.hips);                                        // pants down → bare hips/crotch
  for (const leg of [parts.leftLeg, parts.rightLeg]) recolor(leg?.children?.[0] as THREE.Mesh | undefined); // bare upper thighs
  sc.avatar.traverse((o) => { if (o.userData.maleBulge) o.visible = false; }); // hide the clothed bulge
  const { len, rad } = maleAnatomy(sc.look);
  const penis = new THREE.Group(); penis.position.set(0, -0.42, 0.15);
  const shaft = new THREE.Mesh(new THREE.CapsuleGeometry(rad, len * 0.7, 6, 10), skin);
  shaft.position.y = -(len * 0.35 + rad); penis.add(shaft);
  const tip = new THREE.Object3D(); tip.position.y = -(len * 0.7 + rad * 2); penis.add(tip);
  penis.rotation.x = -1.0; // sticks out FORWARD (and a touch down) → clears the body, visible stream into the bowl
  penis.userData.peeTip = tip;
  parts.torso.add(penis);
  sc.peePenis = penis;
  const group = new THREE.Group(); sc.scene.add(group);
  sc.peeFx = { group, parts: [] };
}

/** Hold the avatar at the fixture for the activity's duration; pose the arms for
 *  wash/dry. Movement (after a short grace) cancels early. Cleans up on end. */
export function stepActivity(sc: CasinoScene, dt: number) {
  const a = sc.activity!;
  const now = sc.clock.getElapsedTime();
  if (now >= a.until || (now >= a.graceUntil && sc.hasMoveInput())) { endActivity(sc); return; }
  sc.pos.x = a.x; sc.pos.z = a.z;
  sc.updateVertical(dt);
  sc.phase += dt * 2.2;
  sc.avatar.position.set(a.x, sc.posY, a.z);
  sc.avatar.rotation.set(0, a.ry, 0);
  animateAvatar(sc.avatar, sc.phase, false);
  // Reach both hands forward/down over the basin or under the dryer.
  const parts = sc.avatar.userData.parts as (SeatedParts & { leftArm: THREE.Object3D; rightArm: THREE.Object3D }) | undefined;
  if (parts && (a.kind === "sink" || a.kind === "dryer")) {
    const scrub = a.kind === "sink" ? Math.sin(sc.phase * 3) * 0.12 : 0;
    parts.leftArm.rotation.x = -1.1 + scrub; parts.leftArm.rotation.z = 0.25;
    parts.rightArm.rotation.x = -1.1 - scrub; parts.rightArm.rotation.z = -0.25;
  } else if (parts && a.kind === "stall") {
    if (sc.peePenis) { // MALE: arms DOWN at the sides (kept clear of the look-down camera)
      parts.leftArm.rotation.set(0.05, 0, 0.12); parts.rightArm.rotation.set(0.05, 0, -0.12);
      stepPeeFx(sc, dt);
    } else { // FEMALE: sit ONTO the bowl, facing away from it (uses the true bowl position)
      const dx = a.bowlX - a.x, dz = a.bowlZ - a.z, d = Math.hypot(dx, dz) || 1;
      const nx = dx / d, nz = dz / d;                                  // stand → bowl
      sc.avatar.position.set(a.bowlX - nx * 0.08, sc.posY - 0.32, a.bowlZ - nz * 0.08); // butt on the seat
      sc.avatar.rotation.set(0, Math.atan2(-nx, -nz), 0);            // face away from the bowl (toward the door)
      parts.leftLeg.rotation.set(-1.45, 0, 0.12); parts.rightLeg.rotation.set(-1.45, 0, -0.12);
      parts.leftKnee.rotation.x = 1.5; parts.rightKnee.rotation.x = 1.5;
      parts.leftArm.rotation.set(0.1, 0, 0.18); parts.rightArm.rotation.set(0.1, 0, -0.18);
    }
  }
  if (sc.dryerFx) stepDryerFx(sc, dt);
}

/** Emit + advance the pee stream from the penis tip into the bowl. */
export function stepPeeFx(sc: CasinoScene, dt: number) {
  const fx = sc.peeFx, tipObj = sc.peePenis?.userData.peeTip as THREE.Object3D | undefined;
  if (!fx || !tipObj) return;
  const o = new THREE.Vector3(); tipObj.getWorldPosition(o);
  const fwdX = Math.sin(sc.bodyYaw), fwdZ = Math.cos(sc.bodyYaw);
  const now = sc.clock.getElapsedTime();
  // ── Primary visual: a continuous, bright stream from the tip DOWN into the bowl.
  // Drawn on top (depthTest off) so the bowl rim / thighs can't occlude it — that
  // occlusion is why the old droplet-only spray read as "no stream". He now stands
  // in front of the bowl, so aim the stream at the true bowl position. ──
  const a = sc.activity;
  const tx = a ? a.bowlX : o.x + fwdX * 0.3;
  const tz = a ? a.bowlZ : o.z + fwdZ * 0.3;
  const ty = floorBaseY(sc.currentFloor) + 0.3;              // bowl rim / water height
  if (!fx.stream) { fx.stream = new THREE.Mesh(PEE_STREAM_GEO, PEE_STREAM_MAT); fx.stream.renderOrder = 1200; fx.group.add(fx.stream); }
  const dir = new THREE.Vector3(tx - o.x, ty - o.y, tz - o.z);
  const len = Math.max(0.18, dir.length());
  dir.normalize();
  fx.stream.position.set((o.x + tx) / 2, (o.y + ty) / 2, (o.z + tz) / 2);
  fx.stream.quaternion.setFromUnitVectors(PEE_UP, dir);
  const flick = 0.9 + Math.sin(now * 38) * 0.12;               // subtle pulse so it reads as flowing
  fx.stream.scale.set(flick, len, flick);
  // ── Splash droplets at the bowl landing point (secondary sparkle). ──
  for (let i = 0; i < 2; i++) {
    const m = new THREE.Mesh(PEE_GEO, PEE_MAT);
    m.position.set(tx + (Math.random() - 0.5) * 0.05, ty + 0.02, tz + (Math.random() - 0.5) * 0.05);
    fx.parts.push({ m, vx: fwdX * 0.2 + (Math.random() - 0.5) * 0.3, vy: 0.25 + Math.random() * 0.2, vz: fwdZ * 0.2 + (Math.random() - 0.5) * 0.3, life: 0.5 }); // pop up off the water then fall
    fx.group.add(m);
  }
  const floorY = floorBaseY(sc.currentFloor) + 0.12;
  for (let i = fx.parts.length - 1; i >= 0; i--) {
    const p = fx.parts[i]; p.vy -= 7 * dt; p.life -= dt;
    p.m.position.x += p.vx * dt; p.m.position.y += p.vy * dt; p.m.position.z += p.vz * dt;
    if (p.life <= 0 || p.m.position.y < floorY) { fx.group.remove(p.m); fx.parts.splice(i, 1); }
  }
}

export function endActivity(sc: CasinoScene) {
  const a = sc.activity;
  if (!a) return;
  if (a.stallIdx >= 0) sc.bathrooms.stalls[a.stallIdx].occupied = false;
  if (a.sinkIdx >= 0) sc.bathrooms.sinks[a.sinkIdx].stream.visible = false;
  if (sc.dryerFx) { sc.scene.remove(sc.dryerFx.group); sc.dryerFx = null; }
  if (sc.peeCam || sc.peeFx || sc.peePenis) {
    // End the pee IN PLACE (no rebuild): drop the stream + cam, remove the penis, put the
    // pants back on, re-show the bulge.
    sc.peeCam = false;
    if (sc.peeFx) { sc.scene.remove(sc.peeFx.group); sc.peeFx = null; }
    if (sc.peePenis) {
      sc.peePenis.parent?.remove(sc.peePenis);
      sc.peePenis.traverse((o) => { const m = o as THREE.Mesh; if (m.geometry && !m.geometry.userData?.shared) m.geometry.dispose(); const mt = m.material as THREE.Material | undefined; if (mt && !Array.isArray(mt)) mt.dispose(); }); // temp shaft geo + skin mat
      sc.peePenis = undefined;
    }
    if (sc.peeRestore) { for (const r of sc.peeRestore) r.mesh.material = r.mat; sc.peeRestore = undefined; }
    sc.avatar.traverse((o) => { if (o.userData.maleBulge) o.visible = true; });
  }
  stripclub.resetLocalPose(sc); // straighten any posed limbs (wash/dry/sit)
  sc.activity = null;
}

/** A short-lived puff of translucent streaks blowing down out of the dryer. */
export function spawnDryerFx(sc: CasinoScene, x: number, z: number, y: number, ry: number, sec: number) {
  if (sc.dryerFx) { sc.scene.remove(sc.dryerFx.group); }
  const group = new THREE.Group();
  group.position.set(x, y, z);
  group.rotation.y = ry;
  const mat = new THREE.MeshBasicMaterial({ color: 0xdff0ff, transparent: true, opacity: 0.4 });
  for (let i = 0; i < 10; i++) {
    const streak = new THREE.Mesh(new THREE.PlaneGeometry(0.04, 0.3), mat);
    streak.position.set((Math.random() - 0.5) * 0.3, -Math.random() * 0.6, 0.05);
    streak.userData.spd = 1.2 + Math.random() * 1.2;
    group.add(streak);
  }
  sc.scene.add(group);
  sc.dryerFx = { group, until: sc.clock.getElapsedTime() + sec };
}

export function stepDryerFx(sc: CasinoScene, dt: number) {
  const fx = sc.dryerFx!;
  for (const s of fx.group.children) {
    s.position.y -= (s.userData.spd as number) * dt;
    s.position.x *= 1.0 + dt * 1.5; // fan outward as it falls
    if (s.position.y < -0.9) { s.position.y = -0.05; s.position.x *= 0.2; }
  }
}

/** Grab a paper towel at the nearest dispenser, face the bin, and enter aim
 *  mode (mouse = aim, scroll = power, click = throw). False if nothing's in
 *  reach or we're busy. */
export function grabTowel(sc: CasinoScene): boolean {
  if (sc.toss || sc.activity) return false;
  let towel: BathroomFixture | null = null, bd = CasinoScene.BATH_RANGE;
  for (const t of sc.bathrooms.towels) {
    if (t.floor !== sc.currentFloor) continue;
    const d = Math.hypot(sc.pos.x - t.x, sc.pos.z - t.z);
    if (d < bd) { bd = d; towel = t; }
  }
  if (!towel) return false;
  let bin: BathroomTrash | null = null, bbd = Infinity;
  for (const b of sc.bathrooms.trash) {
    if (b.floor !== sc.currentFloor) continue;
    const d = Math.hypot(towel.x - b.x, towel.z - b.z);
    if (d < bbd) { bbd = d; bin = b; }
  }
  if (!bin) return false;
  const ball = makeCrumpledTowel();
  sc.scene.add(ball);
  const ry = Math.atan2(bin.x - towel.x, bin.z - towel.z); // face the bin
  sc.pos.x = towel.x; sc.pos.z = towel.z;
  sc.vel.x = 0; sc.vel.z = 0;
  sc.bodyYaw = ry; sc.prevBodyYaw = ry; sc.leanPitch = 0; sc.leanRoll = 0;
  sc.yaw = ry; // swing the camera around behind the throw so the bin is framed

  // Trajectory preview: a row of dots ending in a landing reticle.
  const preview = new THREE.Group();
  const dotGeo = new THREE.SphereGeometry(0.03, 6, 6);
  const dotMat = new THREE.MeshBasicMaterial({ color: 0xbfeaff, transparent: true, opacity: 0.85 });
  for (let i = 0; i < 14; i++) { const d = new THREE.Mesh(dotGeo, dotMat); d.userData.dot = true; preview.add(d); }
  const reticle = new THREE.Mesh(new THREE.TorusGeometry(0.22, 0.025, 8, 22), new THREE.MeshBasicMaterial({ color: 0x43e088 }));
  reticle.rotation.x = -Math.PI / 2; reticle.userData.reticle = true; preview.add(reticle);
  sc.scene.add(preview);

  sc.toss = {
    phase: "hold", ball, preview, binX: bin.x, binZ: bin.z, rimY: bin.rimY,
    handX: towel.x, handZ: towel.z, ry, aimYaw: 0, power: 0.7,
    graceUntil: sc.clock.getElapsedTime() + 0.6,
    t: 0, from: new THREE.Vector3(), to: new THREE.Vector3(), arc: 0, swish: false,
  };
  return true;
}

/** Aim the held toss left/right (mouse delta) — clamped. */
export function aimToss(sc: CasinoScene, dx: number) {
  const k = sc.toss;
  if (!k || k.phase !== "hold") return;
  k.aimYaw = THREE.MathUtils.clamp(k.aimYaw + dx * CasinoScene.TOSS_AIM_SENS, -CasinoScene.TOSS_AIM_CLAMP, CasinoScene.TOSS_AIM_CLAMP);
}

/** Adjust throw power (scroll). `dy` is wheel deltaY (up = more power). */
export function powerToss(sc: CasinoScene, dy: number) {
  const k = sc.toss;
  if (!k || k.phase !== "hold") return;
  k.power = THREE.MathUtils.clamp(k.power - dy * 0.0009, 0.15, 1.0);
}

export function isAimingToss(sc: CasinoScene): boolean { return sc.toss?.phase === "hold"; }

/** Solve the arc for the current aim + power: where it lands and whether that's
 *  a clean swish into the bin. */
export function computeToss(sc: CasinoScene) {
  const k = sc.toss!;
  const handY = sc.posY + 1.35;
  const from = new THREE.Vector3(k.handX, handY, k.handZ);
  const baseAng = Math.atan2(k.binX - k.handX, k.binZ - k.handZ);
  const ang = baseAng + k.aimYaw;
  const horizToBin = Math.hypot(k.binX - k.handX, k.binZ - k.handZ);
  const reach = horizToBin * (0.4 + k.power * 0.85); // ~0.7 power lands on the bin
  const landX = k.handX + Math.sin(ang) * reach;
  const landZ = k.handZ + Math.cos(ang) * reach;
  const swish = Math.hypot(landX - k.binX, landZ - k.binZ) < 0.22;
  const to = swish
    ? new THREE.Vector3(k.binX, k.rimY - 0.25, k.binZ) // drop into the liner
    : new THREE.Vector3(landX, sc.posY + 0.06, landZ);
  const arc = 0.5 + horizToBin * 0.22 + (handY - to.y) * 0.2;
  return { from, to, arc, swish };
}

/** Release the held towel along the previewed arc (click). */
export function launchToss(sc: CasinoScene) {
  const k = sc.toss;
  if (!k || k.phase !== "hold") return;
  const sol = computeToss(sc);
  k.from = sol.from; k.to = sol.to; k.arc = sol.arc; k.swish = sol.swish;
  k.t = 0; k.phase = "flying";
  k.preview.visible = false;
  sc.opts.onTossThrow?.();
}

/** Abort a held toss (no throw) — drop back to normal control. */
export function cancelToss(sc: CasinoScene): void {
  if (!sc.toss) return;
  sc.scene.remove(sc.toss.ball); disposeGroup(sc.toss.ball);
  sc.scene.remove(sc.toss.preview); disposeGroup(sc.toss.preview);
  sc.toss = null;
  sc.opts.onTossEnd?.(null);
}

export function stepToss(sc: CasinoScene, dt: number) {
  const k = sc.toss!;
  sc.updateVertical(dt);
  sc.avatar.position.set(sc.pos.x, sc.posY, sc.pos.z);
  sc.avatar.rotation.set(0, k.ry, 0);
  sc.phase += dt * 1.5;
  animateAvatar(sc.avatar, sc.phase, false);
  const parts = sc.avatar.userData.parts as { rightArm: THREE.Object3D } | undefined;

  if (k.phase === "hold") {
    // Cock the throwing arm up/back; ball sits in the hand. Movement cancels.
    if (parts?.rightArm) { parts.rightArm.rotation.x = -2.1; parts.rightArm.rotation.z = -0.2; }
    k.ball.position.set(sc.pos.x + Math.sin(k.ry) * 0.25, sc.posY + 1.5, sc.pos.z + Math.cos(k.ry) * 0.25);
    // Live trajectory preview.
    const sol = computeToss(sc);
    const dots = k.preview.children.filter((c) => c.userData.dot);
    for (let i = 0; i < dots.length; i++) {
      const t = (i + 1) / (dots.length + 1);
      dots[i].position.set(
        THREE.MathUtils.lerp(sol.from.x, sol.to.x, t),
        THREE.MathUtils.lerp(sol.from.y, sol.to.y, t) + sol.arc * Math.sin(Math.PI * t),
        THREE.MathUtils.lerp(sol.from.z, sol.to.z, t),
      );
    }
    const reticle = k.preview.children.find((c) => c.userData.reticle) as THREE.Mesh | undefined;
    if (reticle) {
      reticle.position.set(sol.to.x, sc.posY + 0.03, sol.to.z);
      (reticle.material as THREE.MeshBasicMaterial).color.setHex(sol.swish ? 0x43e088 : 0xffb24a);
    }
    if (sc.clock.getElapsedTime() >= k.graceUntil && sc.hasMoveInput()) cancelToss(sc);
    return;
  }

  // Flying: arc the ball along the parabola; swing the arm forward on release.
  k.t += dt / 0.75;
  if (parts?.rightArm) {
    const a = Math.min(1, k.t * 4); // quick forward snap
    parts.rightArm.rotation.x = -2.1 + a * 2.7;
    parts.rightArm.rotation.z = -0.2 + a * 0.2;
  }
  const t = Math.min(1, k.t);
  k.ball.position.set(
    THREE.MathUtils.lerp(k.from.x, k.to.x, t),
    THREE.MathUtils.lerp(k.from.y, k.to.y, t) + k.arc * Math.sin(Math.PI * t),
    THREE.MathUtils.lerp(k.from.z, k.to.z, t),
  );
  k.ball.rotation.x += dt * 9; k.ball.rotation.y += dt * 7;
  if (k.t >= 1) {
    const swish = k.swish;
    if (parts?.rightArm) { parts.rightArm.rotation.set(0, 0, 0); }
    sc.scene.remove(k.preview); disposeGroup(k.preview);
    if (swish) {
      // Let it settle in the bin, then remove + dispose it (tracked so a
      // mid-flight unmount cancels the timer and frees the ball right away).
      const id = window.setTimeout(() => {
        sc.pendingTimers.delete(id);
        sc.scene.remove(k.ball); disposeGroup(k.ball);
      }, 600);
      sc.pendingTimers.add(id);
    } else {
      sc.scene.remove(k.ball); disposeGroup(k.ball);
    }
    sc.toss = null;
    sc.opts.onTossEnd?.(swish);
  }
}
