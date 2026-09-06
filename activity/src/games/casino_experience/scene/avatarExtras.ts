// Avatar add-ons: emote poses, the drink/drug vice props, the cocktail tray, and
// the adult-content body extras layered onto a built avatar.

import * as THREE from "three";
import { maleAnatomy, femaleAnatomy } from "../avatars";
import type { AvatarLook } from "../types";

export const EMOTES: { id: string; emoji: string; name: string }[] = [
  { id: "wave", emoji: "👋", name: "Wave" },
  { id: "dance", emoji: "🕺", name: "Dance" },
  { id: "clap", emoji: "👏", name: "Clap" },
  { id: "cheer", emoji: "🙌", name: "Cheer" },
  { id: "bow", emoji: "🙇", name: "Bow" },
];
export const EMOTE_DUR = 6;
export const IDLE_GESTURES = ["wave", "clap", "cheer", "dance"]; // crowd fidgets while loitering

export interface PoseParts { head: THREE.Object3D; torso: THREE.Object3D; leftArm: THREE.Object3D; rightArm: THREE.Object3D }
/** Pose an avatar for an emote at absolute time `t` (applied AFTER animateAvatar,
 *  which resets arm roll each frame). */
export function applyEmotePose(parts: PoseParts, id: string, t: number) {
  const { head, torso, leftArm, rightArm } = parts;
  const s = Math.sin(t * 6), s2 = Math.sin(t * 6 + 1);
  switch (id) {
    case "wave": rightArm.rotation.z = -2.5; rightArm.rotation.x = 0.4 * s; break;
    case "dance":
      leftArm.rotation.z = 1.7 + 0.5 * s; rightArm.rotation.z = -1.7 - 0.5 * s2;
      torso.rotation.y = 0.18 * Math.sin(t * 4); break;
    case "clap":
      leftArm.rotation.x = -1.4; rightArm.rotation.x = -1.4;
      leftArm.rotation.z = 0.45 - 0.3 * Math.abs(s); rightArm.rotation.z = -0.45 + 0.3 * Math.abs(s); break;
    case "cheer": { const up = 2.4 + 0.3 * Math.abs(s); leftArm.rotation.z = up; rightArm.rotation.z = -up; break; }
    case "bow": torso.rotation.x = 0.85; head.rotation.x = 0.4; break;
  }
}

export function makeViceProp(kind: "drink" | "drug"): THREE.Mesh {
  const prop = kind === "drink"
    ? new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.07, 0.18, 10),
        new THREE.MeshStandardMaterial({ color: 0xffcf73, transparent: true, opacity: 0.85, roughness: 0.3 }))
    : new THREE.Mesh(new THREE.CylinderGeometry(0.022, 0.022, 0.2, 8),
        new THREE.MeshStandardMaterial({ color: 0xf2f2ea, emissive: 0xff5a1a, emissiveIntensity: 0.8 }));
  prop.position.set(0, -0.62, 0.05); // at the hand (arm pivots at the shoulder)
  return prop;
}

/** A small speech bubble sprite (canvas text) floated above an NPC. */
/** Greedy word-wrap into at most `maxLines` lines for the canvas context `g`. Any words that
 *  don't fit get dumped onto the final line (the caller shrinks the font until it fits). */

export function addHookerExtras(group: THREE.Group, male = false): THREE.Object3D[] {
  const parts = group.userData.parts as { head: THREE.Object3D; torso: THREE.Mesh } | undefined;
  if (!parts) return [];
  const jiggle: THREE.Object3D[] = [];
  if (male) {
    // Tight pants with a slight bulge (for the ladies).
    const bulge = new THREE.Mesh(new THREE.SphereGeometry(0.1, 10, 8),
      new THREE.MeshStandardMaterial({ color: 0x222a40, roughness: 0.7 }));
    bulge.position.set(0, -0.62, 0.16); bulge.userData.by = -0.62; bulge.userData.ph = 0;
    parts.torso.add(bulge); jiggle.push(bulge);
    return jiggle;
  }
  const skirt = new THREE.Mesh(new THREE.ConeGeometry(0.4, 0.5, 14, 1, true),
    new THREE.MeshStandardMaterial({ color: 0xff2b8b, roughness: 0.6 }));
  skirt.position.set(0, -0.5, 0); parts.torso.add(skirt);
  const tail = new THREE.Mesh(new THREE.CapsuleGeometry(0.06, 0.42, 4, 8),
    new THREE.MeshStandardMaterial({ color: 0x2a1a10, roughness: 0.85 }));
  tail.position.set(0, -0.05, -0.24); tail.userData.by = -0.05; tail.userData.ph = 0;
  parts.head.add(tail); jiggle.push(tail);
  for (let i = 0; i < 2; i++) {
    const ch = new THREE.Mesh(new THREE.SphereGeometry(0.12, 10, 8), parts.torso.material as THREE.Material);
    ch.position.set(i === 0 ? -0.12 : 0.12, 0.05, 0.16);
    ch.userData.by = 0.05; ch.userData.ph = i * 0.7;
    parts.torso.add(ch); jiggle.push(ch);
  }
  return jiggle;
}

