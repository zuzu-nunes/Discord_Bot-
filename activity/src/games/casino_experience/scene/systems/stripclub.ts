// The strip club: the stripper roster, roamer promotion, dance/act state
// machine, jiggle + arousal simulation, bill rain and the act camera locks.
//
// Free functions over CasinoScene rather than methods — see the note on the
// class. `sc` is the scene; `s` is avoided because the bodies already use it.

import * as camera from "./camera";
import * as npcs from "./npcs";
import * as THREE from "three";
import { CasinoScene } from "../CasinoScene";
import { SKINS, anchorHeadToTorso, animateAvatar, buildAvatar, normalizeLook, resetHeadAnchor } from "../../avatars";
import { RoomSpec, floorBaseY } from "../../layout";
import { DanceStyle, clearDanceJoints, ensureStripperModels, makeDancer, poseBentOver, poseFreestyle, poseKneel, poseLapDance, poseSit, poseThrust, stepDancer } from "../../strippers";
import { ActPose, AvatarLook, StripperRec } from "../../types";
import { AFTERGLOW, BILL_GEO, BILL_MAT, BJ_MOANS, CLEANUP_LINES, CLIMAX_F, CLIMAX_M, LAP_LINES, LEAD_LINES, Npc, RIDE_MOANS, SPILL_GEO, SPILL_MAT, STRIP_PRIVATE_ROOMS, STRIP_ROOM_SEATS, STRIP_VIP_ROOM, STUD_GRUNTS, SeatedParts, StripperState, UNDRESS_LINES, npcStalled } from "../CasinoScene";
import { EXTRA_PENIS_ANGLE, HARD_PENIS_ANGLE, SOFT_PENIS_ANGLE, addToplessExtras } from "../avatarExtras";
import { makeBubbleSprite } from "../overlays";
import { disposeGroup, lerpAngle, round2 } from "../sceneUtils";

/** True when a roster stripper is engaged by SOMEONE ELSE (so the local client must
 *  not approach her and hides her local idle NPC). */
export function rosterBusyByOther(sc: CasinoScene, sid?: string): boolean {
  if (!sid) return false;
  const r = sc.lastRoster.get(sid);
  return !!r && r.state === "engaged" && r.by !== sc.myPid && r.by !== null;
}

/** Claim a stripper on the server for an exclusive act (idempotent per sid). */
export function claimStripper(sc: CasinoScene, n: Npc) {
  if (!n.sid || sc.engagedSid === n.sid) return;
  sc.engagedSid = n.sid;
  sc.opts.sendFloor?.({ type: "strip_engage", sid: n.sid });
}

/** Release whatever stripper we hold on the server. */
export function releaseStripper(sc: CasinoScene) {
  if (!sc.engagedSid) return;
  sc.opts.sendFloor?.({ type: "strip_release", sid: sc.engagedSid });
  sc.engagedSid = null;
}

/** Server verdict on a strip_engage claim. */
export function onStripEngageResult(sc: CasinoScene, sid: string, ok: boolean) {
  console.debug("[ce] engage verdict " + JSON.stringify({ sid, ok, pending: sc.pendingRoamerSid }));
  // Roamer claim we requested via engageRoamer — promote her on grant (only then,
  // never optimistically, so we can't animate a girl another player won the race for).
  if (sid === sc.pendingRoamerSid) {
    sc.pendingRoamerSid = null;
    if (ok) promoteRoamer(sc, sid);
    else { sc.engagedSid = null; sc.opts.onNearRoamer?.(false); }
    return;
  }
  // Strip-club claim rejection (she was taken first) — drop the local engagement.
  if (ok || sid !== sc.engagedSid) return;
  sc.engagedSid = null;
  const n = sc.engagedStripper;
  const now = sc.clock.getElapsedTime();
  if (n && n.sid === sid && n.strip) {
    sc.engagedStripper = null;
    sc.activeStripperOffer = null;
    sc.opts.onStripperOffer?.(null);
    sayBubble(sc, n, "Sorry hon, I'm taken 😘", 2.4);
    n.strip.state = "leave"; n.strip.until = now + 3; n.strip.cooldown = now + 10;
  }
}

export function updateNearRoamer(sc: CasinoScene) {
  // Stale-claim guard: if the engage verdict never landed (reconnect/HMR),
  // a stuck pending sid would silently kill the prompt + every E press.
  if (sc.pendingRoamerSid && sc.clock.getElapsedTime() > sc.pendingRoamerAt + 5) {
    sc.pendingRoamerSid = null;
    sc.engagedSid = null;
  }
  let best = 1.9, near: string | null = null;
  if (!sc.engagedStripper && !sc.engagedRoamerSid && !sc.pendingRoamerSid) {
    for (const rec of sc.roamers.values()) {
      if (rec.floor !== sc.currentFloor || rosterBusyByOther(sc, rec.sid)) continue;
      const d = Math.hypot(sc.pos.x - rec.group.position.x, sc.pos.z - rec.group.position.z);
      if (d < best) { best = d; near = rec.sid; }
    }
  }
  sc.nearRoamerSid = near;
  const flag = near != null;
  if (flag !== sc.nearRoamerFlag) { sc.nearRoamerFlag = flag; sc.opts.onNearRoamer?.(flag); }
}

/** Engage the nearest roamer (E key): claim her on the server, then await the verdict. */
export function engageRoamer(sc: CasinoScene): boolean {
  const sid = sc.nearRoamerSid;
  console.debug("[ce] engageRoamer " + JSON.stringify({
    sid, pending: sc.pendingRoamerSid, engagedNpc: !!sc.engagedStripper,
    engagedRoamer: sc.engagedRoamerSid, busyByOther: rosterBusyByOther(sc, sid ?? undefined),
    hasSendFloor: !!sc.opts.sendFloor,
  }));
  if (!sid || sc.engagedStripper || sc.engagedRoamerSid || sc.pendingRoamerSid) return false;
  if (rosterBusyByOther(sc, sid)) return false;
  sc.pendingRoamerSid = sid;
  sc.pendingRoamerAt = sc.clock.getElapsedTime();
  sc.engagedSid = sid; // releaseStripper() uses sc
  sc.opts.sendFloor?.({ type: "strip_engage", sid });
  return true;
}

/** Server granted our roamer claim → promote her to a LOCAL act NPC that runs the
 *  existing stripper state machine (lap-only off floor 2; full act on the floor-2 VIP
 *  couch). The synced roster roamer is hidden while engagedRoamerSid is set. */
export function promoteRoamer(sc: CasinoScene, sid: string) {
  try {
    promoteRoamerInner(sc, sid);
  } catch (err) {
    // A throw mid-promotion used to half-engage (girl hidden, no bubble, E
    // dead) with zero feedback — release cleanly and surface it instead.
    console.error("[casino] promoteRoamer failed", err);
    sc.engagedRoamerSid = null;
    sc.engagedSid = null;
    sc.pendingRoamerSid = null;
    sc.opts.sendFloor?.({ type: "strip_release" });
  }
}

export function promoteRoamerInner(sc: CasinoScene, sid: string) {
  const r = sc.lastRoster.get(sid);
  if (!r) { sc.engagedSid = null; return; }
  sc.engagedRoamerSid = sid;
  const floor = r.floor ?? sc.currentFloor;
  const look = normalizeLook(r.look); look.nude = true;
  const baseY = floorBaseY(floor);
  const group = buildAvatar(look, { shadows: false });
  group.position.set(r.x, baseY, r.z);
  const jiggle = addToplessExtras(group, SKINS[look.skin ?? 0]?.color ?? 0xd6a06b, !!r.male, true, look);
  sc.scene.add(group);
  const now = sc.clock.getElapsedTime();
  const venue: StripperState["venue"] = floor === 2 ? "roam_vip" : "roam_lap";
  const room: RoomSpec = { id: "roam", name: "roam", floor, minX: r.x - 8, maxX: r.x + 8, minZ: r.z - 8, maxZ: r.z + 8 };
  const npc: Npc = {
    group, pos: new THREE.Vector3(r.x, 0, r.z), target: new THREE.Vector3(r.x, 0, r.z), ry: r.ry,
    speed: 2.4, phase: 0, repath: 0, room, floor, y: baseY, travels: false, climb: null,
    kind: "stripper", male: !!r.male, sid, jiggle,
    strip: { state: "await_seat", until: now + 30, cooldown: 0, amp: 1, idleStyle: "sway", venue },
  };
  sc.npcs.push(npc);
  sc.engagedStripper = npc;
  sayBubble(sc, npc, sc.isSitting() ? "Mmm, just for you 😏" : "Grab a seat, baby 😘", 3);
}

/** Tear down the transient local NPC when a roamer act ends — the server frees the slot
 *  and the synced roster roamer takes back over (resumes her wander). */
export function demoteRoamer(sc: CasinoScene, n: Npc) {
  sc.engagedRoamerSid = null;
  if (sc.engagedStripper === n) sc.engagedStripper = null;
  // Force-dress after a floor-2 VIP act: the C toggle is disallowed there and the
  // leave-the-club auto-dress never fires off floor 0, so the act owns the revert.
  if (isLocalNude(sc) && !sc.inStripClub) { setLocalNude(sc, false); sc.opts.onForceDress?.(); }
  const i = sc.npcs.indexOf(n);
  if (i >= 0) sc.npcs.splice(i, 1);
  sc.scene.remove(n.group);
  disposeGroup(n.group);
}

/** Which strip room the local player is physically inside (0/1), or null.
 *  Bands match decor.buildStrip (west x[11,21], east x[34,44], both z[-127,-116]). */
export function currentStripRoom(sc: CasinoScene): number | null {
  if (sc.currentFloor !== 0) return null;
  const x = sc.pos.x, z = sc.pos.z;
  if (z < -127 || z > -116) return null;
  if (x >= 11 && x <= 21) return 0;
  if (x >= 34 && x <= 44) return 1;
  return null;
}

/** Per-frame: track the local player's room + notify React (spectator HUD). */
export function updateStripRoom(sc: CasinoScene) {
  const room = currentStripRoom(sc);
  if (room !== sc.localStripRoom) { sc.localStripRoom = room; sc.opts.onStripRoom?.(room); }
}

/** Bill-rain burst over a private-room couch when someone tips the performer. Visible
 *  to everyone the server fanned the FX to (all spectators + the performer). */
export function playStripFx(sc: CasinoScene, room: number, _kind: string) {
  const seat = STRIP_ROOM_SEATS[room];
  if (!seat) return;
  spawnBillRain(sc, seat.x, seat.z, floorBaseY(0) + 2.4);
}

export function spawnBillRain(sc: CasinoScene, x: number, z: number, y: number) {
  const group = new THREE.Group();
  const bills: THREE.Mesh[] = [], vy: number[] = [], vr: number[] = [];
  for (let i = 0; i < 14; i++) {
    const m = new THREE.Mesh(BILL_GEO, BILL_MAT);
    m.position.set(x + (Math.random() - 0.5) * 1.4, y + Math.random() * 0.8, z + (Math.random() - 0.5) * 1.4);
    m.rotation.set(Math.random() * Math.PI, Math.random() * Math.PI, Math.random() * Math.PI);
    group.add(m); bills.push(m);
    vy.push(-(0.8 + Math.random() * 0.7)); vr.push((Math.random() - 0.5) * 4);
  }
  sc.scene.add(group);
  sc.billBursts.push({ group, bills, vy, vr, until: sc.clock.getElapsedTime() + 2.4 });
}

