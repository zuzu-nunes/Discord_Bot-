import * as THREE from "three";
import { hangsOverDoorway } from "../layout";
import { isAnime } from "../worldStyle";
import { makeByobu, makeKakejiku } from "./anime";
import { DARK_WOOD } from "./materials";
import { makePlant } from "./props";

// 5b. FRAMED WALL ART in the lounges/corridors — big blank damask fields need
// something hung on them. Three cached procedural "vintage Vegas" canvases
// (sunset strip / deco fan / neon dice), walnut frames; all shared materials.
export const _artMats: (THREE.MeshStandardMaterial | null)[] = [null, null, null];

export function artMat(v: number): THREE.MeshStandardMaterial {
  const i = v % 3;
  const hit = _artMats[i];
  if (hit) return hit;
  const cv = document.createElement("canvas");
  cv.width = 128; cv.height = 160;
  const x = cv.getContext("2d")!;
  if (i === 0) { // sunset strip: banded sky + black skyline + title bar
    const bands = ["#2a1140", "#6a1d4a", "#b83a3a", "#e08a3a", "#f0c060"];
    bands.forEach((c, bi) => { x.fillStyle = c; x.fillRect(0, bi * 24, 128, 24); });
    x.fillStyle = "#12080e";
    for (let bx = 0; bx < 128; bx += 14) x.fillRect(bx, 96 - (((bx * 7) % 5) + 2) * 6, 12, 64);
    x.fillStyle = "#f0e8d8"; x.fillRect(10, 130, 108, 6); x.fillRect(24, 142, 80, 4);
  } else if (i === 1) { // art-deco gold fan on midnight blue
    x.fillStyle = "#0d1428"; x.fillRect(0, 0, 128, 160);
    x.strokeStyle = "#c9a23a"; x.lineWidth = 3;
    for (let a = 0; a <= 8; a++) {
      const ang = Math.PI + (a / 8) * Math.PI;
      x.beginPath(); x.moveTo(64, 150); x.lineTo(64 + Math.cos(ang) * 130, 150 + Math.sin(ang) * 130); x.stroke();
    }
    for (const r of [40, 70, 100]) { x.beginPath(); x.arc(64, 150, r, Math.PI, 2 * Math.PI); x.stroke(); }
  } else { // neon dice + card on charcoal
    x.fillStyle = "#141018"; x.fillRect(0, 0, 128, 160);
    x.strokeStyle = "#ff2bd0"; x.lineWidth = 4; x.strokeRect(20, 30, 46, 46);
    x.fillStyle = "#ff2bd0";
    for (const [dx, dy] of [[32, 42], [54, 42], [32, 64], [54, 64], [43, 53]] as const) { x.beginPath(); x.arc(dx, dy, 4, 0, Math.PI * 2); x.fill(); }
    x.strokeStyle = "#2bd0ff"; x.strokeRect(56, 76, 46, 60);
    x.fillStyle = "#2bd0ff"; x.font = "bold 28px serif"; x.fillText("A", 70, 112);
  }
  x.strokeStyle = "#d8d0c0"; x.lineWidth = 2; x.strokeRect(1, 1, 126, 158); // matting line
  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.userData.shared = true; // module-cached — never dispose across re-entries
  const m = new THREE.MeshStandardMaterial({ map: tex, roughness: 0.85 });
  m.userData.shared = true;
  _artMats[i] = m;
  return m;
}

export const ART_GEO = new THREE.PlaneGeometry(2.2, 2.75);
ART_GEO.userData.shared = true;

/** Half the frame's width along the wall (the frame box is 2.5 wide). */
export const ART_HALF_W = 1.25;

/** [x, y, z, ry, variant] — ry orients the art's +z normal into the room.
 *  Interior wall faces: hall west wall x=-27.75; north perimeter z≈35.7;
 *  south perimeter z≈-35.7 (spots clear of doors, pulls, backbars, kiosks).
 *  Exported so layout.test.ts can audit every spot against the doorways in the
 *  floor plan — two of these used to hang in mid-air across an opening. */
