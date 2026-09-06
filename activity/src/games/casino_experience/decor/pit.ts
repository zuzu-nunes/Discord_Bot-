import * as THREE from "three";
import { makeStaticSign } from "../building";
import { floorBaseY } from "../layout";
import { ENGAWA_TILE, engawaMaterial } from "../animeInteriors";
import { marbleMaterial } from "../pbrTextures";
import { isAnime } from "../worldStyle";
import { DARK_TIMBER, makeChochin } from "./anime";
import { DARK_WOOD, GLOSS_TOP, GOLD, PORCELAIN, emissive } from "./materials";
import { makeChair, makeSlotCabinet } from "./props";
import { makeSignSprite } from "./signage";
import { AddCollider } from "./types";

/** A round pedestal cocktail/dining table with 3 chairs. */
export function makeLoungeTable(x: number, z: number, dining = false): THREE.Group {
  const tg = new THREE.Group();
  tg.position.set(x, 0, z);
  const pedestal = new THREE.Mesh(new THREE.CylinderGeometry(0.12, 0.22, 0.85, 12), DARK_WOOD);
  pedestal.position.y = 0.42;
  const tableTop = new THREE.Mesh(
    new THREE.CylinderGeometry(0.7, 0.7, 0.1, 20),
    dining ? PORCELAIN : GLOSS_TOP,
  );
  tableTop.position.y = 0.9;
  tableTop.castShadow = true;
  tg.add(pedestal, tableTop);
  for (let i = 0; i < 3; i++) {
    const a = (i / 3) * Math.PI * 2 + 0.4;
    const chair = makeChair();
    chair.position.set(Math.cos(a) * 1.1, 0, Math.sin(a) * 1.1);
    // Face the chair's backrest outward so the seat looks toward the table.
    chair.rotation.y = -a - Math.PI / 2;
    tg.add(chair);
  }
  return tg;
}

// 4. CENTER VIP PIT — chandelier above (0,0) + velvet-rope ring at r≈5.
// Light gold-veined marble shared by the VIP medallion, its inlay strips, and
// the entry-portal columns (ONE cached material → they all merge together).
export let _vipMarble: THREE.MeshStandardMaterial | null = null;

export function vipMarble(): THREE.MeshStandardMaterial {
  // Anime: a raised timber dais, not a marble medallion. Returned rather than
  // recoloured because the vegas material's look lives in a generated marble MAP
  // — tinting it warm gives you warm marble, which is still marble.
  if (isAnime()) return engawaMaterial();
  if (_vipMarble) return _vipMarble;
  _vipMarble = marbleMaterial({ roughness: 0.28 });
  _vipMarble.userData.shared = true; // module-cached — never dispose across re-entries
  _vipMarble.map!.userData.shared = true;
  _vipMarble.normalMap!.userData.shared = true;
  return _vipMarble;
}

/** Scale a disc/plane's UVs so a tiling floor map repeats every `tile` world
 *  units across it. CircleGeometry UVs run 0..1 over the bounding square, so
 *  without this a 12 m medallion gets exactly one plank across it. */
function tileUV(geo: THREE.BufferGeometry, spanU: number, tile: number, spanV = spanU): THREE.BufferGeometry {
  const uv = geo.attributes.uv as THREE.BufferAttribute;
  const ku = spanU / tile, kv = spanV / tile;
  for (let i = 0; i < uv.count; i++) uv.setXY(i, uv.getX(i) * ku, uv.getY(i) * kv);
  uv.needsUpdate = true;
  return geo;
}