export function stepBills(sc: CasinoScene, dt: number) {
  if (!sc.billBursts.length) return;
  const now = sc.clock.getElapsedTime();
  for (let i = sc.billBursts.length - 1; i >= 0; i--) {
    const b = sc.billBursts[i];
    for (let j = 0; j < b.bills.length; j++) {
      const m = b.bills[j];
      m.position.y += b.vy[j] * dt;
      m.rotation.z += b.vr[j] * dt; m.rotation.x += b.vr[j] * 0.5 * dt;
    }
    if (now > b.until) {
      sc.scene.remove(b.group); disposeGroup(b.group);
      sc.billBursts.splice(i, 1);
    }
  }
}

/** Drop ~6 articulated dancers into the strip club. They use the shared avatar rig
 *  (see strippers.ts) so they actually dance — beat-locked hip sway, knee/elbow bend,
 *  spine + head motion — and get the same bare-skin treatment as the topless NPCs. */
export async function spawnStripperDancers(sc: CasinoScene) {
  await ensureStripperModels();
  if (sc.disposed) return; // a StrictMode/HMR remount disposed sc instance before sc resolved
  // Strip club Sapphire is x[11,44] z[-146,-99]; the round stage + chrome pole is at
  // (27,-134). The pole dancer ORBITS the pole; five floor dancers groove in place.
  const POLE = { x: 27, z: -134, radius: 0.55 };
  // Distinct style + per-dancer amplitude variance (amp) so no two move the same.
  const spots: { look: Partial<AvatarLook>; x: number; z: number; ry: number; style: DanceStyle; amp?: number; spin?: number; pole?: typeof POLE; y?: number; male?: boolean; nude?: boolean }[] = [
    { look: { skin: 0, hair: 7, pants: 1 }, x: 27, z: -133, ry: 0, style: "pole", spin: 0.9, pole: POLE }, // pole dancer: orbits the pole
    { look: { skin: 4, hair: 4, pants: 1 }, x: 27, z: -120, ry: Math.PI, style: "hips", amp: 1.1, y: 0.6 }, // on the runway platform (top y=0.6), facing the crowd/door
    { look: { skin: 2, hair: 5, pants: 1 }, x: 18, z: -124, ry: Math.PI / 2, style: "floor", amp: 0.95 }, // west floor
    { look: { skin: 6, hair: 1, pants: 1 }, x: 36, z: -124, ry: -Math.PI / 2, style: "hype", amp: 1.15 }, // east floor
    { look: { skin: 1, hair: 3, pants: 1 }, x: 22, z: -112, ry: Math.PI, style: "sway", amp: 0.9 },   // front floor
  ];
  for (const sp of spots) {
    // Stand each dancer ON her platform top: pole = round stage (0.8), runway dancer
    // = runway box (0.6, via sp.y), floor dancers = ground (0).
    const y = sp.y ?? (sp.pole ? 0.8 : 0);
    const d = makeDancer({ look: sp.look, x: sp.x, z: sp.z, ry: sp.ry, style: sp.style, amp: sp.amp, spin: sp.spin, pole: sp.pole });
    d.baseY = y; d.group.position.y = y;
    // Bare-skin anatomy + jiggle bits (same treatment as the topless NPCs).
    d.jiggle = addToplessExtras(d.group, SKINS[sp.look.skin ?? 0]?.color ?? 0xd6a06b, sp.male, sp.nude);
    sc.scene.add(d.group);
    sc.stripperDancers.push(d);
  }
  // The (formerly stage) nude MALE stripper now tends the bar — a nude figure behind
  // the east counter who roams the (now roomy) back strip and occasionally dances,
  // mostly facing the patrons (-x). Drinks are sold via the BAR_ZONES entry above.
  const bartender = buildAvatar({ skin: 4, hair: 3 }, { shadows: false });
  bartender.position.set(42.4, 0, -140); bartender.rotation.y = -Math.PI / 2;
  const bjiggle = addToplessExtras(bartender, SKINS[4]?.color ?? 0xd6a06b, true, true);
  sc.scene.add(bartender);
  sc.bartender = {
    group: bartender, jiggle: bjiggle,
    pos: { x: 42.4, z: -140 }, target: { x: 42.4, z: -140 },
    ry: -Math.PI / 2, phase: 0, moving: false, dancing: false,
    until: 0, style: "hips",
  };
}

export function stepStripperDancers(sc: CasinoScene, dt: number) {
  if (!sc.stripperDancers.length) return;
  if (sc.currentFloor !== 0) return; // Sapphire is at street level — skip pose math while on upper floors
  // Cheap (a handful of joint rotations each) — leave them on; frustum culling drops
  // them when off-screen. Beat-locked to the club BPM via beatPhase (global, so
  // they re-sync instantly when the player returns to floor 0).
  for (const d of sc.stripperDancers) stepDancer(d, dt, sc.beatPhase);
}

// ── Interactive roaming strippers ────────────────────────────────────────
/** Float an NPC's speech bubble for `secs` (replaces any current one). */
export function sayBubble(sc: CasinoScene, n: Npc, text: string, secs: number) {
  clearBubble(sc, n);
  const b = makeBubbleSprite(text);
  b.position.set(n.group.position.x, n.group.position.y + 2.55, n.group.position.z);
  sc.labelScene.add(b); n.bubble = b;
  n.greetUntil = sc.clock.getElapsedTime() + secs;
}

export function clearBubble(sc: CasinoScene, n: Npc) {
  if (!n.bubble) return;
  sc.labelScene.remove(n.bubble);
  n.bubble.material.map?.dispose(); n.bubble.material.dispose();
  n.bubble = undefined; n.greetUntil = undefined;
}

/** Withdraw a pending offer (timed out / player walked off) → send the NPC away. */
export function endStripperOffer(sc: CasinoScene, n: Npc) {
  if (sc.activeStripperOffer === n) { sc.activeStripperOffer = null; sc.opts.onStripperOffer?.(null); }
  if (sc.engagedStripper === n) sc.engagedStripper = null;
  const now = sc.clock.getElapsedTime();
  const st = n.strip!; st.state = "leave"; st.until = now + 4; st.cooldown = now + 22;
  clearBubble(sc, n);
}

/** Secondary-motion for bare-skin jiggle bits. The penis + sack are PIVOT groups anchored
 *  at the body — they only ROTATE (swing from the fixed base), never translate, so they
 *  can't drift off the avatar. `arousal` (0..1) forces hardness for male dances / the
 *  spill finale; <0 = the ambient random soft↔hard toggle. Allocation-free. */
export function stepJiggle(jiggle: THREE.Object3D[] | undefined, phase: number, t: number, dt: number, arousal = -1, insert = 0) {
  if (!jiggle) return;
  const swing = Math.sin(phase * 0.9);
  const ease = Math.min(1, dt * 2.5);
  for (const m of jiggle) {
    if (m.userData.penis) {
      // Hardness target: explicit arousal (dance/spill) else the ambient random toggle.
      if (arousal < 0 && t > (m.userData.nextToggle ?? 0)) { m.userData.hard = !m.userData.hard; m.userData.nextToggle = t + 7 + Math.random() * 13; }
      const target = arousal >= 0 ? arousal : (m.userData.hard ? 1 : 0);
      const h = (m.userData.h ?? 0) + (target - (m.userData.h ?? 0)) * ease;
      m.userData.h = h;
      const hc = Math.min(h, 1), hx = Math.max(0, Math.min(h, 1.2) - 1); // base [0..1] + extra [0..0.2]
      // Soft = short/thin/drooping; hard = larger/longer/raised; >100% = extra big + steeper.
      // `insert` (0..1) RETRACTS the visible shaft while it's penetrating — the deeper in,
      // the shorter the exposed part, so the tip never clips out the receiver's far side
      // (her body hides the rest → reads as "inside" instead of poking through the back).
      const girth = 0.85 + hc * 0.3 + hx * 1.0;
      const length = (0.5 + hc * 0.65 + hx * 1.0) * (1 - insert * 0.75);
      m.scale.set(girth, length, girth);
      const ang = hc < 1
        ? SOFT_PENIS_ANGLE + (HARD_PENIS_ANGLE - SOFT_PENIS_ANGLE) * hc
        : HARD_PENIS_ANGLE + (EXTRA_PENIS_ANGLE - HARD_PENIS_ANGLE) * (hx / 0.2);
      // Swing the shaft from its FIXED base — rotation only (soft swings more than hard).
      m.rotation.x = ang + swing * 0.14 * (1 - hc * 0.6);
      m.rotation.z = Math.sin(phase * 0.9 + 0.6) * (0.06 + (1 - hc) * 0.1);
      const tj = m.userData.tipJoint as THREE.Object3D | undefined;
      if (tj) tj.rotation.x = -hx * 2.4; // curve the tip UP past 100% (banana when extra-hard)
      continue; // never translate — the base stays anchored to the body
    }
    if (m.userData.balls) {
      const target = arousal >= 0 ? arousal : 0;
      const h = (m.userData.h ?? 0) + (target - (m.userData.h ?? 0)) * ease;
      m.userData.h = h;
      // Grow vertically + hang a little lower when aroused (scale the hanging mesh).
      const bm = m.userData.ballMesh as THREE.Mesh | undefined;
      if (bm) { bm.scale.set(1, 0.82 + h * 0.34, 0.88); bm.position.y = (m.userData.bmy ?? 0) - h * 0.03; }
      // The lower part of the sack swings; the top pivot (at the body) stays put.
      m.rotation.z = swing * (0.12 + h * 0.14);
      m.rotation.x = Math.sin(phase * 1.8) * (0.05 + h * 0.07);
      continue; // never translate — anchored at the top to the body
    }
    // Generic secondary motion (breasts, ponytail): gentle vertical bob.
    m.position.y = (m.userData.by ?? 0) + Math.sin(phase * 0.9 + (m.userData.ph ?? 0)) * 0.045;
  }
}

/** Lazily build a receiver's penetration bulges (skin-tone): a belly bump (ride) + a cheek
 *  bump (oral), hidden by default. Driven each frame by the act's `insert` depth. */
export function bulgeFor(n: Npc): { belly: THREE.Mesh; cheek: THREE.Mesh } | null {
  let b = n.group.userData.bulges as { belly: THREE.Mesh; cheek: THREE.Mesh } | undefined;
  if (b) return b;
  const parts = n.group.userData.parts as { torso?: THREE.Object3D; head?: THREE.Object3D; torsoMesh?: THREE.Mesh; skinColor?: number } | undefined;
  if (!parts?.torso || !parts.head) return null;
  // Reuse the bare-skin material addToplessExtras put on the torso. The shared
  // vertex-colour body material can't be reused here (these plain spheres have no
  // colour attribute) → fall back to a fresh skin-tone material.
  const tm = parts.torsoMesh?.material as THREE.MeshStandardMaterial | undefined;
  const skin: THREE.Material = tm && !tm.vertexColors ? tm : new THREE.MeshStandardMaterial({ color: parts.skinColor ?? 0xd6a06b, roughness: 0.7 });
  const belly = new THREE.Mesh(new THREE.SphereGeometry(0.12, 10, 8), skin);
  belly.scale.set(1.1, 0.85, 0.7); belly.position.set(0, -0.26, 0.2); belly.visible = false;
  parts.torso.add(belly);
  const cheek = new THREE.Mesh(new THREE.SphereGeometry(0.065, 8, 6), skin);
  cheek.position.set(0.13, -0.03, 0.15); cheek.visible = false;
  parts.head.add(cheek);
  b = { belly, cheek }; n.group.userData.bulges = b; return b;
}

