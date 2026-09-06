import * as THREE from "three";
import { markShared } from "../sharedResources";
import { isAnime } from "../worldStyle";
import { type KartTrack } from "../karting";

export let kartWorld: { track: KartTrack; pitKarts: THREE.Group[] } | null = null;
/** Set by strip.ts once the Apex track is built. A module-scope `let` can't be
 *  assigned across a module boundary, so the write goes through here; consumers
 *  still read the live `kartWorld` binding directly. */
export function setKartWorld(w: { track: KartTrack; pitKarts: THREE.Group[] } | null): void { kartWorld = w; }

// Procedural, non-interactive casino-lounge decor — no asset files, matching
// the scene.ts / avatars.ts convention (primitives + emissive neon + canvas
// sprites). buildDecor() drops everything straight into the scene, registers
// AABB colliders for solid props, and sprinkles a few warm point lights.

/** Register a solid AABB the player circle (~0.5 radius) is pushed out of. */

/** Register a solid AABB the player circle (~0.5 radius) is pushed out of. */



// ── Neon signage sprite ─────────────────────────────────────────────────────
/** Canvas texture of glowing neon text on a dark plaque. Shared by the floating
 *  neon sprites and the static (wall-mounted) signage in building.ts. */

// ── Neon signage sprite ─────────────────────────────────────────────────────
/** Canvas texture of glowing neon text on a dark plaque. Shared by the floating
 *  neon sprites and the static (wall-mounted) signage in building.ts. */
// Signs repeat heavily — EXIT on every floor, the same wayfinding words at every
// junction — and signTexture is a pure function of (text, colour), so an uncached
// call minted a fresh canvas + GPU texture for each identical plaque. Caching
// them also feeds the material dedup in mergeSceneStatics: same texture means
// same appearance, which means those signs collapse into one draw instead of one
// each. Module-cached, so tagged shared for disposeGroup.
const _signTexCache = new Map<string, THREE.CanvasTexture>();

export function signTexture(text: string, color: string): THREE.CanvasTexture {
  const cacheKey = `${text}|${color}`;
  const cached = _signTexCache.get(cacheKey);
  if (cached) return cached;
  return _signTexCache.set(cacheKey, buildSignTexture(text, color)).get(cacheKey)!;
}

function buildSignTexture(text: string, color: string): THREE.CanvasTexture {
  const pad = 28;
  const probe = document.createElement("canvas").getContext("2d")!;
  probe.font = "700 64px system-ui, sans-serif";
  const w = Math.ceil(probe.measureText(text).width) + pad * 2;
  const h = 128;
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const c = canvas.getContext("2d")!;
  // Dark rounded plaque backing.
  c.fillStyle = "rgba(8,9,14,0.86)";
  roundRect(c, 4, 4, w - 8, h - 8, 22);
  c.fill();
  c.strokeStyle = color;
  c.lineWidth = 4;
  c.stroke();
  // Glowing neon text.
  c.font = "700 64px system-ui, sans-serif";
  c.textBaseline = "middle";
  c.textAlign = "center";
  c.shadowColor = color;
  c.shadowBlur = 26;
  c.fillStyle = color;
  c.fillText(text, w / 2, h / 2 + 2);
  c.fillText(text, w / 2, h / 2 + 2); // second pass intensifies the glow

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  markShared(tex); // module-cached by (text, colour) — never dispose across re-entries
  return tex;
}

/** A floating, camera-facing neon sign (used for room labels like BAR / EATS). */

/** A floating, camera-facing neon sign (used for room labels like BAR / EATS). */
/** Anime-mode restyling for the FLOATING room labels only.
 *
 *  Two changes, both cosmetic: the text gets Japanese corner brackets (the
 *  quotation marks that wrap a shop name on half the signage in the country),
 *  and cool neon shifts toward the warm vermilion/gold end. Colours already in
 *  that range are left alone so a gold sign doesn't get "corrected" into a
 *  slightly different gold.
 *
 *  Deliberately NOT applied to signTexture() itself, which also backs the EXIT
 *  signs, fire-equipment placards and wayfinding. Those are safety and
 *  navigation signage — they need to stay instantly legible and conventional,
 *  and bracketing EXIT would be a joke at the reader's expense. */
const SIGN_RECOLOR: Record<string, string> = {
  "#2bd0ff": "#ffb45c", "#7fd0ff": "#ffc46a", "#2bffd0": "#ffd08a",
  "#9fe0a0": "#ffc9a0", "#8b5bff": "#ff7f9c", "#ff4fa3": "#ff5c72",
  "#ff2bd0": "#e8422c", "#4fc3ff": "#ffb45c",
};

function animeSign(text: string, color: string): [string, string] {
  const t = text.trim();
  // Skip the wrap when the label is already punctuated or is a bare glyph —
  // brackets around a single emoji look like a mistake rather than a style.
  const wrapped = t.length > 2 && !t.startsWith("「") ? `「${t}」` : t;
  return [wrapped, SIGN_RECOLOR[color.toLowerCase()] ?? color];
}

export function makeSignSprite(text: string, color: string): THREE.Sprite {
  const [t, c] = isAnime() ? animeSign(text, color) : [text, color];
  const tex = signTexture(t, c);
  const w = (tex.image as HTMLCanvasElement).width;
  const h = (tex.image as HTMLCanvasElement).height;
  const mat = new THREE.SpriteMaterial({ map: tex, transparent: true, depthWrite: false });
  const sprite = new THREE.Sprite(mat);
  const scale = 0.0085;
  sprite.scale.set(w * scale, h * scale, 1);
  sprite.userData.neon = true; // scene gives these a subtle neon flicker
  return sprite;
}

export function roundRect(c: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  c.beginPath();
  c.moveTo(x + r, y);
  c.arcTo(x + w, y, x + w, y + h, r);
  c.arcTo(x + w, y + h, x, y + h, r);
  c.arcTo(x, y + h, x, y, r);
  c.arcTo(x, y, x + w, y, r);
  c.closePath();
}
