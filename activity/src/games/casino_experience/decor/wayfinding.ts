import * as THREE from "three";
import { BUILD_H, floorBaseY } from "../layout";
import { markShared } from "../sharedResources";
import { DARK_WOOD, GOLD } from "./materials";
import { signTexture } from "./signage";

// ── Overhead wayfinding signage (hung from the ceiling) ─────────────────────
export function wayfindingTexture(lines: string[]): THREE.CanvasTexture {
  const lh = 96, pad = 24;
  const FONT = "700 60px Georgia, serif";
  // Resolve each line to its drawn form (with arrows) and measure it so the
  // canvas — and therefore the plaque — is always wide enough (no clipped text).
  const drawn = lines.map((ln) =>
    ln.startsWith("<") ? "← " + ln.slice(1).trim()
      : ln.startsWith("^") ? "↑ " + ln.slice(1).trim()
      : ln.endsWith(">") ? ln.slice(0, -1).trim() + " →" : ln);
  const meas = document.createElement("canvas").getContext("2d")!;
  meas.font = FONT;
  const widest = drawn.reduce((m, t) => Math.max(m, meas.measureText(t).width), 0);
  const w = Math.max(768, Math.ceil(widest) + 100); // +100 = side margins
  const h = lines.length * lh + pad * 2;
  const c = document.createElement("canvas");
  c.width = w; c.height = h;
  const g = c.getContext("2d")!;
  g.fillStyle = "#f2c200"; g.fillRect(0, 0, w, h);          // casino-yellow plaque
  g.strokeStyle = "#8a6d00"; g.lineWidth = 10; g.strokeRect(5, 5, w - 10, h - 10);
  g.fillStyle = "#1a1206"; g.font = "700 60px Georgia, serif";
  g.textBaseline = "middle";
  lines.forEach((ln, i) => {
    const y = pad + lh * i + lh / 2;
    if (ln.startsWith("<")) { g.textAlign = "left"; g.fillText("← " + ln.slice(1).trim(), 40, y); }
    else if (ln.startsWith("^")) { g.textAlign = "center"; g.fillText("↑ " + ln.slice(1).trim(), w / 2, y); }
    else if (ln.endsWith(">")) { g.textAlign = "right"; g.fillText(ln.slice(0, -1).trim() + " →", w - 40, y); }
    else { g.textAlign = "center"; g.fillText(ln, w / 2, y); }
  });
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

export function makeWayfindingSign(lines: string[], x: number, y: number, z: number, faceYaw: number, floor = 0): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, floorBaseY(floor), z);
  g.rotation.y = faceYaw;
  const tex = wayfindingTexture(lines);
  const img = tex.image as HTMLCanvasElement;
  const hgt = 1.3, wid = (img.width / img.height) * hgt;
  const frame = new THREE.Mesh(new THREE.BoxGeometry(wid + 0.2, hgt + 0.2, 0.12), DARK_WOOD);
  frame.position.set(0, y, 0);
  const panel = new THREE.Mesh(new THREE.PlaneGeometry(wid, hgt),
    new THREE.MeshBasicMaterial({ map: tex }));
  panel.position.set(0, y, 0.08);
  g.add(frame, panel);
  // Drop rods to the ceiling.
  for (const rx of [-wid / 3, wid / 3]) {
    const rod = new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.03, 9 - (y + hgt / 2), 6), GOLD);
    rod.position.set(rx, (y + hgt / 2 + 9) / 2, 0);
    g.add(rod);
  }
  return g;
}

/** Free-standing wayfinding sign on a weighted post (for the open-air rooftop,
 *  which has no ceiling to hang from). Double-sided panel. */

/** Free-standing wayfinding sign on a weighted post (for the open-air rooftop,
 *  which has no ceiling to hang from). Double-sided panel. */
