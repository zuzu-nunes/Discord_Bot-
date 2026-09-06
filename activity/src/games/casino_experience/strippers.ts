// Strip-club dancers — articulated humanoid avatars that actually dance. They reuse
// the shared procedural rig from avatars.ts (buildAvatar / userData.parts), so the
// limbs rotate at the shoulder / elbow / hip / knee PIVOTS instead of translating
// rigid meshes. Motion is beat-locked to the nightclub BPM (see stepNightclub /
// beatPhase in scene.ts) with a per-instance phase offset + an amplitude variance so
// no two dancers move identically, across several styles (pole / sway / floor / hype /
// hips), plus a lap-dance grind used by the interactive floor strippers.
//
// The joint posing lives in poseDance(), shared by the stage Dancer entities
// (stepDancer) AND by the roaming stripper NPCs in scene.ts (poseFreestyle /
// poseLapDance), so the variance/quality is identical everywhere. No asset files —
// the body is the same primitive rig the rest of the crowd uses. Bare-skin treatment
// (addToplessExtras) and the jiggle bits are applied by the scene at the call site.
import * as THREE from "three";
import { buildAvatar, anchorHeadToTorso, resetHeadAnchor } from "./avatars";
import type { AvatarLook } from "./types";

export type DanceStyle = "pole" | "sway" | "floor" | "hype" | "hips";

// The subset of buildAvatar's userData.parts we drive, plus the arm elbow pivots
// (the leg knee pivots are already exposed as left/rightKnee).
interface DancerParts {
  head: THREE.Object3D;
  torso: THREE.Object3D;
  leftArm: THREE.Object3D;
  rightArm: THREE.Object3D;
  leftLeg: THREE.Object3D;
  rightLeg: THREE.Object3D;
  leftElbow: THREE.Object3D;
  rightElbow: THREE.Object3D;
  leftKnee: THREE.Object3D;
  rightKnee: THREE.Object3D;
}

export interface Dancer {
  group: THREE.Group;
  parts: DancerParts;        // cached joint refs (no per-frame userData lookups)
  phase: number;             // per-instance phase offset (radians) so they desync
  style: DanceStyle;
  amp: number;               // per-dancer amplitude variance (~0.85–1.2)
  spin: number;              // rad/s orbit speed for the pole dancer; 0 = dance in place
  baseRy: number;
  baseY: number;             // floor/stage height the bob is added on top of
  x: number; z: number;
  turn: number;              // accumulated slow body turn (so she twirls/faces around)
  turnRate: number;          // rad/s turn speed (per-dancer, signed)
  poleX: number; poleZ: number; // pole world position the pole dancer orbits
  orbitRadius: number;       // >0 → orbit the pole; 0 → dance in place
  orbitAngle: number;        // accumulated orbit angle (radians)
  jiggle?: THREE.Object3D[]; // secondary-motion bits (chest etc.) — set by the scene
}

/** Kept for call-site compatibility: the dancers are now fully procedural, so there's
 *  nothing to load — this resolves immediately (the scene still awaits it before it
 *  drops dancers in, and re-checks `disposed` after, for the StrictMode/HMR remount). */
export function ensureStripperModels(): Promise<void> {
  return Promise.resolve();
}

const RAW_PARTS = ["head", "torso", "leftArm", "rightArm", "leftLeg", "rightLeg", "leftKnee", "rightKnee"] as const;
type RawParts = Record<(typeof RAW_PARTS)[number], THREE.Object3D>;

/** Build the cached joint refs (incl. the arm elbow pivots) from an avatar's
 *  userData.parts. */
function buildDancerParts(p: RawParts): DancerParts {
  return {
    head: p.head, torso: p.torso,
    leftArm: p.leftArm, rightArm: p.rightArm,
    leftLeg: p.leftLeg, rightLeg: p.rightLeg,
    leftElbow: p.leftArm.userData.knee as THREE.Object3D,   // buildLimb names the elbow "knee"
    rightElbow: p.rightArm.userData.knee as THREE.Object3D,
    leftKnee: p.leftKnee, rightKnee: p.rightKnee,
  };
}