/** Ease an avatar's skin toward a sweaty sheen (lower roughness + a touch of specular).
 *  The body shares one skin material, so tweaking the torso mesh wets the whole body. */
export function sweatSkin(group: THREE.Object3D, target: number, dt: number) {
  const cur = (group.userData.sweat ?? 0) + (target - (group.userData.sweat ?? 0)) * Math.min(1, dt * 1.5);
  group.userData.sweat = cur;
  const parts = group.userData.parts as { torsoMesh?: THREE.Mesh } | undefined;
  let mat = parts?.torsoMesh?.material as THREE.MeshStandardMaterial | undefined;
  if (!mat || !mat.isMeshStandardMaterial) return;
  if (mat.userData?.shared) {
    // The torso is on the ONE avatar-wide vertex-colour body material — tinting it
    // would sweat every avatar on the floor. Clone it for this body the first time
    // it actually sweats (the clone is per-avatar, so disposeGroup frees it).
    if (cur < 0.01) return;
    mat = mat.clone();
    mat.userData = {};
    parts!.torsoMesh!.material = mat;
  }
  mat.roughness = 0.7 - cur * 0.36; mat.metalness = cur * 0.14;
}

/** Rhythm-timed vocalisation during an intimate act (replaces the NPC's speech bubble).
 *  `every` is the base seconds between lines (moans are frequent; teasing is sparser). */
export function actMoan(sc: CasinoScene, n: Npc, lines: string[], now: number, every = 1.3) {
  const st = n.strip!;
  if (now > (st.moanAt ?? 0)) {
    sayBubble(sc, n, lines[Math.floor(Math.random() * lines.length)], 1.8);
    st.moanAt = now + every + Math.random() * 1.1;
  }
}

/** Whether stripper `n` should auto-approach the local player, by gender pairing:
 *  female strippers approach MALE-avatar patrons; the male stripper approaches
 *  FEMALE-avatar patrons (who get the same lap-dance sequence). */
export function localPlayerApproachable(sc: CasinoScene, n: Npc): boolean {
  const localIsFemale = (sc.look.gender ?? "male") === "female";
  return !!n.male === localIsFemale;
}

export function nearestPrivateRoomIdx(n: Npc): number {
  let bi = 0, bd = Infinity;
  for (let i = 0; i < STRIP_PRIVATE_ROOMS.length; i++) {
    const d = STRIP_PRIVATE_ROOMS[i].door;
    const dd = Math.hypot(d.x - n.pos.x, d.z - n.pos.z);
    if (dd < bd) { bd = dd; bi = i; }
  }
  return bi;
}

// Move an NPC toward (tx,tz); returns true if it actually moved this frame (i.e. was
// farther than `stop`). Faces the travel direction. Allocation-free.
export function stripperGoto(sc: CasinoScene, n: Npc, tx: number, tz: number, stop: number, dt: number, noClip = false): boolean {
  const ddx = tx - n.pos.x, ddz = tz - n.pos.z, d = Math.hypot(ddx, ddz);
  if (d <= stop) return false;
  n.pos.x += (ddx / d) * n.speed * dt;
  n.pos.z += (ddz / d) * n.speed * dt;
  // noClip (leading through the doorway): skip collision-slide so she can't wedge on a wall
  // corner or furniture — the waypoint lane is authored to stay clear of walls anyway.
  if (!noClip) sc.resolvePoint(n.pos, floorBaseY(n.floor), false, n.floor);
  n.ry = lerpAngle(n.ry, Math.atan2(ddx, ddz), 0.18);
  return true;
}

// Wander the current room (repath on arrival/timeout). Returns true if it moved.
export function stripperWander(sc: CasinoScene, n: Npc, dt: number): boolean {
  const d = Math.hypot(n.target.x - n.pos.x, n.target.z - n.pos.z);
  n.repath -= dt;
  // npcStalled: same orbit guard as stepNpcs — without it a stripper whose waypoint
  // landed across a table/booth collision-slides around it until the repath timer.
  if (d < 0.6 || n.repath <= 0 || npcStalled(n, d, dt)) { n.target = npcs.npcPickTarget(sc, n); n.repath = 6 + Math.random() * 8; return false; }
  return stripperGoto(sc, n, n.target.x, n.target.z, 0.3, dt);
}

/** Full per-frame update for a roaming stripper NPC: roam/offer/lap/lead state
 *  machine, movement, facing, bob, and the beat-locked pose. Allocation-free. */
