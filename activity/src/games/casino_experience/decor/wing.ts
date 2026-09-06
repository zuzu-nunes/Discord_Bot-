import * as THREE from "three";
import { DARK_WOOD, PORCELAIN, WOOD, emissive } from "./materials";
import { makePlant } from "./props";
import { makeSignSprite } from "./signage";
import { AddCollider } from "./types";

// ── North Entertainment Wing dressing (ring / golf green / pet lounge) ───────
export function buildWing(scene: THREE.Scene, addCollider: AddCollider): void {
  buildWrestlingRing(scene, addCollider, 0, 45);
  buildGolfGreen(scene, 29, 45);
  buildPetArea(scene);
}

export function buildWrestlingRing(scene: THREE.Scene, addCollider: AddCollider, cx: number, cz: number): void {
  const g = new THREE.Group();
  g.position.set(cx, 0, cz);
  const size = 8, deck = 0.7, half = size / 2;
  const apron = new THREE.Mesh(new THREE.BoxGeometry(size + 0.8, deck, size + 0.8),
    new THREE.MeshStandardMaterial({ color: 0x7a1530, roughness: 0.9 }));
  apron.position.y = deck / 2; apron.castShadow = true;
  const canvas = new THREE.Mesh(new THREE.BoxGeometry(size, 0.12, size),
    new THREE.MeshStandardMaterial({ color: 0x8f9098, roughness: 0.95 })); // muted so it doesn't bloom to a white slab
  canvas.position.y = deck + 0.06;
  g.add(apron, canvas);
  const POST = new THREE.MeshStandardMaterial({ color: 0xc01818, roughness: 0.4, metalness: 0.3 });
  const ROPE = new THREE.MeshStandardMaterial({ color: 0x84848c, roughness: 0.6 }); // muted; bright ropes bloom into fat tubes
  const postH = 1.7;
  for (const [px, pz] of [[-half, -half], [half, -half], [half, half], [-half, half]] as const) {
    const post = new THREE.Mesh(new THREE.CylinderGeometry(0.12, 0.12, postH, 10), POST);
    post.position.set(px, deck + postH / 2, pz);
    g.add(post);
  }
  // Three rope rows on all four sides. Each rope spans exactly post-to-post
  // (length = size) using a single-axis rotation so orientation is unambiguous:
  // north/south edges run along X, east/west edges run along Z.
  for (const ry of [0.5, 0.95, 1.4]) {
    const y = deck + ry;
    for (const z of [-half, half]) {
      const rope = new THREE.Mesh(new THREE.CylinderGeometry(0.045, 0.045, size, 6), ROPE);
      rope.rotation.z = Math.PI / 2; // Y-cylinder → lies along X
      rope.position.set(0, y, z);
      g.add(rope);
    }
    for (const x of [-half, half]) {
      const rope = new THREE.Mesh(new THREE.CylinderGeometry(0.045, 0.045, size, 6), ROPE);
      rope.rotation.x = Math.PI / 2; // Y-cylinder → lies along Z
      rope.position.set(x, y, 0);
      g.add(rope);
    }
  }
  const sign = makeSignSprite("🤼 ARENA", "#ff4f6a");
  sign.position.set(0, deck + 2.6, 0);
  g.add(sign);
  scene.add(g);
  addCollider(cx - half - 0.4, cx + half + 0.4, cz - half - 0.4, cz + half + 0.4);
}

export function buildGolfGreen(scene: THREE.Scene, cx: number, cz: number): void {
  const g = new THREE.Group();
  g.position.set(cx, 0, cz);
  const green = new THREE.Mesh(new THREE.CircleGeometry(6, 36),
    new THREE.MeshStandardMaterial({ color: 0x2f8f3a, roughness: 0.95 }));
  green.rotation.x = -Math.PI / 2; green.position.y = 0.02;
  const hole = new THREE.Mesh(new THREE.CircleGeometry(0.3, 16),
    new THREE.MeshStandardMaterial({ color: 0x05070a }));
  hole.rotation.x = -Math.PI / 2; hole.position.set(1.5, 0.03, -1);
  const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.03, 1.8, 6), PORCELAIN);
  pole.position.set(1.5, 0.9, -1);
  const flag = new THREE.Mesh(new THREE.BoxGeometry(0.6, 0.36, 0.02), emissive(0xff3b3b, 0.25));
  flag.position.set(1.85, 1.5, -1);
  g.add(green, hole, pole, flag);
  // Floating "orbital" planets for theme.
  for (const [px, py, pz, r, c] of [[-2, 2.6, 1, 0.4, 0x8fd6ff], [2, 3.4, 2, 0.28, 0xffb13b], [-1, 3.0, -2, 0.22, 0xff6ad5]] as const) {
    const planet = new THREE.Mesh(new THREE.SphereGeometry(r, 12, 10), emissive(c, 0.5));
    planet.position.set(px, py, pz);
    g.add(planet);
  }
  const sign = makeSignSprite("⛳ ORBITAL GOLF", "#8fe0ff");
  sign.position.set(0, 3.4, 0);
  g.add(sign);
  scene.add(g);
}