/** Lazily cache the joint refs on a plain avatar group (NPC strippers) so the
 *  per-frame pose helpers don't re-walk userData or allocate. */
function dancerPartsOf(group: THREE.Group): DancerParts | null {
  let P = group.userData.dancerParts as DancerParts | undefined;
  if (P) return P;
  const p = group.userData.parts as RawParts | undefined;
  if (!p) return null;
  P = buildDancerParts(p);
  group.userData.dancerParts = P;
  return P;
}

/** Build an articulated dancer from the shared avatar rig, posed for a given style. */
export function makeDancer(opts: {
  look: Partial<AvatarLook>;
  x: number; z: number; ry: number;
  style: DanceStyle;
  amp?: number;
  spin?: number;
  pole?: { x: number; z: number; radius: number }; // pole dancer: orbit this point
}): Dancer {
  const group = buildAvatar(opts.look, { shadows: false }); // indoors → no contact shadow
  group.position.set(opts.x, 0, opts.z);
  group.rotation.y = opts.ry;
  const parts = buildDancerParts(group.userData.parts as RawParts);
  group.userData.dancerParts = parts; // share the cache with the NPC pose helpers
  return {
    group, parts, style: opts.style, amp: opts.amp ?? (0.85 + Math.random() * 0.35),
    spin: opts.spin ?? 0,
    phase: Math.random() * Math.PI * 2, baseRy: opts.ry, baseY: 0,
    x: opts.x, z: opts.z,
    turn: 0, turnRate: (0.18 + Math.random() * 0.32) * (Math.random() < 0.5 ? 1 : -1),
    poleX: opts.pole?.x ?? opts.x, poleZ: opts.pole?.z ?? opts.z,
    orbitRadius: opts.pole?.radius ?? 0, orbitAngle: Math.random() * Math.PI * 2,
  };
}

/**
 * Pose ONLY the limb joints for a dance `style` at beat-locked angle `b`. `amp`
 * scales the dynamic range so dancers vary. Never touches group.position/rotation
 * (callers own world placement + the vertical bob). No allocations.
 */