export function stepStripper(sc: CasinoScene, n: Npc, dt: number) {
  // A stripper another player has engaged is "away" — hide her local idle NPC and
  // pause her machine (the remote owner renders her as a partner avatar). She pops
  // back to roaming the instant the server frees her.
  if (rosterBusyByOther(sc, n.sid)) {
    n.group.visible = false;
    if (n.strip && n.strip.state !== "roam") n.strip.state = "roam";
    return;
  }
  n.group.visible = n.floor === sc.currentFloor;
  const now = sc.clock.getElapsedTime();
  const st = n.strip!;
  const dx = sc.pos.x - n.pos.x, dz = sc.pos.z - n.pos.z;
  const dp = Math.hypot(dx, dz);
  const sameFloor = n.floor === sc.currentFloor;
  const px = n.pos.x, pz = n.pos.z; // pre-move position (stuck detection)
  let moving = false;
  let dancing: "lap" | "free" | null = null;
  const faceYaw = Math.atan2(dx, dz); // toward the player
  let actY: number | null = null; // private-act override for the stripper's group height
  let actBob = 0;                  // private-act override for the bounce/thrust offset
  let actPose: "kneel" | "thrust" | "bentover" | "cleanup" | "sit" | null = null; // private-act custom pose (else dancing/walk)
  let stripperInsert = 0;          // 0..1 penetration depth for HER own member (male "inside")
  let sweatTarget = 0;             // 0..1 sweaty-skin sheen during an intimate act

  if (n.bubble) n.bubble.position.set(n.group.position.x, n.group.position.y + 2.55, n.group.position.z);
  const bulges = n.group.userData.bulges as { belly: THREE.Mesh; cheek: THREE.Mesh } | undefined;
  if (bulges) { bulges.belly.visible = false; bulges.cheek.visible = false; } // act states re-show as needed

  switch (st.state) {
    case "offer": {
      // Approach within the club only — she doesn't chase you out the door, and the prompt
      // withdraws the moment you leave the club or walk off (so it can't linger on the road).
      moving = stripperGoto(sc, n, sc.pos.x, sc.pos.z, 2.2, dt);
      if (!moving) n.ry = lerpAngle(n.ry, faceYaw, 0.25);
      if (!sameFloor || !sc.inStripClub || dp > 6.5 || now > st.until || sc.activeStripperOffer !== n) endStripperOffer(sc, n);
      break;
    }
    case "await_seat": {
      // Player said yes but is standing → follow them (in the club) and wait until they sit.
      moving = stripperGoto(sc, n, sc.pos.x, sc.pos.z, 2.0, dt);
      if (!moving) n.ry = lerpAngle(n.ry, faceYaw, 0.25);
      if (sc.isSitting()) { st.state = "lap"; st.until = now + 22; sayBubble(sc, n, "Mmm, good choice 💋", 3); }
      // Roamers (venue set) follow you anywhere on the floor — only the club girls
      // are confined to the strip club, so don't require inStripClub for a roamer.
      else if (!sameFloor || (!st.venue && !sc.inStripClub) || dp > 8 || now > st.until) { sayBubble(sc, n, "Find me when you're ready 😘", 2); st.state = "leave"; st.until = now + 4; st.cooldown = now + 18; }
      break;
    }
    case "lap": {
      // Lap dance ON a seated patron: stand just in front of the seat, facing them.
      const seat = sc.isSitting() ? sc.sitting : null;
      if (!n.male && !seat) { sayBubble(sc, n, "Sit back down, baby 😘", 2); st.state = "leave"; st.until = now + 4; st.cooldown = now + 12; break; }
      let tx = sc.pos.x, tz = sc.pos.z, face = faceYaw;
      // Stand ~0.9 in front of the seat (just beyond the sitter's forward thighs/knees)
      // and lean in from there — closer than this and the dance pose clips into them.
      if (seat) { tx = seat.x + Math.sin(seat.ry) * 0.9; tz = seat.z + Math.cos(seat.ry) * 0.9; face = seat.ry + Math.PI; }
      moving = stripperGoto(sc, n, tx, tz, seat ? 0.18 : 1.0, dt);
      // Dance once she reaches the spot, OR once she's near the seat but BLOCKED (a table /
      // chair in front of the seat can wall off the exact spot) — then just dance from there.
      const dSeat = seat ? Math.hypot(seat.x - n.pos.x, seat.z - n.pos.z) : 0;
      if (!moving || (seat && dSeat <= 1.5 && (st.stuckT ?? 0) > 0.6)) { moving = false; n.ry = lerpAngle(n.ry, face, 0.3); dancing = "lap"; actMoan(sc, n, LAP_LINES, now, 3.4); sc.actSpotlight = { x: n.pos.x, z: n.pos.z }; }
      if (dancing === "lap" && (sc.look.gender ?? "male") === "male") sc.patronArousalTarget = Math.min(0.9, sc.patronArousalTarget + dt * 0.05); // a nude male patron slowly hardens as the dance builds (either stripper)
      if (now > st.until) {
        if (st.venue === "roam_lap") {
          // Roaming stripper off floor 2: lap dance only — no room.
          sayBubble(sc, n, "Mmm, hope you enjoyed that 😘", 3);
          st.state = "leave"; st.until = now + 4; st.cooldown = now + 8;
        } else if (st.venue === "roam_vip") {
          // Floor-2 Penthouse: offer the FULL act in place on the VIP couch (no lead walk).
          st.roomIdx = STRIP_VIP_ROOM;
          sc.activeStripperOffer = n;
          st.state = "ask_private"; st.until = now + 18;
          sayBubble(sc, n, "Mmm… wanna take this further, baby? 🔥", 4);
          sc.opts.onStripperOffer?.({ kind: "private3" });
        } else {
          sc.activeStripperOffer = n;
          if (n.male) { // the male stripper offers his "spill mess" finale (3 ways)
            st.state = "ask_spill"; st.until = now + 20;
            sayBubble(sc, n, "That was fun 😏", 3);
            sc.opts.onStripperOffer?.({ kind: "spill" });
          } else { // a female offers to take the patron to a room
            st.state = "ask_follow"; st.until = now + 18;
            sayBubble(sc, n, "Follow me to the back? 😏", 4);
            sc.opts.onStripperOffer?.({ kind: "follow" });
          }
        }
      }
      break;
    }
    case "ask_spill": {
      moving = stripperGoto(sc, n, sc.pos.x, sc.pos.z, 2.0, dt);
      if (!moving) { n.ry = lerpAngle(n.ry, faceYaw, 0.25); dancing = "lap"; }
      if (!sameFloor || dp > 14 || now > st.until || sc.activeStripperOffer !== n) endStripperOffer(sc, n);
      break;
    }
    case "spill": {
      // Fire the ejaculate FX, then leave. For the FACE target the patron is kneeling in
      // front (actLock "kneel"); he stands close, member at their face, + screen overlay.
      if (st.spillTarget === "face") {
        // He kneels and sucks (head bobs); her member retracts on the in-bob so it reads as
        // going into his mouth. Then she pulls back + finishes on his face.
        const a = sc.actLock;
        if (a && a.mode === "kneel") { n.pos.x = a.x + Math.sin(a.ry) * 0.3; n.pos.z = a.z + Math.cos(a.ry) * 0.3; n.ry = a.ry + Math.PI; } // stand right at his kneeling face, member toward his mouth
        else n.ry = lerpAngle(n.ry, faceYaw, 0.25);
        if (!st.didSpill) stripperInsert = Math.max(0, Math.sin(now * 7)) * 0.8; // sucked on the in-bob (matches his head bob)
        sweatTarget = 0.8; sc.actSpotlight = { x: n.pos.x, z: n.pos.z };
        actMoan(sc, n, STUD_GRUNTS, now);
        if (!st.didSpill && now > st.until - 1.2) sc.cinemaZoom = Math.min(1, sc.cinemaZoom + dt * 2.5); // push-in for the facial
      } else {
        const seat = sc.isSitting() ? sc.sitting : null;
        n.ry = lerpAngle(n.ry, seat ? seat.ry + Math.PI : faceYaw, 0.2); dancing = "lap";
      }
      if (!st.didSpill && now > st.until) {
        st.didSpill = true;
        spillFromPenis(sc, penisPivotOf(n.jiggle), new THREE.Vector3(n.pos.x, floorBaseY(n.floor) + 1.0, n.pos.z), st.spillTarget === "face" ? 1.1 : 0.6);
        if (st.spillTarget === "face") sc.opts.onFaceSpill?.();
        st.climaxUntil = now + 1.7; sayBubble(sc, n, CLIMAX_M[Math.floor(Math.random() * CLIMAX_M.length)], 2);
        sc.cinemaShake = 1; sc.opts.onClimax?.();
        st.until = now + 1.8;
      } else if (st.didSpill && now > st.until) {
        if (st.spillTarget === "face") endInsideAct(sc); // release the kneeling patron
        sayBubble(sc, n, AFTERGLOW[Math.floor(Math.random() * AFTERGLOW.length)], 3);
        st.state = "leave"; st.until = now + 7; st.cooldown = now + 16; st.didSpill = false; st.cleanupUntil = now + 3;
      }
      break;
    }
    case "ask_follow": {
      moving = stripperGoto(sc, n, sc.pos.x, sc.pos.z, 2.0, dt);
      if (!moving) { n.ry = lerpAngle(n.ry, faceYaw, 0.25); dancing = n.male ? null : "free"; }
      if (!sameFloor || dp > 12 || now > st.until || sc.activeStripperOffer !== n) endStripperOffer(sc, n);
      break;
    }
    case "lead": {
      // Walk stage → approach → door → inside so she/he funnels through the doorway. noClip
      // so a wall corner / cocktail table can never wedge the leader (lanes are wall-clear).
      const room = STRIP_PRIVATE_ROOMS[st.roomIdx ?? 0];
      const step = st.leadStep ?? 0;
      const wp = step === 0 ? room.stage : step === 1 ? room.approach : step === 2 ? room.door : room.inside;
      moving = stripperGoto(sc, n, wp.x, wp.z, step >= 3 ? 0.4 : 0.5, dt, true);
      actMoan(sc, n, LEAD_LINES, now, 3.0); // chatter on the way back
      sc.beingLed = { sx: n.pos.x, sz: n.pos.z, sry: n.ry }; // auto-walk the patron alongside her, hand in hand
      if (!moving) {
        if (step < 3) { st.leadStep = step + 1; }
        else if (n.male) { // male led the patron back for the "inside" act
          n.ry = lerpAngle(n.ry, faceYaw, 0.2);
          beginInsideAct(sc, n, room);
        } else { // female arrived → strips the patron, then offers nude dance vs hook up
          n.ry = lerpAngle(n.ry, faceYaw, 0.2); dancing = "free";
          ensurePlayerNude(sc); // she undresses you
          sc.activeStripperOffer = n; st.state = "ask_private"; st.until = now + 22;
          sayBubble(sc, n, UNDRESS_LINES[Math.floor(Math.random() * UNDRESS_LINES.length)], 4);
          sc.opts.onStripperOffer?.({ kind: "private3" });
        }
      }
      break;
    }
    case "nude_dance": {
      // Free nude dance in the room, then leave.
      n.ry = lerpAngle(n.ry, faceYaw, 0.2); dancing = "free";
      if (now > st.until) { st.state = "leave"; st.until = now + 4; st.cooldown = now + 16; }
      break;
    }
    case "male_sex": {
      // Male stripper tops the patron. RIDE (female patron): he SITS on the couch and she
      // rides his lap (cowgirl/reverse) — mirror of the female-stripper hookup. Otherwise he
      // humps from BEHIND (male patron bent/kneeling, or female doggy). Then he spills + leaves.
      const a = sc.actLock;
      if (!a && now > sc.actGraceUntil) { endInsideAct(sc); st.state = "leave"; st.until = now + 4; st.cooldown = now + 16; break; } // patron left, after grace
      if (a?.mode === "ride") { // he sits, she rides (stepActLock drives her bounce)
        const s = STRIP_ROOM_SEATS[st.roomIdx ?? 0];
        n.pos.x = s.x; n.pos.z = s.z; n.ry = s.ry; // seated, facing out
        actY = floorBaseY(n.floor) - 0.45;          // sit him down on the couch
        actPose = "sit";
        stripperInsert = (1 - Math.abs(Math.sin(now * 6))) * 0.85; // deepest at the bottom of her bounce
      } else { // humped from behind
        const thrust = Math.sin(now * 8) * 0.16;
        const base = sc.actAnchor; // {x,z,ry} = stripper rest pose, facing the patron's back
        if (base) { n.pos.x = base.x + Math.sin(base.ry) * thrust; n.pos.z = base.z + Math.cos(base.ry) * thrust; n.ry = base.ry; }
        if (a?.mode === "knees") actY = floorBaseY(n.floor) - 0.4; // crouch behind a kneeling patron
        actPose = "thrust";
        stripperInsert = Math.max(0, Math.sin(now * 8)) * 0.85; // retract on the in-stroke (no clip-through)
      }
      sc.patronBulgeDepth = stripperInsert; // bulge the patron's body where he's inside them
      actMoan(sc, n, STUD_GRUNTS, now);
      sweatTarget = 0.9;
      if (!st.didSpill && now > st.until - 1.5) sc.cinemaZoom = Math.min(1, sc.cinemaZoom + dt * 2.2); // push-in toward the finish
      if (!st.didSpill && now > st.until) {
        st.didSpill = true;
        spillFromPenis(sc, penisPivotOf(n.jiggle), new THREE.Vector3(n.pos.x, floorBaseY(n.floor) + 1.0, n.pos.z), 0.4);
        st.climaxUntil = now + 1.7; sayBubble(sc, n, CLIMAX_M[Math.floor(Math.random() * CLIMAX_M.length)], 2);
        sc.cinemaShake = 1; sc.opts.onClimax?.();
        st.until = now + 1.6;
      } else if (st.didSpill && now > st.until) { endInsideAct(sc); sayBubble(sc, n, AFTERGLOW[Math.floor(Math.random() * AFTERGLOW.length)], 3); st.state = "leave"; st.until = now + 7; st.cooldown = now + 18; st.didSpill = false; st.cleanupUntil = now + 3; }
      break;
    }
    case "ask_private": {
      n.ry = lerpAngle(n.ry, faceYaw, 0.2); dancing = "free";
      if (!sameFloor || dp > 16 || now > st.until || sc.activeStripperOffer !== n) endStripperOffer(sc, n);
      break;
    }
    case "hookup": {
      // Player-driven sex: pick a position (cowgirl / reverse / doggy) and finish when ready.
      // Runs until the player taps Finish (or a long safety timeout). Patron stays hard.
      const pos = st.position ?? "ride";
      let depth: number;
      if (pos === "doggy") {
        // Patron STANDS behind (actLock "doggy"); she's bent over in front, facing away, and
        // rocks back onto him. If the lock was lost (player moved), bail out.
        const a = sc.actLock;
        if (!a || a.mode !== "doggy") { sc.patronArousalTarget = 0; endActControls(sc); st.state = "leave"; st.until = now + 3; st.cooldown = now + 12; break; }
        const rock = Math.max(0, Math.sin(now * 7)); // 0..1 back-stroke
        n.pos.x = a.x + Math.sin(a.ry) * (0.5 - rock * 0.12);
        n.pos.z = a.z + Math.cos(a.ry) * (0.5 - rock * 0.12);
        n.ry = a.ry;                                  // facing the same way as him → rear to him
        actPose = "bentover";
        depth = rock * 0.85;
      } else {
        // Seated ride — cowgirl (facing) or reverse (turned around). She bounces on his lap.
        const seat = sc.sitting;
        if (!seat) { sc.patronArousalTarget = 0; endActControls(sc); st.state = "leave"; st.until = now + 4; st.cooldown = now + 14; break; } // patron stood up
        n.pos.x = seat.x + Math.sin(seat.ry) * 0.16;
        n.pos.z = seat.z + Math.cos(seat.ry) * 0.16;
        n.ry = seat.ry + (pos === "reverse" ? 0 : Math.PI); // reverse faces away, cowgirl faces him
        actY = (seat.y ?? floorBaseY(n.floor)) - 0.18; // hips on his lap
        actBob = Math.abs(Math.sin(now * 6)) * 0.14;   // bounce
        dancing = "lap";
        depth = 1 - Math.abs(Math.sin(now * 6));       // deepest when she's down
      }
      sc.patronInsert = Math.min(0.85, depth);
      { const bg = bulgeFor(n); if (bg) { bg.belly.visible = true; const d = sc.patronInsert; bg.belly.scale.set(1.1 + d * 0.3, 0.85 + d * 0.25, 0.7 + d * 0.7); bg.belly.position.z = 0.2 + d * 0.06; } }
      actMoan(sc, n, RIDE_MOANS, now);
      sweatTarget = 0.9;
      sc.cinemaZoom = Math.min(0.6, sc.cinemaZoom + dt * 1.5);
      sc.patronArousalTarget = 1.2; // extra-hard → angles UP into her
      if (now > st.until) { // safety timeout → wrap up
        endActControls(sc); sc.activeStripperOffer = n; st.state = "ask_bj"; st.until = now + 20;
        sayBubble(sc, n, "Mmm… want me to spill mess? 💦", 4);
        sc.opts.onStripperOffer?.({ kind: "bj" });
      }
      break;
    }
    case "ask_bj": {
      const seat = sc.sitting;
      if (seat) { n.ry = seat.ry + Math.PI; n.pos.x = seat.x + Math.sin(seat.ry) * 0.7; n.pos.z = seat.z + Math.cos(seat.ry) * 0.7; }
      dancing = "free"; sc.patronArousalTarget = 1;
      if (!seat || now > st.until || sc.activeStripperOffer !== n) { sc.patronArousalTarget = 0; endStripperOffer(sc, n); }
      break;
    }
    case "bj": {
      // She kneels in front of the STANDING patron, up at his member, then he spills on her face.
      const a = sc.actLock;
      if (!a || a.mode !== "stand") { sc.patronArousalTarget = 0; endInsideAct(sc); st.state = "leave"; st.until = now + 4; st.cooldown = now + 14; break; } // patron moved off
      n.pos.x = a.x + Math.sin(a.ry) * 0.4;   // kneel just in front of him, facing up at him
      n.pos.z = a.z + Math.cos(a.ry) * 0.4;
      n.ry = a.ry + Math.PI;
      actY = floorBaseY(n.floor) - 0.45; // down on her knees; head bobs up at his standing member
      actPose = "kneel";
      sc.patronInsert = Math.min(0.9, 0.5 + 0.45 * Math.sin(n.phase * 6)); // deep as her head dips onto it
      { const bg = bulgeFor(n); if (bg) { bg.cheek.visible = true; bg.cheek.scale.setScalar(0.7 + sc.patronInsert * 1.0); } }
      actMoan(sc, n, BJ_MOANS, now);
      sweatTarget = 0.9;
      sc.cinemaZoom = Math.min(1, sc.cinemaZoom + dt * 2.2); // cinematic push-in toward the finish
      sc.patronArousalTarget = 1.2; // extra-hard → member angles UP to her kneeling face
      if (!st.didSpill && now > st.until) {
        st.didSpill = true;
        spillFromPenis(sc, penisPivotOf(sc.localJiggle), new THREE.Vector3(sc.pos.x, (sc.posY ?? 0) + 0.7, sc.pos.z), 0.2);
        st.climaxUntil = now + 1.7; sayBubble(sc, n, CLIMAX_F[Math.floor(Math.random() * CLIMAX_F.length)], 2); // his finish lands on her face → she reacts
        sc.cinemaShake = 1; sc.opts.onClimax?.();

        st.until = now + 1.8;
      } else if (st.didSpill && now > st.until) {
        endInsideAct(sc); sayBubble(sc, n, AFTERGLOW[Math.floor(Math.random() * AFTERGLOW.length)], 3); // release the standing patron
        st.state = "leave"; st.until = now + 7; st.cooldown = now + 18; st.didSpill = false; st.cleanupUntil = now + 3;
      }
      break;
    }
    case "leave": {
      if ((st.cleanupUntil ?? 0) > now) { // post-act wipe-off beat: stand + tidy up
        n.ry = lerpAngle(n.ry, faceYaw, 0.12); actPose = "cleanup";
        actMoan(sc, n, CLEANUP_LINES, now, 2.4);
      } else if (n.pos.z < -116 && st.roomIdx != null) {
        // Still inside a back room → glide OUT through the doorway (noClip) before
        // wandering, or she'd path toward her floor wander-box and wedge in a room corner.
        const r = STRIP_PRIVATE_ROOMS[st.roomIdx];
        const ex = st.exitStep ?? 0;
        const wp = ex === 0 ? r.door : r.stage;
        moving = stripperGoto(sc, n, wp.x, wp.z, 0.5, dt, true);
        if (!moving) st.exitStep = ex + 1;
      } else {
        st.exitStep = undefined;
        moving = stripperWander(sc, n, dt);
        if (now > st.until) st.state = "roam";
      }
      break;
    }
    default: { // "roam"
      moving = stripperWander(sc, n, dt);
      if (!moving) dancing = n.male ? null : "free"; // pause to dance (females)
      if (sameFloor && dp < 2.8 && !sc.engagedStripper && localPlayerApproachable(sc, n)
          && !rosterBusyByOther(sc, n.sid) // don't proposition a girl another player has
          && now > st.cooldown && !sc.playingStation && Math.random() < 0.03) {
        sc.activeStripperOffer = n; st.state = "offer"; st.until = now + 9;
        sc.opts.onStripperOffer?.({ kind: "lap" });
      }
    }
  }

  // Stuck recovery: if she should be moving but geometry is blocking her, repick a
  // wander target — or, while leading, shove on to the next door waypoint.
  if (moving) {
    st.stuckT = Math.hypot(n.pos.x - px, n.pos.z - pz) < n.speed * dt * 0.4 ? (st.stuckT ?? 0) + dt : 0;
    // While leading through the doorway, skip to the next waypoint FAST (0.5s) so the
    // leader funnels through instead of grinding on furniture / a wall corner.
    if ((st.stuckT ?? 0) > (st.state === "lead" ? 0.5 : 1.2)) {
      st.stuckT = 0;
      if (st.state === "lead") st.leadStep = Math.min(3, (st.leadStep ?? 0) + 1);
      else { n.target = npcs.npcPickTarget(sc, n); n.repath = 4; }
    }
  }

  // Single approacher: claim the global engaged slot while interacting; release it
  // once she's just roaming/leaving so the next stripper may approach.
  if (st.state === "roam" || st.state === "leave") {
    if (sc.engagedStripper === n) { sc.engagedStripper = null; sc.patronArousalTarget = 0; releaseStripper(sc); } // patron cools off once she's done
    if (st.privNude) { setSkirtHidden(n, false); st.privNude = false; } // restore the skirt
    // A promoted roamer is transient — once her act ends, tear down the local NPC; the
    // server frees the slot and the synced roster roamer takes back over.
    if (n.sid && n.sid === sc.engagedRoamerSid) { demoteRoamer(sc, n); return; }
  } else { sc.engagedStripper = n; claimStripper(sc, n); }

  if (n.bubble && n.greetUntil != null && now > n.greetUntil) clearBubble(sc, n);

  n.y = floorBaseY(n.floor);
  n.phase += dt * (moving ? 9 : 2.2);
  // Male member arousal is driven by the ENGAGEMENT STATE, not per-frame movement — so it
  // stays hard through the whole lap-dance/spill sequence instead of flickering soft every
  // time he steps to reposition. Fully hard for the spill finale. Idle/roam → ambient toggle.
  let arousal = -1;
  if (n.male) {
    const spike = Math.sin(now * 0.7 + n.phase * 1.3) > 0.84 ? 0.2 : 0; // occasional extra-hard throb
    const nearSpill = !st.didSpill && now > st.until - 1.5;             // about to bust → 120%
    switch (st.state) {
      case "spill": arousal = st.spillTarget === "face" ? 1.2 : nearSpill ? 1.2 : 1.0; break; // face BJ: stay extra-hard, member up at his kneeling mouth
      case "male_sex": arousal = (st.position === "ride" || st.position === "reverse") ? 1.2 : nearSpill ? 1.2 : 1.0; break; // seated ride: member up into her; else peaks before the spill
      case "ask_spill": arousal = 1.0 + spike; break;
      case "lap": arousal = 0.95 + spike; break;               // mid lap dance, occasional throb
      case "await_seat": case "lead": arousal = 0.7; break;    // moving into position, warming up
      case "offer": arousal = 0.45; break;
      default: arousal = -1;                                   // roam/leave → ambient soft↔hard
    }
  }
  stepJiggle(n.jiggle, n.phase, now, dt, arousal, stripperInsert);
  sweatSkin(n.group, sweatTarget, dt); // ease a sweaty sheen in/out with the act
  const bob = actY !== null ? actBob : (moving ? Math.abs(Math.sin(n.phase)) * 0.07 : 0);
  n.group.position.set(n.pos.x, (actY !== null ? actY : n.y) + bob, n.pos.z);
  n.group.rotation.y = n.ry;
  n.group.visible = npcs.npcVisible(sc, n);
  if (n.group.visible) {
    if (actPose === "kneel") poseKneel(n.group, n.phase);
    else if (actPose === "thrust") poseThrust(n.group, n.phase);
    else if (actPose === "bentover") poseBentOver(n.group, n.phase);
    else if (actPose === "sit") poseSit(n.group);
    else if (actPose === "cleanup") { // stand + wipe a hand across her face/chest
      clearDanceJoints(n.group); animateAvatar(n.group, n.phase, false);
      const P = n.group.userData.dancerParts as { rightArm: THREE.Object3D; head: THREE.Object3D } | undefined;
      if (P) { P.rightArm.rotation.set(-1.7, 0, 0.25 + Math.sin(now * 5) * 0.35); P.head.rotation.x = 0.12; }
    }
    else if (dancing === "lap") poseLapDance(n.group, n.phase, sc.beatPhase);
    else if (dancing === "free") poseFreestyle(n.group, n.phase, sc.beatPhase, st.amp, st.idleStyle);
    else { clearDanceJoints(n.group); animateAvatar(n.group, n.phase, moving); } // straighten any dance-bent elbows/knees first
    // Leading hand-in-hand: reach her RIGHT arm out to the side, toward the patron walking
    // alongside her (he's on her right; see stepBeingLed).
    if (st.state === "lead" && sc.beingLed) {
      const P = n.group.userData.dancerParts as { rightArm: THREE.Object3D } | undefined;
      if (P) P.rightArm.rotation.set(-0.1, 0, -1.15); // arm out to her right, hand toward his
    }
    // Climax: arch back, head tossed back, fast tremble — layered over whatever pose ran.
    if ((st.climaxUntil ?? 0) > now) {
      const P = n.group.userData.dancerParts as { torso: THREE.Object3D; head: THREE.Object3D } | undefined;
      if (P) { const tr = Math.sin(now * 28) * 0.04; P.torso.rotation.x += -0.22 + tr; P.torso.rotation.z += tr; P.head.rotation.x += -0.32; anchorHeadToTorso(P.head, P.torso.rotation.x); }
    }
  }
  // While she's performing FOR the player (engaged + stationary intimate state), frame HER
  // whole body (incl. genitals) instead of orbiting the player around the room.
  if (sc.engagedStripper === n) {
    switch (st.state) {
      case "lap": case "ask_spill": case "spill": case "ask_private": case "nude_dance":
      case "hookup": case "ask_bj": case "bj": case "male_sex":
        // Focus the CONTACT POINT between the two bodies (where the action is), biased a
        // touch toward her, so the close cam frames genitals/the join for any position.
        sc.actCam = { x: n.pos.x * 0.6 + sc.pos.x * 0.4, z: n.pos.z * 0.6 + sc.pos.z * 0.4, baseY: floorBaseY(n.floor) };
    }
  }
}

