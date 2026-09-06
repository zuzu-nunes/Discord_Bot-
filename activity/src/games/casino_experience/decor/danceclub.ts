import * as THREE from "three";
import { buildAvatar } from "../avatars";
import { addSlabWithHoles, makeStaticSign } from "../building";
import { BUILD_H, CLUB, floorBaseY } from "../layout";
import { DARK_WOOD, GLOSS_TOP, WOOD, emissive } from "./materials";
import { makeCoffeeTable, makeCouch, makeStool } from "./props";
import { makeSpeaker } from "./skylounge";
import { AddCollider } from "./types";
import { makeBackBar } from "./wing";

// ── East DANCE CLUB annex: 4 dark neon levels (one per casino floor), each with
//    a stage + DJ, a lit dance floor, colored lights, a bar, and dancers ──
export const CLUB_NAMES = ["🪩 NEON UNDERGROUND", "🪩 PULSE", "🪩 SKYBOX", "🪩 CLOUD NINE"];

export function buildDanceClub(scene: THREE.Scene, addCollider: AddCollider): void {
  const g = new THREE.Group();
  const c = CLUB;
  const cw = c.maxX - c.minX, cd = c.maxZ - c.minZ;
  const ccx = (c.minX + c.maxX) / 2, ccz = (c.minZ + c.maxZ) / 2;
  const floorMat = new THREE.MeshStandardMaterial({ color: 0x0a0a12, roughness: 0.35, metalness: 0.5 });
  const wallMat = new THREE.MeshStandardMaterial({ color: 0x0b0b15, roughness: 0.9 });
  const ceilMat = new THREE.MeshStandardMaterial({ color: 0x05050a, roughness: 1 });
  const tileCols = [0xff2bd0, 0x2bd0ff, 0x2bff7a, 0xffd23b, 0x8b5bff, 0xff4f6a];

  const clubRect = { minX: c.minX, maxX: c.maxX, minZ: c.minZ, maxZ: c.maxZ };
  const LFT = { minX: 45, maxX: 51, minZ: -8, maxZ: -2 }; // club lift footprint

  for (let F = 0; F <= 3; F++) {
    const by = floorBaseY(F);
    // Dark floor + ceiling, punched where the club lift passes through.
    addSlabWithHoles(scene, clubRect, by + 0.02, floorMat, true, F > 0 ? [LFT] : []);
    addSlabWithHoles(scene, clubRect, by + BUILD_H - 0.5, ceilMat, false, F < 3 ? [LFT] : []);
    // Outer shell walls (E / N / S; the W side is the casino wall with the door).
    const wallH = BUILD_H - 0.1;
    const eWall = new THREE.Mesh(new THREE.BoxGeometry(0.4, wallH, cd), wallMat); eWall.position.set(c.maxX, by + wallH / 2, ccz);
    const nWall = new THREE.Mesh(new THREE.BoxGeometry(cw, wallH, 0.4), wallMat); nWall.position.set(ccx, by + wallH / 2, c.maxZ);
    const sWall = new THREE.Mesh(new THREE.BoxGeometry(cw, wallH, 0.4), wallMat); sWall.position.set(ccx, by + wallH / 2, c.minZ);
    g.add(eWall, nWall, sWall);
    addCollider(c.maxX - 0.2, c.maxX + 0.2, c.minZ, c.maxZ, F);
    addCollider(c.minX, c.maxX, c.maxZ - 0.2, c.maxZ + 0.2, F);
    addCollider(c.minX, c.maxX, c.minZ - 0.2, c.minZ + 0.2, F);

    // Dance floor rect (x 52..60.4, z -30..-9) is left CLEAR here — the ANIMATED
    // RGB disco tiles + beat-synced spotlight cones are built per level by
    // building.buildNightclub (relocated from the back wrestling-ring room).
    // Colored disco lights (3/floor) + mirror ball.
    for (const [lx, lz, col] of [[55, -14, 0xff2bd0], [58, -22, 0x2bd0ff], [54, -26, 0x2bff7a]] as const) {
      const dl = new THREE.PointLight(col, 0.7, 16, 2); dl.position.set(lx, by + 5.6, lz); g.add(dl);
    }
    const ceilUnder = by + BUILD_H - 0.5;
    const ball = new THREE.Mesh(new THREE.SphereGeometry(0.5, 16, 12),
      new THREE.MeshStandardMaterial({ color: 0xcfd3dc, metalness: 1, roughness: 0.15, emissive: 0x222233, emissiveIntensity: 0.5 }));
    ball.position.set(56, by + 7.0, -18);
    const ballRod = new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.03, Math.max(0.2, ceilUnder - (by + 7.5)), 6), DARK_WOOD);
    ballRod.position.set(56, (by + 7.5 + ceilUnder) / 2, -18);
    g.add(ball, ballRod);

    // Stage against the east wall (x=64): platform, DJ booth + DJ, big screen, beams.
    const stage = new THREE.Mesh(new THREE.BoxGeometry(4, 0.5, 10), new THREE.MeshStandardMaterial({ color: 0x14141c, roughness: 0.6 }));
    stage.position.set(62, by + 0.25, -21); g.add(stage);
    addCollider(60, 64, -26, -16, F);
    const booth = new THREE.Mesh(new THREE.BoxGeometry(0.6, 1.0, 2.6), new THREE.MeshStandardMaterial({ color: 0x101018, roughness: 0.5, emissive: tileCols[F % tileCols.length], emissiveIntensity: 0.25 }));
    booth.position.set(62, by + 1.0, -21); g.add(booth);
    const dj = buildAvatar({ skin: 3, shirt: 0, hat: 5 }, { shadows: false }); dj.position.set(63, by + 0.5, -21); dj.rotation.y = -Math.PI / 2; g.add(dj);
    const screen = new THREE.Mesh(new THREE.PlaneGeometry(6, 3.2), emissive(tileCols[F % tileCols.length], 0.5));
    screen.position.set(63.55, by + 4.3, -21); screen.rotation.y = -Math.PI / 2; g.add(screen); // off the wall face
    // (Static stage beams removed — the animated RGB spotlight cones from
    // buildNightclub cover the floor now.)
    g.add(makeSpeaker(59, by, -16), makeSpeaker(59, by, -26));

    // Club BAR against the north wall (z=8) — sells drinks (see BAR_ZONES).
    // Counter pulled SOUTH (front) to open a walkable strip behind it (counter
    // back ≈6.7 → back-bar front ≈7.35) for the roaming bartender NPC (scene
    // BARTENDERS — the collider stays solid; bartenders skip collision).
    const barCx = 57, barLen = 10;
    const front = new THREE.Mesh(new THREE.BoxGeometry(barLen, 1.1, 1.4), WOOD); front.position.set(barCx, by + 0.55, 6.0);
    const top = new THREE.Mesh(new THREE.BoxGeometry(barLen + 0.4, 0.12, 1.7), GLOSS_TOP); top.position.set(barCx, by + 1.16, 6.0);
    g.add(front, top, makeBackBar(barCx, by, barLen, 8));
    for (let i = 0; i < 5; i++) { const s = makeStool(); s.position.set(barCx - 4 + i * 2, by, 4.4); g.add(s); }
    addCollider(barCx - barLen / 2 - 0.2, barCx + barLen / 2 + 0.2, 5.3, 8, F);

    // Neon name marquee mounted on the east wall (x=64) above the DJ stage,
    // facing into the club (-x). + dancers (arms up) around the floor.
    const sign = makeStaticSign(CLUB_NAMES[F], "#ff4fa3", false, true, 1.0); sign.position.set(63.7, by + 6.5, -21); g.add(sign);
    for (const [dx, dz] of [[54, -16], [58, -22], [53, -26]] as const) {
      const dancer = buildAvatar({ skin: (dx * 3) % 7, hair: (dz + 40) % 8, shirt: (dx + 2) % 8, pants: (dz + 5) % 5, hat: 0 }, { shadows: false });
      const parts = dancer.userData.parts as { leftArm: THREE.Object3D; rightArm: THREE.Object3D } | undefined;
      if (parts) { parts.leftArm.rotation.z = 2.2; parts.rightArm.rotation.z = -2.2; } // arms up
      dancer.position.set(dx, by, dz); dancer.rotation.y = (dx + dz);
      g.add(dancer);
    }

    // Dark, dimly-lit side alcoves along the south wall — moody nooks with couches.
    for (const [ax, acol] of [[49, 0xff2b6a], [59, 0x8b2bff]] as const) {
      const al = new THREE.PointLight(acol, 0.45, 9, 2); al.position.set(ax, by + 2.6, -33); g.add(al);
      g.add(makeCouch(ax, -34.5, 0, by), makeCoffeeTable(ax, -31.5, by));
      for (const dx of [-2.6, 2.6]) {
        const div = new THREE.Mesh(new THREE.BoxGeometry(0.2, 2.4, 4.5), wallMat);
        div.position.set(ax + dx, by + 1.2, -33.5); g.add(div);
        addCollider(ax + dx - 0.15, ax + dx + 0.15, -35.8, -31.3, F);
      }
    }
  }
  scene.add(g);
}