/** Bare-skin treatment for strip-club dancers. Recolours the actual torso meshes to
 *  skin (the torso is a GROUP — the shirt colour lives on torsoMesh/chest), then adds
 *  the anatomy: bare breasts for the women (+ a fitted mini-skirt for partial nudity), and
 *  full nudity with visible genitalia for the man. Jiggle bits wobble in stepNpc. */
// Penis pivot rest angles (radians, about the groin root). The shaft hangs along the
// pivot's local -Y, so 0 = straight down; NEGATIVE leans the tip forward (+Z). SOFT is a
// short forward-down droop (drapes over the sack); HARD swings forward & slightly up.
// Eased between by hardness `h` in stepJiggle (which also scales size).
export const SOFT_PENIS_ANGLE = -0.5;   // short forward-down droop (flaccid)
export const HARD_PENIS_ANGLE = -1.6;   // raised forward / slightly up (erect, 100%)
export const EXTRA_PENIS_ANGLE = -2.1;  // extra-hard (>100%): stands up steeply + the tip curves up

export function addToplessExtras(group: THREE.Group, skinColor: number, male = false, nude = false, look?: Partial<AvatarLook> | null): THREE.Object3D[] {
  const p = group.userData.parts as {
    torso: THREE.Object3D; torsoMesh?: THREE.Mesh; chest?: THREE.Mesh; hips?: THREE.Mesh;
    leftLeg?: THREE.Object3D; rightLeg?: THREE.Object3D;
  } | undefined;
  if (!p?.torsoMesh) return [];
  const skin = new THREE.MeshStandardMaterial({ color: skinColor, roughness: 0.7, metalness: 0.02 });
  p.torsoMesh.material = skin;                 // bare chest/back (was the shirt colour)
  if (p.chest) p.chest.material = skin;
  // Hide the clothed bulge / chest shaping — the real anatomy below replaces it.
  group.traverse((o) => { if (o.userData.bulge) o.visible = false; });
  const jiggle: THREE.Object3D[] = [];
  const bump = (m: THREE.Object3D, by: number, ph: number) => { m.userData.by = by; m.userData.ph = ph; p.torso.add(m); jiggle.push(m); };
  if (male) {
    // Fully nude: bare hips + legs (no clothes) and visible genitalia, sized from the
    // sliders — longer/girthier penis + bigger balls that hang lower (and swing: see stepJiggle).
    if (p.hips) p.hips.material = skin;
    for (const leg of [p.leftLeg, p.rightLeg]) leg?.traverse((o) => { if ((o as THREE.Mesh).isMesh) (o as THREE.Mesh).material = skin; });
    const { len, rad, ball } = maleAnatomy(look);
    // Shaft AND sack each hang from a PIVOT fixed at the groin (raised onto the pelvis so
    // they read as attached). They ONLY rotate — never translate — so the gait swing can't
    // pull them off the body: the base stays put while the lower part swings. The sack
    // hangs BELOW the (short, soft) shaft; both grow / raise with arousal (see stepJiggle).
    const groinY = -0.43 - (ball - 0.085) * 0.5; // a touch lower for a bigger sack
    // Sack: pivot at the groin, sphere hanging just below so the TOP is the anchor point.
    const balls = new THREE.Group(); balls.position.set(0, groinY, 0.11);
    const ballMesh = new THREE.Mesh(new THREE.SphereGeometry(ball, 10, 8), skin);
    ballMesh.scale.set(1, 0.82, 0.88); ballMesh.position.y = -(ball * 0.7); // top overlaps the groin (attached), bottom hangs below the shaft
    balls.add(ballMesh);
    balls.userData.balls = true; balls.userData.ballMesh = ballMesh; balls.userData.bmy = ballMesh.position.y; balls.userData.h = 0;
    // Shaft: pivot at the groin (just forward of the sack), capsule hanging down from it.
    const penis = new THREE.Group(); penis.position.set(0, groinY + 0.02, 0.16);
    // ONE continuous shaft with an INTERNAL hinge: two same-radius capsules that share a
    // sphere "knuckle" at the joint and OVERLAP into it, so it reads as a single cohesive
    // shaft that simply flexes (curving up when extra-hard) — not two detached segments.
    const mainLen = len * 0.55, tipLen = len * 0.45;
    const hingeY = -(mainLen + rad); // joint sits inside the main shaft's lower cap → caps overlap
    const shaft = new THREE.Mesh(new THREE.CapsuleGeometry(rad, mainLen, 6, 12), skin);
    shaft.position.y = -(mainLen / 2 + rad); penis.add(shaft); // base cap at the pivot; drapes down
    const knuckle = new THREE.Mesh(new THREE.SphereGeometry(rad * 1.03, 12, 10), skin); // fills the flex point
    knuckle.position.y = hingeY; penis.add(knuckle);
    const tipJoint = new THREE.Object3D(); tipJoint.position.y = hingeY; penis.add(tipJoint);
    const tipMesh = new THREE.Mesh(new THREE.CapsuleGeometry(rad, tipLen, 6, 12), skin);
    tipMesh.position.y = -(tipLen / 2); tipJoint.add(tipMesh); // top cap pokes UP into the knuckle → seamless
    const tip = new THREE.Object3D(); tip.position.y = -(tipLen + rad); tipJoint.add(tip); // spill emits here
    penis.userData.tip = tip; penis.userData.tipJoint = tipJoint;
    penis.rotation.x = SOFT_PENIS_ANGLE; penis.scale.set(0.85, 0.5, 0.85); // start soft (short/thin)
    penis.userData.penis = true; penis.userData.hard = false; penis.userData.h = 0;
    penis.userData.nextToggle = 5 + Math.random() * 12; // ambient soft↔hard toggle in stepJiggle
    p.torso.add(balls); p.torso.add(penis); jiggle.push(balls, penis);
  } else {
    // FEMALE: topless + BARE LEGS (stripper). Recolour hips + legs to skin so when the
    // mini-skirt is hidden (paid nude dance) the body is actually nude, not pants-clad.
    if (p.hips) p.hips.material = skin;
    for (const leg of [p.leftLeg, p.rightLeg]) leg?.traverse((o) => { if ((o as THREE.Mesh).isMesh) (o as THREE.Mesh).material = skin; });
    if (!nude) {
      // A fitted mini-skirt — snug at the hip waistband, flaring to a WIDE mid-thigh hem
      // so the upper legs stay inside it through the full dance range (hip sway, knee
      // bends, leg lifts) without poking through. DoubleSide so the open cylinder's
      // inside isn't backface-culled. Tagged so a paid nude dance can hide it → fully nude.
      const skirt = new THREE.Mesh(
        new THREE.CylinderGeometry(0.31, 0.54, 0.44, 20, 1, true),
        new THREE.MeshStandardMaterial({ color: 0x141019, roughness: 0.5, metalness: 0.1, side: THREE.DoubleSide }),
      );
      skirt.position.set(0, -0.56, 0); skirt.userData.skirt = true; p.torso.add(skirt);
    }
    const { breast: breastR, hole: holeR } = femaleAnatomy(look);
    for (let i = 0; i < 2; i++) {
      const breast = new THREE.Mesh(new THREE.SphereGeometry(breastR, 12, 10), skin);
      breast.position.set(i === 0 ? -0.13 : 0.13, 0.04, 0.16);
      bump(breast, 0.04, i * 0.7);
    }
    // Crotch "hole" — a small dark cleft RECESSED into the lower-front of the pelvis,
    // angled to face down-forward between the legs. Always present (hidden behind the
    // skirt when worn) so hiding the skirt reveals it. Scales with looseness.
    const hole = new THREE.Mesh(new THREE.CylinderGeometry(holeR, holeR * 0.6, 0.06, 10),
      new THREE.MeshStandardMaterial({ color: 0x2a1018, roughness: 0.85 }));
    hole.rotation.x = 2.0; hole.position.set(0, -0.47, 0.12); p.torso.add(hole);
  }
  return jiggle;
}

