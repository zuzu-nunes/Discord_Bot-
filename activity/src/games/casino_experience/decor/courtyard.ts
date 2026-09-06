import * as THREE from "three";
import { isAnime } from "../worldStyle";
import { makeBlossomGarland, makeChochin, makeSakuraTree, makeStoneLantern } from "./anime";
import { cityTowerMat } from "./floors";
import { GOLD, emissive, neonMat } from "./materials";
import { vipMarble } from "./pit";
import { makePlant } from "./props";
import { makeGrandFountain } from "./rooftop";
import { makeSignSprite, signTexture } from "./signage";
import { STRIP_ROOF } from "./street";
import { AddCollider } from "./types";

// ── Outdoor courtyard (Fremont-at-night neon plaza, z[-60,-36]) ─────────────
export function fremontCanopyTexture(): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = 512; c.height = 128;
  const g = c.getContext("2d")!;
  const cols = ["#ff2bd0", "#2bd0ff", "#2bff7a", "#ffd23b", "#ff7a3b", "#8b5bff"];
  for (let x = 0; x < 512; x += 32) {
    for (let y = 0; y < 128; y += 32) {
      g.fillStyle = cols[((x + y) / 32) % cols.length];
      g.globalAlpha = 0.55 + 0.45 * Math.abs(Math.sin(x * 0.13 + y * 0.21));
      g.fillRect(x + 2, y + 2, 28, 28);
    }
  }
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