function poseDance(P: DancerParts, b: number, style: string, amp: number): void {
  resetHeadAnchor(P.head); // dances keep the torso upright → head at its default neck spot
  const s = Math.sin(b);
  const c = Math.cos(b);
  switch (style) {
    case "pole": {
      // Grip an (implied) pole overhead — hands converge on the centreline, back
      // arched, one leg lifting & bending. (stepDancer drives the orbit + bob.)
      P.leftArm.rotation.x = -2.3 + s * 0.1; P.leftArm.rotation.z = -0.22;
      P.rightArm.rotation.x = -2.0 - s * 0.1; P.rightArm.rotation.z = 0.22;
      P.leftElbow.rotation.x = 0.2; P.rightElbow.rotation.x = 0.3;
      P.torso.rotation.x = -0.12 + s * 0.05; P.torso.rotation.z = c * 0.12; P.torso.rotation.y = 0;
      P.head.rotation.x = -0.15; P.head.rotation.y = 0; P.head.rotation.z = c * 0.08;
      const lift = (Math.sin(b * 0.5) + 1) * 0.5;
      P.rightLeg.rotation.x = -0.1 - lift * 0.4; P.rightLeg.rotation.z = -0.22;
      P.rightKnee.rotation.x = 0.3 + lift * 0.7;
      P.leftLeg.rotation.x = 0.06; P.leftLeg.rotation.z = 0; P.leftKnee.rotation.x = 0.12;
      break;
    }
    case "floor": {
      // Low grounded groove: deep knee dips, forward lean, big hip sway.
      const dip = (1 - Math.cos(b)) * 0.5;
      P.leftKnee.rotation.x = 0.4 + dip * 0.6; P.rightKnee.rotation.x = 0.4 + dip * 0.6;
      P.leftLeg.rotation.x = -0.25 - dip * 0.2; P.leftLeg.rotation.z = 0.12;
      P.rightLeg.rotation.x = -0.25 - dip * 0.2; P.rightLeg.rotation.z = -0.12;
      P.torso.rotation.z = s * 0.2 * amp; P.torso.rotation.y = c * 0.14; P.torso.rotation.x = 0.12;
      P.leftArm.rotation.x = -0.5 + s * 0.4 * amp; P.leftArm.rotation.z = 0.25;
      P.rightArm.rotation.x = -0.5 - s * 0.4 * amp; P.rightArm.rotation.z = -0.25;
      P.leftElbow.rotation.x = 0.7; P.rightElbow.rotation.x = 0.7;
      P.head.rotation.x = 0.12; P.head.rotation.y = 0; P.head.rotation.z = -s * 0.1;
      break;
    }
    case "hype": {
      // High-energy: hands thrown up overhead, double-time bounce, big stomps.
      const s2 = Math.sin(b * 2);
      P.leftArm.rotation.x = -2.7 + s2 * 0.25 * amp; P.leftArm.rotation.z = 0.35 + s * 0.2;
      P.rightArm.rotation.x = -2.7 - s2 * 0.25 * amp; P.rightArm.rotation.z = -0.35 + s * 0.2;
      P.leftElbow.rotation.x = 0.35 + Math.max(0, s2) * 0.4;
      P.rightElbow.rotation.x = 0.35 + Math.max(0, -s2) * 0.4;
      P.leftLeg.rotation.x = Math.max(0, s) * 0.35 * amp; P.leftLeg.rotation.z = 0.06;
      P.rightLeg.rotation.x = Math.max(0, -s) * 0.35 * amp; P.rightLeg.rotation.z = -0.06;
      P.leftKnee.rotation.x = 0.1 + Math.max(0, s) * 0.45; P.rightKnee.rotation.x = 0.1 + Math.max(0, -s) * 0.45;
      P.torso.rotation.x = 0.03; P.torso.rotation.y = s * 0.1; P.torso.rotation.z = 0;
      P.head.rotation.x = 0; P.head.rotation.y = 0; P.head.rotation.z = s2 * 0.12;
      break;
    }
    case "hips": {
      // Hip-roll focus: big figure-8 pelvis, hands tracing the waist, slow & sultry.
      P.torso.rotation.z = s * 0.24 * amp; P.torso.rotation.x = c * 0.12; P.torso.rotation.y = s * 0.08;
      P.leftKnee.rotation.x = 0.18 + Math.max(0, s) * 0.4; P.rightKnee.rotation.x = 0.18 + Math.max(0, -s) * 0.4;
      P.leftLeg.rotation.x = -0.05; P.leftLeg.rotation.z = 0.1;
      P.rightLeg.rotation.x = -0.05; P.rightLeg.rotation.z = -0.1;
      P.leftArm.rotation.x = -0.9 + s * 0.2; P.leftArm.rotation.z = 0.4;
      P.rightArm.rotation.x = -0.9 - s * 0.2; P.rightArm.rotation.z = -0.4;
      P.leftElbow.rotation.x = 1.1; P.rightElbow.rotation.x = 1.1; // hands up at the waist
      P.head.rotation.x = 0; P.head.rotation.y = c * 0.12; P.head.rotation.z = -s * 0.12;
      break;
    }
    case "lap": {
      // Seated lap dance facing the patron (+Z — the NPC is turned to face the seat):
      // a WIDE straddle over their lap, leaning IN toward them with a slow hip grind,
      // hands resting on their shoulders and rising toward her own hair on the offbeat.
      // (Reads as a lap dance, not a forward twerk — she faces and leans toward them.)
      P.leftLeg.rotation.x = -0.15; P.leftLeg.rotation.z = 0.42; P.leftKnee.rotation.x = 0.5;   // wide straddle stance
      P.rightLeg.rotation.x = -0.15; P.rightLeg.rotation.z = -0.42; P.rightKnee.rotation.x = 0.5;
      P.torso.rotation.x = 0.24 + s * 0.16 * amp; // lean toward the patron + grind on the beat
      P.torso.rotation.z = c * 0.16; P.torso.rotation.y = s * 0.12;
      const reach = -1.45 - Math.max(0, c) * 0.85; // hands on shoulders → rise toward her hair as c climbs
      P.leftArm.rotation.x = reach; P.leftArm.rotation.z = 0.3;
      P.rightArm.rotation.x = reach; P.rightArm.rotation.z = -0.3;
      P.leftElbow.rotation.x = 0.7; P.rightElbow.rotation.x = 0.7;
      P.head.rotation.x = 0.12 + s * 0.06; P.head.rotation.y = 0; P.head.rotation.z = c * 0.14;
      break;
    }
    default: { // "sway" — upright club dance, arms overhead, S-curve hip sway
      P.torso.rotation.z = s * 0.17 * amp; P.torso.rotation.y = s * 0.13; P.torso.rotation.x = 0.02 + Math.abs(c) * 0.03;
      P.leftKnee.rotation.x = 0.08 + Math.max(0, s) * 0.55; P.rightKnee.rotation.x = 0.08 + Math.max(0, -s) * 0.55;
      P.leftLeg.rotation.x = -0.05 + Math.max(0, s) * 0.18; P.leftLeg.rotation.z = 0.07;
      P.rightLeg.rotation.x = -0.05 + Math.max(0, -s) * 0.18; P.rightLeg.rotation.z = -0.07;
      P.leftArm.rotation.x = -2.5 + s * 0.25 * amp; P.leftArm.rotation.z = 0.3 + s * 0.18;
      P.rightArm.rotation.x = -2.5 - s * 0.25 * amp; P.rightArm.rotation.z = -0.3 + s * 0.18;
      P.leftElbow.rotation.x = 0.5 + Math.max(0, s) * 0.3; P.rightElbow.rotation.x = 0.5 + Math.max(0, -s) * 0.3;
      P.head.rotation.x = 0; P.head.rotation.y = s * 0.1; P.head.rotation.z = -s * 0.13;
      break;
    }
  }
  // Anatomical clamp. The limb rig is SHARED between arms and legs, so a positive pivot
  // rotation bends a knee correctly (calf swings back) but an elbow the WRONG way (forearm
  // backward = "broken arm"). Elbows flex the opposite direction from knees, so the poses
  // author elbow bend as a positive amount and we apply it NEGATED — forearm always forward.
  P.leftElbow.rotation.x = -THREE.MathUtils.clamp(Math.abs(P.leftElbow.rotation.x), 0.02, 2.6);
  P.rightElbow.rotation.x = -THREE.MathUtils.clamp(Math.abs(P.rightElbow.rotation.x), 0.02, 2.6);
  P.leftKnee.rotation.x = THREE.MathUtils.clamp(P.leftKnee.rotation.x, 0, 2.6);
  P.rightKnee.rotation.x = THREE.MathUtils.clamp(P.rightKnee.rotation.x, 0, 2.6);
}