/** The player answers the active female stripper's Yes/No prompt (React → scene). */
export function answerStripperOffer(sc: CasinoScene, accept: boolean) {
  const n = sc.activeStripperOffer;
  if (!n || !n.strip) return;
  const st = n.strip; const now = sc.clock.getElapsedTime();
  sc.activeStripperOffer = null; sc.opts.onStripperOffer?.(null);
  if (st.state === "offer") {
    if (accept) {
      // Lap dance happens on a SEATED patron — if standing, send her to wait for them
      // to grab a seat first.
      if (sc.isSitting()) { st.state = "lap"; st.until = now + 22; sayBubble(sc, n, "Just for you 💋", 3); }
      else { st.state = "await_seat"; st.until = now + 25; sayBubble(sc, n, "Grab a seat first, baby 💋", 4); }
    } else {
      sayBubble(sc, n, ["Your loss 💅", "Maybe later 😘", "Suit yourself 💋"][Math.floor(Math.random() * 3)], 3);
      st.state = "leave"; st.until = now + 4; st.cooldown = now + 20;
    }
  } else if (st.state === "ask_follow") {
    if (accept) { // lead the patron to a room; she asks nude-vs-hookup once inside
      st.roomIdx = nearestPrivateRoomIdx(n); st.leadStep = 0;
      st.state = "lead"; st.until = now + 9999;
      sayBubble(sc, n, "This way, baby 💕", 4);
    } else { sayBubble(sc, n, "Another time 😉", 3); st.state = "leave"; st.until = now + 4; st.cooldown = now + 18; }
  } else if (st.state === "ask_bj") {
    if (accept) {
      // Stand the patron up for the BJ so his member is up at her kneeling face.
      if (sc.sitting) sc.stand();
      const s = STRIP_ROOM_SEATS[st.roomIdx ?? 0];
      sc.actLock = { x: s.x, z: s.z, ry: s.ry, mode: "stand" };
      sc.actGraceUntil = now + 1.4;
      st.state = "bj"; st.didSpill = false; st.until = now + 6; sc.patronArousalTarget = 1; sayBubble(sc, n, "Stand up for me 😋", 2);
    } else { sc.patronArousalTarget = 0; sayBubble(sc, n, "Tease 😏", 2); st.state = "leave"; st.until = now + 4; st.cooldown = now + 16; }
  }
}

