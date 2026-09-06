import * as THREE from "three";
import { buildAvatar } from "../avatars";
import { makeStaticSign } from "../building";
import { BUILD_H } from "../layout";
import { loadPbrMaterial } from "../pbrTextures";
import { DARK_WOOD, GLOSS_TOP, GOLD, PORCELAIN, VELVET, WOOD, emissive } from "./materials";
import { makeChandelier, makeLoungeTable } from "./pit";
import { makeStool } from "./props";
import { makeSignSprite } from "./signage";
import { AddCollider } from "./types";
import { makeBackBar, makeWallTV } from "./wing";

// 1. BAR & LOUNGE — north room (x∈[-28,28] z∈[22,36]); counter on the north wall.
export function buildBar(scene: THREE.Scene, addCollider: AddCollider): void {
  const g = new THREE.Group();

  // Counter: dark glossy top over a grained wood front, against the north wall.
  const cx = 0, cz = 34, len = 16;
  const front = new THREE.Mesh(new THREE.BoxGeometry(len, 1.1, 1.6), loadPbrMaterial("wood", { repeat: [6, 1], roughness: 0.7, fallbackColor: 0x4a2e18 }));
  front.position.set(cx, 0.55, cz);
  front.castShadow = true;
  const top = new THREE.Mesh(new THREE.BoxGeometry(len + 0.4, 0.12, 1.9), GLOSS_TOP);
  top.position.set(cx, 1.16, cz);
  g.add(front, top);

  // Tall, fully-stocked back bar against the north wall + TVs above it.
  g.add(makeBackBar(cx, 0, len, 36));
  g.add(makeWallTV(cx - 4.2, 5.0, 35.7, Math.PI), makeWallTV(cx + 4.2, 5.0, 35.7, Math.PI));

  // Bar stools out front.
  for (let i = 0; i < 6; i++) {
    const stool = makeStool();
    stool.position.set(cx - 7.5 + i * 3, 0, 32.4);
    g.add(stool);
  }

  // Lounge cocktail tables out in the room.
  for (const [tx, tz] of [[-18, 27], [-9, 25.5], [9, 25.5], [18, 27]] as const) {
    g.add(makeLoungeTable(tx, tz));
  }

  // Crystal chandelier over the lounge (relocated from the atrium void). Anchor
  // its cord to the actual ceiling slab (BUILD_H - 0.15) so it hangs flush.
  g.add(makeChandelier(0, 28, BUILD_H - 0.15));

  // Neon sign mounted on the back wall above the back-bar (faces the room, -z).
  const sign = makeStaticSign("🍸 SKY BAR", "#ff4fa3", true, true, 1.0);
  sign.position.set(cx, 6.7, 35.55); // proud of the wall (back-bar back is ~35.75)
  g.add(sign);

  // Bartender avatar behind the counter, facing -Z (toward the room).

  scene.add(g);

  // Solid box: counter front + back-bar shelf as one footprint.
  addCollider(cx - len / 2 - 0.2, cx + len / 2 + 0.2, 33.2, 35.6);
}

