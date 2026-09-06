// Screen-space-ish overlays drawn as canvas textures: player speech bubbles and
// the elevator floor-number plate.

import * as THREE from "three";

export function wrapBubbleText(g: CanvasRenderingContext2D, text: string, maxW: number, maxLines: number): string[] {
  const words = text.split(" ");
  const lines: string[] = []; let cur = "";
  for (let i = 0; i < words.length; i++) {
    if (lines.length === maxLines - 1) { cur = (cur ? cur + " " : "") + words.slice(i).join(" "); break; } // last line takes the rest
    const test = cur ? cur + " " + words[i] : words[i];
    if (g.measureText(test).width <= maxW || !cur) cur = test;
    else { lines.push(cur); cur = words[i]; }
  }
  if (cur) lines.push(cur);
  return lines.length ? lines : [text];
}

// Four cached digit textures for the elevator live-floor screens (shared by
// every landing of both lifts — swapping material.map is a uniform update).
export const _liftTexCache: (THREE.CanvasTexture | null)[] = [null, null, null, null];
export function liftFloorTex(floor: number): THREE.CanvasTexture {
  const f = Math.max(0, Math.min(3, floor));
  const hit = _liftTexCache[f];
  if (hit) return hit;
  const c = document.createElement("canvas"); c.width = 64; c.height = 44;
  const g = c.getContext("2d")!;
  g.fillStyle = "#0a0d14"; g.fillRect(0, 0, 64, 44);
  g.strokeStyle = "#2a3242"; g.lineWidth = 3; g.strokeRect(1.5, 1.5, 61, 41);
  g.fillStyle = "#59d8ff"; g.font = "700 30px system-ui, sans-serif";
  g.textAlign = "center"; g.textBaseline = "middle";
  g.fillText(String(f + 1), 32, 24);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.userData.shared = true; // module-cached — never dispose across re-entries
  _liftTexCache[f] = tex;
  return tex;
}

export function makeBubbleSprite(text: string): THREE.Sprite {
  // Pick the largest font (≤30px) that fits the text in ≤2 lines within a sensible width;
  // then size the bubble to the wrapped content so nothing gets clipped.
  const meas = document.createElement("canvas").getContext("2d")!;
  const MAXW = 360; // px text width before we wrap / shrink
  let font = 30, lines: string[] = [text];
  for (; font >= 16; font -= 2) {
    meas.font = `600 ${font}px system-ui, sans-serif`;
    lines = wrapBubbleText(meas, text, MAXW, 2);
    const widest = Math.max(...lines.map((l) => meas.measureText(l).width));
    if (lines.length <= 2 && widest <= MAXW) break;
  }
  meas.font = `600 ${font}px system-ui, sans-serif`;
  const widest = Math.max(...lines.map((l) => meas.measureText(l).width));
  const padX = 22, padY = 14, lineH = font + 8, tailH = 16;
  const boxW = Math.ceil(widest + padX * 2), boxH = Math.ceil(lines.length * lineH + padY * 2);
  const W = boxW, H = boxH + tailH;
  const c = document.createElement("canvas"); c.width = W; c.height = H;
  const g = c.getContext("2d")!;
  const r = 16;
  g.beginPath(); g.moveTo(2 + r, 2);
  g.arcTo(W - 2, 2, W - 2, boxH - 2, r); g.arcTo(W - 2, boxH - 2, 2, boxH - 2, r);
  g.arcTo(2, boxH - 2, 2, 2, r); g.arcTo(2, 2, W - 2, 2, r); g.closePath();
  g.fillStyle = "rgba(18,14,26,0.92)"; g.fill();
  g.strokeStyle = "#ff7ac0"; g.lineWidth = 3; g.stroke();
  g.beginPath(); g.moveTo(W / 2 - 10, boxH - 3); g.lineTo(W / 2 + 10, boxH - 3); g.lineTo(W / 2, boxH + tailH - 4); g.closePath(); g.fill();
  g.fillStyle = "#fff"; g.font = `600 ${font}px system-ui, sans-serif`;
  g.textAlign = "center"; g.textBaseline = "middle";
  let ty = padY + lineH / 2;
  for (const l of lines) { g.fillText(l, W / 2, ty); ty += lineH; }
  const tex = new THREE.CanvasTexture(c); tex.colorSpace = THREE.SRGBColorSpace;
  const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, transparent: true, depthWrite: false }));
  const PPU = 0.0086; // world units per canvas px → constant text size; bubble grows to fit
  sp.scale.set(W * PPU, H * PPU, 1);
  return sp;
}

/** Dress up an avatar as a club "working" NPC + return the secondary-motion bits
 *  (ponytail + chest, or a bulge for the male one) that wobble as they move. */
