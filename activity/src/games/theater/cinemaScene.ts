import * as THREE from "three";
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { RenderPass } from "three/examples/jsm/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import type Hls from "hls.js";
import type { TheaterPlayer, PlaybackState } from "./types";

// ── Layout ──────────────────────────────────────────────────────────────────
// Wider 16:9 screen at cinema scale
const SCREEN_W = 9.6;
const SCREEN_H = SCREEN_W * (9 / 16);        // 5.4
const SCREEN_Z = -10.5;
const SCREEN_Y = 4.0;                         // center height

// Three audience rows, front-to-back (row 0 = closest to screen, smallest)
const ROW_DEFS = [
  { z: -0.2, floorY: 0.00, count: 5 },
  { z:  2.6, floorY: 0.45, count: 6 },
  { z:  5.4, floorY: 0.90, count: 7 },
] as const;
const SEAT_SPACING = 1.72;
const HEAD_R = 0.30;
const SEAT_SY_OFFSET = 0.40;   // seat-surface above groundY
const TORSO_Y = 0.22;          // torso center above seat surface

// Camera (behind row 2, slightly high)
const CAM_BASE = new THREE.Vector3(0, 4.6, 9.0);
const CAM_LOOK = new THREE.Vector3(0, SCREEN_Y - 0.2, SCREEN_Z);
const DRIFT_AMP = 0.014;
const DRIFT_T   = 8.5;
const DRAG_X_MAX = 3.5;
const DRAG_Y_MAX = 0.85;
const DRAG_LERP  = 0.07;

// Bloom params — threshold is tuned so only the screen emissive blooms
const BLOOM_STRENGTH  = 0.40;
const BLOOM_RADIUS    = 0.44;
const BLOOM_THRESHOLD = 0.86;

// Sync
const DRIFT_THRESHOLD = 0.75;
const DRIFT_CHECK_MS  = 2000;

// ── Seat slot table ─────────────────────────────────────────────────────────
interface Slot { x: number; groundY: number; z: number; }
const SLOTS: Slot[] = [];
for (const row of ROW_DEFS) {
  const half = (SEAT_SPACING * (row.count - 1)) / 2;
  for (let c = 0; c < row.count; c++) {
    SLOTS.push({ x: -half + c * SEAT_SPACING, groundY: row.floorY, z: row.z });
  }
}

// ── Public handle ───────────────────────────────────────────────────────────
export interface CinemaHandle {
  updatePlayers(players: TheaterPlayer[], youPid: string): void;
  updatePlayback(pb: PlaybackState, skew: number): void;
  showEmote(pid: string, emote: string, id: string): void;
  dispose(): void;
}

// ── Micro-helpers ───────────────────────────────────────────────────────────
function hexColor(hex: string): number {
  return parseInt((hex || "#0f1e38").replace("#", ""), 16);
}

function canvasTex(w: number, h: number, fn: (ctx: CanvasRenderingContext2D) => void): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = w; c.height = h;
  fn(c.getContext("2d")!);
  return new THREE.CanvasTexture(c);
}

function computeExpected(pb: PlaybackState, skew: number): number {
  if (!pb.is_playing) return pb.position_seconds;
  return pb.position_seconds +
    Math.max(0, Date.now() / 1000 + skew - pb.last_updated_server_ts) * pb.playback_rate;
}

