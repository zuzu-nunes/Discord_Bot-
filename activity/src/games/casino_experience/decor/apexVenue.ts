// Apex Karting: everything inside the hall that ISN'T the ribbon itself —
// pit garages, the jumbotron, sponsor banners, the spectator gantry, marshal
// posts and trackside boards.
//
// Split out of strip.ts because the v4 hall is 169u deep and its dressing grew
// past the point where it belonged inline in a function that also builds five
// other venues. Takes the built track so every hand-placed piece can be
// clearance-checked against the ribbon rather than trusting coordinates that
// were true for whichever spline was current when they were written.

import * as THREE from "three";
import { buildAvatar } from "../avatars";
import { makeStaticSign } from "../building";
import { KartTrack, PIT_GAPS, PIT_WALKWAY, WALKWAY_HALF_W, groundClear, ribbonEdge } from "../karting";
import { markShared } from "../sharedResources";
import { emissive } from "./materials";
import { AddCollider } from "./types";

const STEEL = new THREE.MeshStandardMaterial({ color: 0x8a8f9a, roughness: 0.4, metalness: 0.75 });
const DARK_STEEL = new THREE.MeshStandardMaterial({ color: 0x23262e, roughness: 0.6, metalness: 0.5 });
const PANEL = new THREE.MeshStandardMaterial({ color: 0x1b1e25, roughness: 0.85 });
const ROLLER = new THREE.MeshStandardMaterial({ color: 0x2f343d, roughness: 0.7, metalness: 0.3 });
markShared(STEEL, DARK_STEEL, PANEL, ROLLER);

/** Sponsor cloth — bold block colour with a name knocked out of it. Cached per
 *  (text,colour) so the eight banners around the hall share four textures. */
const _bannerCache = new Map<string, THREE.CanvasTexture>();
function bannerTexture(text: string, bg: string, fg: string): THREE.CanvasTexture {
  const key = `${text}|${bg}`;
  const hit = _bannerCache.get(key);
  if (hit) return hit;
  const c = document.createElement("canvas");
  c.width = 512; c.height = 128;
  const x = c.getContext("2d")!;
  x.fillStyle = bg; x.fillRect(0, 0, 512, 128);
  x.fillStyle = fg;
  x.font = "bold 72px system-ui, sans-serif";
  x.textAlign = "center"; x.textBaseline = "middle";
  x.fillText(text, 256, 68);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  markShared(t);
  _bannerCache.set(key, t);
  return t;
}

/** Live-ish jumbotron face: standings board look, baked (no per-frame cost). */
function jumbotronTexture(): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = 512; c.height = 288;
  const x = c.getContext("2d")!;
  x.fillStyle = "#06080d"; x.fillRect(0, 0, 512, 288);
  x.fillStyle = "#2bffd0";
  x.font = "bold 34px system-ui, sans-serif";
  x.fillText("APEX  LIVE", 18, 44);
  x.font = "bold 22px ui-monospace, monospace";
  const rows: [string, string, string][] = [
    ["1", "VIPER", "0:34.812"],
    ["2", "ROOK", "0:35.104"],
    ["3", "ACE", "0:35.660"],
    ["4", "NOVA", "0:36.021"],
    ["5", "DASH", "0:36.884"],
  ];
  rows.forEach(([p, n, t], i) => {
    const y = 92 + i * 36;
    x.fillStyle = i === 0 ? "#ffd23b" : "#cfe6ff";
    x.fillText(p.padStart(2, " "), 20, y);
    x.fillText(n, 70, y);
    x.fillStyle = i === 0 ? "#ffd23b" : "#8fd0ff";
    x.fillText(t, 300, y);
  });
  x.strokeStyle = "#1b2430"; x.lineWidth = 2;
  for (let i = 0; i < 5; i++) { x.beginPath(); x.moveTo(16, 102 + i * 36); x.lineTo(496, 102 + i * 36); x.stroke(); }
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  markShared(t);
  return t;
}

