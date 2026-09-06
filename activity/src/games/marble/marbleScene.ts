import * as THREE from "three";
import { buildSpine, channelGeometry, type SpinePiece } from "./trackGeometry";

// `next` is optional throughout: a server on an older build sends a flat chain
// of pieces with no graph links at all, and the scene has to survive that.
type TubePiece = {
  kind: "tube"; path: number[][]; r: number; r2?: number; next?: number[];
  branch?: "a" | "b"; steep?: boolean; catch?: boolean; chamber?: boolean;
  lip?: boolean; taper?: boolean; runin?: boolean; finish?: boolean;
};
type FunnelPiece = {
  kind: "funnel"; cx: number; cz: number; y_top: number; y_hole: number;
  r_top: number; r_hole: number; next?: number[];
};
type PoolPiece = {
  kind: "pool"; cx: number; cz: number; r: number;
  y_water: number; y_rim: number; y_floor: number; next?: number[];
};
type Piece = TubePiece | FunnelPiece | PoolPiece;

/** One row of the live running order the scene hands back to the HUD. */
export interface Standing {
  pid: string;
  place: number;
  progress: number;      // 0..1 of the way to the line
  finished: boolean;
}

/** The racing payload the server sends once, at race start (and on reconnect). */
export interface MarbleSnapshot {
  course: {
    type: string;
    tier?: "standard" | "mega";
    pieces: Piece[];
    radius: number;        // marble radius
    tube_r: number;        // chute radius
    fps: number;
    obstacles?: { c: number[]; r: number; splitter?: boolean }[];
    finish_point: number[] | null;
    finish_normal: number[] | null;
    finish_pi?: number;
    spawn?: number[];
  };
  paths: Record<string, number[]>;         // pid -> flat [x,y,z, x,y,z, ...] world path
  racers: { pid: string; name: string; color: string }[];
  finish_times?: Record<string, number>;   // pid -> race seconds when it crossed
  start_at: number;
  duration: number;
  server_now: number;
  you?: string | null;
}

export interface MarbleSceneHooks {
  /** Live running order, pushed a few times a second. */
  onStandings?: (rows: Standing[]) => void;
  /** Fired once, the moment the leader's marble actually crosses the line. */
  onWinner?: (pid: string) => void;
  /** Fired for each marble as it hits the water, for sound. */
  onSplash?: () => void;
}

const UP = new THREE.Vector3(0, 1, 0);
const TRAIL_LEN = 26;

/** Renders the luge — open channels, glass drop shafts, funnels and the splash
 *  pool — and plays back the server's recorded marble paths. All physics
 *  happened server-side; nothing here decides anything. */
export class MarbleScene {
  private renderer: THREE.WebGLRenderer;
  private scene: THREE.Scene;
  private camera: THREE.PerspectiveCamera;
  private sun: THREE.DirectionalLight;
  private ro: ResizeObserver;
  private container: HTMLElement;
  private disposed = false;

  private snap: MarbleSnapshot;
  private hooks: MarbleSceneHooks;
  private fps: number;
  private timeOffset: number;
  private marbles = new Map<string, {
    group: THREE.Group; ball: THREE.Mesh; prev: THREE.Vector3;
    trail: THREE.Line; trailPts: Float32Array; splashed: boolean;
  }>();
  private spine: THREE.Vector3[] = [];   // main-route path, for camera fallback + bounds

  // finish + pool furniture
  private finishPos = new THREE.Vector3();
  private finishFwd = new THREE.Vector3(0, 0, 1);
  private hasFinish = false;
  private finishGlow: THREE.Mesh | null = null;
  private pool: PoolPiece | null = null;
  private water: THREE.Mesh | null = null;
  private ripples: { mesh: THREE.Mesh; life: number }[] = [];

  // per-marble playback bookkeeping
  private prefix = new Map<string, Float64Array>();   // distance travelled by frame
  private toFinish = new Map<string, number>();       // distance from start to the line
  private finishT = new Map<string, number>();
  private order: string[] = [];                       // pids sorted by finish time
  private announced = false;
  private lastStandings = 0;

  private _a = new THREE.Vector3();
  private _b = new THREE.Vector3();
  private _centroid = new THREE.Vector3();
  private _prevCentroid = new THREE.Vector3();
  private _camPos = new THREE.Vector3();
  private _camTarget = new THREE.Vector3();
  private _camUp = new THREE.Vector3();
  private _axis = new THREE.Vector3();
  private _fwd = new THREE.Vector3(0, 0, 1);
  private _camTargetSmooth = new THREE.Vector3();
  private _camReady = false;
  private _fov = 62;
  private _lastT = 0;
  private trackGroup = new THREE.Group();
  // Chunked bounding boxes of the track, for the camera's line-of-sight test.
  // NOT the meshes themselves: three.js raycasting has no BVH, so intersecting
  // the real geometry tests every triangle of every mesh the ray's bounding
  // sphere touches — ~30k of them on a full-length course, several times a
  // frame. That alone dragged playback to single-digit FPS. A box per ~10 path
  // points is a couple of hundred cheap slab tests and is easily precise enough
  // to answer "is there a slab of deck between us and the pack".
  private occluders: THREE.Box3[] = [];
  private _ray = new THREE.Raycaster();
  private _boxHit = new THREE.Vector3();
  private _lift = 0;                        // extra camera height to clear the track
  private _liftTick = 0;
  private _side = 1;                        // which side of the finish straight to shoot from

  // ── free cam ────────────────────────────────────────────────────────────
  // An ORBIT rather than a fly-cam: the course is over a kilometre long and a
  // player who flies off into the void mid-race has no way back. Here the
  // camera always has a focus point, which tracks the pack until you pan away
  // from it and snaps back on demand — so "lost" isn't a state you can reach.
  private freeCam = false;
  private _orbYaw = 0;
  private _orbPitch = 0.5;
  private _orbDist = 60;
  private _orbFocus = new THREE.Vector3();
  private _orbFollow = true;                // focus tracks the pack (vs panned away)
  private _dragging = false;
  private _dragX = 0;
  private _dragY = 0;
  private _keys = new Set<string>();
  private _onPointerDown?: (e: PointerEvent) => void;
  private _onPointerMove?: (e: PointerEvent) => void;
  private _onPointerUp?: (e: PointerEvent) => void;
  private _onWheel?: (e: WheelEvent) => void;
  private _onKeyDown?: (e: KeyboardEvent) => void;
  private _onKeyUp?: (e: KeyboardEvent) => void;