/** Per-frame stage-dancer update: world placement (orbit / sway turn / bob) + the
 *  beat-locked joint pose. No allocations. */
export function stepDancer(d: Dancer, dt: number, beatPhase: number): void {
  const b = beatPhase * Math.PI * 2 + d.phase; // continuous, beat-locked, per-dancer
  const s2 = Math.sin(b * 2);
  d.turn += dt * d.turnRate; // slow continuous body turn so she twirls / faces around

  if (d.style === "pole") {
    if (d.orbitRadius > 0) {
      d.orbitAngle += d.spin * dt;
      d.group.position.x = d.poleX + Math.cos(d.orbitAngle) * d.orbitRadius;
      d.group.position.z = d.poleZ + Math.sin(d.orbitAngle) * d.orbitRadius;
      d.group.rotation.y = Math.atan2(-Math.cos(d.orbitAngle), -Math.sin(d.orbitAngle)); // face the pole
    } else {
      d.group.rotation.y += d.spin * dt; // no pole: spin in place
    }
    d.group.position.y = d.baseY + Math.abs(s2) * 0.03;
  } else if (d.style === "floor") {
    d.group.rotation.y = d.baseRy + d.turn + Math.sin(b) * 0.25;
    const dip = (1 - Math.cos(b)) * 0.5;
    d.group.position.y = d.baseY - dip * 0.12 + Math.abs(s2) * 0.02;
  } else {
    d.group.rotation.y = d.baseRy + d.turn + Math.sin(b) * 0.18;
    d.group.position.y = d.baseY + Math.abs(s2) * (d.style === "hype" ? 0.06 : 0.035);
  }

  // Amplitude "breathes" over time so the loop never reads as a tight repeat.
  poseDance(d.parts, b, d.style, d.amp * (1 + 0.16 * Math.sin(d.turn * 1.7)));

  // Secondary motion: wobble the bare-skin jiggle bits the scene attached (if any).
  if (d.jiggle) for (const m of d.jiggle) m.position.y = (m.userData.by ?? 0) + Math.sin(b + (m.userData.ph ?? 0)) * 0.05;
}