export function buildVipPit(scene: THREE.Scene): void {
  const g = new THREE.Group();

  // Marble medallion floor under the cascade chandelier: light gold-veined
  // marble disc with gold border rings and a red velvet centre pad under the
  // table, plus four marble inlay strips running OVER the dark walkway ring
  // toward the atrium colonnade corners — anchors the whole light well.
  const anime = isAnime();
  // Anime: vermilion lacquer where the vegas medallion uses gold leaf. Same
  // rings in the same places — a shrine dais is edged too, just not in gold.
  const goldRing = anime
    ? new THREE.MeshStandardMaterial({ color: 0xd93b28, roughness: 0.45, metalness: 0.05, emissive: 0x5a1108, emissiveIntensity: 0.35, side: THREE.DoubleSide })
    : new THREE.MeshStandardMaterial({ color: 0xd9a93b, emissive: 0x4a3208, emissiveIntensity: 0.5, side: THREE.DoubleSide });
  const medGeo = new THREE.CircleGeometry(6.2, 48);
  if (anime) tileUV(medGeo, 12.4, ENGAWA_TILE);
  const medallion = new THREE.Mesh(medGeo, vipMarble());
  medallion.rotation.x = -Math.PI / 2;
  medallion.position.y = 0.02;
  g.add(medallion);
  const rugTrim = new THREE.Mesh(new THREE.RingGeometry(5.9, 6.2, 48), goldRing);
  rugTrim.rotation.x = -Math.PI / 2;
  rugTrim.position.y = 0.03;
  g.add(rugTrim);
  const innerRing = new THREE.Mesh(new THREE.RingGeometry(2.5, 2.72, 40), goldRing);
  innerRing.rotation.x = -Math.PI / 2;
  innerRing.position.y = 0.03;
  g.add(innerRing);
  const pad = new THREE.Mesh(new THREE.CircleGeometry(2.3, 36),
    new THREE.MeshStandardMaterial({ color: 0x4a0d22, roughness: 0.95 }));
  pad.rotation.x = -Math.PI / 2;
  pad.position.y = 0.026;
  g.add(pad);
  // Inlay strips from the medallion edge to each colonnade plinth (±8.9, ±5.9).
  // In anime these are the stepping-stone paths (tobi-ishi) crossing the gravel
  // bed to the columns — the same four spokes, doing the same job of tying the
  // centre to the colonnade, which is why they keep the strip's exact geometry.
  const stripGeo = new THREE.PlaneGeometry(3.9, 0.55);
  if (anime) tileUV(stripGeo, 3.9, ENGAWA_TILE, 0.55);
  stripGeo.rotateX(-Math.PI / 2);
  for (const [cx, cz] of [[8.9, 5.9], [-8.9, 5.9], [8.9, -5.9], [-8.9, -5.9]] as const) {
    const d = Math.hypot(cx, cz), ux = cx / d, uz = cz / d;
    const rc = 6.25 + 3.9 / 2; // from the medallion edge out to the plinth
    const strip = new THREE.Mesh(stripGeo, vipMarble());
    strip.rotation.y = Math.atan2(-uz, ux); // local +x points at the column
    strip.position.set(ux * rc, 0.028, uz * rc);
    g.add(strip);
  }

  // ── Grand cascade chandelier down the atrium shaft ──────────────────────────
  // Anchored to the SKYLIGHT cap at the top of the void (the old single fixture
  // floated with its cord in mid-air; this one owns the whole shaft): a long gold
  // stem with three gold tiers stepping down + out, warm candle bulbs and crystal
  // drops. Pure emissive + two shared materials — static, merge-friendly, no
  // lights — and visible from the ground hall, mezzanine, and penthouse rails.
  {
    const ch = new THREE.Group();
    const stemTop = floorBaseY(3) - 0.05; // just under the walk-on skylight panel
    const stemLen = stemTop - 14.6;
    const stem = new THREE.Mesh(new THREE.CylinderGeometry(0.07, 0.07, stemLen, 8), anime ? DARK_TIMBER : GOLD);
    stem.position.y = 14.6 + stemLen / 2; ch.add(stem);
    if (anime) {
      // Anime: the same three-tier cascade down the same shaft, but the tiers
      // are timber hoops carrying paper lanterns. This is the fixture the whole
      // atrium is composed around — visible from the hall, both mezzanine rails
      // and the rooftop — so it can't stay a crystal chandelier and have the
      // building read as anything but Vegas from any of those four vantages.
      for (const [r, y] of [[1.0, 21.0], [1.7, 18.2], [2.5, 15.4]] as const) {
        const hoop = new THREE.Mesh(new THREE.TorusGeometry(r, 0.07, 8, 28), DARK_TIMBER);
        hoop.rotation.x = Math.PI / 2; hoop.position.y = y; ch.add(hoop);
        for (let i = 0; i < 4; i++) { // suspension cords back to the stem
          const a = (i / 4) * Math.PI * 2 + 0.4;
          const cord = new THREE.Mesh(new THREE.CylinderGeometry(0.02, 0.02, r, 5), DARK_TIMBER);
          cord.rotation.z = Math.PI / 2; cord.rotation.y = -a;
          cord.position.set(Math.cos(a) * r / 2, y, Math.sin(a) * r / 2); ch.add(cord);
        }
        // Lanterns hang BELOW their hoop (makeChochin's y is the cap), so each
        // tier's lamps sit in the gap over the tier beneath instead of inside it.
        const n = Math.max(5, Math.round(r * 4));
        for (let i = 0; i < n; i++) {
          const a = (i / n) * Math.PI * 2 + (r > 2 ? 0.3 : 0);
          ch.add(makeChochin(Math.cos(a) * r, y - 0.1, Math.sin(a) * r, 1.5, i % 2 === 0));
        }
      }
      const drop = new THREE.Mesh(new THREE.ConeGeometry(0.2, 0.7, 10), DARK_TIMBER);
      drop.position.y = 14.25; drop.rotation.x = Math.PI; ch.add(drop);
      g.add(ch);
    } else {
    const candleMat = emissive(0xffd9a0, 1.3);
    const candleGeo = new THREE.SphereGeometry(0.08, 8, 8);
    const crystalMat = emissive(0xfff4d6, 0.7);
    const crystalGeo = new THREE.OctahedronGeometry(0.12);
    const spokeGeo = new THREE.CylinderGeometry(0.03, 0.03, 1, 6); spokeGeo.rotateZ(Math.PI / 2); // along +X
    const tiers: [number, number][] = [[1.0, 21.0], [1.7, 18.2], [2.5, 15.4]]; // [radius, world y], widening downward
    for (const [r, y] of tiers) {
      const ring = new THREE.Mesh(new THREE.TorusGeometry(r, 0.08, 10, 36), GOLD);
      ring.rotation.x = Math.PI / 2; ring.position.y = y; ch.add(ring);
      for (let i = 0; i < 4; i++) { // spokes tying the ring back to the stem
        const a = (i / 4) * Math.PI * 2 + 0.4;
        const sp = new THREE.Mesh(spokeGeo, GOLD);
        sp.scale.x = r; sp.rotation.y = -a;
        sp.position.set(Math.cos(a) * r / 2, y, Math.sin(a) * r / 2); ch.add(sp);
      }
      const n = Math.round(r * 10);
      for (let i = 0; i < n; i++) {
        const a = (i / n) * Math.PI * 2;
        const c = new THREE.Mesh(candleGeo, candleMat);
        c.position.set(Math.cos(a) * r, y + 0.1, Math.sin(a) * r); ch.add(c);
        const cr = new THREE.Mesh(crystalGeo, crystalMat);
        cr.position.set(Math.cos(a + 0.15) * (r - 0.2), y - 0.28, Math.sin(a + 0.15) * (r - 0.2)); ch.add(cr);
      }
    }
    const finial = new THREE.Mesh(new THREE.ConeGeometry(0.22, 0.8, 12), GOLD);
    finial.position.y = 14.2; ch.add(finial);
    g.add(ch);
    }
  }

  // Velvet-rope stanchion ring at radius ~5 with two entrance gaps.
  const N = 12;
  const ropeMat = emissive(0x8b1530, 0.25);
  const posts: THREE.Vector3[] = [];
  // Gaps centered near angle indices 0 and N/2 (entrances toward +Z and -Z).
  const skip = new Set([0, 1, N / 2, N / 2 + 1]);
  for (let i = 0; i < N; i++) {
    const a = (i / N) * Math.PI * 2;
    const px = Math.cos(a) * 5, pz = Math.sin(a) * 5;
    if (!skip.has(i)) {
      const post = new THREE.Group();
      post.position.set(px, 0, pz);
      const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.05, 0.95, 12), GOLD);
      pole.position.y = 0.5;
      const ball = new THREE.Mesh(new THREE.SphereGeometry(0.1, 12, 10), GOLD);
      ball.position.y = 1.0;
      const foot = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.26, 0.08, 14), DARK_WOOD);
      foot.position.y = 0.04;
      post.add(foot, pole, ball);
      g.add(post);
    }
    posts.push(new THREE.Vector3(px, 0.78, pz));
  }
  // Drape ropes between consecutive posts that both exist (skip across gaps).
  for (let i = 0; i < N; i++) {
    const aIdx = i, bIdx = (i + 1) % N;
    if (skip.has(aIdx) || skip.has(bIdx)) continue;
    const a = posts[aIdx], b = posts[bIdx];
    const mid = a.clone().add(b).multiplyScalar(0.5);
    const dir = b.clone().sub(a);
    const length = dir.length();
    const rope = new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.04, length, 8), ropeMat);
    rope.position.copy(mid);
    rope.position.y = 0.74;
    // Lay the (Y-axis) cylinder along the post-to-post direction so it drapes
    // horizontally. (lookAt pointed the wrong axis and left the ropes vertical.)
    rope.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir.clone().normalize());
    g.add(rope);
  }
  // NOTE: ropes/stanchions get NO colliders — players must reach the table.

  scene.add(g);
}