/** Male stripper "spill mess" choice (React → scene). "inside" is charged $500 client-side
 *  BEFORE this is called (only reached if the charge succeeds). */
export function chooseSpill(sc: CasinoScene, target: "no" | "face" | "inside") {
  const n = sc.activeStripperOffer;
  if (!n || !n.strip || n.strip.state !== "ask_spill") return;
  const st = n.strip; const now = sc.clock.getElapsedTime();
  sc.activeStripperOffer = null; sc.opts.onStripperOffer?.(null);
  if (target === "no") { sayBubble(sc, n, "Suit yourself 😏", 2); st.state = "leave"; st.until = now + 4; st.cooldown = now + 16; return; }
  if (target === "face") {
    // Patron drops to their knees right in front of him, face at his member, then he spills.
    const fx = Math.sin(n.ry), fz = Math.cos(n.ry); // his facing (toward the patron)
    if (sc.sitting) sc.stand();
    sc.actLock = { x: n.pos.x + fx * 0.42, z: n.pos.z + fz * 0.42, ry: n.ry + Math.PI, mode: "kneel" };
    st.spillTarget = "face"; st.state = "spill"; st.didSpill = false; st.until = now + 3.5;
    sayBubble(sc, n, "On your knees 😈", 3); return;
  }
  // inside → lead the patron to a room, then the act there
  st.spillTarget = "ground"; st.roomIdx = nearestPrivateRoomIdx(n); st.leadStep = 0;
  st.state = "lead"; st.until = now + 9999; ensurePlayerNude(sc);
  sayBubble(sc, n, "Come to the back 😏", 3);
}

/** Female private-room choice (React → scene): leave / free nude dance / hook up ($500,
 *  charged client-side before this is called). */
export function choosePrivateAct(sc: CasinoScene, act: "no" | "nude" | "hookup") {
  const n = sc.activeStripperOffer;
  if (!n || !n.strip || n.strip.state !== "ask_private") return;
  const st = n.strip; const now = sc.clock.getElapsedTime();
  sc.activeStripperOffer = null; sc.opts.onStripperOffer?.(null);
  if (act === "no") { sayBubble(sc, n, "Maybe next time 😘", 2); st.state = "leave"; st.until = now + 4; st.cooldown = now + 16; return; }
  st.privNude = true; setSkirtHidden(n, true);
  if (act === "nude") { st.state = "nude_dance"; st.until = now + 16; sayBubble(sc, n, "Just for you 🔥", 3); return; }
  // hook up: seat the patron in the room, go hard, ride his lap
  ensurePlayerNude(sc);
  seatPlayerInRoom(sc, st.roomIdx ?? 0);
  st.state = "hookup"; st.until = now + 150; st.position = "ride"; sc.patronArousalTarget = 1; // long session; player drives + finishes
  sc.actGraceUntil = now + 1.4;
  emitActControls(sc, st);
  sayBubble(sc, n, "Come here, baby 🔥", 3);
}

/** Push the current act's position controls to the HUD. */
export function emitActControls(sc: CasinoScene, st: StripperState) {
  sc.opts.onActControls?.({
    positions: [
      { id: "ride", label: "Cowgirl 🤠" },
      { id: "reverse", label: "Reverse 🔄" },
      { id: "doggy", label: "Doggy 🐶" },
    ],
    current: st.position ?? "ride",
  });
}

export function endActControls(sc: CasinoScene) { sc.opts.onActControls?.(null); }

/** Player picks a sex position mid-act (React → scene). Re-seats / stands them as needed. */
export function setActPosition(sc: CasinoScene, id: "ride" | "reverse" | "doggy" | "seated" | "behind" | "knees") {
  const n = sc.engagedStripper;
  if (!n || !n.strip) return;
  const st = n.strip;
  if (st.position === id) return;
  const now = sc.clock.getElapsedTime();
  sc.actGraceUntil = now + 0.9; // don't let the position swap get cancelled by held input

  if (st.state === "male_sex") { // male stripper tops the patron — positions vary by patron sex
    st.position = id;
    const room = STRIP_PRIVATE_ROOMS[st.roomIdx ?? 0];
    const spot = room.inside;
    const ddx = Math.sign(room.door.x - spot.x), ddz = Math.sign(room.door.z - spot.z); // toward the door
    if (id === "doggy" || id === "behind" || id === "knees") {
      // Taken from behind. doggy/knees = on all fours (lower); behind = standing bent over.
      // Patron faces away from the door; the stripper presses up behind on the door side.
      if (sc.sitting) sc.stand();
      const lower = id !== "behind";
      const ry = Math.atan2(-ddx, -ddz);
      sc.actLock = { x: spot.x, z: spot.z, ry, mode: lower ? "knees" : "behind" };
      const off = lower ? 0.3 : 0.34;
      sc.actAnchor = { x: spot.x + ddx * off, z: spot.z + ddz * off, ry }; // behind them, facing their back
      n.pos.x = sc.actAnchor.x; n.pos.z = sc.actAnchor.z; n.ry = ry;
      sayBubble(sc, n, lower ? "On your knees 😈" : "Bend over for me 😈", 2);
    } else { // ride / reverse: HE sits on the couch, SHE rides his lap (mirror of the hookup)
      if (sc.sitting) sc.stand();
      const s = STRIP_ROOM_SEATS[st.roomIdx ?? 0];
      n.pos.x = s.x; n.pos.z = s.z; n.ry = s.ry;
      sc.actAnchor = { x: s.x, z: s.z, ry: s.ry };
      sc.actLock = { x: s.x + Math.sin(s.ry) * 0.12, z: s.z + Math.cos(s.ry) * 0.12, ry: id === "reverse" ? s.ry : s.ry + Math.PI, mode: "ride" };
      sayBubble(sc, n, id === "reverse" ? "Turn around for me 😏" : "Ride me 😏", 2);
    }
    sc.opts.onActControls?.(st.insideFemale
      ? { positions: [{ id: "ride", label: "Ride 🤠" }, { id: "reverse", label: "Reverse 🔄" }, { id: "doggy", label: "Doggy 🐶" }], current: id }
      : { positions: [{ id: "behind", label: "Standing 🧍" }, { id: "knees", label: "On knees 🍑" }], current: id });
    return;
  }

  if (st.state !== "hookup") return;
  st.position = id;
  if (id === "doggy") {
    if (sc.sitting) sc.stand(); // stand him up behind her
    const s = STRIP_ROOM_SEATS[st.roomIdx ?? 0];
    sc.actLock = { x: s.x + Math.sin(s.ry) * 0.18, z: s.z + Math.cos(s.ry) * 0.18, ry: s.ry, mode: "doggy" };
    sayBubble(sc, n, "Bend me over 😈", 2);
  } else {
    sc.actLock = null;
    seatPlayerInRoom(sc, st.roomIdx ?? 0); // back onto his lap
    sayBubble(sc, n, id === "reverse" ? "Turn around 😏" : "Ride you 🤠", 2);
  }
  emitActControls(sc, st);
}

/** Player taps Finish during a sex act (React → scene) → wrap up to the spill finale. */
export function finishAct(sc: CasinoScene) {
  const n = sc.engagedStripper;
  if (!n || !n.strip) return;
  const st = n.strip; const now = sc.clock.getElapsedTime();
  if (st.state === "hookup") {
    endActControls(sc); sc.actLock = null;
    seatPlayerInRoom(sc, st.roomIdx ?? 0); // sit him for the finish
    sc.activeStripperOffer = n; st.state = "ask_bj"; st.until = now + 20;
    sayBubble(sc, n, "Mmm… want me to spill mess? 💦", 4);
    sc.opts.onStripperOffer?.({ kind: "bj" });
  } else if (st.state === "male_sex") {
    endActControls(sc); st.until = now - 1; // forces the spill next frame
  }
}

/** Seat the patron on the room's couch (female hookup/BJ sequence). */
export function seatPlayerInRoom(sc: CasinoScene, roomIdx: number) {
  sc.sitting = STRIP_ROOM_SEATS[roomIdx] ?? STRIP_ROOM_SEATS[0];
  sc.actLock = null;
}

/** Position the male stripper + the patron for the "inside" act. A FEMALE patron is seated
 *  on the room couch and he presses in from the front (penis → hole, crouched to her
 *  height). A MALE patron is stood up + turned around and gets humped from behind. */
export function beginInsideAct(sc: CasinoScene, n: Npc, room: typeof STRIP_PRIVATE_ROOMS[number]) {
  const now = sc.clock.getElapsedTime();
  const st = n.strip!;
  const female = (sc.look.gender ?? "male") === "female";
  st.insideFemale = female;
  if (female) {
    // Mirror of the female-stripper hookup: HE sits on the couch, SHE rides his lap.
    st.position = "ride";
    ensurePlayerNude(sc);
    if (sc.sitting) sc.stand();
    const s = STRIP_ROOM_SEATS[st.roomIdx ?? 0];
    n.pos.x = s.x; n.pos.z = s.z; n.ry = s.ry; // stripper seated, facing out (toward the door)
    sc.actAnchor = { x: s.x, z: s.z, ry: s.ry };
    sc.actLock = { x: s.x + Math.sin(s.ry) * 0.12, z: s.z + Math.cos(s.ry) * 0.12, ry: s.ry + Math.PI, mode: "ride" }; // she straddles, facing him
    sayBubble(sc, n, "Come ride me 😏", 3);
  } else {
    // Male patron: stand him up, turned around; the stripper humps from right behind.
    st.position = "behind";
    const spot = room.inside;
    const ddx = Math.sign(room.door.x - spot.x), ddz = Math.sign(room.door.z - spot.z); // toward the door
    ensurePlayerNude(sc);
    sc.actLock = { x: spot.x, z: spot.z, ry: Math.atan2(-ddx, -ddz), mode: "behind" }; // faces away from the door
    const bx = spot.x + ddx * 0.32, bz = spot.z + ddz * 0.32; // pressed right up behind him
    sc.actAnchor = { x: bx, z: bz, ry: Math.atan2(-ddx, -ddz) };
    n.pos.x = bx; n.pos.z = bz; n.ry = sc.actAnchor.ry;
    sayBubble(sc, n, "Stand up and turn around, big guy 😏", 3);
  }
  st.state = "male_sex"; st.until = now + 150; st.didSpill = false; // long; player taps Finish to bust
  sc.actGraceUntil = now + 1.4; // don't let leftover follow-input cancel it instantly
  sc.opts.onActControls?.(female // female patron rides (cowgirl/reverse/doggy); male patron is taken from behind
    ? { positions: [{ id: "ride", label: "Ride 🤠" }, { id: "reverse", label: "Reverse 🔄" }, { id: "doggy", label: "Doggy 🐶" }], current: st.position ?? "ride" }
    : { positions: [{ id: "behind", label: "Standing 🧍" }, { id: "knees", label: "On knees 🍑" }], current: st.position ?? "behind" });
}

