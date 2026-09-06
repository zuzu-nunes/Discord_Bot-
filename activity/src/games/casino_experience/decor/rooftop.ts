import * as THREE from "three";
import { floorBaseY } from "../layout";
import { isAnime } from "../worldStyle";
import { makeChochin } from "./anime";
import { CITY_TILES, cityTowerMat } from "./floors";
import { DARK_WOOD, GLOSS_TOP, GOLD, WOOD, emissive, neonMat } from "./materials";
import { makeLoungeTable } from "./pit";
import { GAZEBO_RIM, GAZEBO_ROOF, makeCoffeeTable, makeCouch, makePlant, makeStool } from "./props";
import { makeSignSprite } from "./signage";
import { AddCollider } from "./types";
import { makeFixedSign } from "./wayfinding";
import { makeBackBar } from "./wing";

// ── Floor-4 OPEN-AIR ROOFTOP: night sky, Vegas skyline, covered bar + garden ──
/** A stone fire-pit bowl with layered flame cones and a warm light. The flames +
 *  light are tagged on `userData.fire` so the scene flickers them each frame. */
export function makeFirePit(x: number, z: number, baseY: number): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, baseY, z);
  const rnd = (() => { let s = (x * 73.1 + z * 19.7) % 1000; return () => { s = (s * 9301 + 49297) % 233280; return s / 233280; }; })();
  const metalMat = new THREE.MeshStandardMaterial({ color: 0x23252b, roughness: 0.75, metalness: 0.4 });
  const stoneMat = new THREE.MeshStandardMaterial({ color: 0x4c4842, roughness: 0.96, metalness: 0.02 });
  const logMat = new THREE.MeshStandardMaterial({ color: 0x231711, roughness: 0.96 });
  // Squat metal bowl on a pedestal foot.
  const bowl = new THREE.Mesh(new THREE.CylinderGeometry(1.05, 0.78, 0.5, 24), metalMat);
  bowl.position.y = 0.42; bowl.castShadow = true; g.add(bowl);
  const foot = new THREE.Mesh(new THREE.CylinderGeometry(0.34, 0.5, 0.42, 16), metalMat);
  foot.position.y = 0.0; g.add(foot);
  // Stone rim ring around the lip.
  const rim = new THREE.Mesh(new THREE.TorusGeometry(1.0, 0.13, 8, 28), stoneMat);
  rim.rotation.x = Math.PI / 2; rim.position.y = 0.66; g.add(rim);
  // Charred logs criss-crossed in the bowl.
  for (let i = 0; i < 4; i++) {
    const a = (i / 4) * Math.PI + rnd() * 0.4;
    const log = new THREE.Mesh(new THREE.CylinderGeometry(0.1, 0.12, 1.45, 8), logMat);
    log.rotation.set(Math.PI / 2, a, 0.1 * (i % 2 ? 1 : -1));
    log.position.set(Math.cos(a) * 0.16, 0.6, Math.sin(a) * 0.16);
    log.castShadow = true; g.add(log);
  }
  // Glowing embers nestled among the logs.
  const emberMat = emissive(0xff4a12, 1.8);
  for (let i = 0; i < 12; i++) {
    const a = rnd() * Math.PI * 2, rr = rnd() * 0.72;
    const e = new THREE.Mesh(new THREE.BoxGeometry(0.09, 0.05, 0.09), emberMat);
    e.position.set(Math.cos(a) * rr, 0.6 + rnd() * 0.04, Math.sin(a) * rr);
    e.rotation.y = rnd() * Math.PI; g.add(e);
  }
  // A cluster of small, irregular flame tongues (animated by stepFires) — reads as
  // real fire instead of three giant smooth cones.
  const flames: THREE.Object3D[] = [];
  const matLow = emissive(0xff681c, 1.2), matMid = emissive(0xffaa3a, 1.6), matHigh = emissive(0xffe79a, 2.0);
  for (let i = 0; i < 13; i++) {
    const a = (i / 13) * Math.PI * 2 + rnd() * 0.5;
    const rr = rnd() * 0.5;
    const h = 0.42 + rnd() * 0.72;
    const r = 0.09 + rnd() * 0.1;
    const geo = new THREE.ConeGeometry(r, h, 7); geo.translate(0, h / 2, 0);
    const fl = new THREE.Mesh(geo, h > 0.92 ? matHigh : h > 0.68 ? matMid : matLow);
    fl.position.set(Math.cos(a) * rr, 0.6, Math.sin(a) * rr);
    fl.rotation.z = (rnd() - 0.5) * 0.36;
    g.add(fl); flames.push(fl);
  }
  const light = new THREE.PointLight(0xff8a2a, 0.85, 15, 2);
  light.position.y = 1.3;
  g.add(light);
  g.userData.fire = { flames, light, baseI: light.intensity, phase: x * 0.7 + z * 0.31 };
  return g;
}

