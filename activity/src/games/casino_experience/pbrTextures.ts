// Procedural PBR material toolkit — generates albedo + normal (+ roughness) maps
// on a <canvas> at runtime, so we get real surface relief (marble veins, wood
// grain, brushed metal, felt nap, carpet pile) without shipping any image assets.
// All builders are LAZY (call them inside scene/decor build code, never at module
// load) because canvas 2D isn't available in the test (jsdom) environment.

import * as THREE from "three";
import { setAniso } from "./textureQuality";

type Draw = (ctx: CanvasRenderingContext2D, size: number) => void;

function canvas(size: number): [HTMLCanvasElement, CanvasRenderingContext2D] {
  const c = document.createElement("canvas");
  c.width = c.height = size;
  return [c, c.getContext("2d", { willReadFrequently: true })!];
}

/** Paint an albedo/colour texture from a draw callback. */
export function makeTexture(draw: Draw, size = 512, repeat = 1): THREE.CanvasTexture {
  const [c, ctx] = canvas(size);
  draw(ctx, size);
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.repeat.set(repeat, repeat);
  setAniso(t);
  return t;
}

/** Derive a tangent-space normal map from a grayscale height field (Sobel). The
 *  draw callback paints heights as luminance; `strength` scales the relief. */
export function makeNormalMap(drawHeight: Draw, size = 512, strength = 2.0, repeat = 1): THREE.CanvasTexture {
  const [, hctx] = canvas(size);
  drawHeight(hctx, size);
  const h = hctx.getImageData(0, 0, size, size).data;
  const at = (x: number, y: number) => h[(((y + size) % size) * size + ((x + size) % size)) * 4] / 255;

  const [nc, nctx] = canvas(size);
  const out = nctx.createImageData(size, size);
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const dx = (at(x + 1, y) - at(x - 1, y)) * strength;
      const dy = (at(x, y + 1) - at(x, y - 1)) * strength;
      let nx = -dx, ny = -dy, nz = 1;
      const len = Math.hypot(nx, ny, nz) || 1;
      nx /= len; ny /= len; nz /= len;
      const i = (y * size + x) * 4;
      out.data[i] = (nx * 0.5 + 0.5) * 255;
      out.data[i + 1] = (ny * 0.5 + 0.5) * 255;
      out.data[i + 2] = (nz * 0.5 + 0.5) * 255;
      out.data[i + 3] = 255;
    }
  }
  nctx.putImageData(out, 0, 0);
  const t = new THREE.CanvasTexture(nc);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.repeat.set(repeat, repeat);
  return t;
}

// ── Pattern painters (shared by the albedo + height passes) ──────────────────

function fillNoise(ctx: CanvasRenderingContext2D, size: number, base: string, amt: number) {
  ctx.fillStyle = base; ctx.fillRect(0, 0, size, size);
  const img = ctx.getImageData(0, 0, size, size);
  for (let i = 0; i < img.data.length; i += 4) {
    const n = (Math.random() - 0.5) * amt;
    img.data[i] += n; img.data[i + 1] += n; img.data[i + 2] += n;
  }
  ctx.putImageData(img, 0, 0);
}

/** Wandering marble veins (a few branching strokes). `col` is the vein colour. */
function marbleVeins(ctx: CanvasRenderingContext2D, size: number, col: string, width: number, n: number) {
  ctx.strokeStyle = col; ctx.lineCap = "round";
  for (let v = 0; v < n; v++) {
    ctx.lineWidth = width * (0.5 + Math.random());
    ctx.globalAlpha = 0.25 + Math.random() * 0.4;
    ctx.beginPath();
    let x = Math.random() * size, y = Math.random() * size;
    ctx.moveTo(x, y);
    const steps = 6 + Math.floor(Math.random() * 6);
    for (let s = 0; s < steps; s++) {
      const nx = x + (Math.random() - 0.5) * size * 0.5;
      const ny = y + (Math.random() - 0.5) * size * 0.5;
      const cx = (x + nx) / 2 + (Math.random() - 0.5) * 40;
      const cy = (y + ny) / 2 + (Math.random() - 0.5) * 40;
      ctx.quadraticCurveTo(cx, cy, nx, ny);
      x = nx; y = ny;
    }
    ctx.stroke();
  }
  ctx.globalAlpha = 1;
}