/** A roped-off VIP table area: round rug + gold-stanchion velvet-rope ring with
 *  two entrance gaps, centred on (cx,cz) at `floor`. The playable table itself
 *  comes from the matching STATION (buildStation) placed at the same spot. */

/** A roped-off VIP table area: round rug + gold-stanchion velvet-rope ring with
 *  two entrance gaps, centred on (cx,cz) at `floor`. The playable table itself
 *  comes from the matching STATION (buildStation) placed at the same spot. */
export function buildRopedTable(scene: THREE.Scene, cx: number, cz: number, floor: number, label: string, signColor: string, radius = 4): void {
  const g = new THREE.Group();
  g.position.set(cx, floorBaseY(floor), cz);
  const rug = new THREE.Mesh(new THREE.CircleGeometry(radius + 1.2, 44),
    new THREE.MeshStandardMaterial({ color: 0x4a0d22, roughness: 0.95 }));
  rug.rotation.x = -Math.PI / 2; rug.position.y = 0.02; g.add(rug);
  const trim = new THREE.Mesh(new THREE.RingGeometry(radius + 0.9, radius + 1.2, 44),
    new THREE.MeshStandardMaterial({ color: 0xd9a93b, emissive: 0x4a3208, emissiveIntensity: 0.5, side: THREE.DoubleSide }));
  trim.rotation.x = -Math.PI / 2; trim.position.y = 0.03; g.add(trim);

  const N = 12;
  const ropeMat = emissive(0x8b1530, 0.25);
  const skip = new Set([0, N / 2]); // single-post entrance gaps toward ±X
  const posts: THREE.Vector3[] = [];
  for (let i = 0; i < N; i++) {
    const a = (i / N) * Math.PI * 2;
    const px = Math.cos(a) * radius, pz = Math.sin(a) * radius;
    if (!skip.has(i)) {
      const post = new THREE.Group();
      post.position.set(px, 0, pz);
      const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.05, 0.95, 12), GOLD); pole.position.y = 0.5;
      const ball = new THREE.Mesh(new THREE.SphereGeometry(0.1, 12, 10), GOLD); ball.position.y = 1.0;
      const foot = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.26, 0.08, 14), DARK_WOOD); foot.position.y = 0.04;
      post.add(foot, pole, ball);
      g.add(post);
    }
    posts.push(new THREE.Vector3(px, 0.74, pz));
  }
  for (let i = 0; i < N; i++) {
    const b = (i + 1) % N;
    if (skip.has(i) || skip.has(b)) continue;
    const dir = posts[b].clone().sub(posts[i]);
    const rope = new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.04, dir.length(), 8), ropeMat);
    rope.position.copy(posts[i].clone().add(posts[b]).multiplyScalar(0.5));
    rope.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir.clone().normalize());
    g.add(rope);
  }
  const sign = makeSignSprite(label, signColor);
  sign.position.set(0, 3.0, 0);
  g.add(sign);
  scene.add(g);
}