/** A little hexagonal gazebo (open posts + peaked roof + hanging lantern) to
 *  shelter a rooftop game table. Entrance side (toward the deck) is left railing-
 *  free. Posts get thin colliders; the centre stays walkable for the table. */

/** A little hexagonal gazebo (open posts + peaked roof + hanging lantern) to
 *  shelter a rooftop game table. Entrance side (toward the deck) is left railing-
 *  free. Posts get thin colliders; the centre stays walkable for the table. */
export function makeGazebo(x: number, z: number, baseY: number, addCollider: AddCollider): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, baseY, z);
  const R = 4.1, postH = 4.2, sides = 6;
  const posts: [number, number][] = [];
  for (let i = 0; i < sides; i++) {
    const a = (i / sides) * Math.PI * 2 + Math.PI / sides;
    posts.push([Math.cos(a) * R, Math.sin(a) * R]);
  }
  for (const [px, pz] of posts) {
    const post = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.18, postH, 10), DARK_WOOD);
    post.position.set(px, postH / 2, pz); post.castShadow = true;
    g.add(post);
    addCollider(x + px - 0.25, x + px + 0.25, z + pz - 0.25, z + pz + 0.25, 3);
  }
  // Low rails between posts — skipped on the deck-facing side (midpoint toward -x).
  for (let i = 0; i < sides; i++) {
    const [ax, az] = posts[i], [bx, bz] = posts[(i + 1) % sides];
    const mx = (ax + bx) / 2, mz = (az + bz) / 2;
    if (mx < -1.6) continue; // entrance gap facing the deck
    const len = Math.hypot(bx - ax, bz - az);
    const rail = new THREE.Mesh(new THREE.BoxGeometry(len, 0.7, 0.12), WOOD);
    rail.position.set(mx, 0.75, mz);
    rail.rotation.y = Math.atan2(bz - az, bx - ax);
    g.add(rail);
  }
  // Peaked hex roof + rim band (shared mats — multiple gazebos merge).
  const rim = new THREE.Mesh(new THREE.CylinderGeometry(R + 0.85, R + 0.85, 0.3, sides), GAZEBO_RIM);
  rim.position.y = postH; g.add(rim);
  const roof = new THREE.Mesh(new THREE.ConeGeometry(R + 0.9, 2.4, sides), GAZEBO_ROOF);
  roof.position.y = postH + 1.25; roof.castShadow = true; g.add(roof);
  const finial = new THREE.Mesh(new THREE.SphereGeometry(0.22, 10, 8), GOLD);
  finial.position.y = postH + 2.5; g.add(finial);
  // Hanging lantern + warm glow under the roof.
  const lantern = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.55, 0.42), emissive(0xffd98a, 0.95));
  lantern.position.y = postH - 0.9; g.add(lantern);
  const light = new THREE.PointLight(0xffd9a0, 0.55, 15, 2);
  light.position.y = postH - 0.7; g.add(light);
  const sign = makeSignSprite("♠️ SKY HOLD'EM", "#46e0c8");
  sign.position.set(0, postH + 1.0, R + 0.2);
  g.add(sign);
  return g;
}