// ── Real CC0 PBR texture sets (downloaded by scripts/fetch-assets.mjs) ───────
// All streaming goes through one LoadingManager so the scene can find out when
// the queue drains: every map that lands sets needsUpdate and mints a NEW
// shader-program key, so the floor prewarm must re-run after streaming settles
// or the stair-crossing recompile freeze comes back.
const _pbrManager = new THREE.LoadingManager();
const _texLoader = new THREE.TextureLoader(_pbrManager);
let _pbrBusy = false;
let _pbrIdleCbs: (() => void)[] = [];
_pbrManager.onStart = () => { _pbrBusy = true; };
_pbrManager.onLoad = () => {
  _pbrBusy = false;
  const cbs = _pbrIdleCbs; _pbrIdleCbs = [];
  for (const cb of cbs) cb();
};
/** Run `cb` once the PBR streaming queue next drains (immediately if idle).
 *
 *  Returns an unsubscribe. Callers MUST hold it and call it on teardown: the
 *  pending list is module-level and only drains on LoadingManager.onLoad, so a
 *  callback that closes over a scene (prewarmFloors does) keeps that whole dead
 *  scene reachable for as long as the queue stays busy — and if any map 404s,
 *  or the player leaves mid-stream, it never drains at all and the scene is
 *  retained for the life of the page, once per visit. */
export function onPbrStreamIdle(cb: () => void): () => void {
  if (!_pbrBusy) { cb(); return () => {}; }
  _pbrIdleCbs.push(cb);
  return () => {
    const i = _pbrIdleCbs.indexOf(cb);
    if (i >= 0) _pbrIdleCbs.splice(i, 1);
  };
}

/** A MeshStandardMaterial backed by a real ambientCG PBR set in
 *  public/assets/pbr/<name>/ (color + normal + roughness). The maps stream in
 *  async; until they land (or if fetch-assets wasn't run) it shows `fallbackColor`
 *  so nothing breaks. `repeat` may be a single value or [x, y] for rectangles. */
export function loadPbrMaterial(name: string, opts: {
  repeat?: number | [number, number]; roughness?: number; metalness?: number;
  envMapIntensity?: number; fallbackColor?: number;
} = {}): THREE.MeshStandardMaterial {
  const [rx, ry] = Array.isArray(opts.repeat) ? opts.repeat : [opts.repeat ?? 4, opts.repeat ?? 4];
  const base = `${import.meta.env.BASE_URL}assets/pbr/${name}/`;
  const mat = new THREE.MeshStandardMaterial({
    color: opts.fallbackColor ?? 0xffffff,
    roughness: opts.roughness ?? 0.8, metalness: opts.metalness ?? 0.0,
    envMapIntensity: opts.envMapIntensity ?? 0.32,
  });
  const cfg = (t: THREE.Texture, srgb = false) => {
    t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(rx, ry); setAniso(t);
    if (srgb) t.colorSpace = THREE.SRGBColorSpace;
    return t;
  };
  _texLoader.load(base + "color.jpg", (t) => { mat.map = cfg(t, true); mat.color.set(0xffffff); mat.needsUpdate = true; }, undefined, () => { /* keep fallback colour */ });
  _texLoader.load(base + "normal.jpg", (t) => { mat.normalMap = cfg(t); mat.needsUpdate = true; }, undefined, () => {});
  _texLoader.load(base + "roughness.jpg", (t) => { attachRoughness(mat, cfg(t)); }, undefined, () => {});
  return mat;
}

/** Land a streamed roughness map on a material — unless the reflections
 *  setting has dulled it (scene.applyReflections sets userData.dullSpecular),
 *  in which case the map is stashed for restore instead of applied. The maps
 *  load async, so this can run AFTER the quality pass. */