/** Overhead layout, exported so apexVenue.test.ts can assert the clearances
 *  instead of trusting the arithmetic in these comments.
 *
 *  Banners hang between the top deck (which peaks at y≈11.7 beneath them) and
 *  the lighting trusses at 15.95. A kart plus driver stands ~1.9 above the
 *  ribbon, so the banner's underside has to clear the deck by more than that —
 *  at the first attempt it cleared by 1.5 and the top deck ran through it. */
export const APEX_BANNERS = { xs: [98, 142], zs: [-118, -152, -186, -220, -250], y: 14.9, w: 8, h: 1.6 };
export const APEX_JUMBOTRON = { x: 120, z: -266.6, y: 11.5, w: 16, h: 9 };
/** The hall's front doorway, x[94,100] at z=-99 (see decor/strip.ts: door centre
 *  97, width 6). Nothing in the pit may sit across it — an earlier lane started
 *  at x=96 and you walked into the building through the pits. */
export const APEX_DOOR = { x0: 94, x1: 100 };

/** Pit lane slab (north-south, west of the east straight) + garage bay centres,
 *  which are z values here because the bays face east across the lane.
 *  KART_PITS in karting.ts parks the mountable karts on this slab, so the two
 *  have to agree.
 *
 *  Sited here because the east straight's west edge is at y=0.14 for its whole
 *  length — level with the lane — so the connections are flat aprons with no
 *  slope at all. */
export const APEX_PIT_LANE = {
  x0: 126, x1: 138, z0: -236, z1: -204,
  bays: [-210, -218, -226],
};

/** A panel readable from BOTH sides — two single-sided faces back to back, the
 *  rear one turned 180°.
 *
 *  THREE.DoubleSide does not do this. It draws the same texture on the back
 *  face with its UVs unchanged, so from behind you read the artwork mirrored:
 *  fine for cloth or a colour field, useless for anything with text on it. */
function doubleSidedPanel(w: number, h: number, mat: THREE.Material): THREE.Group {
  const grp = new THREE.Group();
  const front = new THREE.Mesh(new THREE.PlaneGeometry(w, h), mat);
  front.position.z = 0.03;
  const back = new THREE.Mesh(new THREE.PlaneGeometry(w, h), mat);
  back.position.z = -0.03;
  back.rotation.y = Math.PI; // turned to face the other way, so the text reads
  grp.add(front, back);
  return grp;
}