/** A drinks tray with three foamy beers, carried forward on the right hand
 *  (the waitress's right arm is posed to hold it level — see stepNpc). */
export function makeTray(): THREE.Group {
  const tray = new THREE.Group();
  tray.position.set(0.26, 1.22, 0.5);
  const plate = new THREE.Mesh(new THREE.CylinderGeometry(0.32, 0.32, 0.04, 16),
    new THREE.MeshStandardMaterial({ color: 0x9a9aa2, metalness: 0.6, roughness: 0.4 }));
  tray.add(plate);
  for (const [mx, mz] of [[-0.14, -0.1], [0.14, -0.1], [0, 0.16]] as const) {
    const mug = new THREE.Mesh(new THREE.CylinderGeometry(0.07, 0.06, 0.18, 10),
      new THREE.MeshStandardMaterial({ color: 0xffcf73, transparent: true, opacity: 0.85, roughness: 0.3 }));
    mug.position.set(mx, 0.11, mz); tray.add(mug);
    const foam = new THREE.Mesh(new THREE.CylinderGeometry(0.07, 0.07, 0.03, 10),
      new THREE.MeshStandardMaterial({ color: 0xfff4e0 }));
    foam.position.set(mx, 0.21, mz); tray.add(foam);
  }
  return tray;
}