export function makeWayfindingStand(lines: string[], x: number, z: number, faceYaw: number, floor: number): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, floorBaseY(floor), z);
  g.rotation.y = faceYaw;
  const tex = wayfindingTexture(lines);
  const img = tex.image as HTMLCanvasElement;
  const hgt = 1.1, wid = (img.width / img.height) * hgt;
  const panelY = 2.25;
  const frame = new THREE.Mesh(new THREE.BoxGeometry(wid + 0.18, hgt + 0.18, 0.12), DARK_WOOD);
  frame.position.set(0, panelY, 0);
  const front = new THREE.Mesh(new THREE.PlaneGeometry(wid, hgt), new THREE.MeshBasicMaterial({ map: tex }));
  front.position.set(0, panelY, 0.07);
  const back = new THREE.Mesh(new THREE.PlaneGeometry(wid, hgt), new THREE.MeshBasicMaterial({ map: tex }));
  back.position.set(0, panelY, -0.07); back.rotation.y = Math.PI;
  g.add(frame, front, back);
  const postLen = panelY - hgt / 2;
  const post = new THREE.Mesh(new THREE.CylinderGeometry(0.07, 0.08, postLen, 8), SIGN_FRAME_MAT);
  post.position.set(0, postLen / 2, 0);
  const base = new THREE.Mesh(new THREE.CylinderGeometry(0.34, 0.42, 0.12, 16), SIGN_FRAME_MAT);
  base.position.y = 0.06;
  g.add(post, base);
  return g;
}

export function buildRooftopWayfinding(scene: THREE.Scene): void {
  // Guests arrive off the lift/stairs at the NE (x≈32-40, z≈16-30) and spread onto
  // the open deck. Floor-stand boards point them around.
  scene.add(makeWayfindingStand(["Sky Garden Rooftop", "<Pool · Sun Loungers", "Rooftop Bar · Hold'em>"], 26, 12, Math.PI / 2, 3));
  scene.add(makeWayfindingStand(["Pool & Sun Deck", "Lounges ↓"], -2, 2, Math.PI, 3));
  scene.add(makeWayfindingStand(["<VIP Cabanas", "Garden Fire Pits>"], 2, -12, 0, 3));
}

export function buildWayfinding(scene: THREE.Scene): void {
  // Hung in the hall facing players walking IN (north, +Z). In this view east(+x)
  // reads on the LEFT (←) and west(−x) on the RIGHT (→), straight ahead is ↑.
  // Placed between ceiling-fixture rows (z=-8/0/8) so they don't clip a light.
  // Near the entrance: east rooms (arcade/quick play) ←, west rooms (salon/diner/
  // restrooms) →.
  scene.add(makeWayfindingSign(
    ["<Arcade & Games", "<Quick Play", "Salon / Diner>", "Restrooms>"], 0, 7.2, -13, Math.PI));
  // Deeper in: bar & wing straight ahead, stairs/atrium (NE = east) ←.
  scene.add(makeWayfindingSign(
    ["^Bar & Lounge", "^Entertainment Wing", "<Upstairs / Stairs"], 0, 7.2, 13, Math.PI));

  // ── Upper floors: hung off the stairs/elevator ARRIVAL (east Sky Floor / Deck)
  //    facing +z (north) so guests stepping off the stairs/lift read them head-on.
  //    Pushed well back from the top of the staircase (z 13 → 4) so they sit ahead
  //    in the walkway and read clearly instead of crowding the stair head. ──
  scene.add(makeWayfindingSign(
    ["Welcome to Floor 2", "Penthouse Games · Sky Bar", "High-Limit · Arcade Loft"], 33, 7.2, 4, 0, 1));
  scene.add(makeWayfindingSign(
    ["Welcome to Floor 3", "Sky Deck · Rooftop Bar", "VIP & Cigar Lounges"], 33, 7.2, 4, 0, 2));

  // Extra directional boards deeper in each upper floor (centred labels, hung high
  // over the open mezzanine — north toward the bar, south toward the lounges).
  for (const f of [1, 2]) {
    scene.add(makeWayfindingSign([f === 1 ? "Sky Lounge & Bar" : "Penthouse Bar", "Drinks Ahead"], 0, 7.2, 18, Math.PI, f));
    scene.add(makeWayfindingSign(
      f === 1 ? ["Quiz Lounge", "High-Limit Rooms"] : ["VIP Lounge", "Cigar Lounge"], 0, 7.2, -18, 0, f));
  }
}

export const SIGN_FRAME_MAT = new THREE.MeshStandardMaterial({ color: 0x0a0c12, roughness: 0.6, metalness: 0.3 });
markShared(SIGN_FRAME_MAT);

/** A static lit sign plaque (single face). `anchorY` + `mode` attach it to the
 *  building: "ceiling" drops rods UP to the ceiling; "pole" runs a post DOWN to
 *  the deck (for the open-air rooftop, which has no ceiling). Not a billboard. */

/** A static lit sign plaque (single face). `anchorY` + `mode` attach it to the
 *  building: "ceiling" drops rods UP to the ceiling; "pole" runs a post DOWN to
 *  the deck (for the open-air rooftop, which has no ceiling). Not a billboard. */