/** Beat-locked freestyle dance posed onto a plain avatar group (roaming stripper NPCs
 *  dancing in place). Callers own world position/facing + the bob. No allocations. */
export function poseFreestyle(group: THREE.Group, phase: number, beatPhase: number, amp = 1, style: DanceStyle = "sway"): void {
  const P = dancerPartsOf(group);
  if (!P) return;
  poseDance(P, beatPhase * Math.PI * 2 + phase, style, amp);
}

/** Beat-locked lap-dance grind posed onto a plain avatar group, facing +Z (toward
 *  the seated/standing target the NPC has turned to face). No allocations. */
export function poseLapDance(group: THREE.Group, phase: number, beatPhase: number): void {
  const P = dancerPartsOf(group);
  if (!P) return;
  poseDance(P, beatPhase * Math.PI * 2 + phase, "lap", 1);
}

/** Kneeling oral pose: calves folded under (kneeling), torso leaning toward the lap, head
 *  bobbing on the rhythm, hands resting forward. The caller lowers the group to knee height. */
export function poseKneel(group: THREE.Group, phase: number): void {
  const P = dancerPartsOf(group);
  if (!P) return;
  const bob = Math.sin(phase * 7); // suck rhythm
  // Up on her knees, facing a STANDING partner. The torso stays nearly UPRIGHT — the head and
  // torso are separate root children, so a big spine lean would tear the head off the neck.
  // Instead the HEAD tilts up to his member and bobs; the arms reach up to hold it.
  P.leftLeg.rotation.set(0.02, 0, 0.12); P.rightLeg.rotation.set(0.02, 0, -0.12);
  P.leftKnee.rotation.x = 2.0; P.rightKnee.rotation.x = 2.0;             // calves folded under = kneeling
  P.torso.rotation.set(0.16, 0, 0);                                      // only a slight forward lean
  P.head.rotation.set(-0.4 + bob * 0.28, 0, 0);                          // gaze UP at his member, bobbing on it
  P.leftArm.rotation.set(-1.5, 0, 0.16); P.rightArm.rotation.set(-1.5, 0, -0.16); // hands up holding his shaft/hips
  P.leftElbow.rotation.x = -0.7; P.rightElbow.rotation.x = -0.7;
  anchorHeadToTorso(P.head, P.torso.rotation.x); // keep the head glued to the (leaned) neck
}

/** Seated pose (the male stripper sitting on the couch while the patron rides his lap):
 *  thighs forward, shins down (L-shaped sit), leaning back a hair, hands resting/ gripping. */
export function poseSit(group: THREE.Group): void {
  const P = dancerPartsOf(group);
  if (!P) return;
  P.leftLeg.rotation.set(-1.45, 0, 0.14); P.rightLeg.rotation.set(-1.45, 0, -0.14);
  P.leftKnee.rotation.x = 1.5; P.rightKnee.rotation.x = 1.5;
  P.torso.rotation.set(-0.05, 0, 0); P.head.rotation.set(0, 0, 0);
  P.leftArm.rotation.set(-0.25, 0, 0.35); P.rightArm.rotation.set(-0.25, 0, -0.35); // hands up on her hips
  P.leftElbow.rotation.x = -0.5; P.rightElbow.rotation.x = -0.5;
  anchorHeadToTorso(P.head, P.torso.rotation.x);
}

