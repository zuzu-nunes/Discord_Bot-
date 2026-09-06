import * as THREE from "three";
import { buildAvatar } from "../avatars";
import { makeStaticSign } from "../building";
import { BUILD_H, floorBaseY } from "../layout";
import { DARK_WOOD, GLOSS_TOP, GOLD, WOOD, emissive } from "./materials";
import { makeStool } from "./props";
import { makeSignSprite } from "./signage";
import { AddCollider } from "./types";
import { makeBackBar, makeWallTV } from "./wing";

// ── Floor-2 Sky Lounge: a bar + a disco dance-floor corner ──────────────────
export function buildSkyBar(scene: THREE.Scene, addCollider: AddCollider): void {
  const g = new THREE.Group();
  const y = floorBaseY(1); // floor-2 base height

  // Bar counter against the north wall (west-centre of the Sky Lounge).
  const cx = -8, cz = 34.6, len = 10;
  const front = new THREE.Mesh(new THREE.BoxGeometry(len, 1.1, 1.4), WOOD);
  front.position.set(cx, y + 0.55, cz);
  const top = new THREE.Mesh(new THREE.BoxGeometry(len + 0.4, 0.12, 1.7), GLOSS_TOP);
  top.position.set(cx, y + 1.16, cz);
  g.add(front, top);
  // Tall, fully-stocked back bar against the north wall + TVs above it.
  g.add(makeBackBar(cx, y, len, 36));
  g.add(makeWallTV(cx - 3, y + 5.0, 35.7, Math.PI), makeWallTV(cx + 3, y + 5.0, 35.7, Math.PI));
  for (let i = 0; i < 4; i++) { const s = makeStool(); s.position.set(cx - 4 + i * 2.6, y, 33.2); g.add(s); }
  const sign = makeStaticSign("🍸 SKY BAR", "#ff4fa3", true, true, 0.95);
  sign.position.set(cx, y + 6.2, 35.55);
  g.add(sign);
  addCollider(cx - len / 2 - 0.2, cx + len / 2 + 0.2, 33.8, 35.6, 1);

  // Disco dance floor in the NE corner — lit checker tiles + colored lights + ball.
  const fx0 = 14, fz0 = 25, fw = 12, fd = 9;
  const cols = 6, rows = 5;
  const tileCols = [0xff2bd0, 0x2bd0ff, 0x2bff7a, 0xffd23b];
  for (let i = 0; i < cols; i++) {
    for (let j = 0; j < rows; j++) {
      const tile = new THREE.Mesh(new THREE.PlaneGeometry(fw / cols, fd / rows),
        emissive(tileCols[(i + j) % tileCols.length], 0.28));
      tile.rotation.x = -Math.PI / 2;
      tile.position.set(fx0 + (i + 0.5) * fw / cols, y + 0.03, fz0 + (j + 0.5) * fd / rows);
      g.add(tile);
    }
  }
  // Two dim colored disco lights for a moody corner (kept low for perf).
  for (const [lx, lz, c] of [[18, 29, 0xff2bd0], [24, 32, 0x2bd0ff]] as const) {
    const dl = new THREE.PointLight(c, 0.5, 11, 2);
    dl.position.set(lx, y + 3.4, lz);
    g.add(dl);
  }
  // Mirror ball, hung near the ceiling on a drop rod (not floating mid-air).
  const ballX = 20, ballZ = 30, ceilY = y + BUILD_H, ballY = y + 7.0;
  const ball = new THREE.Mesh(new THREE.SphereGeometry(0.5, 16, 12),
    new THREE.MeshStandardMaterial({ color: 0xcfd3dc, metalness: 1.0, roughness: 0.15, emissive: 0x222233, emissiveIntensity: 0.4 }));
  ball.position.set(ballX, ballY, ballZ);
  const rodTop = ballY + 0.5, rodLen = ceilY - rodTop;
  const ballRod = new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.03, rodLen, 6), DARK_WOOD);
  ballRod.position.set(ballX, rodTop + rodLen / 2, ballZ);
  const ballCanopy = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.18, 0.1, 12), DARK_WOOD);
  ballCanopy.position.set(ballX, ceilY - 0.05, ballZ);
  g.add(ball, ballRod, ballCanopy);

  // Speaker stacks framing the dance floor.
  for (const [sx, sz] of [[13, 25.5], [27, 25.5], [13, 33.5], [27, 33.5]] as const) {
    g.add(makeSpeaker(sx, y, sz));
  }

  scene.add(g);
}

/** A floor-standing PA speaker cabinet (dark box with two woofer cones). */

/** A floor-standing PA speaker cabinet (dark box with two woofer cones). */
export function makeSpeaker(x: number, baseY: number, z: number): THREE.Group {
  const sp = new THREE.Group();
  sp.position.set(x, baseY, z);
  const box = new THREE.Mesh(new THREE.BoxGeometry(0.7, 1.6, 0.6),
    new THREE.MeshStandardMaterial({ color: 0x14151b, roughness: 0.8 }));
  box.position.y = 0.8; box.castShadow = true;
  sp.add(box);
  const coneMat = new THREE.MeshStandardMaterial({ color: 0x2a2c33, roughness: 0.6 });
  for (const cy of [0.55, 1.1]) {
    const cone = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.22, 0.06, 16), coneMat);
    cone.rotation.x = Math.PI / 2;
    cone.position.set(0, cy, 0.31);
    sp.add(cone);
  }
  return sp;
}

/** World position of the flavor cashier NPC (scene watches it for the speech bubble). */

/** World position of the flavor cashier NPC (scene watches it for the speech bubble). */
export const CASHIER_POS = { x: 20, z: -33, floor: 0 };

export function buildCashier(scene: THREE.Scene, addCollider: AddCollider): void {
  const g = new THREE.Group();
  const { x: cx, z: cz } = CASHIER_POS;
  const counter = new THREE.Mesh(new THREE.BoxGeometry(3.4, 1.1, 1.0), WOOD);
  counter.position.set(cx, 0.55, cz); counter.castShadow = true;
  const top = new THREE.Mesh(new THREE.BoxGeometry(3.6, 0.12, 1.2), GLOSS_TOP);
  top.position.set(cx, 1.16, cz);
  g.add(counter, top);
  // Brass cage bars above the counter.
  for (let i = 0; i < 5; i++) {
    const bar = new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.04, 1.6, 8), GOLD);
    bar.position.set(cx - 1.4 + i * 0.7, 2.0, cz - 0.3);
    g.add(bar);
  }
  const header = new THREE.Mesh(new THREE.BoxGeometry(3.6, 0.2, 0.5), DARK_WOOD);
  header.position.set(cx, 2.85, cz - 0.3);
  g.add(header);
  const sign = makeSignSprite("💵 CASHIER", "#ffd23b");
  sign.position.set(cx, 3.4, cz - 0.2);
  g.add(sign);
  // The cashier (static NPC) behind the counter, facing the guests (+Z).
  const teller = buildAvatar({ skin: 4, hair: 3, shirt: 3, hat: 2 }, { shadows: false });
  teller.position.set(cx, 0, cz - 0.7);
  g.add(teller);
  scene.add(g);
  addCollider(cx - 1.8, cx + 1.8, cz - 0.6, cz + 0.6);
}