export const ART_SPOTS: [number, number, number, number, number][] = [
  // Hall west wall. z=-1 sits between the big leaderboard screen (z[-12.7,-3.3])
  // and the salon door (z[2,5]); z=10.5 is between the salon and women's doors.
  // (z=-16 used to be here — it hung across the DINER doorway z[-16,-13].)
  [-27.62, 3.8, -1, Math.PI / 2, 0], [-27.62, 3.8, 10.5, Math.PI / 2, 1],
  // Ground bar north wall. x=-10/18 flank the back bar (x[-8,8]); x=18 is east of
  // the ENTERTAINMENT doorway x[9,13] (it used to hang in that opening at x=10).
  [-10, 3.8, 35.6, Math.PI, 2], [18, 3.8, 35.6, Math.PI, 0],
  [-11, 12.8, 35.6, Math.PI, 1], [11, 12.8, 35.6, Math.PI, 2],               // sky lounge (floor 1)
  [-11, 21.8, 35.6, Math.PI, 0], [11, 21.8, 35.6, Math.PI, 1],               // penthouse bar (floor 2)
  [-18, 12.8, -35.6, 0, 2], [18, 12.8, -35.6, 0, 0],                         // quiz lounge (floor 1)
  [-18, 21.8, -35.6, 0, 1], [18, 21.8, -35.6, 0, 2],                         // VIP lounge (floor 2)
];

export function buildWallArt(scene: THREE.Scene): void {
  const g = new THREE.Group();
  for (const [ax, ay, az, ry, v] of ART_SPOTS) {
    // Guard: never hang a canvas over a doorway (or its casing) — there's no
    // wall behind it, so it floats in the opening.
    if (hangsOverDoorway(ax, ay, az, ry, ART_HALF_W)) {
      console.warn(`[casino] wall art at (${ax}, ${ay}, ${az}) hangs over a doorway — skipped`);
      continue;
    }
    const holder = new THREE.Group();
    holder.position.set(ax, ay, az);
    holder.rotation.y = ry;
    if (isAnime()) {
      // A hanging scroll instead of a framed print — same validated wall spots,
      // so it inherits the doorway guard above and can't end up in an opening.
      // Dropped slightly: a kakejiku is taller than the canvas it replaces and
      // hangs from a hook near the picture rail rather than centring on it.
      holder.position.y = ay - 0.15;
      holder.add(makeKakejiku(v));
    } else {
      const frame = new THREE.Mesh(new THREE.BoxGeometry(2.5, 3.05, 0.1), DARK_WOOD);
      frame.position.z = -0.06;
      const art = new THREE.Mesh(ART_GEO, artMat(v));
      holder.add(frame, art);
    }
    g.add(holder);
  }
  // Folding screens in the ground-floor hall corners. Placed here rather than
  // beside the plants because these four corners are already known clear (the
  // art audit covers this floor plan), and a byōbu wants a corner to stand in.
  if (isAnime()) {
    for (const [bx, bz, bry] of [
      [25.4, 17.6, -Math.PI * 0.75], [-25.4, 17.6, Math.PI * 0.75],
      [25.4, -17.6, -Math.PI * 0.25], [-25.4, -17.6, Math.PI * 0.25],
    ] as const) {
      g.add(makeByobu(bx, bz, bry));
    }
  }
  scene.add(g);
}

// 6. PLANTS in open corners across the building.
export function buildPlants(scene: THREE.Scene): void {
  const spots: [number, number][] = [
    [26, 19], [-26, 19], [26, -19], [-26, -19], // hall corners
    [-26, 34], [26, 34],                         // bar lounge corners (clear of kiosks)
    [-43, -2],                                   // diner west wall
    [42, 14], [42, -8],                          // arcade / sportsbook
  ];
  for (const [x, z] of spots) scene.add(makePlant(x, z));
}
