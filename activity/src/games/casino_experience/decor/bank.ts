import * as THREE from "three";
import { buildAvatar } from "../avatars";
import { makeStaticSign } from "../building";
import { CEIL_PLANK_TILE, STONE_TILE, ceilingPlankMaterial, stoneMaterial, surfacePlane } from "../animeInteriors";
import { loadPbrMaterial } from "../pbrTextures";
import { isAnime } from "../worldStyle";
import { CHROME, GLOSS_TOP, GOLD, VELVET, WOOD, emissive } from "./materials";
import { makeChair, makePlant, stripDoorOpenH } from "./props";
import { AddCollider } from "./types";

// ── A real, walkable BANK building on the west side of the front courtyard ────
// Footprint x[-44,-24] z[-58,-40]; grand entrance (columns + pediment) on the
// EAST wall facing the plaza. Inside: a teller line (with a teller NPC + the bank
// terminal), loan-officer desks, a vault, a queue, signage + lighting.
export function buildBank(scene: THREE.Scene, addCollider: AddCollider, tx: number, tz: number): void {
  const g = new THREE.Group();
  const X0 = -44, X1 = -24, Z0 = -58, Z1 = -40, H = 7;
  // Authored around the plaza centre (-34,-49) facing +x. Rotate the whole group
  // -90° (entrance → +z, the boulevard) and slide it so the centre lands at
  // (tx,tz); addC maps each axis-aligned collider through the same turn.
  const px = tx + (-49), pz = tz - (-34);
  g.position.set(px, 0, pz); g.rotation.y = -Math.PI / 2;
  const addC = (minX: number, maxX: number, minZ: number, maxZ: number, floor?: number, top?: number, bottom?: number) =>
    addCollider(px - maxZ, px - minZ, pz + minX, pz + maxX, floor, top, bottom);
  const cx = (X0 + X1) / 2, cz = (Z0 + Z1) / 2; // (-34, -49)
  const DOOR_Z0 = -51, DOOR_Z1 = -47;            // entrance gap on the east wall
  const STONE = new THREE.MeshStandardMaterial({ color: 0xcdc7b8, roughness: 0.85, metalness: 0.04 });
  const COUNTER = new THREE.MeshStandardMaterial({ color: 0x392316, roughness: 0.5, metalness: 0.15 });
  const GLASSP = new THREE.MeshStandardMaterial({ color: 0xbcd6e6, transparent: true, opacity: 0.16, roughness: 0.08, metalness: 0.2, side: THREE.DoubleSide });
  const VAULT = new THREE.MeshStandardMaterial({ color: 0x6a7079, roughness: 0.35, metalness: 0.85 });

  // Polished marble floor (real CC0 marble, falls back to grey) — cut granite
  // paving in anime, which is what a stone civic hall is floored with when it
  // isn't pretending to be a Beaux-Arts bank. The ceiling gets boards to match,
  // since the roof slab's underside is the room's ceiling here.
  const fw = X1 - X0 - 0.4, fd = Z1 - Z0 - 0.4;
  let floor: THREE.Mesh;
  if (isAnime()) {
    floor = surfacePlane(fw, fd, STONE_TILE, stoneMaterial());
    const ceil = surfacePlane(fw, fd, CEIL_PLANK_TILE, ceilingPlankMaterial(), -1);
    ceil.position.set(cx, H - 0.22, cz); g.add(ceil);
  } else {
    floor = new THREE.Mesh(new THREE.PlaneGeometry(fw, fd),
      loadPbrMaterial("marble", { repeat: [(X1 - X0) / 3, (Z1 - Z0) / 3], roughness: 0.5, envMapIntensity: 0.3, fallbackColor: 0xe6e0d4 }));
    floor.rotation.x = -Math.PI / 2;
    floor.receiveShadow = true;
  }
  floor.position.set(cx, 0.07, cz); g.add(floor);

  // Flat roof slab.
  const roof = new THREE.Mesh(new THREE.BoxGeometry(X1 - X0 + 0.5, 0.4, Z1 - Z0 + 0.5), STONE);
  roof.position.set(cx, H, cz); roof.castShadow = true; g.add(roof);

  // Walls (full height) with colliders; the east wall is split for the doorway.
  const T = 0.4;
  const wall = (ax: number, az: number, bx: number, bz: number) => {
    const w = Math.max(T, Math.abs(bx - ax)), d = Math.max(T, Math.abs(bz - az));
    const mx = (ax + bx) / 2, mz = (az + bz) / 2;
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, H, d), STONE);
    m.position.set(mx, H / 2, mz); m.castShadow = true; m.receiveShadow = true; g.add(m);
    addC(mx - w / 2, mx + w / 2, mz - d / 2, mz + d / 2);
  };
  wall(X0, Z0, X0, Z1);          // west
  wall(X0, Z0, X1, Z0);          // south
  wall(X0, Z1, X1, Z1);          // north
  wall(X1, Z0, X1, DOOR_Z0);     // east, south of the door
  wall(X1, DOOR_Z1, X1, Z1);     // east, north of the door
  const openH = stripDoorOpenH(H);               // tall doorway, matching the strip storefronts
  const header = new THREE.Mesh(new THREE.BoxGeometry(T, H - openH, DOOR_Z1 - DOOR_Z0), STONE);
  header.position.set(X1, openH + (H - openH) / 2, (DOOR_Z0 + DOOR_Z1) / 2); g.add(header); // lintel over the door

  // Entrance facade: two columns + caps, a pediment band, and a brass BANK sign.
  for (const pz of [DOOR_Z0 - 0.6, DOOR_Z1 + 0.6]) {
    const col = new THREE.Mesh(new THREE.CylinderGeometry(0.42, 0.48, H, 16), STONE);
    col.position.set(X1 + 0.7, H / 2, pz); col.castShadow = true; g.add(col);
    for (const cy of [0.2, H - 0.2]) {
      const cap = new THREE.Mesh(new THREE.BoxGeometry(1.25, 0.3, 1.25), GOLD);
      cap.position.set(X1 + 0.7, cy, pz); g.add(cap);
    }
  }
  const pediment = new THREE.Mesh(new THREE.BoxGeometry(0.6, 1.1, (DOOR_Z1 - DOOR_Z0) + 3), STONE);
  pediment.position.set(X1 + 0.7, H + 0.55, (DOOR_Z0 + DOOR_Z1) / 2); pediment.castShadow = true; g.add(pediment);
  const bankSign = makeStaticSign("🏦 FIRST LUCKY BANK", "#2bd66a", false, false, 0.85);
  bankSign.position.set(X1 + 1.05, H + 0.55, (DOOR_Z0 + DOOR_Z1) / 2); g.add(bankSign);
  const exitSign = makeStaticSign("EXIT", "#33ff66", false, true, 0.4); // faces -x → -z (into the lobby) after the turn
  exitSign.position.set(X1 - 0.35, H - 0.7, (DOOR_Z0 + DOOR_Z1) / 2); g.add(exitSign);

  // ── Teller line along the WEST wall, facing the entrance (+x) ──
  const tcx = -41.5, tz0 = -54, tz1 = -44, tlen = tz1 - tz0, tcz = (tz0 + tz1) / 2;
  const base = new THREE.Mesh(new THREE.BoxGeometry(0.9, 1.1, tlen), COUNTER);
  base.position.set(tcx, 0.55, tcz); base.castShadow = true; g.add(base);
  const top = new THREE.Mesh(new THREE.BoxGeometry(1.1, 0.12, tlen + 0.3), GLOSS_TOP);
  top.position.set(tcx, 1.17, tcz); g.add(top);
  // Glass screen with three teller-window gaps.
  for (let i = 0; i < 3; i++) {
    const seg = new THREE.Mesh(new THREE.BoxGeometry(0.05, 1.2, tlen / 3 - 0.7), GLASSP);
    seg.position.set(tcx - 0.2, 1.85, tz0 + (i + 0.5) * (tlen / 3)); g.add(seg);
  }
  addC(tcx - 0.55, tcx + 0.55, tz0 - 0.2, tz1 + 0.2);
  // Brass "TELLERS" plate above the counter.
  const tellerSign = makeStaticSign("TELLERS", "#ffd24a", true, false, 0.5);
  tellerSign.position.set(tcx, 3.0, tcz); tellerSign.rotation.y = Math.PI / 2; g.add(tellerSign);
  // Teller NPC behind the counter (suited), facing the customers (+x).
  const teller = buildAvatar({ skin: 1, hair: 2, shirt: 6, pants: 1, hat: 0, outfit: 4 }, { shadows: false });
  teller.position.set(tcx - 1.0, 0, tcz); teller.rotation.y = Math.PI / 2; g.add(teller);

  // ── Loan-officer desks (south side) with chairs ──
  for (const [dx, dz] of [[-30, -54.5], [-30, -49.5]] as const) {
    const desk = new THREE.Mesh(new THREE.BoxGeometry(1.7, 0.75, 0.9), WOOD);
    desk.position.set(dx, 0.75, dz); desk.castShadow = true; g.add(desk);
    const dtop = new THREE.Mesh(new THREE.BoxGeometry(1.8, 0.06, 1.0), GLOSS_TOP);
    dtop.position.set(dx, 1.16, dz); g.add(dtop);
    const lamp = new THREE.Mesh(new THREE.SphereGeometry(0.12, 10, 8), emissive(0xffe6a0, 1.0));
    lamp.position.set(dx + 0.6, 1.4, dz); g.add(lamp);
    const c1 = makeChair(); c1.position.set(dx - 1.1, 0, dz); c1.rotation.y = Math.PI / 2; g.add(c1); // officer
    const c2 = makeChair(); c2.position.set(dx + 1.1, 0, dz); c2.rotation.y = -Math.PI / 2; g.add(c2); // customer
    addC(dx - 1.0, dx + 1.0, dz - 0.6, dz + 0.6);
  }
  const loanSign = makeStaticSign("LOANS & ACCOUNTS", "#9fdcff", true, false, 0.42);
  loanSign.position.set(-30, 3.2, -57.7); g.add(loanSign);

  // ── Vault (decorative round door) on the south wall ──
  const vz = Z0 + 0.5;
  const vaultDoor = new THREE.Mesh(new THREE.CylinderGeometry(1.7, 1.7, 0.45, 28), VAULT);
  vaultDoor.rotation.x = Math.PI / 2; vaultDoor.position.set(-37, 2.0, vz); g.add(vaultDoor);
  const vaultRim = new THREE.Mesh(new THREE.TorusGeometry(1.7, 0.18, 12, 32), GOLD);
  vaultRim.position.set(-37, 2.0, vz + 0.2); g.add(vaultRim);
  const wheel = new THREE.Mesh(new THREE.TorusGeometry(0.55, 0.1, 10, 24), CHROME);
  wheel.position.set(-37, 2.0, vz + 0.3); g.add(wheel);
  for (let i = 0; i < 4; i++) {
    const spoke = new THREE.Mesh(new THREE.BoxGeometry(0.08, 1.1, 0.08), CHROME);
    spoke.position.set(-37, 2.0, vz + 0.3); spoke.rotation.z = (i / 4) * Math.PI; g.add(spoke);
  }
  const vaultSign = makeStaticSign("VAULT", "#ffd24a", true, false, 0.42);
  vaultSign.position.set(-37, 3.6, Z0 + 0.35); g.add(vaultSign);
  addC(-39, -35, Z0, Z0 + 0.7);

  // ── Queue stanchions (gold posts + velvet rope) leading from the door to the
  //    teller window. No colliders (the player walks the lane). ──
  const ropePts: [number, number][] = [[-26, -47.5], [-30, -47.5], [-34, -47.5], [-38, -47.5]];
  for (let i = 0; i < ropePts.length; i++) {
    const [px, pz] = ropePts[i];
    const post = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.06, 1.0, 10), GOLD);
    post.position.set(px, 0.5, pz); g.add(post);
    const knob = new THREE.Mesh(new THREE.SphereGeometry(0.08, 10, 8), GOLD);
    knob.position.set(px, 1.05, pz); g.add(knob);
    if (i > 0) {
      const [qx, qz] = ropePts[i - 1];
      const rope = new THREE.Mesh(new THREE.CylinderGeometry(0.035, 0.035, Math.hypot(px - qx, pz - qz), 8), VELVET);
      rope.position.set((px + qx) / 2, 0.85, (pz + qz) / 2);
      rope.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), new THREE.Vector3(px - qx, 0, pz - qz).normalize());
      g.add(rope);
    }
  }

  // ── Waiting bench by the entrance + plants in the corners ──
  const bench = new THREE.Mesh(new THREE.BoxGeometry(2.4, 0.45, 0.7), WOOD);
  bench.position.set(-27, 0.45, -43); g.add(bench);
  const benchBack = new THREE.Mesh(new THREE.BoxGeometry(2.4, 0.6, 0.12), WOOD);
  benchBack.position.set(-27, 0.85, -42.7); g.add(benchBack);
  addC(-28.3, -25.7, -43.5, -42.5);
  for (const [px, pz] of [[-42, -41.5], [-42, -56.5], [-26, -56.5]] as const) g.add(makePlant(px, pz));

  // ── Interior lighting (warm), so it reads as a lit lobby ──
  for (const [lx, lz] of [[-37, -45], [-30, -52], [-40, -50]] as const) {
    const lp = new THREE.PointLight(0xffe6b8, 0.8, 22, 2); lp.position.set(lx, H - 0.8, lz); g.add(lp);
  }

  scene.add(g);
}