function attachRoughness(mat: THREE.MeshStandardMaterial, t: THREE.Texture): void {
  mat.userData.baseRoughMap = t;
  if (mat.userData.dullSpecular) return;
  mat.roughnessMap = t;
  mat.needsUpdate = true;
}

/** Add a real PBR set's normal + roughness relief onto an EXISTING material
 *  (keeping its base colour) — for shared materials like the wood/metal consts
 *  where we want grain/brush relief without changing the colour or merging. */
export function applyPbrRelief(mat: THREE.MeshStandardMaterial, name: string, repeat: number | [number, number] = 2): void {
  const [rx, ry] = Array.isArray(repeat) ? repeat : [repeat, repeat];
  const base = `${import.meta.env.BASE_URL}assets/pbr/${name}/`;
  const cfg = (t: THREE.Texture) => { t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(rx, ry); setAniso(t); return t; };
  _texLoader.load(base + "normal.jpg", (t) => { mat.normalMap = cfg(t); mat.needsUpdate = true; }, undefined, () => {});
  _texLoader.load(base + "roughness.jpg", (t) => { attachRoughness(mat, cfg(t)); }, undefined, () => {});
}

// ── Material factories ───────────────────────────────────────────────────────

/** Polished marble: pale stone with grey/gold veins, gentle relief, low gloss. */
export function marbleMaterial(opts: { base?: string; vein?: string; roughness?: number; repeat?: number } = {}): THREE.MeshStandardMaterial {
  const base = opts.base ?? "#cdc7bd", vein = opts.vein ?? "#7d756a", repeat = opts.repeat ?? 3;
  const albedo = makeTexture((ctx, s) => {
    fillNoise(ctx, s, base, 14);
    marbleVeins(ctx, s, vein, 3, 10);
    marbleVeins(ctx, s, "#b9a06a", 1.5, 4); // faint gold seams
  }, 512, repeat);
  const normal = makeNormalMap((ctx, s) => {
    ctx.fillStyle = "#808080"; ctx.fillRect(0, 0, s, s);
    marbleVeins(ctx, s, "#3a3a3a", 3, 10); // veins read as shallow grooves
  }, 512, 1.1, repeat);
  return new THREE.MeshStandardMaterial({ map: albedo, normalMap: normal, roughness: opts.roughness ?? 0.32, metalness: 0.0, envMapIntensity: 0.3 });
}

/** Wood: warm grain stripes with subtle relief. For bars, trim, tables. */
export function woodMaterial(opts: { base?: string; grain?: string; roughness?: number; repeat?: number } = {}): THREE.MeshStandardMaterial {
  const base = opts.base ?? "#5a3a22", grain = opts.grain ?? "#3c2614", repeat = opts.repeat ?? 2;
  const draw: Draw = (ctx, s) => {
    ctx.fillStyle = base; ctx.fillRect(0, 0, s, s);
    ctx.strokeStyle = grain;
    for (let i = 0; i < 60; i++) {
      ctx.globalAlpha = 0.06 + Math.random() * 0.12;
      ctx.lineWidth = 0.5 + Math.random() * 1.5;
      const y = Math.random() * s;
      ctx.beginPath(); ctx.moveTo(0, y);
      for (let x = 0; x <= s; x += 16) ctx.lineTo(x, y + Math.sin(x * 0.03 + i) * 3);
      ctx.stroke();
    }
    ctx.globalAlpha = 1;
  };
  const albedo = makeTexture(draw, 512, repeat);
  const normal = makeNormalMap((ctx, s) => { ctx.fillStyle = "#808080"; ctx.fillRect(0, 0, s, s); ctx.strokeStyle = "#5a5a5a";
    for (let i = 0; i < 60; i++) { ctx.globalAlpha = 0.4; ctx.lineWidth = 1; const y = Math.random() * s; ctx.beginPath(); ctx.moveTo(0, y); for (let x = 0; x <= s; x += 16) ctx.lineTo(x, y + Math.sin(x * 0.03 + i) * 3); ctx.stroke(); } ctx.globalAlpha = 1;
  }, 512, 1.0, repeat);
  return new THREE.MeshStandardMaterial({ map: albedo, normalMap: normal, roughness: opts.roughness ?? 0.5, metalness: 0.05, envMapIntensity: 0.3 });
}