/** Build the hall dressing. `g` is the venue group (static → merged). */
export function buildApexVenue(g: THREE.Group, addCollider: AddCollider, track: KartTrack): void {
  // ── PIT LANE ─────────────────────────────────────────────────────────────
  // Runs NORTH-SOUTH alongside the east straight, in the empty bay west of it.
  //
  // This is the third location, and the first one that works. The problem was
  // never the ramp geometry — it was the site. Against the hairpin the track
  // sits ~2.7u up on banked, still-descending ribbon, so any connection needed
  // a 17u ramp, and a long shallow ramp at the edge of a dark hall reads as a
  // floating sheet however it is built. Here the straight's west edge is at
  // y=0.14 for its entire length: the same height as the lane. The connections
  // are FLAT APRONS, not ramps. There is no slope to get wrong.
  //
  // It also puts the pit well away from the front door, which the north-bay
  // version kept crowding.
  const { x0: LANE_X0, x1: LANE_X1, z0: LANE_Z0, z1: LANE_Z1 } = APEX_PIT_LANE;
  const LANE_Y = 0.15;
  {
    const lane = new THREE.Mesh(
      new THREE.BoxGeometry(LANE_X1 - LANE_X0, 0.1, LANE_Z1 - LANE_Z0),
      new THREE.MeshStandardMaterial({ color: 0x1a1d24, roughness: 0.55, metalness: 0.1 }));
    lane.position.set((LANE_X0 + LANE_X1) / 2, 0.1, (LANE_Z0 + LANE_Z1) / 2);
    lane.receiveShadow = true;
    g.add(lane);
    // Edge line along the east side, between the lane and the racing line.
    const line = new THREE.Mesh(new THREE.BoxGeometry(0.18, 0.02, LANE_Z1 - LANE_Z0),
      new THREE.MeshStandardMaterial({ color: 0xd8d8dc, roughness: 0.8 }));
    line.position.set(LANE_X1 - 0.6, LANE_Y + 0.01, (LANE_Z0 + LANE_Z1) / 2);
    g.add(line);
  }

  // Garages along the WEST wall of the lane, openings facing EAST onto it.
  APEX_PIT_LANE.bays.forEach((cz, b) => {
    const back = LANE_X0, front = LANE_X0 + 4.6;
    for (const sz of [-2.5, 2.5]) {
      const w = new THREE.Mesh(new THREE.BoxGeometry(front - back, 3.8, 0.25), PANEL);
      w.position.set((back + front) / 2, 1.9, cz + sz); g.add(w);
    }
    const wall = new THREE.Mesh(new THREE.BoxGeometry(0.3, 3.8, 5.25), PANEL);
    wall.position.set(back, 1.9, cz); g.add(wall);
    addCollider(back - 0.2, back + 0.2, cz - 2.7, cz + 2.7);
    const roll = new THREE.Mesh(new THREE.BoxGeometry(0.3, 0.7, 4.9), ROLLER);
    roll.position.set(front, 3.3, cz); g.add(roll);
    const header = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.5, 5.25), DARK_STEEL);
    header.position.set(front, 3.85, cz); g.add(header);
    const num = makeStaticSign(`${b + 1}`, "#ffd23b", false, true, 0.5);
    num.position.set(front + 0.12, 4.3, cz); num.rotation.y = Math.PI / 2; g.add(num);
    const glow = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.1, 4.2), emissive(0xffd9a0, 1.6));
    glow.position.set(back + 1.2, 3.5, cz); g.add(glow);
    const bench = new THREE.Mesh(new THREE.BoxGeometry(0.7, 0.9, 4.0), DARK_STEEL);
    bench.position.set(back + 0.6, 0.45, cz); g.add(bench);
    const tyreGeo = new THREE.CylinderGeometry(0.4, 0.4, 0.55, 10);
    const tyreMat = new THREE.MeshStandardMaterial({ color: 0x121216, roughness: 0.9 });
    for (let i = 0; i < 3; i++) {
      const ty = new THREE.Mesh(tyreGeo, tyreMat);
      ty.position.set(back + 1.0, 0.28 + i * 0.55, cz + 1.9); g.add(ty);
    }
    const mech = buildAvatar({ skin: (b * 3) % 7, hair: 2, shirt: 5 }, { shadows: false });
    mech.position.set(back + 1.6, 0, cz - 1.1);
    mech.rotation.y = Math.PI / 2; // facing east, out of the bay
    g.add(mech);
  });

  // ── PIT APRONS ───────────────────────────────────────────────────────────
  // Flat tarmac joining the lane to the ribbon's edge at each opening. Built
  // from ribbonEdge() so an apron and its opening cannot drift apart, and level
  // because the track is level here — no embankments, no slope, no ramp.
  const coneGeo = new THREE.CylinderGeometry(0.02, 0.24, 0.6, 10);
  const coneMat = new THREE.MeshStandardMaterial({ color: 0xff6a1f, roughness: 0.75 });
  const bandGeo = new THREE.CylinderGeometry(0.13, 0.17, 0.12, 10);
  const bandMat = new THREE.MeshStandardMaterial({ color: 0xf2f2f5, roughness: 0.8 });
  const coneBaseGeo = new THREE.BoxGeometry(0.52, 0.05, 0.52);
  markShared(coneMat, bandMat);

  PIT_GAPS.forEach((gap, gi) => {
    const eA = ribbonEdge(track, gap.from, gap.side);
    const eB = ribbonEdge(track, gap.to, gap.side);
    // Lane-side corners sit straight across at the lane's edge, same height.
    const lA = new THREE.Vector3(LANE_X1, LANE_Y, eA.z);
    const lB = new THREE.Vector3(LANE_X1, LANE_Y, eB.z);

    const apron = new THREE.BufferGeometry();
    apron.setAttribute("position", new THREE.Float32BufferAttribute([
      eA.x, eA.y, eA.z,
      eB.x, eB.y, eB.z,
      lA.x, lA.y, lA.z,
      lB.x, lB.y, lB.z,
    ], 3));
    apron.setIndex([0, 1, 2, 1, 3, 2]);
    apron.computeVertexNormals();
    g.add(new THREE.Mesh(apron, new THREE.MeshStandardMaterial({
      color: 0x1f232a, roughness: 0.6, metalness: 0.1, side: THREE.DoubleSide,
    })));

    // Hatched edge marking along the apron's outer side, the way a pit entry is
    // painted off from the racing line.
    for (let h = 0; h < 5; h++) {
      const t0 = h / 5, t1 = t0 + 0.55 / 5;
      const p0 = new THREE.Vector3().lerpVectors(eA, eB, t0);
      const p1 = new THREE.Vector3().lerpVectors(eA, eB, t1);
      const q0 = new THREE.Vector3().lerpVectors(lA, lB, t0);
      const q1 = new THREE.Vector3().lerpVectors(lA, lB, t1);
      const hatch = new THREE.BufferGeometry();
      hatch.setAttribute("position", new THREE.Float32BufferAttribute([
        p0.x, p0.y + 0.02, p0.z, p1.x, p1.y + 0.02, p1.z,
        q0.x, q0.y + 0.02, q0.z, q1.x, q1.y + 0.02, q1.z,
      ], 3));
      hatch.setIndex([0, 1, 2, 1, 3, 2]);
      hatch.computeVertexNormals();
      g.add(new THREE.Mesh(hatch, new THREE.MeshStandardMaterial({
        color: 0x6a7078, roughness: 0.9, side: THREE.DoubleSide,
      })));
    }

    // Cones close the ENTRY only. Barricading both ends reads as abandoned;
    // blocking the way in is how a pit lane is actually shut.
    if (gi !== 0) return;
    const a = new THREE.Vector3().lerpVectors(eA, lA, 0.5);
    const b = new THREE.Vector3().lerpVectors(eB, lB, 0.5);
    for (let i = 0; i < 6; i++) {
      const p = new THREE.Vector3().lerpVectors(a, b, (i + 0.5) / 6);
      const base = new THREE.Mesh(coneBaseGeo, coneMat); base.position.set(p.x, p.y + 0.05, p.z); g.add(base);
      const cone = new THREE.Mesh(coneGeo, coneMat); cone.position.set(p.x, p.y + 0.35, p.z); g.add(cone);
      const band = new THREE.Mesh(bandGeo, bandMat); band.position.set(p.x, p.y + 0.37, p.z); g.add(band);
    }
  });

  // No overhead gantry across the lane: its east post landed on the entry
  // apron, and the walkway's pole signs (EXIT one way, PIT LANE the other)
  // already carry the wayfinding it was added for. The cones across the entry
  // ramp say "closed" on their own.

  // ── JUMBOTRON ────────────────────────────────────────────────────────────
  // Hung on the SOUTH WALL above the grandstand, facing north up the length of
  // the hall — where a real venue puts the board, and visible from the whole
  // main straight and the south loop.
  //
  // It was previously on a mast in the middle of the south bay, which put it
  // straight through the climb to the top deck: 19 track samples ran through
  // the screen volume at y≈8.5. Every other hand-placed prop in this file gets
  // clearance-checked and this one, the largest of them, did not. A wall mount
  // sidesteps the question — the wall is 14u behind the nearest ribbon edge —
  // but it is asserted anyway, because "obviously clear" is what the mast was.
  {
    const { x: jx, z: jz, y: jy, w: jw, h: jh } = APEX_JUMBOTRON;
    if (groundClear(track, jx, jz, jw / 2, jy + jh / 2)) {
      const frame = new THREE.Mesh(new THREE.BoxGeometry(jw + 0.8, jh + 0.8, 0.5), DARK_STEEL);
      frame.position.set(jx, jy, jz); g.add(frame);
      const face = new THREE.Mesh(new THREE.PlaneGeometry(jw, jh),
        new THREE.MeshBasicMaterial({ map: jumbotronTexture() }));
      face.position.set(jx, jy, jz + 0.28); g.add(face); // single face: its back is the wall
      // Bracket arms back to the wall, and a warm wash on the crowd below.
      for (const ox of [-6.5, 6.5]) {
        const arm = new THREE.Mesh(new THREE.BoxGeometry(0.3, 0.3, 1.4), STEEL);
        arm.position.set(jx + ox, jy + jh / 2 - 0.6, jz - 0.85); g.add(arm);
      }
      const wash = new THREE.Mesh(new THREE.BoxGeometry(jw, 0.16, 0.3), emissive(0x8fd0ff, 1.4));
      wash.position.set(jx, jy - jh / 2 - 0.5, jz + 0.3); g.add(wash);
    }
  }

  // ── WALKWAY OUT OF THE PITS ──────────────────────────────────────────────
  buildWalkway(g, track);

  // ── SPONSOR BANNERS ──────────────────────────────────────────────────────
  // Hung from the roof structure well above the y11 top deck.
  const sponsors: [string, string, string][] = [
    ["APEX", "#c8232c", "#ffffff"],
    ["NITRO", "#1c8cff", "#00122b"],
    ["REDLINE", "#111318", "#ff4bd8"],
    ["GRIP CO", "#ffd23b", "#231a00"],
  ];
  APEX_BANNERS.zs.forEach((bz, i) => {
    for (const bx of APEX_BANNERS.xs) {
      const [txt, bg, fg] = sponsors[(i + (bx > 120 ? 1 : 0)) % sponsors.length];
      // Two faces, not DoubleSide — these carry text, and a DoubleSide plane
      // shows it mirrored from behind.
      const cloth = doubleSidedPanel(APEX_BANNERS.w, APEX_BANNERS.h,
        new THREE.MeshStandardMaterial({ map: bannerTexture(txt, bg, fg), roughness: 0.9 }));
      cloth.position.set(bx, APEX_BANNERS.y, bz);
      cloth.rotation.y = bx > 120 ? Math.PI : 0;
      g.add(cloth);
    }
  });

  // ── SPECTATOR GANTRY ─────────────────────────────────────────────────────
  // A viewing bridge spanning the hall at z=-190, high enough to clear the top
  // deck (which is at y≈7.4 there) with headroom to spare. Decorative — it
  // gives the space a middle storey to look at instead of empty air.
  {
    const gz = -190, gy = 12.6;
    const deck = new THREE.Mesh(new THREE.BoxGeometry(66, 0.3, 2.4), DARK_STEEL);
    deck.position.set(120, gy, gz); g.add(deck);
    for (const rz of [-1.15, 1.15]) {
      const rail = new THREE.Mesh(new THREE.BoxGeometry(66, 0.08, 0.08), STEEL);
      rail.position.set(120, gy + 1.05, gz + rz); g.add(rail);
      for (let px = 88; px <= 152; px += 4) {
        const post = new THREE.Mesh(new THREE.BoxGeometry(0.08, 1.05, 0.08), STEEL);
        post.position.set(px, gy + 0.55, gz + rz); g.add(post);
      }
    }
    // Legs only where they miss every ribbon below.
    for (const lx of [88, 100, 140, 152]) {
      if (!groundClear(track, lx, gz, 1.0, gy)) continue;
      const leg = new THREE.Mesh(new THREE.BoxGeometry(0.5, gy, 0.5), DARK_STEEL);
      leg.position.set(lx, gy / 2, gz); g.add(leg);
    }
    for (const [sx, sf] of [[97, 0], [110, 3], [131, 5], [146, 1]] as const) {
      const a = buildAvatar({ skin: sf % 7, hair: (sf + 1) % 5, shirt: (sf + 3) % 8 }, { shadows: false });
      a.position.set(sx, gy + 0.15, gz);
      a.rotation.y = Math.PI; // leaning on the south rail, watching the track
      g.add(a);
    }
  }

  // ── MARSHAL POSTS ────────────────────────────────────────────────────────
  // Small raised platforms with a marshal, at corners with a view. Guarded, so
  // a relayout drops the ones that would end up on the racing line.
  for (const [mx, mz] of [[96, -246], [143, -252], [88, -170], [151, -170], [110, -212]] as const) {
    if (!groundClear(track, mx, mz, 2.2, 1.6)) continue;
    const pad = new THREE.Mesh(new THREE.BoxGeometry(2.6, 0.5, 2.6), DARK_STEEL);
    pad.position.set(mx, 0.25, mz); g.add(pad);
    addCollider(mx - 1.3, mx + 1.3, mz - 1.3, mz + 1.3);
    for (const [ox, oz] of [[-1.2, -1.2], [1.2, -1.2], [-1.2, 1.2], [1.2, 1.2]] as const) {
      const post = new THREE.Mesh(new THREE.BoxGeometry(0.08, 1.1, 0.08), STEEL);
      post.position.set(mx + ox, 1.05, mz + oz); g.add(post);
    }
    const marshal = buildAvatar({ skin: (mx | 0) % 7, hair: 1, shirt: 2 }, { shadows: false });
    marshal.position.set(mx, 0.5, mz); g.add(marshal);
    // Yellow flag on a stick.
    const stick = new THREE.Mesh(new THREE.BoxGeometry(0.05, 1.3, 0.05), STEEL);
    stick.position.set(mx + 0.5, 1.5, mz + 0.3); g.add(stick);
    const flag = new THREE.Mesh(new THREE.PlaneGeometry(0.7, 0.5),
      new THREE.MeshStandardMaterial({ color: 0xffd23b, roughness: 0.9, side: THREE.DoubleSide }));
    flag.position.set(mx + 0.85, 1.95, mz + 0.3); g.add(flag);
  }

  // ── BRAKING BOARDS ───────────────────────────────────────────────────────
  // 3-2-1 markers down the main straight into the south hairpin, the way a real
  // circuit measures a braking zone. East wall side, clear of the ribbon.
  ([[-196, "3"], [-208, "2"], [-220, "1"]] as const).forEach(([bz, n]) => {
    const bx = 154.2;
    const board = new THREE.Mesh(new THREE.BoxGeometry(0.15, 1.5, 1.5), PANEL);
    board.position.set(bx, 1.6, bz); g.add(board);
    const num = makeStaticSign(n, "#ffffff", false, true, 0.7);
    num.position.set(bx - 0.16, 1.6, bz);
    num.rotation.y = -Math.PI / 2; // facing back up the straight
    g.add(num);
  });

  // ── GRANDSTAND BUNTING ───────────────────────────────────────────────────
  // A run of pennants along the front of the stands.
  for (let i = 0; i < 26; i++) {
    const px = 105 + i * 1.4;
    const pen = new THREE.Mesh(new THREE.PlaneGeometry(0.55, 0.7),
      new THREE.MeshStandardMaterial({
        color: [0x35e0ff, 0xff4bd8, 0x59ff7a, 0xffd23b][i % 4],
        roughness: 0.9, side: THREE.DoubleSide,
      }));
    pen.position.set(px, 4.6 + Math.sin(i * 0.9) * 0.12, -258.4);
    g.add(pen);
  }
}