/** Grand roped-off Hold'em pits filling the open upper mezzanines (floors 1-2):
 *  one Xtreme Hold'em + one Texas Hold'em per floor, flanking the atrium. */

/** Grand roped-off Hold'em pits filling the open upper mezzanines (floors 1-2):
 *  one Xtreme Hold'em + one Texas Hold'em per floor, flanking the atrium. */
export function buildUpperRopedPits(scene: THREE.Scene): void {
  for (const floor of [1, 2]) {
    buildRopedTable(scene, -16, 11, floor, "♠️ XTREME HOLD'EM", "#46e0c8");
    buildRopedTable(scene, 16, 11, floor, "🃏 TEXAS HOLD'EM", "#ffd24a");
  }
}

/** Crystal chandelier hung from a real ceiling. `topY` is the ceiling the cord
 *  anchors to; the fixture body hangs ~1.6 below it. */

/** Crystal chandelier hung from a real ceiling. `topY` is the ceiling the cord
 *  anchors to; the fixture body hangs ~1.6 below it. */
export function makeChandelier(x: number, z: number, topY: number): THREE.Group {
  const chand = new THREE.Group();
  chand.position.set(x, topY - 1.6, z);
  // Cord runs from the fixture body UP to exactly the ceiling (top at local y=1.6
  // → world topY), so it never pokes through the ceiling / floor above.
  const cord = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.05, 1.6, 8), DARK_WOOD);
  cord.position.y = 0.8;
  chand.add(cord);

  // Anime: a lantern cluster on a timber hoop. Same anchor, same 1.6 drop, same
  // ~1.5 radius and the same point light, so every caller's headroom and lighting
  // budget are unchanged — this is the light fitting for the Nugget's two halls
  // and the casino lounge, and all three were still lit by cut crystal.
  if (isAnime()) {
    const hoop = new THREE.Mesh(new THREE.TorusGeometry(1.35, 0.08, 8, 28), DARK_TIMBER);
    hoop.rotation.x = Math.PI / 2; chand.add(hoop);
    for (let i = 0; i < 4; i++) {
      const a = (i / 4) * Math.PI * 2 + 0.4;
      const spoke = new THREE.Mesh(new THREE.CylinderGeometry(0.025, 0.025, 1.35, 5), DARK_TIMBER);
      spoke.rotation.z = Math.PI / 2; spoke.rotation.y = -a;
      spoke.position.set(Math.cos(a) * 0.675, 0, Math.sin(a) * 0.675);
      chand.add(spoke);
    }
    // Ring of eight lanterns plus one larger in the middle, alternating red and
    // cream so the fitting has the two-tone rhythm a matsuri lantern run does.
    for (let i = 0; i < 8; i++) {
      const a = (i / 8) * Math.PI * 2;
      chand.add(makeChochin(Math.cos(a) * 1.35, 0, Math.sin(a) * 1.35, 1.15, i % 2 === 0));
    }
    chand.add(makeChochin(0, 0.25, 0, 1.5, true));
    const animeLight = new THREE.PointLight(0xffc98a, 0.8, 28, 1.5);
    animeLight.position.y = -0.6;
    chand.add(animeLight);
    return chand;
  }
  // Four gold tiers (a small crown up top down to a wide base ring).
  const tiers = [[0.3, 1.15], [0.65, 0.85], [1.05, 0.45], [1.5, 0]] as const;
  for (const [r, y] of tiers) {
    const ring = new THREE.Mesh(new THREE.TorusGeometry(r, 0.07, 10, 32), GOLD);
    ring.rotation.x = Math.PI / 2;
    ring.position.y = y;
    chand.add(ring);
  }
  // Warm "candle" bulbs spaced around each ring.
  const candleMat = emissive(0xffd9a0, 1.3);
  const candleGeo = new THREE.SphereGeometry(0.06, 8, 8);
  for (const [r, y] of tiers) {
    const n = Math.max(6, Math.round(r * 8));
    for (let i = 0; i < n; i++) {
      const a = (i / n) * Math.PI * 2;
      const c = new THREE.Mesh(candleGeo, candleMat);
      c.position.set(Math.cos(a) * r, y + 0.07, Math.sin(a) * r);
      chand.add(c);
    }
  }
  // Draping crystal strands hanging from the wide base ring.
  const crystalMat = emissive(0xfff4d6, 0.7);
  const crystalGeo = new THREE.OctahedronGeometry(0.11);
  for (let i = 0; i < 18; i++) {
    const a = (i / 18) * Math.PI * 2;
    for (let j = 0; j < 3; j++) {
      const rr = 1.5 - j * 0.18;
      const cr = new THREE.Mesh(crystalGeo, crystalMat);
      cr.scale.setScalar(1 - j * 0.18);
      cr.position.set(Math.cos(a) * rr, -0.18 - j * 0.26, Math.sin(a) * rr);
      chand.add(cr);
    }
  }
  // Central finial spire pointing down.
  const finial = new THREE.Mesh(new THREE.ConeGeometry(0.16, 0.5, 12), GOLD);
  finial.position.y = -0.45;
  finial.rotation.x = Math.PI;
  chand.add(finial);
  const chandLight = new THREE.PointLight(0xffe6b0, 0.8, 28, 1.5);
  chandLight.position.y = -0.2;
  chand.add(chandLight);
  return chand;
}