/** End the male "inside" act — release the patron + clear the anchor. */
export function endInsideAct(sc: CasinoScene) {
  sc.actLock = null; sc.actAnchor = null; sc.patronArousalTarget = 0; endActControls(sc);
  resetLocalPose(sc); // straighten the kneel/bent joints so he doesn't walk away still crouched
}

/** Zero the local avatar's posed joints (knees/legs/torso/head/arms) so a held act pose
 *  doesn't persist into the walk cycle (animateAvatar only drives limb pitch, not these). */
export function resetLocalPose(sc: CasinoScene) {
  const p = sc.avatar.userData.parts as (SeatedParts & { leftArm?: THREE.Object3D; rightArm?: THREE.Object3D }) | undefined;
  if (!p) return;
  p.leftLeg.rotation.set(0, 0, 0); p.rightLeg.rotation.set(0, 0, 0);
  p.leftKnee.rotation.x = 0; p.rightKnee.rotation.x = 0;
  p.torso.rotation.set(0, 0, 0); p.head.rotation.set(0, 0, 0);
  resetHeadAnchor(p.head); // park the head back on the neck after a kneel/bent act pose
  p.leftArm?.rotation.set(0, 0, 0); p.rightArm?.rotation.set(0, 0, 0);
}

/** Hold the patron in place + posed during an act that needs them STANDING/KNEELING:
 *  "behind" = bent over for the male "inside" act; "kneel" = on their knees in front of the
 *  stripper for a face spill. Movement input breaks out. */
export function stepActLock(sc: CasinoScene, dt: number) {
  const a = sc.actLock!;
  if (sc.hasMoveInput() && sc.clock.getElapsedTime() > sc.actGraceUntil) { endInsideAct(sc); return; } // patron moves → cancel (after grace)
  sc.pos.set(a.x, 0, a.z);
  const fy = floorBaseY(sc.currentFloor);
  const rideBounce = a.mode === "ride" ? -0.26 + Math.abs(Math.sin(sc.clock.getElapsedTime() * 6)) * 0.16 : 0; // bounce on his lap (lowest = deepest)
  const yOff = a.mode === "kneel" ? -0.5 : a.mode === "knees" ? -0.4 : a.mode === "ride" ? rideBounce : 0; // drop onto the knees / ride on the lap
  sc.posY = fy; sc.feetY = fy;
  sc.bodyYaw = a.ry; sc.prevBodyYaw = a.ry; sc.moving = false;
  sc.vel.x = 0; sc.vel.z = 0; sc.leanPitch = 0; sc.leanRoll = 0;
  sc.phase += dt * 1.4;
  sc.avatar.position.set(a.x, fy + yOff, a.z);
  sc.avatar.rotation.set(0, a.ry, 0);
  animateAvatar(sc.avatar, sc.phase, false);
  const parts = sc.avatar.userData.parts as (SeatedParts & { leftArm?: THREE.Object3D; rightArm?: THREE.Object3D }) | undefined;
  if (parts && a.mode === "behind") { // bent forward (hands-on-knees) so he's taken from behind
    parts.torso.rotation.x = 0.5;
    parts.leftLeg.rotation.x = -0.25; parts.rightLeg.rotation.x = -0.25;
    parts.leftKnee.rotation.x = 0.3; parts.rightKnee.rotation.x = 0.3;
  } else if (parts && a.mode === "kneel") { // on his knees, BOBBING up at the stripper's member
    const bob = Math.sin(sc.clock.getElapsedTime() * 7);
    parts.leftLeg.rotation.set(0.02, 0, 0.12); parts.rightLeg.rotation.set(0.02, 0, -0.12);
    parts.leftKnee.rotation.x = 2.0; parts.rightKnee.rotation.x = 2.0; // calves folded under
    parts.torso.rotation.x = 0.16;                                     // slight lean, head does the work
    parts.head.rotation.x = -0.4 + bob * 0.28;                         // gaze up + bob onto it (sucking)
    if (parts.leftArm && parts.rightArm) { parts.leftArm.rotation.set(-1.5, 0, 0.16); parts.rightArm.rotation.set(-1.5, 0, -0.16); } // hands up holding it
  } else if (parts && a.mode === "doggy") { // standing, thrusting into her from behind
    const thr = Math.sin(sc.clock.getElapsedTime() * 7) * 0.05;
    parts.torso.rotation.x = 0.18 + thr;
    if (parts.leftArm && parts.rightArm) { parts.leftArm.rotation.set(-0.7, 0, 0.42); parts.rightArm.rotation.set(-0.7, 0, -0.42); } // grip her hips
  } else if (parts && a.mode === "knees") { // on all fours, taken from behind
    parts.torso.rotation.x = 1.0; parts.head.rotation.x = -0.5; // chest down, head up
    parts.leftLeg.rotation.x = -0.1; parts.rightLeg.rotation.x = -0.1;
    parts.leftKnee.rotation.x = 1.7; parts.rightKnee.rotation.x = 1.7; // kneeling
    if (parts.leftArm && parts.rightArm) { parts.leftArm.rotation.set(0.2, 0, 0.12); parts.rightArm.rotation.set(0.2, 0, -0.12); } // hands to the floor
  } else if (parts && a.mode === "ride") { // straddling + bouncing on the seated stripper's lap
    parts.leftLeg.rotation.set(-0.55, 0, 0.5); parts.rightLeg.rotation.set(-0.55, 0, -0.5); // wide straddle, thighs up
    parts.leftKnee.rotation.x = 1.25; parts.rightKnee.rotation.x = 1.25; // shins tucked down beside him
    parts.torso.rotation.x = 0.12;
    if (parts.leftArm && parts.rightArm) { parts.leftArm.rotation.set(-1.3, 0, 0.3); parts.rightArm.rotation.set(-1.3, 0, -0.3); } // arms up on his shoulders
  }
  // Keep the head glued to the torso for any leaned pose (behind/knees fold it hard); a
  // no-op for upright modes (torso.x≈0 → head parks at its default neck position).
  if (parts) anchorHeadToTorso(parts.head, parts.torso.rotation.x);
  // "stand" = receiving a BJ — just stand upright (animateAvatar idle already handles it).
  sc.patronArousalTarget = (a.mode === "behind" || a.mode === "stand") ? 1 : a.mode === "doggy" ? 1.2 : 0; // hard while active/taken/serviced
  camera.updateCamera(sc, false);
}

/** Show/hide a female stripper's skirt (nude dance toggles it off). */
export function setSkirtHidden(n: Npc, hidden: boolean) {
  n.group.traverse((o) => { if (o.userData.skirt) o.visible = !hidden; });
}

/** Find the tagged penis pivot inside a jiggle-bit list (male stripper or local patron). */
export function penisPivotOf(jiggle?: THREE.Object3D[]): THREE.Object3D | undefined {
  if (jiggle) for (const m of jiggle) if (m.userData.penis) return m;
  return undefined;
}

/** Fire the cartoonish "spill mess" burst from a penis pivot's TIP, shooting out along
 *  the shaft's WORLD direction (base→tip) so it leaves the end, not the base — then arcs
 *  under gravity. `aimUp` lifts the arc (e.g. toward a face). Particles allocated once
 *  here (not per frame) and animated in stepSpillFx; shared geo/mat. */
export function spillFromPenis(sc: CasinoScene, penisPivot: THREE.Object3D | undefined, fallback: THREE.Vector3, aimUp = 0.6) {
  const o = new THREE.Vector3();
  const dir = new THREE.Vector3(0, 0, 1);
  if (penisPivot) {
    const tip = (penisPivot.userData.tip as THREE.Object3D) ?? penisPivot;
    tip.getWorldPosition(o);
    const base = new THREE.Vector3(); penisPivot.getWorldPosition(base);
    dir.copy(o).sub(base);
    if (dir.lengthSq() < 1e-6) dir.set(0, 0, 1);
    dir.normalize();
  } else o.copy(fallback);
  if (sc.spillFx) { sc.scene.remove(sc.spillFx.group); sc.spillFx = null; } // clear any prior burst
  const group = new THREE.Group();
  const parts: { m: THREE.Mesh; vx: number; vy: number; vz: number }[] = [];
  for (let i = 0; i < 14; i++) {
    const m = new THREE.Mesh(SPILL_GEO, SPILL_MAT);
    m.position.copy(o);
    const sp = 2.0 + Math.random() * 1.6;
    parts.push({
      m,
      vx: dir.x * sp + (Math.random() - 0.5) * 0.7,
      vy: dir.y * sp + aimUp + Math.random() * 0.6,
      vz: dir.z * sp + (Math.random() - 0.5) * 0.7,
    });
    group.add(m);
  }
  sc.scene.add(group);
  sc.spillFx = { group, parts, until: sc.clock.getElapsedTime() + 1.6 };
}

export function stepSpillFx(sc: CasinoScene, dt: number) {
  const fx = sc.spillFx;
  if (!fx) return;
  for (const p of fx.parts) {
    p.vy -= 6.5 * dt; // gravity (cartoonish)
    p.m.position.x += p.vx * dt; p.m.position.y += p.vy * dt; p.m.position.z += p.vz * dt;
  }
  if (sc.clock.getElapsedTime() > fx.until) { sc.scene.remove(fx.group); sc.spillFx = null; } // shared geo/mat — don't dispose
}

/** Player-initiated dance from the male stripper they're standing next to. He comes
 *  over and performs; prefers the patron seated (orients to the seat) but will dance
 *  for a standing player too since they asked. */
export function requestStripperDance(sc: CasinoScene) {
  const n = sc.nearStripperNpc;
  if (!n || !n.strip || !n.male) return;
  if (sc.engagedStripper && sc.engagedStripper !== n) return; // someone's already on the player
  const now = sc.clock.getElapsedTime();
  if (n.strip.state === "lap") return;
  sc.engagedStripper = n;
  n.strip.state = "lap"; n.strip.until = now + 22;
  sayBubble(sc, n, sc.isSitting() ? "For you 😏" : "Take a seat, big spender 😏", 3);
}

export function updateStripClub(sc: CasinoScene) {
  const inClub = sc.currentFloor === 0 && sc.pos.x > 11 && sc.pos.x < 44 && sc.pos.z > -146 && sc.pos.z < -99;
  if (inClub !== sc.inStripClub) { sc.inStripClub = inClub; sc.opts.onStripClub?.(inClub); }
}

export function updateNearStripper(sc: CasinoScene) {
  let near: Npc | null = null; let best = 1.8;
  const localIsFemale = (sc.look.gender ?? "male") === "female";
  // The manual "ask for a dance" prompt is only for the male stripper + a MALE-avatar
  // patron (female patrons get auto-approached), and only when nobody's engaged.
  if (!localIsFemale && !sc.engagedStripper) {
    for (const n of sc.npcs) {
      if (n.kind !== "stripper" || !n.male || n.floor !== sc.currentFloor) continue;
      if (n.strip && n.strip.state !== "roam") continue; // busy
      if (rosterBusyByOther(sc, n.sid)) continue; // another player has him
      const d = Math.hypot(sc.pos.x - n.pos.x, sc.pos.z - n.pos.z);
      if (d < best && !sc.wallBetween(n.pos.x, n.pos.z)) { best = d; near = n; }
    }
  }
  sc.nearStripperNpc = near;
  const flag = near != null;
  if (flag !== sc.nearStripperFlag) { sc.nearStripperFlag = flag; sc.opts.onNearStripper?.(flag); }
}