/** Brushed metal: fine anisotropic-looking streaks. For rails, kick-plates, trim. */
export function brushedMetalMaterial(opts: { base?: string; roughness?: number; metalness?: number; repeat?: number } = {}): THREE.MeshStandardMaterial {
  const base = opts.base ?? "#b9bdc4", repeat = opts.repeat ?? 2;
  const normal = makeNormalMap((ctx, s) => {
    ctx.fillStyle = "#808080"; ctx.fillRect(0, 0, s, s);
    ctx.strokeStyle = "#6a6a6a";
    for (let i = 0; i < 300; i++) { ctx.globalAlpha = 0.2; ctx.lineWidth = 0.5; const y = Math.random() * s; ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(s, y + (Math.random() - 0.5) * 2); ctx.stroke(); }
    ctx.globalAlpha = 1;
  }, 256, 0.6, repeat);
  return new THREE.MeshStandardMaterial({ color: new THREE.Color(base), normalMap: normal, roughness: opts.roughness ?? 0.35, metalness: opts.metalness ?? 0.85, envMapIntensity: 0.45 });
}

/** Felt / baize: matte fabric with a fine fuzzy nap. For card-table tops. The
 *  nap normal is generated once and shared across all felts (just the colour
 *  varies), so theming a whole floor of tables is cheap. */
let _feltNormal: THREE.CanvasTexture | null = null;
export function feltMaterial(color: number | string = "#0e5a32"): THREE.MeshStandardMaterial {
  if (!_feltNormal) {
    _feltNormal = makeNormalMap((ctx, s) => { fillNoise(ctx, s, "#808080", 90); }, 256, 0.5, 4);
    _feltNormal.userData.shared = true; // module-cached + reused across tables/re-entries — never dispose
  }
  return new THREE.MeshStandardMaterial({ color: new THREE.Color(color), normalMap: _feltNormal, roughness: 0.95, metalness: 0.0, envMapIntensity: 0.08 });
}

/** A subtle micro-relief normal map (plaster, carpet pile) to break up flat
 *  painted surfaces so they catch light instead of looking like plastic. */
export function microNormal(strength = 0.4, size = 256, repeat = 1): THREE.CanvasTexture {
  return makeNormalMap((ctx, s) => { fillNoise(ctx, s, "#808080", 70); }, size, strength, repeat);
}

/** A slot-reel symbol strip (8 cells of classic symbols) to wrap around a reel
 *  drum — spinning the drum scrolls the symbols past the window. */
export function slotReelTexture(): THREE.CanvasTexture {
  const cw = 128, ch = 512, cells = 8, cell = ch / cells;
  const c = document.createElement("canvas"); c.width = cw; c.height = ch;
  const ctx = c.getContext("2d", { willReadFrequently: true })!;
  const syms: [string, string, string][] = [
    ["7", "#1a0e22", "#ff3b6b"], ["★", "#0e1622", "#ffd24a"], ["♦", "#0e2218", "#46e0c8"], ["BAR", "#221008", "#ffae3b"],
    ["7", "#1a0e22", "#ff3b6b"], ["♣", "#0e1622", "#9b6bff"], ["★", "#0e2218", "#ffd24a"], ["BAR", "#221008", "#ffae3b"],
  ];
  for (let i = 0; i < cells; i++) {
    const [sym, bg, fg] = syms[i];
    ctx.fillStyle = bg; ctx.fillRect(0, i * cell, cw, cell);
    ctx.fillStyle = fg;
    ctx.font = `bold ${sym.length > 1 ? 34 : 52}px sans-serif`;
    ctx.textAlign = "center"; ctx.textBaseline = "middle";
    ctx.fillText(sym, cw / 2, i * cell + cell / 2);
  }
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  return t;
}