// 5. DECORATIVE SLOT BANKS lining the hall's north/south inner walls.
export function buildSlotBanks(scene: THREE.Scene, addCollider: AddCollider): void {
  const banks: [number, number, number][] = [
    // [x, z, faceRotY] — face toward the room center.
    [-13, 19.5, Math.PI], [-9, 19.5, Math.PI], [9, 19.5, Math.PI], [13, 19.5, Math.PI],
    [-13, -19.5, 0], [-9, -19.5, 0], [9, -19.5, 0], [13, -19.5, 0],
  ];
  for (const [x, z, rot] of banks) {
    const cab = makeSlotCabinet(x, z, rot);
    scene.add(cab);
    // Small footprint collider (cabinet ~1.2 wide x 0.9 deep, +margin).
    addCollider(x - 0.7, x + 0.7, z - 0.55, z + 0.55);
  }

  // Lit topper signs over each cabinet pair — the classic casino-floor glow
  // layer at eye level. Gold end posts + a neon sign header + an amber bulb
  // strip; one topper per pair, facing the room centre like the cabinets.
  const toppers: [number, number, string, string][] = [
    [-11, 19.5, "🎰 SLOTS", "#ffd23b"], [11, 19.5, "💰 JACKPOT", "#ff9a2e"],
    [-11, -19.5, "💎 LUCKY REELS", "#2bd0ff"], [11, -19.5, "🎰 SLOTS", "#ffd23b"],
  ];
  const g = new THREE.Group();
  for (const [cx, z, text, color] of toppers) {
    const faceNorth = z > 0; // north row faces -z (room centre); south row faces +z
    for (const px of [cx - 3, cx + 3]) {
      const post = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.08, 3.1, 8), GOLD);
      post.position.set(px, 1.55, z); g.add(post);
    }
    const sign = makeStaticSign(text, color, true, faceNorth, 0.5);
    sign.position.set(cx, 3.35, z + (faceNorth ? -0.08 : 0.08));
    g.add(sign);
    const strip = new THREE.Mesh(new THREE.BoxGeometry(6.2, 0.09, 0.09), emissive(0xffd98a, 1.1));
    strip.position.set(cx, 2.95, z + (faceNorth ? -0.06 : 0.06));
    g.add(strip);
  }
  scene.add(g);
}