/** Standing thrust/hump pose (male "inside" act): slight forward lean + a subtle rock, hands
 *  reaching forward to grip. The thrust travel itself is the caller moving the group. */
export function poseThrust(group: THREE.Group, phase: number): void {
  const P = dancerPartsOf(group);
  if (!P) return;
  const h = Math.sin(phase * 7);
  P.leftLeg.rotation.set(-0.05, 0, 0.08); P.rightLeg.rotation.set(-0.05, 0, -0.08);
  P.leftKnee.rotation.x = 0.16; P.rightKnee.rotation.x = 0.16;
  P.torso.rotation.set(0.26 + h * 0.07, 0, 0);                          // lean in + rock with the thrust
  P.head.rotation.set(0.12, 0, 0);
  // Reach down + forward and bend the elbows in so the hands land on the partner's hips
  // (gripping) rather than floating out in front.
  P.leftArm.rotation.set(-0.8, 0, 0.45); P.rightArm.rotation.set(-0.8, 0, -0.45);
  P.leftElbow.rotation.x = -0.95; P.rightElbow.rotation.x = -0.95;
  anchorHeadToTorso(P.head, P.torso.rotation.x);
}

/** Bent-over "doggy" pose: legs near-straight, torso folded forward at the hips, hands
 *  hanging toward the knees. (A true all-fours reads broken on this rig because the arms
 *  pivot from the root, not the torso — so we keep her standing + bent.) */
export function poseBentOver(group: THREE.Group, phase: number): void {
  const P = dancerPartsOf(group);
  if (!P) return;
  const rock = Math.sin(phase * 7) * 0.04;
  P.torso.rotation.set(1.05 + rock, 0, 0);                              // fold forward at the hips
  P.head.rotation.set(-0.55, 0, 0);                                     // look up/ahead
  P.leftLeg.rotation.set(0.12, 0, 0.1); P.rightLeg.rotation.set(0.12, 0, -0.1);
  P.leftKnee.rotation.x = 0.28; P.rightKnee.rotation.x = 0.28;          // a slight bend in the legs
  P.leftArm.rotation.set(0.25, 0, 0.16); P.rightArm.rotation.set(0.25, 0, -0.16); // hands toward the knees
  P.leftElbow.rotation.x = -0.3; P.rightElbow.rotation.x = -0.3;
  anchorHeadToTorso(P.head, P.torso.rotation.x); // folded forward → head rides down onto the neck
}

/** Straighten the elbow/knee pivots a dance pose bent — animateAvatar (the walk/idle
 *  cycle) doesn't touch those, so call this before reverting a former dancer to
 *  walking or they'd keep frozen bent limbs. No-op if the group never danced. */
export function clearDanceJoints(group: THREE.Group): void {
  const P = group.userData.dancerParts as DancerParts | undefined;
  if (!P) return;
  P.leftElbow.rotation.x = 0; P.rightElbow.rotation.x = 0;
  P.leftKnee.rotation.x = 0; P.rightKnee.rotation.x = 0;
  // animateAvatar's walk/idle only drives limb PITCH (rotation.x) + torso/head YAW. It
  // never touches limb ROLL (z), torso pitch, or arm pitch — so a dance pose's leg splay
  // (crossed/straddled legs), arm flare, forward lean, or head/torso z-tilt would persist
  // into walking as a weird gait or "broken neck". Zero them all so a former dancer walks
  // normally. (Leg/arm pitch is fine — animateAvatar overwrites it every frame.)
  P.leftLeg.rotation.z = 0; P.rightLeg.rotation.z = 0;
  P.leftArm.rotation.z = 0; P.rightArm.rotation.z = 0;
  P.torso.rotation.x = 0; P.torso.rotation.z = 0;
  P.head.rotation.z = 0; P.head.rotation.x = 0;
  resetHeadAnchor(P.head); // a former kneel/bent-over pose slid the head down the neck — park it back
}