export function buildRooftop(scene: THREE.Scene, addCollider: AddCollider): void {
  const g = new THREE.Group();
  const y = floorBaseY(3); // rooftop deck height
  const lift = <T extends THREE.Object3D>(o: T): T => { o.position.y += y; return o; };

  // Starfield dome — fog-independent so the night sky always reads.
  const N = 900;
  const starPos = new Float32Array(N * 3);
  for (let i = 0; i < N; i++) {
    const t = i * 2.399963;                       // golden-angle scatter
    const ph = Math.acos(1 - 1.7 * ((i + 0.5) / N)); // bias toward the upper dome
    const r = 240;
    starPos[i * 3] = r * Math.sin(ph) * Math.cos(t);
    starPos[i * 3 + 1] = 45 + Math.abs(r * Math.cos(ph)) * 0.8;
    starPos[i * 3 + 2] = r * Math.sin(ph) * Math.sin(t);
  }
  const starGeo = new THREE.BufferGeometry();
  starGeo.setAttribute("position", new THREE.BufferAttribute(starPos, 3));
  g.add(new THREE.Points(starGeo, new THREE.PointsMaterial({
    color: 0xffffff, size: 1.2, sizeAttenuation: true, fog: false, transparent: true, opacity: 0.9,
  })));

  // Moon.
  const moon = new THREE.Mesh(new THREE.SphereGeometry(7, 24, 18),
    new THREE.MeshBasicMaterial({ color: 0xeef2ff, fog: false }));
  moon.position.set(-130, 105, -165);
  g.add(moon);

  // Vegas skyline — a ring of towers with LIT WINDOW facades (so they read as
  // buildings, not flat colored boxes). Unlit + fog-independent so the distant
  // city glows past the scene fog.
  const NEON = [0xff2bd0, 0x2bd0ff, 0x2bff7a, 0xffd23b, 0xff7a3b, 0x8b5bff, 0xff4f6a, 0xffffff];
  // Keep the backdrop towers out of the road SIGHTLINES — not just the local road
  // segment. Looking down a street, a tower anywhere along it reads as "in the road",
  // so the keep-out corridors run the FULL length of each axis: the boulevard open
  // E-W to the horizon, the cross street open N-S through the T (both directions),
  // plus the strip building block.
  const CROSS_HALF = 13, BLVD_N = -62, BLVD_S = -94;
  const inRoad = (x: number, z: number, half: number): boolean =>
    (z > BLVD_S - half && z < BLVD_N + half) ||                                // boulevard corridor (any x)
    (Math.abs(x) < CROSS_HALF + half) ||                                       // cross-street corridor (any z)
    (x > -48 - half && x < 158 + half && z > -270 - half && z < -95 + half) || // strip building block (deep Nugget + v4 Apex hall, back wall z=-268)
    (x > -78 - half && x < -42 + half && z > -64 - half && z < -6 + half) ||   // Starlite theater block (north side, west of the casino)
    (x > 42 - half && x < 116 + half && z > -64 - half && z < -36 + half) ||   // NE storefront parade (north side, east of the plaza)
    (x > -140 - half && x < -78 + half && z > -64 - half && z < -36 + half) || // NW backdrop row
    (x > 112 - half && x < 182 + half && z > -64 - half && z < -36 + half) ||  // NE backdrop row (beyond the clamp)
    (x > 156 - half && x < 214 + half && z > -124 - half && z < -95 + half);   // SE backdrop row (beyond the expanded Apex)
  for (let i = 0; i < 40; i++) {
    const bw = 6 + ((i * 17) % 9), half = bw / 2;
    let a = (i / 40) * Math.PI * 2 + (i % 3) * 0.11;
    let dist = 0, bx = 0, bz = 0;
    // Place on the ring; if it falls in a road sightline, rotate it around to the
    // next clear angle (keeps it on the skyline at its proper distance — a radial
    // push can't clear a tower whose ray runs straight down a road).
    for (let tries = 0; tries < 28; tries++) {
      dist = 80 + ((i * 53) % 70) + Math.max(0, -Math.sin(a)) * 80; // push DUE-south towers well out
      bx = Math.cos(a) * dist; bz = Math.sin(a) * dist;
      if (!inRoad(bx, bz, half)) break;
      a += 0.14;
    }
    const bh = 18 + ((i * 41) % 60);       // 18..78 tall
    const body = new THREE.Mesh(new THREE.BoxGeometry(bw, bh, bw),
      cityTowerMat(i % CITY_TILES, Math.max(2, Math.round(bw / 2.4)), Math.max(3, Math.round(bh / 3.2))));
    body.position.set(bx, bh / 2, bz);
    g.add(body);
    const crown = new THREE.Mesh(new THREE.BoxGeometry(bw + 0.5, 1.4, bw + 0.5), neonMat(NEON[i % NEON.length]));
    crown.position.set(bx, bh, bz);
    g.add(crown);
  }
  // Landmark mega-towers with lit window facades + glowing spires.
  for (const [lx, lz, lh, lc, lv] of [[125, -40, 112, 0x2bd0ff, 0], [-155, 35, 132, 0xff2bd0, 1], [55, 155, 96, 0xffd23b, 2]] as const) {
    const t = new THREE.Mesh(new THREE.BoxGeometry(13, lh, 13), cityTowerMat(lv, 6, Math.round(lh / 3)));
    t.position.set(lx, lh / 2, lz); g.add(t);
    const spire = new THREE.Mesh(new THREE.ConeGeometry(2.2, 16, 8), neonMat(lc));
    spire.position.set(lx, lh + 8, lz); g.add(spire);
  }

  // ── Covered bar pavilion (roof on posts), centre-north of the deck ──
  // Raised ceiling so there's headroom for the hung sign + it feels less cramped.
  const PX0 = -16, PX1 = 16, PZ0 = 15, PZ1 = 33, postH = 5.8;
  const roof = new THREE.Mesh(new THREE.BoxGeometry(PX1 - PX0 + 3, 0.4, PZ1 - PZ0 + 3),
    new THREE.MeshStandardMaterial({ color: 0x241a12, roughness: 0.8 }));
  roof.position.set((PX0 + PX1) / 2, y + postH, (PZ0 + PZ1) / 2);
  roof.castShadow = true;
  g.add(roof);
  for (const [px, pz] of [[PX0, PZ0], [PX1, PZ0], [PX0, PZ1], [PX1, PZ1], [0, PZ0], [0, PZ1]] as const) {
    const post = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.18, postH, 10), DARK_WOOD);
    post.position.set(px, y + postH / 2, pz);
    g.add(post);
  }
  // Neon ceiling strips under the awning so the bar reads lively, not dark/dull.
  for (const [sz, col] of [[19, 0xff4fa3], [29, 0x2bd0ff]] as const) {
    const strip = new THREE.Mesh(new THREE.BoxGeometry(PX1 - PX0 - 1, 0.12, 0.28), emissive(col, 1.1));
    strip.position.set((PX0 + PX1) / 2, y + postH - 0.45, sz);
    g.add(strip);
  }
  const pav = new THREE.PointLight(0xffe0b0, 0.95, 30, 2);
  pav.position.set(0, y + postH - 0.7, 24);
  g.add(pav);

  // Bar counter along the north of the pavilion + back bar, stools, tender.
  const cx = 0, cz = 31.4, len = 12;
  const front = new THREE.Mesh(new THREE.BoxGeometry(len, 1.1, 1.4), WOOD); front.position.set(cx, y + 0.55, cz);
  const top = new THREE.Mesh(new THREE.BoxGeometry(len + 0.4, 0.12, 1.7), GLOSS_TOP); top.position.set(cx, y + 1.16, cz);
  g.add(front, top);
  g.add(makeBackBar(cx, y, len, 33.4));
  for (let i = 0; i < 5; i++) { const s = makeStool(); s.position.set(cx - 5 + i * 2.5, y, 29.8); g.add(s); }
  // Hung from the pavilion roof (no wall up here) above the bar, facing the deck.
  g.add(makeFixedSign("🍸 ROOFTOP BAR", "#ff4fa3", cx, y + 4.2, 30, Math.PI, y + postH, "ceiling"));
  addCollider(cx - len / 2 - 0.2, cx + len / 2 + 0.2, 30.8, 33.4, 3);

  // Covered lounge seating under the pavilion.
  for (const [tx, tz] of [[-10, 20], [10, 20]] as const) { g.add(lift(makeLoungeTable(tx, tz))); }

  // ── Open courtyard garden: tons of plants + lounge clusters + a fire pit ──
  const plantSpots: [number, number][] = [
    [-38, -32], [-28, -32], [-16, -32], [-4, -32], [8, -32], [20, -32], [32, -32], [40, -32],
    [-40, -22], [-26, -20], [26, -20], [40, -20],
    [-40, -8], [40, -8], [-40, 6], [40, 6],
    [-22, -12], [22, -12], [-12, 2], [12, 2],
    [-34, 10], [34, 10], [40, 14], [-40, 18], [40, -2], [-30, -2], [30, 2],
  ];
  for (const [px, pz] of plantSpots) g.add(lift(makePlant(px, pz)));

  // Lounge clusters out on the open deck.
  for (const [tx, tz] of [[-20, -10], [20, -10], [0, 6]] as const) {
    g.add(makeCoffeeTable(tx, tz, y));
    g.add(makeCouch(tx, tz - 1.3, 0, y), makeCouch(tx, tz + 1.3, Math.PI, y));
    addCollider(tx - 1.2, tx + 1.2, tz - 1.7, tz + 1.7, 3);
  }

  // Animated fire pits: a central feature plus two that anchor cosy couch
  // circles out in the garden (the scene flickers their flames + light).
  for (const [fx, fz] of [[0, -18], [-32, -20], [33, -20]] as const) {
    g.add(makeFirePit(fx, fz, y));
    addCollider(fx - 1.4, fx + 1.4, fz - 1.4, fz + 1.4, 3);
  }
  // Couches ringing the two garden fire pits (collider half-extents match each
  // couch's facing — front/back run along x, the side pair along z).
  for (const [fx, fz] of [[-32, -20], [33, -20]] as const) {
    g.add(makeCouch(fx, fz - 2.6, 0, y), makeCouch(fx, fz + 2.6, Math.PI, y));
    g.add(makeCouch(fx - 2.6, fz, Math.PI / 2, y), makeCouch(fx + 2.6, fz, -Math.PI / 2, y));
    for (const [ox, oz, hx, hz] of [[0, -2.6, 1.1, 0.6], [0, 2.6, 1.1, 0.6], [-2.6, 0, 0.6, 1.1], [2.6, 0, 0.6, 1.1]] as const)
      addCollider(fx + ox - hx, fx + ox + hx, fz + oz - hz, fz + oz + hz, 3);
  }

  // ── Rooftop pool (lit water) in the south garden ──
  const PX = 0, PZ = -26, pw = 14, pd = 8;
  const basin = new THREE.Mesh(new THREE.BoxGeometry(pw + 1, 0.6, pd + 1),
    new THREE.MeshStandardMaterial({ color: 0x1b2230, roughness: 0.5, metalness: 0.3 }));
  basin.position.set(PX, y + 0.3, PZ);
  const water = new THREE.Mesh(new THREE.BoxGeometry(pw, 0.5, pd),
    new THREE.MeshStandardMaterial({ color: 0x2b8bff, emissive: 0x1a6fd0, emissiveIntensity: 0.5, roughness: 0.12, metalness: 0.2, transparent: true, opacity: 0.85 }));
  water.position.set(PX, y + 0.52, PZ);
  g.add(basin, water);
  const copMat = new THREE.MeshStandardMaterial({ color: 0xcfc8ba, roughness: 0.7 });
  for (const [cw, cd, ox, oz] of [[pw + 1.6, 0.6, 0, -(pd / 2 + 0.4)], [pw + 1.6, 0.6, 0, pd / 2 + 0.4], [0.6, pd + 1.6, -(pw / 2 + 0.4), 0], [0.6, pd + 1.6, pw / 2 + 0.4, 0]] as const) {
    const strip = new THREE.Mesh(new THREE.BoxGeometry(cw, 0.26, cd), copMat);
    strip.position.set(PX + ox, y + 0.64, PZ + oz);
    g.add(strip);
  }
  const poolLight = new THREE.PointLight(0x3aa0ff, 0.6, 18, 2);
  poolLight.position.set(PX, y + 1.0, PZ);
  g.add(poolLight);
  // No blocking collider over the water — the player can walk straight in for a
  // swim (scene.ts floats + paddles them while inside the pool footprint). Decor
  // colliders are full-height, so a rim collider would wall the pool off — omit it.

  // ── String lights crisscrossing the garden (warm bulbs on light poles) ──
  const polePts: [number, number][] = [[-32, -30], [0, -34], [32, -30], [-36, -6], [36, -6], [-20, 9], [20, 9]];
  for (const [px, pz] of polePts) {
    const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.1, 4.2, 8), DARK_WOOD);
    pole.position.set(px, y + 2.1, pz);
    const cap = new THREE.Mesh(new THREE.SphereGeometry(0.14, 8, 6), emissive(0xffd98a, 0.95));
    cap.position.set(px, y + 4.3, pz);
    g.add(pole, cap);
  }
  const bulbMat = emissive(0xffe0a0, 0.95);
  const wireMat = new THREE.MeshStandardMaterial({ color: 0x161109, roughness: 0.85 });
  const sag = (t: number) => y + 4.0 - Math.sin(Math.PI * t) * 0.6; // gentle droop
  const strings: [number, number, number, number][] = [
    [-32, -30, 0, -34], [0, -34, 32, -30], [-32, -30, -36, -6], [32, -30, 36, -6],
    [-36, -6, -20, 9], [36, -6, 20, 9], [-20, 9, 20, 9],
  ];
  for (const [x1, z1, x2, z2] of strings) {
    // The actual drooping wire the bulbs hang from (was missing → floating globes).
    const pts: THREE.Vector3[] = [];
    for (let i = 0; i <= 16; i++) { const t = i / 16; pts.push(new THREE.Vector3(x1 + (x2 - x1) * t, sag(t), z1 + (z2 - z1) * t)); }
    g.add(new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 16, 0.018, 5, false), wireMat));
    // Anime mode strings chōchin off the same wires instead of bulbs — the
    // festival-lit garden. Fewer of them (they're an order of magnitude bigger
    // than a bulb, so bulb spacing would make a solid wall of paper) and
    // alternating red/warm down each run.
    const segs = isAnime() ? 6 : 12;
    for (let i = 1; i < segs; i++) {
      const t = i / segs;
      const bx = x1 + (x2 - x1) * t, bz = z1 + (z2 - z1) * t;
      if (isAnime()) {
        g.add(makeChochin(bx, sag(t) - 0.02, bz, 0.62, i % 2 === 1));
      } else {
        const b = new THREE.Mesh(new THREE.SphereGeometry(0.08, 6, 5), bulbMat);
        b.position.set(bx, sag(t) - 0.09, bz); // hang just under the wire
        g.add(b);
      }
    }
  }

  // ── Gazebo sheltering the rooftop Xtreme Hold'em table (station at 30,-8) ──
  g.add(makeGazebo(30, -8, y, addCollider));

  // ── Sun loungers flanking the pool (angled back, towel, little side table) ──
  for (const [lx, lz, face] of [[-11, -26, 1], [11, -26, -1]] as const) {
    const lounger = new THREE.Group();
    lounger.position.set(lx, y, lz);
    const frameMat = new THREE.MeshStandardMaterial({ color: 0xe8e2d4, roughness: 0.6 });
    const seat = new THREE.Mesh(new THREE.BoxGeometry(0.7, 0.12, 2.0), frameMat);
    seat.position.set(0, 0.42, 0); seat.castShadow = true; lounger.add(seat);
    const back = new THREE.Mesh(new THREE.BoxGeometry(0.7, 0.12, 0.9), frameMat);
    back.position.set(0, 0.7, -0.8); back.rotation.x = 0.6; lounger.add(back);
    const towel = new THREE.Mesh(new THREE.BoxGeometry(0.62, 0.04, 1.5), new THREE.MeshStandardMaterial({ color: 0x2bd0ff, roughness: 0.9 }));
    towel.position.set(0, 0.49, 0.1); lounger.add(towel);
    for (const lx2 of [-0.3, 0.3]) for (const lz2 of [-0.85, 0.85]) {
      const leg = new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.04, 0.4, 8), DARK_WOOD);
      leg.position.set(lx2, 0.2, lz2); lounger.add(leg);
    }
    lounger.rotation.y = face > 0 ? 0.25 : -0.25;
    g.add(lounger);
    addCollider(lx - 0.6, lx + 0.6, lz - 1.1, lz + 1.1, 3);
  }

  // ── Bistro sets (pedestal cafe table + two stools) tucked against the rails ──
  for (const [bx, bz] of [[-38, 0], [38, 0], [-30, 8], [30, 8]] as const) {
    const post = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.1, 0.9, 10), GLOSS_TOP);
    post.position.set(bx, y + 0.45, bz);
    const ttop = new THREE.Mesh(new THREE.CylinderGeometry(0.55, 0.55, 0.08, 16), WOOD);
    ttop.position.set(bx, y + 0.92, bz);
    g.add(post, ttop);
    for (const dx of [-1.1, 1.1]) { const s = makeStool(); s.position.set(bx + dx, y, bz); g.add(s); }
    addCollider(bx - 0.6, bx + 0.6, bz - 0.6, bz + 0.6, 3);
  }

  // A few more planters in the remaining gaps so the deck reads lush, not bare.
  for (const [px, pz] of [[-30, 14], [30, 14], [-12, 8], [12, 8], [-40, -16], [40, -16]] as const)
    g.add(lift(makePlant(px, pz)));

  // ── Perimeter glass railing + edge safety ──
  // The 1.3 parapet alone is hop-over-able (a jump clears it → you walk off the
  // roof). Add a clear glass balustrade on top (keeps the view) and a FULL-HEIGHT
  // collider along each edge so you physically can't get past the parapet. Edges
  // skip the NW restroom block (own walls) + the east club doorway (z -23..-18).
  const glassMat = new THREE.MeshStandardMaterial({ color: 0xbcd6e6, transparent: true, opacity: 0.16, roughness: 0.08, metalness: 0.2, side: THREE.DoubleSide });
  const railEdges: [number, number, number, number][] = [
    [-44, -36, 44, -36],  // south
    [-28, 36, 44, 36],    // north (east of the restroom)
    [-44, -36, -44, 24],  // west (up to the restroom)
    [44, -36, 44, -23],   // east (south of the club door)
    [44, -18, 44, 36],    // east (north of the club door)
  ];
  for (const [x1, z1, x2, z2] of railEdges) {
    const horizontal = Math.abs(x2 - x1) > Math.abs(z2 - z1);
    const len = Math.hypot(x2 - x1, z2 - z1);
    const mx = (x1 + x2) / 2, mz = (z1 + z2) / 2;
    const glass = new THREE.Mesh(new THREE.BoxGeometry(horizontal ? len : 0.07, 0.95, horizontal ? 0.07 : len), glassMat);
    glass.position.set(mx, y + 1.78, mz); g.add(glass);
    const cap = new THREE.Mesh(new THREE.BoxGeometry(horizontal ? len : 0.11, 0.09, horizontal ? 0.11 : len), GOLD);
    cap.position.set(mx, y + 2.3, mz); g.add(cap);
    if (horizontal) addCollider(Math.min(x1, x2) - 0.2, Math.max(x1, x2) + 0.2, mz - 0.35, mz + 0.35, 3);
    else addCollider(mx - 0.35, mx + 0.35, Math.min(z1, z2) - 0.2, Math.max(z1, z2) + 0.2, 3);
  }

  scene.add(g);
}