/** Build the broadcast ActPose for whatever the local player is doing with their
 *  engaged stripper, or null. Reads the existing engagedStripper + StripperState —
 *  no new state machine. Other clients render a partner stripper from sc. */
export function localAct(sc: CasinoScene): ActPose | null {
  const n = sc.engagedStripper;
  if (!n || !n.sid || !n.strip) return null;
  const st = n.strip;
  let kind: ActPose["kind"] = null;
  switch (st.state) {
    case "lap": case "await_seat": case "ask_follow": kind = "lap"; break;
    case "ask_spill": case "spill": kind = "spill"; break;
    case "hookup": case "ask_private": kind = "hookup"; break;
    case "ask_bj": case "bj": kind = "bj"; break;
    case "male_sex": kind = "male_sex"; break;
    case "nude_dance": kind = "nude"; break;
    default: return null; // roam / lead / leave → nothing to show
  }
  return {
    sid: n.sid, kind,
    room: st.roomIdx ?? null,
    pos: st.position ?? null,
    nude: !!st.privNude || !!n.male,
    phase: round2(sc.actPhase),
  };
}

/** Drive the local male patron's member every frame: ease hardness toward its target
 *  (snaps up for an act, lingers ~18s on the way back to soft) so it never freezes hard. */
export function stepPatron(sc: CasinoScene, dt: number) {
  // Ease arousal toward its target every frame (so the CLOTHED bulge can react too).
  const tgt = sc.patronArousalTarget;
  if (tgt >= sc.patronArousal) sc.patronArousal = Math.min(tgt, sc.patronArousal + dt * 4);
  // Drop fast for throbs (1.2→1.0) but linger ~18s only when fully releasing (act over).
  else sc.patronArousal = Math.max(tgt, sc.patronArousal - dt * (tgt <= 0.02 ? 1 / 18 : 2));
  // Clothed + male → tent the pants bulge with arousal (grows as he gets turned on).
  if (!sc.localJiggle) {
    const b = sc.localClothedBulge, bs = b?.userData.baseScale as THREE.Vector3 | undefined;
    if (b && bs) { const a = sc.patronArousal; b.scale.set(bs.x * (1 + a * 0.45), bs.y * (1 + a * 0.55), bs.z * (1 + a * 1.1)); b.position.z = 0.13 + a * 0.04; }
    return;
  }
  stepJiggle(sc.localJiggle, sc.phase, sc.clock.getElapsedTime(), dt, sc.patronArousal, sc.patronInsert);
  sc.patronInsert = 0; // consumed — the female act re-sets it each frame while penetrating
  // Receiver bulge on the PLAYER's body when the stripper is inside them (male "inside" act).
  const lb = localBulge(sc);
  if (lb) { const d = sc.patronBulgeDepth; lb.visible = d > 0.02; lb.scale.set(1.1 + d * 0.3, 0.85 + d * 0.25, 0.7 + d * 0.7); lb.position.z = 0.2 + d * 0.06; }
  sc.patronBulgeDepth = 0; // consumed — male_sex re-sets it each frame while inside the patron
  sweatSkin(sc.avatar, Math.max(0, Math.min(1, (sc.patronArousal - 0.3) / 0.7)), dt); // sweaty when aroused
}

/** Lazily build (+cache) the player's own belly bulge, hidden by default. Rebuilt with the
 *  avatar (a nudity rebuild clears userData), so it always matches the current body. */
export function localBulge(sc: CasinoScene): THREE.Mesh | null {
  let b = sc.avatar.userData.localBulge as THREE.Mesh | undefined;
  if (b) return b;
  const parts = sc.avatar.userData.parts as { torso?: THREE.Object3D; torsoMesh?: THREE.Mesh; skinColor?: number } | undefined;
  if (!parts?.torso) return null;
  // As in bulgeFor: never put the shared vertex-colour body material on this plain
  // sphere (no colour attribute) — fall back to a skin-tone material instead.
  const tm = parts.torsoMesh?.material as THREE.MeshStandardMaterial | undefined;
  const skin: THREE.Material = tm && !tm.vertexColors ? tm : new THREE.MeshStandardMaterial({ color: parts.skinColor ?? 0xd6a06b, roughness: 0.7 });
  b = new THREE.Mesh(new THREE.SphereGeometry(0.12, 10, 8), skin);
  b.scale.set(1.1, 0.85, 0.7); b.position.set(0, -0.26, 0.2); b.visible = false;
  parts.torso.add(b); sc.avatar.userData.localBulge = b; return b;
}

/** Auto-walk the patron ALONGSIDE the leading stripper (hand in hand) to the back room —
 *  fully scripted end-to-end, no player input needed. Returns true (took over this frame). */
export function stepBeingLed(sc: CasinoScene, dt: number): boolean {
  const l = sc.beingLed!;
  // Walk on her RIGHT, level with her, facing her travel direction.
  const tx = l.sx + Math.cos(l.sry) * 0.5, tz = l.sz - Math.sin(l.sry) * 0.5;
  const dx = tx - sc.pos.x, dz = tz - sc.pos.z;
  const fy = floorBaseY(sc.currentFloor);
  sc.pos.x += dx * Math.min(1, dt * 7); sc.pos.z += dz * Math.min(1, dt * 7); // glide alongside her
  sc.posY = fy; sc.feetY = fy;
  sc.bodyYaw = lerpAngle(sc.bodyYaw, l.sry, 0.25); sc.prevBodyYaw = sc.bodyYaw;
  sc.moving = true; sc.vel.x = 0; sc.vel.z = 0; sc.leanPitch = 0; sc.leanRoll = 0;
  sc.phase += dt * 8;
  sc.avatar.position.set(sc.pos.x, fy, sc.pos.z);
  sc.avatar.rotation.set(0, sc.bodyYaw, 0);
  animateAvatar(sc.avatar, sc.phase, true);
  const ap = sc.avatar.userData.parts as { leftArm?: THREE.Object3D } | undefined;
  if (ap?.leftArm) ap.leftArm.rotation.set(-0.1, 0, 1.15); // his inner (left) arm out toward her hand
  camera.updateCamera(sc, false);
  return true;
}

/** Turn nearby local NPC heads toward a REAL player's open-floor lap-dance show, so
 *  the club visibly reacts to other players' performances. Visual only — no hype/tip. */
export function gawkAtRemoteShow(sc: CasinoScene) {
  let sx = 0, sz = 0, found = false;
  for (const rec of sc.remotes.values()) {
    if (rec.floor !== 0 || !rec.act || rec.act.kind !== "lap" || rec.act.room !== null) continue;
    sx = rec.group.position.x; sz = rec.group.position.z; found = true; break;
  }
  if (!found) return;
  for (const n of sc.npcs) {
    if (n.kind || n.seated || n.floor !== 0 || n.climb) continue;
    const dx = sx - n.pos.x, dz = sz - n.pos.z;
    if (Math.hypot(dx, dz) > 9) continue;
    n.ry = lerpAngle(n.ry, Math.atan2(dx, dz), 0.06);
    n.group.rotation.y = n.ry;
  }
}

/** Diff the server-driven roaming strippers (kind:"roam") from the snapshot — build/
 *  update an avatar per roamer at the broadcast position. Hidden while engaged (the
 *  engaging client renders the act). Topless, like the strip-club girls. */
export function applyRoamers(sc: CasinoScene, strippers: StripperRec[]) {
  const seen = new Set<string>();
  for (const s of strippers) {
    if (s.kind !== "roam") continue;
    seen.add(s.sid);
    const look = normalizeLook(s.look); look.nude = true; // roamers are topless
    const lookKey = `${look.skin}.${look.hair}.${look.gender}.${round2(look.breastSize ?? 0.5)}`;
    let rec = sc.roamers.get(s.sid);
    if (!rec || rec.lookKey !== lookKey) {
      if (rec) { sc.scene.remove(rec.group); disposeGroup(rec.group); }
      const group = buildAvatar(look, { shadows: false });
      group.position.set(s.x, floorBaseY(s.floor ?? 0), s.z);
      const jiggle = addToplessExtras(group, SKINS[look.skin ?? 0]?.color ?? 0xd6a06b, false, true, look);
      sc.scene.add(group);
      rec = { group, jiggle, target: new THREE.Vector3(s.x, 0, s.z), targetRy: s.ry,
        anim: s.anim ?? "idle", floor: s.floor ?? 0, baseY: floorBaseY(s.floor ?? 0), phase: 0, sid: s.sid, lookKey };
      sc.roamers.set(s.sid, rec);
    }
    rec.target.set(s.x, 0, s.z);
    rec.targetRy = s.ry;
    rec.anim = s.anim ?? "idle";
    rec.floor = s.floor ?? 0;
    // Hide her while another player has her (or while WE have her promoted to a local
    // act NPC) — the act render owns her then.
    const hidden = rosterBusyByOther(sc, s.sid) || s.sid === sc.engagedRoamerSid;
    rec.group.visible = !hidden && rec.floor === sc.currentFloor;
  }
  for (const [sid, rec] of sc.roamers) {
    if (!seen.has(sid)) { sc.scene.remove(rec.group); disposeGroup(rec.group); sc.roamers.delete(sid); }
  }
}

/** Per-frame render of the server-driven roaming strippers: smooth toward the broadcast
 *  position/facing, walk/idle cycle, floor-cull, jiggle. The server owns where she IS. */
export function stepRoamers(sc: CasinoScene, dt: number) {
  const a = 1 - Math.pow(0.0018, dt);
  const now = sc.clock.getElapsedTime();
  for (const rec of sc.roamers.values()) {
    rec.group.position.x += (rec.target.x - rec.group.position.x) * a;
    rec.group.position.z += (rec.target.z - rec.group.position.z) * a;
    rec.group.rotation.y = lerpAngle(rec.group.rotation.y, rec.targetRy, a);
    const walking = rec.anim === "walk";
    rec.phase += dt * (walking ? 9 : 2.2);
    const bob = walking ? Math.abs(Math.sin(rec.phase)) * 0.06 : 0;
    rec.group.position.y = floorBaseY(rec.floor) + bob;
    // Hide while engaged (the act render owns her) or off the player's floor.
    const hidden = rosterBusyByOther(sc, rec.sid) || rec.sid === sc.engagedRoamerSid;
    rec.group.visible = !hidden && rec.floor === sc.currentFloor;
    if (!rec.group.visible) continue;
    animateAvatar(rec.group, rec.phase, walking);
    stepJiggle(rec.jiggle, rec.phase, now, dt, 0.2);
  }
}

/** Force the local avatar nude (for a paid act) so the anatomy is visible. */
export function ensurePlayerNude(sc: CasinoScene) {
  if (!sc.look.nude) { sc.look.nude = true; rebuildLocalAvatar(sc); }
}

/** Strip-club nudity toggle (any patron can go nude). Rebuilds the local avatar. */
export function setLocalNude(sc: CasinoScene, nude: boolean) {
  if ((sc.look.nude ?? false) === nude) return;
  sc.look.nude = nude;
  rebuildLocalAvatar(sc);
}

export function isLocalNude(sc: CasinoScene): boolean { return !!sc.look.nude; }

export function rebuildLocalAvatar(sc: CasinoScene) {
  sc.scene.remove(sc.avatar);
  disposeGroup(sc.avatar); // takes any attached chat balloon with it
  sc.localChatSprite = undefined;
  sc.avatar = sc.makeLocalAvatar();
  sc.avatar.position.copy(sc.pos);
  sc.avatar.rotation.y = sc.bodyYaw;
  sc.scene.add(sc.avatar);
}