// 2. DINER — big SW room (x∈[-44,-28] z∈[-30,-6]): counter+pass on the kitchen
//    wall (clear of the kitchen door), booths, tables, and a small live stage.
export function buildDiner(scene: THREE.Scene, addCollider: AddCollider): void {
  const g = new THREE.Group();

  // Counter + kitchen pass on the kitchen wall (z≈-30), EAST of the kitchen door
  // (which is at x[-40,-37]) so nothing blocks it.
  const cx = -32.5, cz = -29.2, len = 7;
  const front = new THREE.Mesh(new THREE.BoxGeometry(len, 1.1, 1.4), WOOD);
  front.position.set(cx, 0.55, cz); front.castShadow = true;
  const top = new THREE.Mesh(new THREE.BoxGeometry(len + 0.4, 0.14, 1.7), PORCELAIN);
  top.position.set(cx, 1.17, cz);
  const lamp = new THREE.Mesh(new THREE.BoxGeometry(len - 1, 0.16, 0.3), emissive(0xff8c1a, 0.7));
  lamp.position.set(cx, 2.3, cz - 0.4);
  g.add(front, top, lamp);
  const host = buildAvatar({ skin: 3, shirt: 3, hat: 1 }, { shadows: false });
  host.position.set(cx, 0, cz - 0.7);
  g.add(host);
  addCollider(cx - len / 2 - 0.2, cx + len / 2 + 0.2, cz - 0.7, cz + 0.7);

  // Booths along the west wall (bench + table), facing east into the room.
  for (const bz of [-25, -19, -13]) { g.add(makeBooth(-42.6, bz)); addCollider(-43.2, -41.4, bz - 1, bz + 1); }
  // Free-standing dining tables in the middle.
  for (const [tx, tz] of [[-35, -16], [-32, -22]] as const) g.add(makeLoungeTable(tx, tz, true));

  // Small live-music stage in the north corner with a warm spotlight + mic.
  const stage = new THREE.Mesh(new THREE.BoxGeometry(4.2, 0.3, 2.4), DARK_WOOD);
  stage.position.set(-37, 0.15, -8); stage.castShadow = true;
  g.add(stage);
  addCollider(-39.2, -34.8, -9.3, -6.9);
  const mic = new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.03, 1.4, 6), GOLD);
  mic.position.set(-37, 1.0, -8);
  const micHead = new THREE.Mesh(new THREE.SphereGeometry(0.08, 8, 8), DARK_WOOD);
  micHead.position.set(-37, 1.75, -8);
  g.add(mic, micHead);
  const spot = new THREE.PointLight(0xffe0b0, 0.7, 12, 2);
  spot.position.set(-37, 4.2, -8);
  g.add(spot);
  const stageSign = new THREE.Mesh(new THREE.PlaneGeometry(1.4, 0.4), emissive(0xff4fa3, 0.5));
  stageSign.position.set(-37, 2.6, -6.4);
  g.add(stageSign);

  const sign = makeSignSprite("🍔 EATS", "#ffd23b");
  sign.position.set(cx, 3.4, cz - 0.6);
  g.add(sign);
  scene.add(g);
}

/** A diner booth: a high-backed velvet bench against the wall + a table. */

/** A diner booth: a high-backed velvet bench against the wall + a table. */
export function makeBooth(x: number, z: number): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, 0, z);
  const seat = new THREE.Mesh(new THREE.BoxGeometry(0.6, 0.45, 1.7), VELVET);
  seat.position.set(0, 0.35, 0);
  const back = new THREE.Mesh(new THREE.BoxGeometry(0.3, 1.3, 1.7), VELVET);
  back.position.set(-0.3, 0.85, 0);
  const table = new THREE.Mesh(new THREE.BoxGeometry(1.0, 0.1, 1.1), GLOSS_TOP);
  table.position.set(0.85, 0.78, 0);
  const leg = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.06, 0.78, 8), DARK_WOOD);
  leg.position.set(0.85, 0.39, 0);
  g.add(seat, back, table, leg);
  return g;
}

// 3. KITCHEN — small back-of-house behind the diner (x∈[-44,-28] z∈[-36,-30]).
export function buildKitchen(scene: THREE.Scene, addCollider: AddCollider): void {
  const g = new THREE.Group();
  const STEEL = new THREE.MeshStandardMaterial({ color: 0x9aa0a8, roughness: 0.3, metalness: 0.8 });

  // Stainless prep counters along the back wall.
  for (const [px, pz, w] of [[-39, -35, 8], [-31, -35, 5]] as const) {
    const counter = new THREE.Mesh(new THREE.BoxGeometry(w, 0.95, 0.9), STEEL);
    counter.position.set(px, 0.48, pz);
    counter.castShadow = true;
    g.add(counter);
    addCollider(px - w / 2, px + w / 2, pz - 0.5, pz + 0.5);
  }

  // Range hood + cooktop against the west wall.
  const hood = new THREE.Mesh(new THREE.BoxGeometry(1.0, 0.6, 3.0), STEEL);
  hood.position.set(-42.8, 2.4, -33);
  g.add(hood);
  for (const hz of [-34, -33, -32]) {
    const burner = new THREE.Mesh(new THREE.CylinderGeometry(0.2, 0.2, 0.04, 14), emissive(0xff5a1a, 0.6));
    burner.position.set(-42.6, 0.98, hz);
    g.add(burner);
  }

  const sign = makeSignSprite("STAFF ONLY", "#ff5577");
  sign.scale.multiplyScalar(0.5);
  sign.position.set(-38.5, 2.7, -30.3);
  g.add(sign);

  // Line cook by the range.
  const cook = buildAvatar({ skin: 5, shirt: 0, hat: 6 }, { shadows: false });
  cook.position.set(-41, 0, -33);
  cook.rotation.y = -Math.PI / 2;
  g.add(cook);

  scene.add(g);
}