  // ── name pings ──────────────────────────────────────────────────────────
  // HTML tags projected onto the marbles rather than sprites in the scene:
  // 10 labels are nothing for the DOM, and text stays crisp at any zoom where
  // a canvas-texture sprite goes soft the moment you push the free cam in.
  private names = true;
  private labelLayer?: HTMLDivElement;
  private labelSvg?: SVGSVGElement;
  private labels = new Map<string, { el: HTMLDivElement; line: SVGLineElement }>();
  private _proj = new THREE.Vector3();
  private _vw = 800;
  private _vh = 600;

  constructor(container: HTMLElement, snap: MarbleSnapshot, hooks: MarbleSceneHooks = {}) {
    this.container = container;
    this.snap = snap;
    this.hooks = hooks;
    this.fps = snap.course.fps || 30;
    this.timeOffset = (snap.server_now ?? Date.now() / 1000) - Date.now() / 1000;

    const w = container.clientWidth || 800;
    const h = container.clientHeight || 600;
    this.renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.setSize(w, h);
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.05;
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    container.appendChild(this.renderer.domElement);

    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0x111827);

    this.camera = new THREE.PerspectiveCamera(this._fov, w / h, 0.1, 4000);
    this.camera.position.set(0, 18, 24);

    this.scene.add(new THREE.HemisphereLight(0xbcd6ff, 0x4a3a2e, 1.0));
    this.sun = new THREE.DirectionalLight(0xfff0d8, 2.2);
    this.sun.position.set(60, 120, 40);
    this.sun.castShadow = true;
    this.sun.shadow.mapSize.set(1024, 1024);
    const sc = this.sun.shadow.camera;
    sc.near = 1; sc.far = 260; sc.left = -44; sc.right = 44; sc.top = 44; sc.bottom = -44;
    this.sun.shadow.bias = -0.0012;
    this.scene.add(this.sun);
    this.scene.add(this.sun.target);

    this.spine = buildSpine(snap.course.pieces as SpinePiece[]);
    if (this.spine.length >= 2) this._fwd.copy(this._b.copy(this.spine[1]).sub(this.spine[0]).normalize());
    this._buildEnvironment();
    this._buildTrack(snap.course);
    this._buildMarbles(snap.racers, snap.course.radius);
    this._preparePlayback();
    this._buildLabels(snap.racers);
    this._resize();   // seed _vw/_vh before the first projected frame
    this._installCameraControls();