// ── Build ────────────────────────────────────────────────────────────────────
export function buildCinema(canvas: HTMLCanvasElement, videoEl: HTMLVideoElement): CinemaHandle {

  // ── Renderer ─────────────────────────────────────────────────────────────
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: "high-performance" });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.setSize(canvas.clientWidth || 1, canvas.clientHeight || 1, false);
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 0.92;

  // ── Scene ─────────────────────────────────────────────────────────────────
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x03030a);
  // Exponential fog — thicker near the back, clears near the bright screen
  scene.fog = new THREE.FogExp2(0x03030a, 0.033);

  // ── Camera ────────────────────────────────────────────────────────────────
  const camera = new THREE.PerspectiveCamera(
    50, (canvas.clientWidth || 1) / (canvas.clientHeight || 1), 0.1, 65,
  );
  camera.position.copy(CAM_BASE);
  camera.lookAt(CAM_LOOK);

  // ── Bloom post-processing ─────────────────────────────────────────────────
  // Threshold tuned so only the screen (emissiveIntensity > 1) blooms.
  const composer = new EffectComposer(renderer);
  const renderPass = new RenderPass(scene, camera);
  const bloomPass  = new UnrealBloomPass(
    new THREE.Vector2(canvas.clientWidth || 1, canvas.clientHeight || 1),
    BLOOM_STRENGTH, BLOOM_RADIUS, BLOOM_THRESHOLD,
  );
  composer.addPass(renderPass);
  composer.addPass(bloomPass);
  composer.addPass(new OutputPass());

  // ── Lighting ──────────────────────────────────────────────────────────────
  // Very dim ambient; the screen should dominate
  scene.add(new THREE.AmbientLight(0x0c0b1e, 0.55));

  // Warm cove sconces along both side walls
  const addSconce = (x: number, z: number) => {
    const l = new THREE.PointLight(0xf0a050, 0.20, 6.5);
    l.position.set(x, 5.2, z);
    scene.add(l);
  };
  addSconce(-10.8, -3.5); addSconce(-10.8, 3.5);
  addSconce( 10.8, -3.5); addSconce( 10.8, 3.5);

  // Screen — main blue-white key light
  const screenLight = new THREE.PointLight(0xb4d0ff, 0.45, 24);
  screenLight.position.set(0, SCREEN_Y, SCREEN_Z + 3.5);
  scene.add(screenLight);

  // Screen floor bounce (subtle warm fill from below front rows)
  const screenFill = new THREE.PointLight(0x8ab4ff, 0.12, 14);
  screenFill.position.set(0, 0.4, SCREEN_Z + 5.0);
  scene.add(screenFill);

  // ── Room ──────────────────────────────────────────────────────────────────
  const wallMat    = new THREE.MeshLambertMaterial({ color: 0x07081a, side: THREE.BackSide });
  const roomBox    = new THREE.Mesh(new THREE.BoxGeometry(24, 12, 26), wallMat);
  roomBox.position.set(0, 5.5, -1.5);
  scene.add(roomBox);

  // Carpet floor (separate, slightly different shade)
  const carpetMat  = new THREE.MeshLambertMaterial({ color: 0x0d0b20 });
  const floor      = new THREE.Mesh(new THREE.PlaneGeometry(24, 26), carpetMat);
  floor.rotation.x = -Math.PI / 2;
  floor.position.set(0, -0.01, -1.5);
  scene.add(floor);

  // Solid front screen wall (behind/above the screen)
  const screenWallMat = new THREE.MeshLambertMaterial({ color: 0x06061a });
  const screenWall    = new THREE.Mesh(new THREE.PlaneGeometry(24, 12), screenWallMat);
  screenWall.position.set(0, 5.5, SCREEN_Z - 1.2);
  scene.add(screenWall);

  // Stage platform the screen sits on
  const stageMat  = new THREE.MeshLambertMaterial({ color: 0x0c0c22 });
  const stage     = new THREE.Mesh(new THREE.BoxGeometry(SCREEN_W + 5.5, 0.40, 2.5), stageMat);
  stage.position.set(0, 0.20, SCREEN_Z - 0.3);
  scene.add(stage);

  // Decorative vertical wall-panel strips (both side walls, creates depth)
  const panelMat = new THREE.MeshLambertMaterial({ color: 0x0f0e26 });
  const addPanels = (x: number) => {
    for (let z = -10; z < 8; z += 3.8) {
      const p = new THREE.Mesh(new THREE.BoxGeometry(0.06, 7, 3.2), panelMat);
      p.position.set(x, 3.8, z + 1.6);
      scene.add(p);
    }
  };
  addPanels(-11.8); addPanels(11.8);

  // Tiered risers under elevated rows
  const riserMat = new THREE.MeshLambertMaterial({ color: 0x0d0b20 });
  for (const row of ROW_DEFS) {
    if (row.floorY <= 0) continue;
    const r = new THREE.Mesh(new THREE.BoxGeometry(24, row.floorY + 0.01, 3.1), riserMat);
    r.position.set(0, row.floorY / 2, row.z);
    scene.add(r);
  }

  // ── Velvet curtains (pleated PlaneGeometry) ───────────────────────────────
  const curtainMat = new THREE.MeshLambertMaterial({ color: 0x3a0f1c, side: THREE.DoubleSide });

  const buildCurtain = (side: -1 | 1) => {
    const W = 4.8, H = 11.0, segsW = 32;
    const geo = new THREE.PlaneGeometry(W, H, segsW, 2);
    const pos = geo.attributes.position as THREE.BufferAttribute;
    for (let col = 0; col <= segsW; col++) {
      const t = col / segsW;
      // Compound sine for natural-looking folds
      const foldZ = Math.sin(t * Math.PI * 8) * 0.20 + Math.sin(t * Math.PI * 15) * 0.07;
      for (let row = 0; row <= 2; row++) {
        pos.setZ(row * (segsW + 1) + col, foldZ);
      }
    }
    pos.needsUpdate = true;
    geo.computeVertexNormals();
    const mesh = new THREE.Mesh(geo, curtainMat);
    const cx = side * (SCREEN_W / 2 + 0.28 + W / 2);
    mesh.position.set(cx, H / 2 - 0.5, SCREEN_Z + 0.08);
    scene.add(mesh);
  };
  buildCurtain(-1); buildCurtain(1);

  // ── Screen surface ────────────────────────────────────────────────────────
  const videoTex = new THREE.VideoTexture(videoEl);
  videoTex.colorSpace = THREE.SRGBColorSpace;

  // Placeholder texture (shown when idle)
  const placeholderTex = canvasTex(640, 360, ctx => {
    ctx.fillStyle = "#01010a";
    ctx.fillRect(0, 0, 640, 360);
    ctx.font = "bold 28px sans-serif";
    ctx.textAlign = "center";
    ctx.fillStyle = "rgba(115,145,215,0.42)";
    ctx.fillText("🎬  No video loaded", 320, 145);
    ctx.font = "16px sans-serif";
    ctx.fillStyle = "rgba(110,140,210,0.24)";
    ctx.fillText("Host: paste a direct .mp4, .webm, or .m3u8 URL", 320, 190);
    ctx.fillText("in the controls below.", 320, 212);
  });

  const ytTex = canvasTex(640, 360, ctx => {
    ctx.fillStyle = "#01010a";
    ctx.fillRect(0, 0, 640, 360);
    ctx.font = "bold 26px sans-serif";
    ctx.textAlign = "center";
    ctx.fillStyle = "rgba(210,65,65,0.52)";
    ctx.fillText("▶  YouTube — audio only", 320, 145);
    ctx.font = "15px sans-serif";
    ctx.fillStyle = "rgba(165,85,85,0.36)";
    ctx.fillText("YouTube is cross-origin; it cannot be rendered", 320, 188);
    ctx.fillText("as a 3D texture. Use a direct .mp4 for full cinema video.", 320, 210);
  });

  // Screen material: emissiveMap = content map so video pixels drive the glow.
  // emissiveIntensity > 1 pushes the screen above the bloom threshold.
  const screenMat = new THREE.MeshStandardMaterial({
    map: placeholderTex,
    emissive: new THREE.Color(1, 1, 1),
    emissiveMap: placeholderTex,
    emissiveIntensity: 0.05,  // idle — below bloom threshold
    roughness: 0.96,
    metalness: 0,
  });
  const screenMesh = new THREE.Mesh(new THREE.PlaneGeometry(SCREEN_W, SCREEN_H), screenMat);
  screenMesh.position.set(0, SCREEN_Y, SCREEN_Z);
  scene.add(screenMesh);

  // White matte border (classic cinema screen frame)
  const matteMat  = new THREE.MeshLambertMaterial({ color: 0xdcdcdc });
  const MATTE     = 0.20;
  const makeBar   = (w: number, h: number, x: number, y: number) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, 0.04), matteMat);
    m.position.set(x, y, SCREEN_Z + 0.01);
    scene.add(m);
  };
  makeBar(SCREEN_W + MATTE * 2, MATTE, 0, SCREEN_Y + SCREEN_H / 2 + MATTE / 2);
  makeBar(SCREEN_W + MATTE * 2, MATTE, 0, SCREEN_Y - SCREEN_H / 2 - MATTE / 2);
  makeBar(MATTE, SCREEN_H, -(SCREEN_W / 2 + MATTE / 2), SCREEN_Y);
  makeBar(MATTE, SCREEN_H,  (SCREEN_W / 2 + MATTE / 2), SCREEN_Y);

  // Outer bezel / housing
  const bezelMat = new THREE.MeshLambertMaterial({ color: 0x070718 });
  const bezel    = new THREE.Mesh(
    new THREE.BoxGeometry(SCREEN_W + MATTE * 2 + 0.28, SCREEN_H + MATTE * 2 + 0.18, 0.12),
    bezelMat,
  );
  bezel.position.set(0, SCREEN_Y, SCREEN_Z - 0.08);
  scene.add(bezel);

  // ── Theater seats (with armrests) ─────────────────────────────────────────
  const seatMat    = new THREE.MeshLambertMaterial({ color: 0x1c0924 });
  const armMat     = new THREE.MeshLambertMaterial({ color: 0x160720 });

  for (const slot of SLOTS) {
    const sy = slot.groundY + SEAT_SY_OFFSET;

    // Seat cushion
    const pan  = new THREE.Mesh(new THREE.BoxGeometry(1.08, 0.09, 0.84), seatMat);
    pan.position.set(slot.x, sy, slot.z);
    scene.add(pan);

    // Seatback (slight lean-back)
    const bk   = new THREE.Mesh(new THREE.BoxGeometry(1.08, 0.66, 0.07), seatMat);
    bk.position.set(slot.x, sy + 0.38, slot.z - 0.38);
    bk.rotation.x = 0.09;
    scene.add(bk);

    // Armrests
    for (const dx of [-0.58, 0.58]) {
      const ar = new THREE.Mesh(new THREE.BoxGeometry(0.07, 0.25, 0.64), armMat);
      ar.position.set(slot.x + dx, sy + 0.17, slot.z - 0.10);
      scene.add(ar);
    }
  }

  // ── Avatar management ─────────────────────────────────────────────────────
  interface AvatarEntry { group: THREE.Group; nameSprite: THREE.Sprite; nameMat: THREE.SpriteMaterial; }
  const avatarMap = new Map<string, AvatarEntry>();

  function addHat(group: THREE.Group, hat: string | null, color: number, headTopY: number) {
    if (!hat) return;
    const m = new THREE.MeshLambertMaterial({ color });
    if (hat === "cowboy") {
      const brim = new THREE.Mesh(new THREE.CylinderGeometry(0.41, 0.41, 0.03, 14), m);
      brim.position.y = headTopY + 0.02;
      group.add(brim);
      const cr = new THREE.Mesh(new THREE.CylinderGeometry(0.19, 0.24, 0.30, 14), m);
      cr.position.y = headTopY + 0.18;
      group.add(cr);
    } else if (hat === "party") {
      const c = new THREE.Mesh(new THREE.ConeGeometry(0.20, 0.46, 9), m);
      c.position.y = headTopY + 0.23;
      group.add(c);
    } else if (hat === "cat") {
      for (const dx of [-0.135, 0.135]) {
        const ear = new THREE.Mesh(new THREE.ConeGeometry(0.08, 0.19, 4), m);
        ear.position.set(dx, headTopY + 0.09, 0);
        group.add(ear);
      }
    } else if (hat === "tophat") {
      const brim = new THREE.Mesh(new THREE.CylinderGeometry(0.30, 0.30, 0.028, 14), m);
      brim.position.y = headTopY + 0.012;
      group.add(brim);
      const cyl = new THREE.Mesh(new THREE.CylinderGeometry(0.165, 0.165, 0.33, 12), m);
      cyl.position.y = headTopY + 0.19;
      group.add(cyl);
    } else if (hat === "crown") {
      const goldMat = new THREE.MeshLambertMaterial({ color: 0xf8c830 });
      const ring = new THREE.Mesh(
        new THREE.CylinderGeometry(0.23, 0.23, 0.12, 18, 1, true),
        new THREE.MeshLambertMaterial({ color: 0xf8c830, side: THREE.DoubleSide }),
      );
      ring.position.y = headTopY + 0.06;
      group.add(ring);
      for (let i = 0; i < 5; i++) {
        const a = (i / 5) * Math.PI * 2;
        const pt = new THREE.Mesh(new THREE.ConeGeometry(0.032, 0.13, 4), goldMat);
        pt.position.set(Math.sin(a) * 0.20, headTopY + 0.19, Math.cos(a) * 0.20);
        group.add(pt);
      }
    }
  }

  function spawnAvatar(player: TheaterPlayer, slot: Slot, isYou: boolean): AvatarEntry {
    const color = hexColor(player.cosmetics?.bodyColor ?? "#0f1e38");
    const mat   = new THREE.MeshLambertMaterial({ color });
    if (isYou) {
      mat.emissive.set(0x1535b0);
      mat.emissiveIntensity = 0.52;
    }

    const group = new THREE.Group();

    // Tapered torso: wider at shoulders, narrows at waist — cylinder viewed from behind
    const torso = new THREE.Mesh(new THREE.CylinderGeometry(0.42, 0.30, 0.42, 10), mat);
    torso.scale.z = 0.68; // flatten depth (back-facing silhouette)
    group.add(torso);

    // Neck
    const neck = new THREE.Mesh(new THREE.CylinderGeometry(0.075, 0.095, 0.14, 8), mat);
    neck.position.y = 0.28;
    group.add(neck);

    // Head — subtly wider than tall, less deep (back-of-head silhouette)
    const head = new THREE.Mesh(new THREE.SphereGeometry(HEAD_R, 12, 10), mat);
    head.position.y = 0.465;
    head.scale.set(1.04, 1.10, 0.91);
    group.add(head);

    const headTopY = 0.465 + HEAD_R * 1.10;
    addHat(group, player.cosmetics?.hat ?? null, color, headTopY);

    const seatSurface = slot.groundY + SEAT_SY_OFFSET;
    group.position.set(slot.x, seatSurface + TORSO_Y, slot.z);
    scene.add(group);

    // Nameplate sprite
    const nc   = document.createElement("canvas");
    nc.width = 256; nc.height = 48;
    const nctx = nc.getContext("2d")!;
    nctx.fillStyle = "rgba(6,4,20,0.68)";
    nctx.fillRect(2, 4, 252, 40);
    nctx.font = "bold 16px sans-serif";
    nctx.textAlign = "center";
    nctx.fillStyle = isYou ? "rgba(110,185,255,0.92)" : "rgba(185,180,228,0.70)";
    nctx.fillText(player.name.slice(0, 16), 128, 28);

    const nameTex = new THREE.CanvasTexture(nc);
    const nameMat = new THREE.SpriteMaterial({ map: nameTex, transparent: true, depthTest: false });
    const nameSprite = new THREE.Sprite(nameMat);
    nameSprite.scale.set(1.4, 0.26, 1);
    const hatBump = player.cosmetics?.hat ? 0.30 : 0.10;
    nameSprite.position.set(
      slot.x,
      seatSurface + TORSO_Y + 0.465 + HEAD_R * 1.10 + hatBump,
      slot.z,
    );
    scene.add(nameSprite);

    return { group, nameSprite, nameMat };
  }

  function removeAvatar(e: AvatarEntry) {
    scene.remove(e.group);
    e.group.traverse(obj => {
      const m = obj as THREE.Mesh;
      if (!m.isMesh) return;
      m.geometry.dispose();
      (Array.isArray(m.material) ? m.material : [m.material])
        .forEach(x => (x as THREE.Material).dispose());
    });
    scene.remove(e.nameSprite);
    e.nameMat.map?.dispose();
    e.nameMat.dispose();
  }

  // ── Emote sprites ─────────────────────────────────────────────────────────
  interface EmoteAnim { sprite: THREE.Sprite; mat: THREE.SpriteMaterial; born: number; y0: number; }
  const emoteAnims: EmoteAnim[] = [];
  const seenEmoteIds = new Set<string>();

  function fireEmote(x: number, y: number, z: number, emote: string) {
    const ec   = document.createElement("canvas");
    ec.width = 80; ec.height = 80;
    const ectx = ec.getContext("2d")!;
    ectx.font = "58px sans-serif";
    ectx.textAlign = "center";
    ectx.textBaseline = "middle";
    ectx.fillText(emote, 40, 44);
    const emat = new THREE.SpriteMaterial({
      map: new THREE.CanvasTexture(ec),
      transparent: true,
      depthTest: false,
    });
    const esp = new THREE.Sprite(emat);
    esp.scale.set(0.56, 0.56, 1);
    esp.position.set(x, y, z);
    scene.add(esp);
    emoteAnims.push({ sprite: esp, mat: emat, born: performance.now(), y0: y });
  }

  // ── Source / HLS state ────────────────────────────────────────────────────
  let currentSourceType: "youtube" | "direct" | null = null;
  let lastSourceId: string | null = null;
  let lastPb: PlaybackState | null = null;
  let lastSkew = 0;
  let lastDriftCheckMs = 0;
  let hlsInstance: Hls | null = null;

  function setScreenContent(tex: THREE.Texture, emissiveIntensity: number) {
    screenMat.map          = tex;
    screenMat.emissiveMap  = tex;
    screenMat.emissiveIntensity = emissiveIntensity;
    screenMat.needsUpdate  = true;
  }

  function applySource(pb: PlaybackState) {
    if (pb.source_type === "direct" && pb.source_id) {
      if (currentSourceType === "direct" && lastSourceId === pb.source_id) return;
      currentSourceType = "direct";
      lastSourceId = pb.source_id;
      if (hlsInstance) { hlsInstance.destroy(); hlsInstance = null; }
      const src = pb.source_id;
      if (/\.m3u8(\?|$)/i.test(src)) {
        import("hls.js").then(({ default: Hls }) => {
          if (!Hls.isSupported()) { videoEl.src = src; }
          else {
            hlsInstance = new Hls({ lowLatencyMode: false, backBufferLength: 90 });
            hlsInstance.loadSource(src);
            hlsInstance.attachMedia(videoEl);
          }
        }).catch(() => { videoEl.src = src; });
      } else {
        videoEl.src = src;
      }
      // 1.25 drives luminance above bloom threshold for typical bright video frames
      setScreenContent(videoTex, 1.25);

    } else if (pb.source_type === "youtube") {
      if (currentSourceType === "youtube") return;
      currentSourceType = "youtube";
      videoEl.pause();
      videoEl.removeAttribute("src");
      if (hlsInstance) { hlsInstance.destroy(); hlsInstance = null; }
      setScreenContent(ytTex, 0.05);

    } else {
      if (currentSourceType === null) return;
      currentSourceType = null;
      lastSourceId = null;
      videoEl.pause();
      videoEl.removeAttribute("src");
      if (hlsInstance) { hlsInstance.destroy(); hlsInstance = null; }
      setScreenContent(placeholderTex, 0.05);
    }
  }

  // ── Camera drag ───────────────────────────────────────────────────────────
  let dragging = false, dragX0 = 0, dragY0 = 0;
  let camOffX = 0, camOffY = 0, camOffXTarget = 0, camOffYTarget = 0;

  const onPD = (e: PointerEvent) => { dragging = true; dragX0 = e.clientX; dragY0 = e.clientY; };
  const onPM = (e: PointerEvent) => {
    if (!dragging) return;
    camOffXTarget = THREE.MathUtils.clamp((e.clientX - dragX0) * 0.012, -DRAG_X_MAX, DRAG_X_MAX);
    camOffYTarget = THREE.MathUtils.clamp(-(e.clientY - dragY0) * 0.008, -DRAG_Y_MAX, DRAG_Y_MAX);
  };
  const onPU = () => { dragging = false; };
  canvas.addEventListener("pointerdown", onPD);
  canvas.addEventListener("pointermove", onPM);
  canvas.addEventListener("pointerup",   onPU);
  canvas.addEventListener("pointercancel", onPU);

  // ── Resize ────────────────────────────────────────────────────────────────
  const ro = new ResizeObserver(() => {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h, false);
    composer.setSize(w, h);
    bloomPass.resolution.set(w, h);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  });
  ro.observe(canvas);

  // ── Render loop ───────────────────────────────────────────────────────────
  let rafId = 0, prevTs = performance.now();

  function animate(ts: number) {
    rafId = requestAnimationFrame(animate);
    const dt = Math.min((ts - prevTs) / 1000, 0.05);
    prevTs = ts;
    const t = ts / 1000;

    // Idle drift
    const driftX = Math.sin((t / DRIFT_T) * Math.PI * 2) * DRIFT_AMP;
    const driftY = Math.sin((t / (DRIFT_T * 1.42)) * Math.PI * 2) * DRIFT_AMP * 0.55;

    camOffX += (camOffXTarget - camOffX) * DRAG_LERP;
    camOffY += (camOffYTarget - camOffY) * DRAG_LERP;

    camera.position.set(
      CAM_BASE.x + driftX + camOffX,
      CAM_BASE.y + driftY + camOffY,
      CAM_BASE.z,
    );
    camera.lookAt(
      CAM_LOOK.x + camOffX * 0.26,
      CAM_LOOK.y + camOffY * 0.17,
      CAM_LOOK.z,
    );

    // Screen PointLight follows playback state
    const isLive = currentSourceType === "direct" && !videoEl.paused && !videoEl.ended;
    const tgtKey  = isLive ? 2.6 : (currentSourceType ? 0.55 : 0.30);
    const tgtFill = isLive ? 0.22 : 0.08;
    const lerpK   = Math.min(1, dt * 2.0);
    screenLight.intensity += (tgtKey  - screenLight.intensity)  * lerpK;
    screenFill.intensity  += (tgtFill - screenFill.intensity)   * lerpK;

    // Push video frame into the texture each frame while playing
    if (currentSourceType === "direct" && !videoEl.paused && videoEl.readyState >= 2) {
      videoTex.needsUpdate = true;
    }

    // Emote float + fade
    const now = performance.now();
    for (let i = emoteAnims.length - 1; i >= 0; i--) {
      const ea = emoteAnims[i];
      const age = (now - ea.born) / 1000;
      if (age > 3.2) {
        scene.remove(ea.sprite);
        ea.mat.map?.dispose();
        ea.mat.dispose();
        emoteAnims.splice(i, 1);
        continue;
      }
      ea.sprite.position.y = ea.y0 + age * 0.68;
      ea.sprite.material.opacity =
        age < 0.16 ? age / 0.16 : age > 2.3 ? Math.max(0, 1 - (age - 2.3) / 0.9) : 1;
    }

    // Periodic drift correction (direct video)
    if (currentSourceType === "direct" && lastPb?.is_playing && ts - lastDriftCheckMs > DRIFT_CHECK_MS) {
      lastDriftCheckMs = ts;
      const expected = computeExpected(lastPb, lastSkew);
      if (Math.abs(videoEl.currentTime - expected) > DRIFT_THRESHOLD) videoEl.currentTime = expected;
    }

    composer.render(); // bloom composer replaces renderer.render()
  }

  rafId = requestAnimationFrame(animate);

  // ── Handle ────────────────────────────────────────────────────────────────
  return {
    updatePlayers(players: TheaterPlayer[], youPid: string) {
      const incoming = new Set(players.map(p => p.pid));
      for (const [pid, e] of avatarMap) {
        if (!incoming.has(pid)) { removeAvatar(e); avatarMap.delete(pid); }
      }
      for (const player of players) {
        if (!avatarMap.has(player.pid)) {
          const slot = SLOTS[player.seat_idx % SLOTS.length];
          avatarMap.set(player.pid, spawnAvatar(player, slot, player.pid === youPid));
        }
      }
    },

    updatePlayback(pb: PlaybackState, skew: number) {
      lastPb = pb; lastSkew = skew;
      applySource(pb);
      if (currentSourceType !== "direct") return;
      const expected = computeExpected(pb, skew);
      if (pb.is_playing) {
        if (videoEl.paused && !videoEl.ended) videoEl.play().catch(() => {});
      } else {
        if (!videoEl.paused) videoEl.pause();
      }
      if (Math.abs(videoEl.currentTime - expected) > DRIFT_THRESHOLD) videoEl.currentTime = expected;
    },

    showEmote(pid: string, emote: string, id: string) {
      if (seenEmoteIds.has(id)) return;
      seenEmoteIds.add(id);
      if (seenEmoteIds.size > 300) seenEmoteIds.delete(seenEmoteIds.values().next().value as string);
      const e = avatarMap.get(pid);
      if (!e) return;
      const { x, y, z } = e.group.position;
      fireEmote(x, y + 1.0, z, emote);
    },

    dispose() {
      cancelAnimationFrame(rafId);
      canvas.removeEventListener("pointerdown", onPD);
      canvas.removeEventListener("pointermove", onPM);
      canvas.removeEventListener("pointerup",   onPU);
      canvas.removeEventListener("pointercancel", onPU);
      ro.disconnect();
      for (const e of avatarMap.values()) removeAvatar(e);
      for (const ea of emoteAnims) {
        scene.remove(ea.sprite);
        ea.mat.map?.dispose();
        ea.mat.dispose();
      }
      if (hlsInstance) { hlsInstance.destroy(); hlsInstance = null; }
      composer.dispose();
      videoTex.dispose();
      placeholderTex.dispose();
      ytTex.dispose();
      screenMat.dispose();
      matteMat.dispose();
      bezelMat.dispose();
      curtainMat.dispose();
      seatMat.dispose();
      armMat.dispose();
      wallMat.dispose();
      carpetMat.dispose();
      stageMat.dispose();
      screenWallMat.dispose();
      panelMat.dispose();
      riserMat.dispose();
      renderer.dispose();
    },
  };
}