export function buildPetArea(scene: THREE.Scene): void {
  const g = new THREE.Group();
  // Pet beds (cushions) + a little fenced play patch.
  for (const [px, pz, c] of [[-34, 44, 0xff7a8a], [-24, 44, 0x8fb0ff], [-30, 48, 0x9fe0a0]] as const) {
    const bed = new THREE.Mesh(new THREE.CylinderGeometry(0.8, 0.9, 0.3, 18),
      new THREE.MeshStandardMaterial({ color: c, roughness: 0.9 }));
    bed.position.set(px, 0.15, pz);
    g.add(bed);
  }
  g.add(makePlant(-42, 54), makePlant(-16, 54));
  const sign = makeSignSprite("🐾 PET LOUNGE", "#ffd24a");
  sign.position.set(-29, 3.6, 40);
  g.add(sign);
  scene.add(g);
}

/** A tall back-bar cabinet against a wall (wallZ), fully stocked with varied
 *  bottles on the FRONT of each shelf board (facing the room) + a mirror. */

/** A tall back-bar cabinet against a wall (wallZ), fully stocked with varied
 *  bottles on the FRONT of each shelf board (facing the room) + a mirror. */
export function makeBackBar(cx: number, baseY: number, len: number, wallZ: number): THREE.Group {
  const g = new THREE.Group();
  const cabZ = wallZ - 0.45;   // cabinet body, flush to the wall
  const frontZ = wallZ - 0.85; // bottles sit in front so they're visible
  const cab = new THREE.Mesh(new THREE.BoxGeometry(len, 3.8, 0.4), DARK_WOOD);
  cab.position.set(cx, baseY + 2.5, cabZ);
  cab.castShadow = true;
  g.add(cab);
  // Mirror back panel.
  const mirror = new THREE.Mesh(new THREE.PlaneGeometry(len - 0.5, 3.2),
    new THREE.MeshStandardMaterial({ color: 0x2a3340, metalness: 0.9, roughness: 0.12 }));
  mirror.position.set(cx, baseY + 2.6, cabZ - 0.21);
  mirror.rotation.y = Math.PI; // face the room (-z when wall is to +z)
  g.add(mirror);
  const colors = [0x44ff88, 0xff5577, 0x55aaff, 0xffcc44, 0xaa66ff, 0x33ddcc, 0xff9933, 0xe0e0ff];
  const count = Math.max(6, Math.round((len - 0.8) / 0.42));
  for (let row = 0; row < 4; row++) {
    const shelfY = baseY + 1.0 + row * 0.72;
    const board = new THREE.Mesh(new THREE.BoxGeometry(len - 0.3, 0.06, 0.34), WOOD);
    board.position.set(cx, shelfY - 0.04, frontZ);
    g.add(board);
    for (let i = 0; i < count; i++) {
      const bx = cx - len / 2 + 0.5 + i * ((len - 1.0) / (count - 1));
      const tall = 0.42 + ((i + row) % 3) * 0.13;       // varied heights
      const rad = 0.06 + ((i + row) % 2) * 0.02;        // varied widths
      const bottle = new THREE.Mesh(
        new THREE.CylinderGeometry(rad * 0.65, rad, tall, 8),
        emissive(colors[(i * 2 + row) % colors.length], 0.7),
      );
      bottle.position.set(bx, shelfY + tall / 2, frontZ);
      g.add(bottle);
    }
  }
  return g;
}

export let _tvTex: THREE.CanvasTexture | null = null;

export function tvTexture(): THREE.CanvasTexture {
  if (_tvTex) return _tvTex;
  const c = document.createElement("canvas");
  c.width = 256; c.height = 144;
  const x = c.getContext("2d")!;
  x.fillStyle = "#0b1c2e"; x.fillRect(0, 0, 256, 144);
  x.fillStyle = "#1f7a3a"; x.fillRect(10, 30, 236, 86);          // pitch
  x.strokeStyle = "#3aa85c"; x.lineWidth = 2; x.strokeRect(20, 40, 216, 66);
  x.beginPath(); x.arc(128, 73, 16, 0, Math.PI * 2); x.stroke();
  for (const [px, pc] of [[70, "#d83b3b"], [180, "#3b6bd8"]] as const) {
    x.fillStyle = pc; x.beginPath(); x.arc(px, 73, 5, 0, Math.PI * 2); x.fill();
  }
  x.fillStyle = "#101418"; x.fillRect(0, 0, 256, 24);            // scorebar
  x.fillStyle = "#ffd23b"; x.font = "bold 15px Arial"; x.textBaseline = "middle";
  x.fillText("LUCKY SPORTS", 8, 13);
  x.fillStyle = "#d83b3b"; x.fillRect(206, 4, 44, 16);
  x.fillStyle = "#fff"; x.font = "bold 11px Arial"; x.fillText("LIVE", 214, 13);
  _tvTex = new THREE.CanvasTexture(c);
  _tvTex.colorSpace = THREE.SRGBColorSpace;
  _tvTex.userData.shared = true; // module-cached singleton + reused across re-entries — never dispose
  return _tvTex;
}

/** A flat-panel TV mounted on a wall, centred at (x,y,z), facing rotY (local +Z
 *  is the screen direction). */

/** A flat-panel TV mounted on a wall, centred at (x,y,z), facing rotY (local +Z
 *  is the screen direction). */
export function makeWallTV(x: number, y: number, z: number, rotY: number): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, y, z);
  g.rotation.y = rotY;
  const bezel = new THREE.Mesh(new THREE.BoxGeometry(2.3, 1.35, 0.12),
    new THREE.MeshStandardMaterial({ color: 0x080a10, roughness: 0.5 }));
  const screen = new THREE.Mesh(new THREE.PlaneGeometry(2.1, 1.15),
    new THREE.MeshBasicMaterial({ map: tvTexture() }));
  screen.position.z = 0.07;
  g.add(bezel, screen);
  return g;
}