    this.ro = new ResizeObserver(() => this._resize());
    this.ro.observe(container);
    this.renderer.setAnimationLoop(() => this._frame());
  }

  resync(snap: MarbleSnapshot) {
    this.snap = snap;
    this.timeOffset = (snap.server_now ?? Date.now() / 1000) - Date.now() / 1000;
  }

  // ── build ──────────────────────────────────────────────────────────────
  private _rail(pts: THREE.Vector3[], mat: THREE.Material, r = 0.16) {
    if (pts.length < 2) return;
    const curve = new THREE.CatmullRomCurve3(pts);
    const geo = new THREE.TubeGeometry(curve, Math.max(8, pts.length), r, 6, false);
    const m = new THREE.Mesh(geo, mat);
    m.castShadow = false;
    this.scene.add(m);
  }

  // ── name pings ────────────────────────────────────────────────────────────
  /** One tag per racer, plus the leader line that ties it to its marble. */
  private _buildLabels(racers: MarbleSnapshot["racers"]) {
    const layer = document.createElement("div");
    layer.className = "mr-nametags";
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", "mr-nameleads");
    layer.appendChild(svg);

    for (const r of racers) {
      const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
      line.setAttribute("stroke", r.color);
      line.setAttribute("stroke-width", "1.5");
      line.setAttribute("stroke-linecap", "round");
      svg.appendChild(line);

      const el = document.createElement("div");
      el.className = `mr-nametag${r.pid === this.snap.you ? " you" : ""}`;
      const dot = document.createElement("i");
      dot.style.background = r.color;
      el.appendChild(dot);
      el.appendChild(document.createTextNode(r.name));
      layer.appendChild(el);

      this.labels.set(r.pid, { el, line });
    }
    this.container.appendChild(layer);
    this.labelLayer = layer;
    this.labelSvg = svg;
  }

  setNames(on: boolean) {
    this.names = on;
    if (this.labelLayer) this.labelLayer.style.display = on ? "" : "none";
  }

  isNames() { return this.names; }

  /** Project each marble to screen and hang its tag up and to the right, with a
   *  leader line back to the ball — a map ping rather than a floating banner
   *  sat on the marble's head.
   *
   *  Tags are pushed apart vertically when they collide, because a marble race
   *  spends most of its time as a single clump and un-decluttered labels there
   *  are an unreadable stack. The leader lines are why that's safe: a tag can
   *  move a long way from its marble and still be unambiguous. */
  private _updateLabels(t: number) {
    if (!this.names || !this.labelLayer) return;
    const rows: { y: number; x: number; sx: number; sy: number; pid: string; far: number }[] = [];
    for (const r of this.snap.racers) {
      const m = this.marbles.get(r.pid);
      const lab = this.labels.get(r.pid);
      if (!m || !lab) continue;
      this._proj.copy(m.group.position).project(this.camera);
      const behind = this._proj.z > 1;
      const sx = (this._proj.x * 0.5 + 0.5) * this._vw;
      const sy = (-this._proj.y * 0.5 + 0.5) * this._vh;
      // A tag whose marble is behind the camera or well outside the frame is
      // noise — and projection behind the camera mirrors the point, so drawing
      // it would put the tag on the wrong side entirely.
      const off = behind || sx < -80 || sx > this._vw + 80 || sy < -80 || sy > this._vh + 80;
      if (off) {
        lab.el.style.display = "none";
        lab.line.style.display = "none";
        continue;
      }
      rows.push({ y: sy - 26, x: sx + 16, sx, sy, pid: r.pid, far: this.camera.position.distanceTo(m.group.position) });
    }

    rows.sort((a, b) => a.y - b.y);
    const GAP = 19;
    for (let i = 1; i < rows.length; i++) {
      if (rows[i].y - rows[i - 1].y < GAP) rows[i].y = rows[i - 1].y + GAP;
    }

    for (const row of rows) {
      const lab = this.labels.get(row.pid)!;
      const ft = this.finishT.get(row.pid);
      const done = ft != null && t >= ft;
      lab.el.style.display = "";
      lab.line.style.display = "";
      lab.el.style.transform = `translate(${row.x}px, ${row.y}px)`;
      // Fades out with distance, and once a marble is home — by the end the
      // whole field is floating in one pool and the names have done their job.
      lab.el.style.opacity = String(Math.max(0.25, Math.min(1, 1 - (row.far - 90) / 260)) * (done ? 0.45 : 1));
      lab.line.setAttribute("x1", String(row.sx));
      lab.line.setAttribute("y1", String(row.sy));
      lab.line.setAttribute("x2", String(row.x));
      lab.line.setAttribute("y2", String(row.y + 9));
      lab.line.setAttribute("opacity", done ? "0.25" : "0.6");
    }
  }

  // ── free cam ──────────────────────────────────────────────────────────────
  /** Wire up drag-orbit / wheel-zoom / WASD-pan. Listeners live for the scene's
   *  lifetime but do nothing while the auto camera is driving, so toggling is
   *  free and there's nothing to re-bind. */
  private _installCameraControls() {
    const el = this.renderer.domElement;
    el.style.touchAction = "none";   // let us handle drags instead of the browser panning

    this._onPointerDown = (e) => {
      if (!this.freeCam || e.button !== 0) return;
      this._dragging = true;
      this._dragX = e.clientX;
      this._dragY = e.clientY;
      el.setPointerCapture(e.pointerId);
    };
    this._onPointerMove = (e) => {
      if (!this._dragging) return;
      this._orbYaw -= (e.clientX - this._dragX) * 0.006;
      // Clamped short of straight up/down: at the poles the up-vector flips and
      // the view rolls over.
      this._orbPitch = Math.max(-1.35, Math.min(1.35, this._orbPitch + (e.clientY - this._dragY) * 0.005));
      this._dragX = e.clientX;
      this._dragY = e.clientY;
    };
    this._onPointerUp = (e) => {
      if (!this._dragging) return;
      this._dragging = false;
      try { el.releasePointerCapture(e.pointerId); } catch { /* already gone */ }
    };
    this._onWheel = (e) => {
      if (!this.freeCam) return;
      e.preventDefault();   // the activity must not scroll under the canvas
      this._orbDist = Math.max(6, Math.min(600, this._orbDist * Math.exp(e.deltaY * 0.0012)));
    };
    this._onKeyDown = (e) => {
      const t = document.activeElement;
      if (t instanceof HTMLInputElement || t instanceof HTMLTextAreaElement || t instanceof HTMLSelectElement) return;
      if (!this.freeCam) return;
      const k = e.key.toLowerCase();
      if (k === "r") { this._orbFollow = true; return; }
      if ("wasdqe".includes(k) || k.startsWith("arrow")) {
        this._keys.add(k);
        e.preventDefault();   // arrows would scroll the page
      }
    };
    this._onKeyUp = (e) => { this._keys.delete(e.key.toLowerCase()); };

    el.addEventListener("pointerdown", this._onPointerDown);
    el.addEventListener("pointermove", this._onPointerMove);
    el.addEventListener("pointerup", this._onPointerUp);
    el.addEventListener("pointercancel", this._onPointerUp);
    el.addEventListener("wheel", this._onWheel, { passive: false });
    window.addEventListener("keydown", this._onKeyDown);
    window.addEventListener("keyup", this._onKeyUp);
  }

  /** Hand the camera to the player, or give it back. Seeds the orbit from
   *  wherever the auto camera currently is, so the view never jumps on toggle. */
  setFreeCam(on: boolean) {
    if (on === this.freeCam) return;
    this.freeCam = on;
    this._keys.clear();
    this._dragging = false;
    if (!on) {
      this._camReady = false;   // let the auto cam re-seat itself rather than lerp across the map
      return;
    }
    this._orbFocus.copy(this._centroid);
    this._orbFollow = true;
    this._b.copy(this.camera.position).sub(this._orbFocus);
    this._orbDist = Math.max(6, Math.min(600, this._b.length() || 60));
    this._orbYaw = Math.atan2(this._b.x, this._b.z);
    this._orbPitch = Math.max(-1.35, Math.min(1.35, Math.asin(this._b.y / (this._b.length() || 1))));
    this._fov = 62;
  }

  isFreeCam() { return this.freeCam; }

  private _freeCamUpdate(dt: number) {
    // Pan speed scales with zoom, so the controls feel the same close up and
    // pulled right back.
    const step = this._orbDist * 1.1 * dt;
    let dx = 0, dz = 0, dy = 0;
    if (this._keys.has("w") || this._keys.has("arrowup")) dz += 1;
    if (this._keys.has("s") || this._keys.has("arrowdown")) dz -= 1;
    if (this._keys.has("a") || this._keys.has("arrowleft")) dx -= 1;
    if (this._keys.has("d") || this._keys.has("arrowright")) dx += 1;
    if (this._keys.has("e")) dy += 1;
    if (this._keys.has("q")) dy -= 1;
    if (dx || dz || dy) {
      this._orbFollow = false;   // you've taken the focus off the pack; R gives it back
      const sy = Math.sin(this._orbYaw), cy = Math.cos(this._orbYaw);
      this._orbFocus.x += (-sy * dz + cy * dx) * step;
      this._orbFocus.z += (-cy * dz - sy * dx) * step;
      this._orbFocus.y += dy * step;
    }
    if (this._orbFollow) this._orbFocus.lerp(this._centroid, Math.min(1, dt * 4));

    const cp = Math.cos(this._orbPitch);
    this._camPos.set(
      this._orbFocus.x + this._orbDist * cp * Math.sin(this._orbYaw),
      this._orbFocus.y + this._orbDist * Math.sin(this._orbPitch),
      this._orbFocus.z + this._orbDist * cp * Math.cos(this._orbYaw),
    );
    if (this.camera.fov !== this._fov) {
      this.camera.fov = this._fov;
      this.camera.updateProjectionMatrix();
    }
    this.camera.position.copy(this._camPos);
    this.camera.lookAt(this._orbFocus);
  }

  /** Add a piece's chunked bounding boxes to the occluder set (see `occluders`).
   *  `pad` is the bore, so the box wraps the chute rather than just its axis. */
  private _addOccluders(pts: THREE.Vector3[], pad: number, chunk = 10) {
    for (let i = 0; i < pts.length - 1; i += chunk) {
      const box = new THREE.Box3();
      for (let j = i; j <= Math.min(pts.length - 1, i + chunk); j++) box.expandByPoint(pts[j]);
      box.expandByScalar(pad);
      this.occluders.push(box);
    }
  }

  /** Is there a clear line of sight from the camera to the pack? Used to lift
   *  the camera over whatever slab of deck is in the way. */
  private _clearShot(from: THREE.Vector3, to: THREE.Vector3): boolean {
    this._b.copy(to).sub(from);
    const dist = this._b.length();
    if (dist < 1e-3) return true;
    this._ray.set(from, this._b.divideScalar(dist));
    const near = 0.5, far = dist - 2.5;
    if (far <= near) return true;
    for (const box of this.occluders) {
      // Camera buried inside the track counts as blocked — that's exactly the
      // case the lift exists to escape.
      if (box.containsPoint(from)) return false;
      const hit = this._ray.ray.intersectBox(box, this._boxHit);
      if (!hit) continue;
      const d = hit.distanceTo(from);
      if (d > near && d < far) return false;
    }
    return true;
  }

  private _buildTrack(course: MarbleSnapshot["course"]) {
    this.scene.add(this.trackGroup);
    const deck = new THREE.MeshStandardMaterial({
      color: 0xb8b2a4, roughness: 0.92, metalness: 0.03, side: THREE.DoubleSide,
    });
    const deckA = new THREE.MeshStandardMaterial({   // fork route A — warm
      color: 0xc0a487, roughness: 0.9, metalness: 0.04, side: THREE.DoubleSide,
    });
    const deckB = new THREE.MeshStandardMaterial({   // fork route B — cool
      color: 0x8fa6b8, roughness: 0.9, metalness: 0.04, side: THREE.DoubleSide,
    });
    const glass = new THREE.MeshStandardMaterial({
      color: 0x9fd8ff, roughness: 0.12, metalness: 0.0, side: THREE.DoubleSide,
      transparent: true, opacity: 0.3,
    });
    const railMat = new THREE.MeshStandardMaterial({ color: 0x6a6f7a, roughness: 0.45, metalness: 0.75 });
    // fork routes get their own rail colour so a split reads instantly from the air
    const railA = new THREE.MeshStandardMaterial({ color: 0xffb457, roughness: 0.4, metalness: 0.5, emissive: 0x3a2003 });
    const railB = new THREE.MeshStandardMaterial({ color: 0x5fd0ff, roughness: 0.4, metalness: 0.5, emissive: 0x043043 });

    for (const p of course.pieces) {
      if (p.kind === "tube") {
        const pts = p.path.map((q) => new THREE.Vector3(q[0], q[1], q[2]));
        if (pts.length < 2) continue;
        const r1 = p.r2 ?? p.r;
        const steep = !!p.steep;
        const mat = steep ? glass : p.branch === "a" ? deckA : p.branch === "b" ? deckB : deck;
        const { geo, edgeA, edgeB } = channelGeometry(pts, p.r, r1, steep ? 0 : 96);
        const mesh = new THREE.Mesh(geo, mat);
        mesh.receiveShadow = true;
        this.trackGroup.add(mesh);
        this._addOccluders(pts, Math.max(p.r, r1));
        if (!steep) {
          const rm = p.branch === "a" ? railA : p.branch === "b" ? railB : railMat;
          this._rail(edgeA, rm);
          this._rail(edgeB, rm);
        }
      } else if (p.kind === "funnel") {
        const h = p.y_top - p.y_hole;
        const geo = new THREE.CylinderGeometry(p.r_top, p.r_hole, h, 36, 4, true);
        const mesh = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({
          color: 0xa9a294, roughness: 0.85, metalness: 0.05, side: THREE.DoubleSide,
        }));
        mesh.position.set(p.cx, (p.y_top + p.y_hole) / 2, p.cz);
        mesh.receiveShadow = true;
        this.trackGroup.add(mesh);
        this.occluders.push(new THREE.Box3(
          new THREE.Vector3(p.cx - p.r_top, p.y_hole, p.cz - p.r_top),
          new THREE.Vector3(p.cx + p.r_top, p.y_top, p.cz + p.r_top),
        ));
        const rim = new THREE.Mesh(new THREE.TorusGeometry(p.r_top, 0.16, 8, 40), railMat);
        rim.rotation.x = Math.PI / 2;
        rim.position.set(p.cx, p.y_top, p.cz);
        this.scene.add(rim);
      } else {
        this._buildPool(p, railMat);
      }
    }

    const obs = course.obstacles ?? [];
    if (obs.length) {
      const obGeo = new THREE.SphereGeometry(1, 18, 14);
      const obMat = new THREE.MeshStandardMaterial({ color: 0xd94f34, roughness: 0.5, metalness: 0.1 });
      const splitMat = new THREE.MeshStandardMaterial({ color: 0xf2c14e, roughness: 0.4, metalness: 0.3 });
      for (const o of obs) {
        const m = new THREE.Mesh(obGeo, o.splitter ? splitMat : obMat);
        m.position.set(o.c[0], o.c[1], o.c[2]);
        m.scale.setScalar(o.r);
        m.castShadow = true;
        this.scene.add(m);
      }
    }

    if (course.spawn) this._startGate(new THREE.Vector3(course.spawn[0], course.spawn[1], course.spawn[2]));
    if (course.finish_point && course.finish_normal) {
      this.finishPos.set(course.finish_point[0], course.finish_point[1], course.finish_point[2]);
      this.finishFwd.set(course.finish_normal[0], 0, course.finish_normal[2]).normalize();
      this.hasFinish = true;
      this._finishGate(course);
    }
  }

  // ── the finish complex ─────────────────────────────────────────────────
  private _checkerTexture(label: string) {
    const c = document.createElement("canvas");
    c.width = 1024; c.height = 128;
    const g = c.getContext("2d")!;
    const s = 32;
    for (let y = 0; y < c.height / s; y++) {
      for (let x = 0; x < c.width / s; x++) {
        g.fillStyle = (x + y) % 2 ? "#12151c" : "#f4f6fb";
        g.fillRect(x * s, y * s, s, s);
      }
    }
    if (label) {
      g.fillStyle = "rgba(10,12,18,0.82)";
      g.fillRect(0, 30, c.width, 68);
      g.font = "bold 60px system-ui, sans-serif";
      g.fillStyle = "#ffffff";
      g.textAlign = "center";
      g.textBaseline = "middle";
      g.letterSpacing = "14px";
      g.fillText(label, c.width / 2, 66);
    }
    const tex = new THREE.CanvasTexture(c);
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.anisotropy = 4;
    return tex;
  }

  private _startGate(pos: THREE.Vector3) {
    const g = new THREE.Group();
    const mat = new THREE.MeshStandardMaterial({ color: 0x2f3542, roughness: 0.6, metalness: 0.4 });
    const w = this.snap.course.tube_r * 2.6;
    for (const s of [-1, 1]) {
      const post = new THREE.Mesh(new THREE.BoxGeometry(0.5, 6, 0.5), mat);
      post.position.set(s * w / 2, 3, 0);
      post.castShadow = true;
      g.add(post);
    }
    const bar = new THREE.Mesh(new THREE.BoxGeometry(w, 1.5, 0.35),
      new THREE.MeshStandardMaterial({ color: 0x39d98a, emissive: 0x0d5c39, roughness: 0.5 }));
    bar.position.y = 5.6;
    g.add(bar);
    g.position.copy(pos);
    if (this.spine.length >= 2) {
      this._b.copy(this.spine[1]).sub(this.spine[0]);
      g.rotation.y = Math.atan2(this._b.x, this._b.z);
    }
    this.scene.add(g);
  }

  /** A gantry you can't miss: checkered banner across the track, checkered
   *  stripe painted on the deck itself, and a glow plane that lights up as the
   *  leader goes through. Anchored with +Z along the track direction, so the
   *  banner actually spans the chute instead of sitting skew to it. */
  private _finishGate(course: MarbleSnapshot["course"]) {
    const g = new THREE.Group();
    const fp = course.pieces[course.finish_pi ?? 0];
    // measure off the finish straight's OWN bore — it's wider than the rest of
    // the course, so borrowing the standard radius would float the deck stripe
    const fr = fp && fp.kind === "tube" ? fp.r : this.snap.course.tube_r;
    const halfW = fr + 1.4;
    const postMat = new THREE.MeshStandardMaterial({ color: 0x272c38, roughness: 0.55, metalness: 0.5 });

    for (const s of [-1, 1]) {
      const post = new THREE.Mesh(new THREE.BoxGeometry(0.7, 12, 0.7), postMat);
      post.position.set(s * halfW, 6 - fr, 0);
      post.castShadow = true;
      g.add(post);
      const foot = new THREE.Mesh(new THREE.BoxGeometry(2.2, 0.6, 2.2), postMat);
      foot.position.set(s * halfW, -fr, 0);
      g.add(foot);
    }
    // Two single-sided faces back to back rather than one DoubleSide plane —
    // a double-sided plane shows the same texture through itself from behind,
    // so the word FINISH comes out mirrored on the approach side.
    const bannerTex = this._checkerTexture("FINISH");
    const bannerGeo = new THREE.PlaneGeometry(halfW * 2, 3.0);
    const bannerMat = new THREE.MeshStandardMaterial({ map: bannerTex, roughness: 0.8, side: THREE.FrontSide });
    for (const face of [0, Math.PI]) {
      const banner = new THREE.Mesh(bannerGeo, bannerMat);
      banner.position.y = 10.4 - fr;
      banner.rotation.y = face;
      g.add(banner);
    }
    // checkered stripe painted across the deck itself, down in the channel
    const stripe = new THREE.Mesh(
      new THREE.PlaneGeometry(halfW * 1.9, 2.2),
      new THREE.MeshStandardMaterial({ map: this._checkerTexture(""), roughness: 0.95, side: THREE.DoubleSide }),
    );
    stripe.rotation.x = -Math.PI / 2;
    stripe.position.y = -fr + 0.06;
    g.add(stripe);
    // the beam the leader breaks
    const glow = new THREE.Mesh(
      new THREE.PlaneGeometry(halfW * 2, 9),
      new THREE.MeshBasicMaterial({ color: 0xffe27a, transparent: true, opacity: 0.0, side: THREE.DoubleSide, depthWrite: false }),
    );
    glow.position.y = 4.5 - fr;
    g.add(glow);
    this.finishGlow = glow;

    g.position.copy(this.finishPos);
    g.rotation.y = Math.atan2(this.finishFwd.x, this.finishFwd.z);
    this.scene.add(g);
  }

  private _buildPool(p: PoolPiece, railMat: THREE.Material) {
    this.pool = p;
    const depth = p.y_rim - p.y_floor;
    const basin = new THREE.Mesh(
      new THREE.CylinderGeometry(p.r, p.r * 0.94, depth, 48, 1, true),
      new THREE.MeshStandardMaterial({ color: 0x6d7684, roughness: 0.9, metalness: 0.05, side: THREE.DoubleSide }),
    );
    basin.position.set(p.cx, (p.y_rim + p.y_floor) / 2, p.cz);
    basin.receiveShadow = true;
    this.scene.add(basin);

    const floor = new THREE.Mesh(
      new THREE.CircleGeometry(p.r, 48),
      new THREE.MeshStandardMaterial({ color: 0x3e4a57, roughness: 0.95 }),
    );
    floor.rotation.x = -Math.PI / 2;
    floor.position.set(p.cx, p.y_floor, p.cz);
    floor.receiveShadow = true;
    this.scene.add(floor);

    const rim = new THREE.Mesh(new THREE.TorusGeometry(p.r, 0.3, 10, 56), railMat);
    rim.rotation.x = Math.PI / 2;
    rim.position.set(p.cx, p.y_rim, p.cz);
    this.scene.add(rim);

    this.water = new THREE.Mesh(
      new THREE.CircleGeometry(p.r * 0.985, 56),
      new THREE.MeshStandardMaterial({
        color: 0x2e93c8, roughness: 0.15, metalness: 0.3,
        transparent: true, opacity: 0.72,
      }),
    );
    this.water.rotation.x = -Math.PI / 2;
    this.water.position.set(p.cx, p.y_water, p.cz);
    this.scene.add(this.water);
  }

  private _splash(at: THREE.Vector3) {
    if (!this.pool) return;
    const ring = new THREE.Mesh(
      new THREE.RingGeometry(0.5, 0.9, 24),
      new THREE.MeshBasicMaterial({ color: 0xdff3ff, transparent: true, opacity: 0.85, side: THREE.DoubleSide, depthWrite: false }),
    );
    ring.rotation.x = -Math.PI / 2;
    ring.position.set(at.x, this.pool.y_water + 0.05, at.z);
    this.scene.add(ring);
    this.ripples.push({ mesh: ring, life: 0 });
    this.hooks.onSplash?.();
  }

  private _buildMarbles(racers: MarbleSnapshot["racers"], radius: number) {
    const geo = new THREE.SphereGeometry(radius, 24, 18);
    const bandGeo = new THREE.TorusGeometry(radius * 1.001, radius * 0.24, 10, 28);
    for (const r of racers) {
      const col = new THREE.Color(r.color);
      const group = new THREE.Group();
      const ball = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({
        color: col, roughness: 0.08, metalness: 0.35, emissive: col.clone().multiplyScalar(0.12),
      }));
      ball.castShadow = true;
      const lum = col.r * 0.299 + col.g * 0.587 + col.b * 0.114;
      const band = new THREE.Mesh(bandGeo, new THREE.MeshStandardMaterial({
        color: lum < 0.5 ? 0xffffff : 0x10121a, roughness: 0.3, metalness: 0.2,
      }));
      band.rotation.x = Math.PI / 2;
      ball.add(band);
      group.add(ball);
      // A small marker drawn on top of everything. The camera does its best to
      // keep the pack in view, but on a course that folds over itself something
      // will occasionally cut across — losing sight of your own marble mid-race
      // is worse than a dot showing through a bit of deck.
      const pip = new THREE.Mesh(
        new THREE.SphereGeometry(radius * 0.5, 10, 8),
        new THREE.MeshBasicMaterial({ color: col, depthTest: false, transparent: true, opacity: 0.55 }),
      );
      pip.renderOrder = 999;
      group.add(pip);
      if (r.pid === this.snap.you) {
        const ring = new THREE.Mesh(new THREE.TorusGeometry(radius * 1.9, radius * 0.13, 8, 28),
          new THREE.MeshBasicMaterial({ color: 0xffffff }));
        ring.rotation.x = Math.PI / 2;
        group.add(ring);
      }
      this.scene.add(group);

      // Seed every trail vertex at the marble's spawn point. Left at zero they
      // all start at the world origin, and since the course is laid out far from
      // it, each marble drags a coloured beam across the whole sky.
      const trailPts = new Float32Array(TRAIL_LEN * 3);
      const sp = this.snap.course.spawn ?? [0, 0, 0];
      for (let i = 0; i < TRAIL_LEN; i++) {
        trailPts[i * 3] = sp[0]; trailPts[i * 3 + 1] = sp[1]; trailPts[i * 3 + 2] = sp[2];
      }
      const tg = new THREE.BufferGeometry();
      tg.setAttribute("position", new THREE.BufferAttribute(trailPts, 3));
      const trail = new THREE.Line(tg, new THREE.LineBasicMaterial({
        color: col, transparent: true, opacity: 0.45,
      }));
      trail.frustumCulled = false;
      this.scene.add(trail);

      this.marbles.set(r.pid, { group, ball, prev: new THREE.Vector3(), trail, trailPts, splashed: false });
    }
  }

  /** Pre-roll the recorded paths into cumulative distances, so the running order
   *  can be computed exactly (and fairly across fork routes of different length)
   *  instead of guessed from raw positions. */
  private _preparePlayback() {
    const ft = this.snap.finish_times ?? {};
    for (const r of this.snap.racers) {
      const flat = this.snap.paths[r.pid];
      if (!flat) continue;
      const n = flat.length / 3;
      const pre = new Float64Array(n);
      for (let i = 1; i < n; i++) {
        const a = (i - 1) * 3, b = i * 3;
        const dx = flat[b] - flat[a], dy = flat[b + 1] - flat[a + 1], dz = flat[b + 2] - flat[a + 2];
        pre[i] = pre[i - 1] + Math.sqrt(dx * dx + dy * dy + dz * dz);
      }
      this.prefix.set(r.pid, pre);
      const t = ft[r.pid];
      const fi = t != null && t > 0 ? Math.min(n - 1, Math.round(t * this.fps)) : n - 1;
      this.toFinish.set(r.pid, Math.max(1e-6, pre[fi]));
      if (t != null && t > 0) this.finishT.set(r.pid, t);
    }
    this.order = [...this.snap.racers]
      .map((r) => r.pid)
      .sort((a, b) => (this.finishT.get(a) ?? 1e9) - (this.finishT.get(b) ?? 1e9));
  }

  private _buildEnvironment() {
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity, minZ = Infinity, maxZ = -Infinity;
    for (const p of this.spine) {
      minX = Math.min(minX, p.x); maxX = Math.max(maxX, p.x);
      minY = Math.min(minY, p.y); maxY = Math.max(maxY, p.y);
      minZ = Math.min(minZ, p.z); maxZ = Math.max(maxZ, p.z);
    }
    if (!isFinite(minX)) { minX = maxX = minY = maxY = minZ = maxZ = 0; }
    const cx = (minX + maxX) / 2, cz = (minZ + maxZ) / 2, cyMid = (minY + maxY) / 2;
    const span = Math.max(maxX - minX, maxZ - minZ, maxY - minY) || 100;
    const groundY = minY - 20;
    const R = Math.max(360, span * 2.6);

    this.scene.fog = new THREE.Fog(0x9fb2c8, span * 1.1, R * 2.0);

    const c = document.createElement("canvas");
    c.width = 8; c.height = 256;
    const g = c.getContext("2d")!;
    const grad = g.createLinearGradient(0, 0, 0, 256);
    grad.addColorStop(0, "#1b3a63");
    grad.addColorStop(0.45, "#5f86ad");
    grad.addColorStop(0.78, "#c6a68b");
    grad.addColorStop(1, "#f0cfa6");
    g.fillStyle = grad; g.fillRect(0, 0, 8, 256);
    const tex = new THREE.CanvasTexture(c);
    tex.colorSpace = THREE.SRGBColorSpace;
    const sky = new THREE.Mesh(new THREE.SphereGeometry(R * 1.8, 24, 16),
      new THREE.MeshBasicMaterial({ map: tex, side: THREE.BackSide, fog: false, depthWrite: false }));
    sky.position.set(cx, cyMid, cz);
    this.scene.add(sky);

    const sunDisc = new THREE.Mesh(new THREE.SphereGeometry(R * 0.045, 18, 14),
      new THREE.MeshBasicMaterial({ color: 0xfff3d0, fog: false }));
    sunDisc.position.set(cx + R * 0.7, maxY + R * 0.3, cz - R * 0.8);
    this.scene.add(sunDisc);

    const mMat = new THREE.MeshStandardMaterial({ color: 0x53637a, roughness: 1, metalness: 0, flatShading: true });
    for (let i = 0; i < 18; i++) {
      const a = (i / 18) * Math.PI * 2 + 0.3;
      const rr = R * (0.9 + 0.22 * Math.sin(i * 1.7));
      const hh = span * (0.55 + 0.5 * Math.abs(Math.sin(i * 2.3)));
      const peak = new THREE.Mesh(new THREE.ConeGeometry(hh * 0.9, hh, 5), mMat);
      peak.position.set(cx + Math.cos(a) * rr, groundY + hh / 2, cz + Math.sin(a) * rr);
      peak.rotation.y = a;
      this.scene.add(peak);
    }

    const ground = new THREE.Mesh(new THREE.PlaneGeometry(R * 5, R * 5),
      new THREE.MeshStandardMaterial({ color: 0x5c6b52, roughness: 1, metalness: 0 }));
    ground.rotation.x = -Math.PI / 2;
    ground.position.set(cx, groundY, cz);
    this.scene.add(ground);
  }

  // ── playback ─────────────────────────────────────────────────────────────
  private _raceTime(): number {
    const t = Date.now() / 1000 + this.timeOffset - this.snap.start_at;
    return Math.max(0, Math.min(this.snap.duration, t));
  }

  private _samplePath(flat: number[], t: number, out: THREE.Vector3) {
    const total = flat.length / 3;
    if (total === 0) return;
    const f = t * this.fps;
    const i = Math.max(0, Math.min(total - 1, Math.floor(f)));
    const j = Math.min(total - 1, i + 1);
    const a = f - i;
    const bi = i * 3, bj = j * 3;
    out.set(
      flat[bi] + (flat[bj] - flat[bi]) * a,
      flat[bi + 1] + (flat[bj + 1] - flat[bi + 1]) * a,
      flat[bi + 2] + (flat[bj + 2] - flat[bi + 2]) * a,
    );
  }

  private _travelled(pid: string, t: number): number {
    const pre = this.prefix.get(pid);
    if (!pre || !pre.length) return 0;
    const f = t * this.fps;
    const i = Math.max(0, Math.min(pre.length - 1, Math.floor(f)));
    const j = Math.min(pre.length - 1, i + 1);
    return pre[i] + (pre[j] - pre[i]) * (f - i);
  }

  private _pushStandings(t: number) {
    const rows: Standing[] = this.snap.racers.map((r) => {
      const ft = this.finishT.get(r.pid);
      const done = ft != null && t >= ft;
      return {
        pid: r.pid,
        place: 0,
        finished: done,
        progress: Math.min(1, this._travelled(r.pid, t) / (this.toFinish.get(r.pid) ?? 1)),
      };
    });
    rows.sort((a, b) => {
      if (a.finished !== b.finished) return a.finished ? -1 : 1;
      if (a.finished) return (this.finishT.get(a.pid) ?? 0) - (this.finishT.get(b.pid) ?? 0);
      return b.progress - a.progress;
    });
    rows.forEach((r, i) => { r.place = i + 1; });
    this.hooks.onStandings?.(rows);
  }

  private _frame() {
    if (this.disposed) return;
    const t = this._raceTime();
    const dt = Math.max(0.001, Math.min(0.1, t - this._lastT));
    this._lastT = t;
    this._prevCentroid.copy(this._centroid);
    this._centroid.set(0, 0, 0);
    let count = 0;
    let topSpeed = 0;

    for (const r of this.snap.racers) {
      const m = this.marbles.get(r.pid);
      const path = this.snap.paths[r.pid];
      if (!m || !path) continue;
      this._samplePath(path, t, this._a);
      this._b.copy(this._a).sub(m.prev);
      const moved = this._b.length();
      topSpeed = Math.max(topSpeed, moved / dt);
      if (moved > 1e-4) {
        this._axis.crossVectors(UP, this._b).normalize();
        m.ball.rotateOnWorldAxis(this._axis, moved / this.snap.course.radius);
      }
      m.group.position.copy(this._a);

      // trail: shift and append
      m.trailPts.copyWithin(0, 3);
      m.trailPts[TRAIL_LEN * 3 - 3] = this._a.x;
      m.trailPts[TRAIL_LEN * 3 - 2] = this._a.y;
      m.trailPts[TRAIL_LEN * 3 - 1] = this._a.z;
      (m.trail.geometry.getAttribute("position") as THREE.BufferAttribute).needsUpdate = true;

      if (this.pool && !m.splashed && this._a.y <= this.pool.y_water
        && Math.hypot(this._a.x - this.pool.cx, this._a.z - this.pool.cz) <= this.pool.r) {
        m.splashed = true;
        this._splash(this._a);
      }
      m.prev.copy(this._a);
      this._centroid.add(this._a);
      count++;
    }

    if (count > 0) {
      this._centroid.divideScalar(count);
      let spread = 0;
      for (const r of this.snap.racers) {
        const m = this.marbles.get(r.pid);
        if (m) spread = Math.max(spread, m.group.position.distanceTo(this._centroid));
      }
      if (this.freeCam) this._freeCamUpdate(dt);
      else this._updateCamera(spread, topSpeed, t);
      this.sun.position.copy(this._centroid).add(this._camUp.set(70, 130, 50));
      this.sun.target.position.copy(this._centroid);
      this.sun.target.updateMatrixWorld();
    }

    // finish beam lights up as the leader goes through, then fades
    const lead = this.order[0];
    const leadT = lead ? this.finishT.get(lead) : undefined;
    if (this.finishGlow) {
      const since = leadT != null ? t - leadT : -1;
      const mat = this.finishGlow.material as THREE.MeshBasicMaterial;
      mat.opacity = since >= 0 && since < 1.6 ? 0.5 * (1 - since / 1.6) : 0;
    }
    if (!this.announced && lead && leadT != null && t >= leadT) {
      this.announced = true;
      this.hooks.onWinner?.(lead);
    }

    // ripples spread and fade
    for (let i = this.ripples.length - 1; i >= 0; i--) {
      const rp = this.ripples[i];
      rp.life += dt;
      const k = rp.life / 1.5;
      rp.mesh.scale.setScalar(1 + k * 7);
      (rp.mesh.material as THREE.MeshBasicMaterial).opacity = Math.max(0, 0.85 * (1 - k));
      if (k >= 1) {
        this.scene.remove(rp.mesh);
        rp.mesh.geometry.dispose();
        (rp.mesh.material as THREE.Material).dispose();
        this.ripples.splice(i, 1);
      }
    }
    if (this.water) this.water.position.y += Math.sin(t * 2.2) * 0.004;

    if (t - this.lastStandings > 0.15) {
      this.lastStandings = t;
      this._pushStandings(t);
    }

    this.renderer.render(this.scene, this.camera);
    // After the render, so the tags line up with the frame just drawn rather
    // than trailing it by one.
    this._updateLabels(t);
  }

  private _updateCamera(spread: number, speed: number, t: number) {
    const lead = this.order[0];
    const leadT = lead ? this.finishT.get(lead) : undefined;
    const lastT = this.order.length ? this.finishT.get(this.order[this.order.length - 1]) : undefined;

    // ── finish cam: swing trackside as the leader comes down the straight ──
    if (this.hasFinish && leadT != null && t > leadT - 2.2 && (lastT == null || t < lastT + 1.4)) {
      // Shoot from whichever side of the straight isn't looking through the
      // course, decided once as the leader comes down rather than every frame.
      this._camTarget.copy(this.finishPos).addScaledVector(this.finishFwd, 8);
      if (++this._liftTick % 7 === 0) {
        for (const s of [this._side, -this._side]) {
          this._b.set(-this.finishFwd.z * s, 0, this.finishFwd.x * s);
          this._camPos.copy(this.finishPos)
            .addScaledVector(this.finishFwd, 14)
            .addScaledVector(this._b, 32)
            .add(this._camUp.set(0, 16, 0));
          if (this._clearShot(this._camPos, this._camTarget)) { this._side = s; break; }
        }
      }
      this._b.set(-this.finishFwd.z * this._side, 0, this.finishFwd.x * this._side);
      this._camPos.copy(this.finishPos)
        .addScaledVector(this.finishFwd, 14)
        .addScaledVector(this._b, 32)
        .add(this._camUp.set(0, 16, 0));
      this._fov += (56 - this._fov) * 0.08;
      this.camera.fov = this._fov;
      this.camera.updateProjectionMatrix();
      this._camTargetSmooth.lerp(this._camTarget, 0.10);
      this.camera.position.lerp(this._camPos, 0.10);
      this.camera.lookAt(this._camTargetSmooth);
      return;
    }

    // ── pool cam: everyone's in the water, pull back and take it in ──
    if (this.pool && lastT != null && t >= lastT + 1.4) {
      const p = this.pool;
      this._camPos.set(p.cx - this.finishFwd.x * (p.r + 22), p.y_water + 28, p.cz - this.finishFwd.z * (p.r + 22));
      this._camTarget.set(p.cx, p.y_water, p.cz);
      this._fov += (60 - this._fov) * 0.05;
      this.camera.fov = this._fov;
      this.camera.updateProjectionMatrix();
      this._camTargetSmooth.lerp(this._camTarget, 0.06);
      this.camera.position.lerp(this._camPos, 0.05);
      this.camera.lookAt(this._camTargetSmooth);
      return;
    }

    // ── chase cam: forward comes from where the pack is actually going, so a
    //    fork doesn't confuse it the way a fixed track spine would ──
    this._b.copy(this._centroid).sub(this._prevCentroid);
    this._b.y = 0;
    if (this._b.lengthSq() > 1e-5) this._fwd.lerp(this._b.normalize(), 0.06).normalize();
    else if (this.spine.length >= 2) {
      let best = 0, bestD = Infinity;
      for (let i = 0; i < this.spine.length; i++) {
        const d = this.spine[i].distanceToSquared(this._centroid);
        if (d < bestD) { bestD = d; best = i; }
      }
      const a = this.spine[Math.max(0, best - 1)];
      const b = this.spine[Math.min(this.spine.length - 1, best + 1)];
      this._b.copy(b).sub(a); this._b.y = 0;
      if (this._b.lengthSq() > 1e-6) this._fwd.lerp(this._b.normalize(), 0.04).normalize();
    }
    // Far enough out to see the track you're on, and high enough to look DOWN
    // at it. Level with the chute the camera ends up behind whatever the track
    // just did and the frame is a wall of deck; from above it always clears.
    const back = 26 + spread * 1.25;
    const up = 22 + spread * 0.9;

    // Occlusion: if the track is between the camera and the pack, climb until
    // it isn't. Guessing fixed offsets can't work — on a course that folds back
    // on itself the thing in the way is whatever the marbles just came down.
    // Checked a few times a second and eased, so the camera drifts rather than
    // popping when something briefly cuts across the view.
    if (++this._liftTick % 5 === 0) {
      let want = 60;
      for (const cand of [0, 12, 26, 44, 60]) {
        this._camPos.copy(this._centroid)
          .addScaledVector(this._fwd, -back)
          .add(this._camUp.set(0, up + cand, 0));
        if (this._clearShot(this._camPos, this._centroid)) { want = cand; break; }
      }
      this._lift += (want - this._lift) * 0.5;
    }
    this._camPos.copy(this._centroid)
      .addScaledVector(this._fwd, -back)
      .add(this._camUp.set(0, up + this._lift, 0));
    this._camTarget.copy(this._centroid).addScaledVector(this._fwd, 6);
    if (!this._camReady) {
      this._camTargetSmooth.copy(this._camTarget);
      this.camera.position.copy(this._camPos);
      this._camReady = true;
    }
    // lens opens up with pace — the speed you feel, rather than the number
    const want = 58 + Math.min(13, speed * 0.28);
    this._fov += (want - this._fov) * 0.05;
    this.camera.fov = this._fov;
    this.camera.updateProjectionMatrix();
    this._camTargetSmooth.lerp(this._camTarget, 0.08);
    this.camera.position.lerp(this._camPos, 0.07);
    this.camera.lookAt(this._camTargetSmooth);
  }

  private _resize() {
    if (this.disposed) return;
    const w = this.container.clientWidth || 800;
    const h = this.container.clientHeight || 600;
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(w, h);
    // Cached for the label projection — reading clientWidth per frame would
    // force a layout on every one of them.
    this._vw = w;
    this._vh = h;
    if (this.labelSvg) this.labelSvg.setAttribute("viewBox", `0 0 ${w} ${h}`);
  }

  dispose() {
    this.disposed = true;
    this.renderer.setAnimationLoop(null);
    this.ro.disconnect();
    const el = this.renderer.domElement;
    if (this._onPointerDown) el.removeEventListener("pointerdown", this._onPointerDown);
    if (this._onPointerMove) el.removeEventListener("pointermove", this._onPointerMove);
    if (this._onPointerUp) {
      el.removeEventListener("pointerup", this._onPointerUp);
      el.removeEventListener("pointercancel", this._onPointerUp);
    }
    if (this._onWheel) el.removeEventListener("wheel", this._onWheel);
    // These two are on WINDOW — leaving them bound would keep the whole scene
    // (and its GPU resources) alive after the race screen unmounts.
    if (this._onKeyDown) window.removeEventListener("keydown", this._onKeyDown);
    if (this._onKeyUp) window.removeEventListener("keyup", this._onKeyUp);
    this.labelLayer?.remove();
    this.labels.clear();
    const freeMat = (x: THREE.Material) => {
      const map = (x as unknown as { map?: THREE.Texture }).map;
      if (map) map.dispose();
      x.dispose();
    };
    this.scene.traverse((o) => {
      const m = o as THREE.Mesh;
      if (m.geometry) m.geometry.dispose();
      const mat = (m as THREE.Mesh).material as THREE.Material | THREE.Material[];
      if (Array.isArray(mat)) mat.forEach(freeMat);
      else if (mat) freeMat(mat);
    });
    this.renderer.dispose();
    this.renderer.forceContextLoss();
    this.renderer.domElement.remove();
  }
}