export function makeFixedSign(text: string, color: string, x: number, y: number, z: number, faceYaw: number, anchorY: number, mode: "ceiling" | "pole" | "wall"): THREE.Group {
  const g = new THREE.Group();
  g.position.set(x, y, z);
  g.rotation.y = faceYaw;
  const tex = signTexture(text, color);
  const img = tex.image as HTMLCanvasElement;
  const h = 0.5, w = (img.width / img.height) * h;
  const frame = new THREE.Mesh(new THREE.BoxGeometry(w + 0.1, h + 0.1, 0.08), SIGN_FRAME_MAT);
  const panel = new THREE.Mesh(new THREE.PlaneGeometry(w, h),
    new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthWrite: false }));
  panel.position.z = 0.05;
  g.add(frame, panel);
  if (mode === "ceiling") {
    const rodLen = anchorY - (y + h / 2);
    if (rodLen > 0.05) for (const rx of [-w / 3, w / 3]) {
      const rod = new THREE.Mesh(new THREE.CylinderGeometry(0.025, 0.025, rodLen, 6), SIGN_FRAME_MAT);
      rod.position.set(rx, h / 2 + rodLen / 2, 0);
      g.add(rod);
    }
  } else if (mode === "pole") {
    const poleLen = (y - h / 2) - anchorY;
    if (poleLen > 0.05) {
      const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.05, poleLen, 8), SIGN_FRAME_MAT);
      pole.position.set(0, -(h / 2 + poleLen / 2), -0.04);
      g.add(pole);
    }
  } // "wall" → the frame box itself is the flush mount (no rods/pole)
  return g;
}

// ── Stairs / elevator / EXIT signage at the vertical circulation, every floor.
//    Fire-code-style: ceiling-hung (or pole-mounted on the open roof), never the
//    floating billboard labels (those are reserved for games/venues). ──
export function buildCirculationSignage(scene: THREE.Scene): void {
  const g = new THREE.Group();
  const TOP = 3;
  // Lift doorway faces south at z≈30; the stair run is x[36,44] z[16,28] (steps
  // fill that column). Hung signs go ONLY over the open walkway (z≈29.3, north of
  // the steps); the STAIRS sign is wall-mounted on the balustrade (x≈35.7, west of
  // the steps) so no mounting rods ever pass through the staircase.
  for (let f = 0; f <= TOP; f++) {
    const by = floorBaseY(f);
    if (f === TOP) {
      // Open-air rooftop: ELEVATOR mounts flush above its door (no floor post in
      // front of the opening); the STAIRS sign stays pole-mounted.
      g.add(makeFixedSign("🛗 ELEVATOR", "#9fdcff", 32, by + 3.0, 29.7, Math.PI, by, "wall"));
      g.add(makeFixedSign("🪜 STAIRS", "#ffd24a", 35.5, by + 2.7, 22, -Math.PI / 2, by, "pole"));
      g.add(makeFixedSign("EXIT ↓", "#33ff66", 38, by + 2.5, 29.3, Math.PI, by, "pole"));
    } else {
      const ceilY = by + BUILD_H - 0.5;
      g.add(makeFixedSign("🛗 ELEVATOR", "#9fdcff", 32, by + 4.4, 29.3, Math.PI, ceilY, "ceiling"));
      g.add(makeFixedSign("🪜 STAIRS", "#ffd24a", 35.7, by + 3.2, 22, -Math.PI / 2, 0, "wall"));
      // Lit fire-code EXIT: upper floors egress DOWN the stairs; the ground floor
      // points back toward the front doors.
      g.add(makeFixedSign(f === 0 ? "← EXIT" : "EXIT ↓", "#33ff66", 38, by + 4.4, 29.3, Math.PI, ceilY, "ceiling"));
    }
  }

  // EXIT sign guiding the way out of the dance club back to the casino (club W
  // wall x=44, doorway gap z[-23,-18]). Hung from the club ceiling just inside
  // the club so it's always attached (never floating in the open doorway), facing
  // +x toward patrons walking out. All four club levels.
  for (let f = 0; f <= 3; f++) {
    const by = floorBaseY(f);
    g.add(makeFixedSign("EXIT", "#33ff66", 45.8, by + 5.0, -20.5, Math.PI / 2, by + BUILD_H - 0.5, "ceiling"));
  }
  scene.add(g);
}