/** Lay the pedestrian route out of the pits: a lit walkway with EXIT signs.
 *
 *  The route (PIT_WALKWAY) was pathfound, and it crosses the racing line ZERO
 *  times — it runs under the elevated sections instead. An earlier hand-drawn
 *  diagonal crossed three times and needed marshalled crossings; letting a
 *  search find the gaps removed the problem rather than decorating it.
 *
 *  The surface sits just above the venue slab and below the ribbon, so where it
 *  passes beneath a deck the geometry stacks correctly. */
function buildWalkway(g: THREE.Group, track: KartTrack): void {
  const W = WALKWAY_HALF_W;
  const Y = 0.08; // above the venue slab (~0.04), below the ribbon (0.14)
  const surf = new THREE.MeshStandardMaterial({ color: 0x232833, roughness: 0.9 });
  const edge = emissive(0x2bffd0, 1.6);
  markShared(surf, edge);

  let sinceSign = 20; // units walked since the last EXIT sign

  for (let i = 0; i < PIT_WALKWAY.length - 1; i++) {
    const [ax, az] = PIT_WALKWAY[i], [bx, bz] = PIT_WALKWAY[i + 1];
    const dx = bx - ax, dz = bz - az;
    const len = Math.hypot(dx, dz);
    const ux = dx / len, uz = dz / len;

    // Surface plus a lit strip down each edge. Segments share end points, so
    // the run reads as one continuous path around the bends.
    for (const [mat, off, w, h] of [
      [surf, 0, W, 0],
      [edge, W - 0.09, 0.09, 0.02],
      [edge, -(W - 0.09), 0.09, 0.02],
    ] as const) {
      const ox = -uz * off, oz = ux * off;
      const qx = -uz * w, qz = ux * w;
      const geo = new THREE.BufferGeometry();
      geo.setAttribute("position", new THREE.Float32BufferAttribute([
        ax + ox - qx, Y + h, az + oz - qz,
        ax + ox + qx, Y + h, az + oz + qz,
        bx + ox - qx, Y + h, bz + oz - qz,
        bx + ox + qx, Y + h, bz + oz + qz,
      ], 3));
      geo.setIndex([0, 1, 2, 1, 3, 2]);
      geo.computeVertexNormals();
      g.add(new THREE.Mesh(geo, mat));
    }

    // EXIT signs on posts beside the path, facing back the way you came so you
    // read them walking out.
    //
    // The SIDE is chosen by measuring, not fixed. The route curves, so a
    // constant offset (it was always the right-hand side) plants some signs
    // inside the ribbon it is threading past. Try both sides, take the clearer,
    // and if neither is clear skip the sign rather than embed it in the track.
    sinceSign += len;
    if (sinceSign >= 24) {
      const mx = (ax + bx) / 2, mz = (az + bz) / 2;
      const OFF = W + 0.9;
      let best: { x: number; z: number; clear: number } | null = null;
      for (const side of [1, -1]) {
        const sx = mx + -uz * OFF * side, sz = mz + ux * OFF * side;
        // Nearest ribbon that the post or sign could touch, up to sign height.
        let clear = Infinity;
        for (const s of track.samples) {
          if (s.y > 2.8) continue; // passes overhead, not through
          clear = Math.min(clear, Math.hypot(s.x - sx, s.z - sz) - s.hw);
        }
        if (!best || clear > best.clear) best = { x: sx, z: sz, clear };
      }
      if (best && best.clear > 0.9) {
        sinceSign = 0;
        const post = new THREE.Mesh(new THREE.BoxGeometry(0.1, 2.4, 0.1), STEEL);
        post.position.set(best.x, 1.2, best.z); g.add(post);
        // Sign top meets the post top rather than hovering above it, and the
        // face is pushed FORWARD to sit against the post instead of around it:
        // the sign frame is 0.07 deep and the post 0.1 wide, so a sign centred
        // on the post's axis has the post poking through the middle of it.
        // Offset = post half-width + frame half-depth, plus a hair.
        const FWD = 0.05 + 0.035 + 0.005;
        const sign = makeStaticSign("🚪 EXIT", "#57f287", true, true, 0.36);
        sign.position.set(best.x - ux * FWD, 2.22, best.z - uz * FWD);
        sign.rotation.y = Math.atan2(-ux, -uz); // faces back the way you came
        g.add(sign);
        // Back of the same post, facing the other way: walking IN from the door
        // you meet this face, so it points onward to the pits. The post is
        // already there and the route is used in both directions.
        const back = makeStaticSign("🏁 PIT LANE", "#2bffd0", true, true, 0.36);
        back.position.set(best.x + ux * FWD, 2.22, best.z + uz * FWD);
        back.rotation.y = Math.atan2(ux, uz);
        g.add(back);
      }
    }
  }
}

// Dev: this module builds world geometry once, at scene construction. A hot
// patch cannot rebuild the already-built hall, and worse, it leaves this module
// running against whatever version of karting.ts the page already had — which
// is how a freshly-added export (WALKWAY_HALF_W) came back "is not defined"
// while tsc and the production build were both clean. Force a full reload, the
// same as karting.ts and decor/safety.ts.
if (import.meta.hot) import.meta.hot.accept(() => { window.location.reload(); });