export function buildCourtyard(scene: THREE.Scene, addCollider: AddCollider): void {
  const g = new THREE.Group();

  // Fremont-style overhead neon canopy (unlit/glowing, faces down).
  const canopy = new THREE.Mesh(new THREE.PlaneGeometry(82, 20),
    new THREE.MeshBasicMaterial({ map: fremontCanopyTexture() }));
  canopy.rotation.x = Math.PI / 2;
  canopy.position.set(0, 11.5, -48);
  g.add(canopy);

  // Big marquee fixed flat on the building facade (static, not a billboard),
  // facing the courtyard / approaching guests (-z).
  const mqTex = signTexture("🎰 LUCKY'S CASINO", "#ff4fa3");
  const mqImg = mqTex.image as HTMLCanvasElement;
  const mqH = 2.8, mqW = (mqImg.width / mqImg.height) * mqH;
  const marquee = new THREE.Mesh(
    new THREE.PlaneGeometry(mqW, mqH),
    new THREE.MeshBasicMaterial({ map: mqTex, transparent: true }),
  );
  marquee.position.set(0, 8.5, -36.8); // well proud of the facade (z=-36) so it doesn't z-fight
  marquee.rotation.y = Math.PI; // face -z (toward the street gate / arrivals)
  g.add(marquee);
  // Facade neon band (matches the other walls' trim at y=7.8) but SPLIT so it cuts
  // off cleanly on each side of the marquee instead of running behind it.
  for (const [x0, x1] of [[-43, -8], [8, 43]] as const) {
    const strip = new THREE.Mesh(new THREE.BoxGeometry(x1 - x0, 0.28, 0.5), emissive(0xff3b8b, 1.4));
    strip.position.set((x0 + x1) / 2, 7.8, -36.3); g.add(strip);
  }
  // ── Grand entry portal: porte-cochère under the marquee ─────────────────────
  // Gold door surround + transom band, a dark canopy with warm lit soffit held
  // up by two marble columns, and a red arrival runner rolling out toward the
  // plaza gate. Everything stays BELOW y≈7.05 so nothing sits behind the
  // transparent marquee plane at z=-36.8 (same rule as the split neon bands).
  {
    // (Kept shallow at z -36.3..-36.6 — the sliding glass panels park at z≈-36.06
    // and travel out to x≈±6 when open, so nothing may reach that plane.)
    for (const px of [-3.45, 3.45]) { // pilasters hugging the doorway jambs
      const p = new THREE.Mesh(new THREE.BoxGeometry(0.55, 7.0, 0.3), GOLD);
      p.position.set(px, 3.5, -36.45); g.add(p);
    }
    const transom = new THREE.Mesh(new THREE.BoxGeometry(7.9, 0.5, 0.3), GOLD);
    transom.position.set(0, 6.8, -36.45); g.add(transom);
    const canopy = new THREE.Mesh(new THREE.BoxGeometry(16.4, 0.3, 4.0), STRIP_ROOF);
    canopy.position.set(0, 6.85, -38.2); g.add(canopy);
    const fasciaF = new THREE.Mesh(new THREE.BoxGeometry(16.8, 0.45, 0.22), GOLD);
    fasciaF.position.set(0, 6.85, -40.15); g.add(fasciaF);
    for (const sx of [-8.3, 8.3]) {
      const fs = new THREE.Mesh(new THREE.BoxGeometry(0.22, 0.45, 4.0), GOLD);
      fs.position.set(sx, 6.85, -38.2); g.add(fs);
    }
    const soffit = new THREE.Mesh(new THREE.BoxGeometry(15.6, 0.06, 3.4), emissive(0xffdfae, 0.9));
    soffit.position.set(0, 6.68, -38.2); g.add(soffit);
    // Marble columns holding the canopy's outer corners (clear of the x±6 gate path).
    for (const cx of [-6.6, 6.6]) {
      const plinth = new THREE.Mesh(new THREE.CylinderGeometry(0.5, 0.56, 0.35, 14), GOLD);
      plinth.position.set(cx, 0.175, -39.4); g.add(plinth);
      const shaft = new THREE.Mesh(new THREE.CylinderGeometry(0.36, 0.4, 6.0, 14), vipMarble());
      shaft.position.set(cx, 3.35, -39.4); shaft.castShadow = true; g.add(shaft);
      const cap = new THREE.Mesh(new THREE.CylinderGeometry(0.48, 0.36, 0.3, 14), GOLD);
      cap.position.set(cx, 6.5, -39.4); g.add(cap);
      addCollider(cx - 0.5, cx + 0.5, -39.9, -38.9);
    }
    // Red arrival runner with faint gold edges, out past the canopy toward the gate.
    const runner = new THREE.Mesh(new THREE.PlaneGeometry(4.6, 5.6),
      new THREE.MeshStandardMaterial({ color: 0x6a1020, roughness: 0.92 }));
    runner.rotation.x = -Math.PI / 2; runner.position.set(0, 0.03, -39.0); g.add(runner);
    for (const rx of [-2.45, 2.45]) {
      const edge = new THREE.Mesh(new THREE.PlaneGeometry(0.18, 5.6), emissive(0xd9a93b, 0.25));
      edge.rotation.x = -Math.PI / 2; edge.position.set(rx, 0.032, -39.0); g.add(edge);
    }
  }

  // Upper-storey lit window grids on the plaza facade + the west flank (the wall
  // the theater lot looks straight at) — the tower floors above the neon canopy
  // read as a lived-in hotel instead of a black monolith. Same cached
  // cityTowerMat tiles as the filler blocks / skyline, so it merges cleanly.
  const towerS = new THREE.Mesh(new THREE.PlaneGeometry(84, 13), cityTowerMat(1, 28, 5));
  towerS.rotation.y = Math.PI; towerS.position.set(0, 19.2, -36.4); g.add(towerS);
  const towerW = new THREE.Mesh(new THREE.PlaneGeometry(68, 13), cityTowerMat(2, 23, 5));
  towerW.rotation.y = -Math.PI / 2; towerW.position.set(-44.4, 19.2, 0); g.add(towerW);
  // North + east tower faces were bare navy: the upper storeys end at z=36 (the
  // z>36 ground-floor wing is single-storey), and the east face is only exposed
  // over z 8..36 — the club annex (x 44..64, z -36..8) rises PAST the tower roof
  // and hides the rest. Same cached cityTowerMat tiles.
  const towerN = new THREE.Mesh(new THREE.PlaneGeometry(84, 13), cityTowerMat(3, 28, 5));
  towerN.position.set(0, 19.2, 36.4); g.add(towerN); // faces +z (outward)
  const towerE = new THREE.Mesh(new THREE.PlaneGeometry(26, 13), cityTowerMat(0, 9, 5));
  towerE.rotation.y = Math.PI / 2; towerE.position.set(44.4, 19.2, 21); g.add(towerE);
  // Neon roofline crown under the rooftop parapet — the casino's silhouette
  // finally reads against the skyline from the boulevard/strip at night. The
  // east run only spans the stretch the club annex doesn't swallow.
  const CROWN_Y = 27.7;
  for (const [w, h, d, cx, cz] of [
    [89.2, 0.3, 0.25, 0, -36.45], [89.2, 0.3, 0.25, 0, 36.45], // south + north edges
    [0.25, 0.3, 72.9, -44.45, 0],                              // west edge
    [0.25, 0.3, 28, 44.45, 22],                                // east edge (exposed z 8..36)
  ] as const) {
    const bar = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), neonMat(0xff3b8b));
    bar.position.set(cx, CROWN_Y, cz); g.add(bar);
  }

  // Grand tiered fountain on the empty RIGHT side of the courtyard (-x; the pet
  // park takes the left/+x). Larger, 3 tiers, animated jets + shimmering water —
  // mirrors the pet park's footprint across the plaza.
  g.add(makeGrandFountain(-30, -48, 0));
  addCollider(-34.3, -25.7, -52.3, -43.7);

  // The walkable bank building (west side) is built separately — see buildBank().

  // Outdoor pet park (east side) — grass patch, low fence, dogs, a Pets desk.
  const grass = new THREE.Mesh(new THREE.PlaneGeometry(18, 13),
    new THREE.MeshStandardMaterial({ color: 0x2f6f33, roughness: 0.95 }));
  grass.rotation.x = -Math.PI / 2; grass.position.set(30, 0.05, -49);
  g.add(grass);
  const FENCE = new THREE.MeshStandardMaterial({ color: 0xc8b487, roughness: 0.8 });
  for (const [fx, fz, w, d] of [[30, -55.5, 18, 0.2], [30, -42.5, 18, 0.2], [39, -49, 0.2, 13]] as const) {
    const rail = new THREE.Mesh(new THREE.BoxGeometry(w, 0.9, d), FENCE);
    rail.position.set(fx, 0.45, fz); g.add(rail);
  }
  for (const [dx, dz, c] of [[26, -47, 0x6b4a2a], [33, -52, 0xcfc4a8]] as const) {
    const dog = new THREE.Group(); dog.position.set(dx, 0, dz);
    const body = new THREE.Mesh(new THREE.BoxGeometry(0.7, 0.35, 0.3), new THREE.MeshStandardMaterial({ color: c, roughness: 0.9 }));
    body.position.y = 0.35;
    const head = new THREE.Mesh(new THREE.BoxGeometry(0.3, 0.3, 0.28), new THREE.MeshStandardMaterial({ color: c, roughness: 0.9 }));
    head.position.set(0.45, 0.5, 0);
    dog.add(body, head); g.add(dog);
  }
  const petSign = makeSignSprite("🐾 PET PARK", "#9fe0a0");
  petSign.position.set(30, 3.6, -43);
  g.add(petSign);

  // Palm trees + a couple of low neon uplights (kept minimal for perf).
  for (const [px, pz] of [[36, -56], [-12, -56], [12, -42]] as const) g.add(makePlant(px, pz));
  for (const [lx, lz, col] of [[-20, -50, 0xff2bd0], [20, -50, 0x2bd0ff]] as const) {
    const l = new THREE.PointLight(col, 0.5, 26, 1.8); l.position.set(lx, 6, lz); g.add(l);
  }

  // ── Anime mode: the plaza becomes a hanami courtyard ──
  // Four full cherries in the corners of the open plaza (well clear of the
  // fountain at the centre and the neon canopy overhead at y=11.5 — the trees
  // top out around 7), stone lanterns lining the approach, chōchin strung under
  // the canopy, and blossom garlands across it. No colliders, same as the street:
  // a re-skin must not change where you can walk.
  if (isAnime()) {
    for (const [tx, tz, seed] of [[-30, -56, 11], [30, -44, 23], [-30, -42, 37], [30, -57, 5]] as const) {
      g.add(makeSakuraTree(tx, tz, seed));
    }
    for (const [lx, lz] of [[-9, -54], [9, -54], [-9, -44], [9, -44]] as const) {
      g.add(makeStoneLantern(lx, lz, 1.15));
    }
    for (let i = 0; i < 10; i++) {
      // Two rows of lanterns hanging just under the canopy plane (y=11.5).
      g.add(makeChochin(-36 + i * 8, 10.9, -53, 1.5, i % 2 === 0));
      g.add(makeChochin(-32 + i * 8, 10.9, -43, 1.5, i % 2 === 1));
    }
    g.add(makeBlossomGarland(-38, -48, 38, -48, 10.6, 1.4));
  }

  scene.add(g);
}