/** A two-tier decorative water fountain, origin at base centre. */


/** A grand 3-tier courtyard fountain — stacked basins, a tall central plume + a
 *  ring of arcing jets, and shimmering pools. Tags `userData.fountain` so the
 *  scene collects it and animates the jets/water/glow. Origin at base centre. */

/** A grand 3-tier courtyard fountain — stacked basins, a tall central plume + a
 *  ring of arcing jets, and shimmering pools. Tags `userData.fountain` so the
 *  scene collects it and animates the jets/water/glow. Origin at base centre. */
export function makeGrandFountain(x: number, z: number, baseY: number): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, baseY, z);
  const STONE = new THREE.MeshStandardMaterial({ color: 0x39414c, roughness: 0.72, metalness: 0.12 });
  const STONE2 = new THREE.MeshStandardMaterial({ color: 0x4b535e, roughness: 0.6, metalness: 0.18 });
  // Jets share one material (we animate their SCALE, not the material). Water pools
  // get their OWN materials so their shimmer can be animated without touching the
  // shared emissive cache.
  const jetMat = new THREE.MeshStandardMaterial({ color: 0xc8e8ff, emissive: 0x8fd0ff, emissiveIntensity: 0.55, roughness: 0.3, transparent: true, opacity: 0.85 });
  const jets: THREE.Object3D[] = [];
  const water: THREE.MeshStandardMaterial[] = [];
  const addWater = (geo: THREE.BufferGeometry, y: number) => {
    const m = new THREE.MeshStandardMaterial({ color: 0x2b8bff, emissive: 0x2b8bff, emissiveIntensity: 0.42, roughness: 0.22, metalness: 0.1 });
    const mesh = new THREE.Mesh(geo, m); mesh.position.y = y; g.add(mesh); water.push(m);
  };
  // Tier 1 — big outer basin + pool + rim.
  const basin = new THREE.Mesh(new THREE.CylinderGeometry(4.0, 4.5, 0.9, 40), STONE); basin.position.y = 0.45; basin.castShadow = true; g.add(basin);
  const rim = new THREE.Mesh(new THREE.TorusGeometry(4.0, 0.16, 10, 40), STONE2); rim.rotation.x = Math.PI / 2; rim.position.y = 0.9; g.add(rim);
  addWater(new THREE.CylinderGeometry(3.82, 3.82, 0.5, 40), 0.64);
  // Pedestal → tier 2 bowl + pool.
  const ped1 = new THREE.Mesh(new THREE.CylinderGeometry(0.55, 0.85, 1.8, 18), STONE); ped1.position.y = 1.75; g.add(ped1);
  const bowl2 = new THREE.Mesh(new THREE.CylinderGeometry(2.0, 1.0, 0.45, 30), STONE2); bowl2.position.y = 2.6; g.add(bowl2);
  addWater(new THREE.CylinderGeometry(1.85, 1.85, 0.2, 30), 2.82);
  // Pedestal → tier 3 bowl + pool.
  const ped2 = new THREE.Mesh(new THREE.CylinderGeometry(0.34, 0.5, 1.1, 14), STONE); ped2.position.y = 3.4; g.add(ped2);
  const bowl3 = new THREE.Mesh(new THREE.CylinderGeometry(1.1, 0.6, 0.35, 24), STONE2); bowl3.position.y = 4.0; g.add(bowl3);
  addWater(new THREE.CylinderGeometry(1.0, 1.0, 0.16, 24), 4.2);
  // Tall central plume + a ring of 8 jets arcing up from the big pool.
  const centre = new THREE.Mesh(new THREE.CylinderGeometry(0.09, 0.22, 2.6, 12), jetMat); centre.position.y = 5.6; g.add(centre); jets.push(centre);
  for (let i = 0; i < 8; i++) {
    const a = (i / 8) * Math.PI * 2;
    const pj = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.1, 1.7, 8), jetMat);
    pj.position.set(Math.cos(a) * 3.1, 1.5, Math.sin(a) * 3.1);
    pj.rotation.set(Math.sin(a) * 0.3, 0, -Math.cos(a) * 0.3); // splay outward-up
    g.add(pj); jets.push(pj);
  }
  // A smaller inner ring around tier 2.
  for (let i = 0; i < 4; i++) {
    const a = (i / 4) * Math.PI * 2 + Math.PI / 4;
    const pj = new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.07, 1.0, 8), jetMat);
    pj.position.set(Math.cos(a) * 1.5, 3.0, Math.sin(a) * 1.5);
    pj.rotation.set(Math.sin(a) * 0.25, 0, -Math.cos(a) * 0.25);
    g.add(pj); jets.push(pj);
  }
  const pl = new THREE.PointLight(0x49a8ff, 0.95, 18, 2); pl.position.y = 2.6; g.add(pl);
  g.userData.fountain = { jets, water, light: pl, baseI: 0.95, phase: 0 };
  return g;
}
