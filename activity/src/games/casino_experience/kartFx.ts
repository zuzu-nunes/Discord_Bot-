// Kart contact FX: tyre smoke, skid marks and rail sparks.
//
// All three are ONE pre-allocated mesh apiece with their buffers updated in
// place — three draw calls total, flat, however much is happening. The obvious
// alternative (an object per particle) is what the rest of this scene spent a
// long optimisation pass undoing: draw-call submission is the scarce resource
// here, not triangles.
//
// Nothing is spawned unless the kart is actually sliding or scraping, so a
// clean lap costs three empty draws.

import * as THREE from "three";

const SMOKE_MAX = 180;
const SPARK_MAX = 120;
const SKID_SEGS = 420; // ~2 per wheel per emit → several seconds of marks

/** Points shader with per-particle alpha and size. PointsMaterial can only fade
 *  the whole system at once, and additive blending (the usual dodge) blows out
 *  against the hall's bright neon. */
function pointsMaterial(tex: THREE.Texture, color: THREE.Color, blending: THREE.Blending): THREE.ShaderMaterial {
  return new THREE.ShaderMaterial({
    uniforms: { uMap: { value: tex }, uColor: { value: color } },
    vertexShader: `
      attribute float aAlpha;
      attribute float aSize;
      varying float vAlpha;
      void main() {
        vAlpha = aAlpha;
        vec4 mv = modelViewMatrix * vec4(position, 1.0);
        gl_PointSize = aSize * 300.0 / max(0.001, -mv.z);
        gl_Position = projectionMatrix * mv;
      }`,
    fragmentShader: `
      uniform sampler2D uMap;
      uniform vec3 uColor;
      varying float vAlpha;
      void main() {
        vec4 t = texture2D(uMap, gl_PointCoord);
        gl_FragColor = vec4(uColor, t.a * vAlpha);
      }`,
    transparent: true,
    depthWrite: false,
    blending,
  });
}

/** Soft round blob for smoke/sparks. */
function blobTexture(): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = c.height = 64;
  const x = c.getContext("2d")!;
  const grd = x.createRadialGradient(32, 32, 0, 32, 32, 32);
  grd.addColorStop(0, "rgba(255,255,255,1)");
  grd.addColorStop(0.45, "rgba(255,255,255,0.55)");
  grd.addColorStop(1, "rgba(255,255,255,0)");
  x.fillStyle = grd;
  x.fillRect(0, 0, 64, 64);
  return new THREE.CanvasTexture(c);
}

interface Particle { x: number; y: number; z: number; vx: number; vy: number; vz: number; life: number; max: number; size: number }

function emptyParticles(n: number): Particle[] {
  return Array.from({ length: n }, () => ({ x: 0, y: 0, z: 0, vx: 0, vy: 0, vz: 0, life: 0, max: 1, size: 1 }));
}

export interface KartFxState {
  x: number; y: number; z: number;
  yaw: number;
  bank: number;      // local track roll, so wheel contact points sit on the surface
  speedFrac: number;
  latSlip: number;   // u/s of lateral slide
  drifting: boolean;
  railHit: boolean;
  railSide: number;  // -1 / +1 along the track SIDE vector (which is left of travel)
}

export class KartFx {
  group = new THREE.Group();
  private smoke = emptyParticles(SMOKE_MAX);
  private sparks = emptyParticles(SPARK_MAX);
  private smokePts: THREE.Points;
  private sparkPts: THREE.Points;
  private skidMesh: THREE.Mesh;
  private smokeIdx = 0;
  private sparkIdx = 0;
  private skidIdx = 0;
  private skidAge: number[] = new Array(SKID_SEGS).fill(-1);
  private lastSkid: { lx: number; lz: number; rx: number; rz: number } | null = null;
  private tex = blobTexture();

  constructor() {
    this.group.userData.noMerge = true;

    const mk = (n: number, color: number, blending: THREE.Blending) => {
      const g = new THREE.BufferGeometry();
      g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(n * 3), 3));
      g.setAttribute("aAlpha", new THREE.BufferAttribute(new Float32Array(n), 1));
      g.setAttribute("aSize", new THREE.BufferAttribute(new Float32Array(n), 1));
      const p = new THREE.Points(g, pointsMaterial(this.tex, new THREE.Color(color), blending));
      p.frustumCulled = false; // buffers are world-space; the bounding sphere would lie
      p.userData.noMerge = true;
      this.group.add(p);
      return p;
    };
    this.smokePts = mk(SMOKE_MAX, 0xb9bec9, THREE.NormalBlending);
    this.sparkPts = mk(SPARK_MAX, 0xffb23a, THREE.AdditiveBlending);

    // Skid marks: a ring buffer of quads laid flat on the surface. Dark, alpha
    // fading with age, multiplied so they darken the asphalt rather than paint
    // grey on top of it.
    const sg = new THREE.BufferGeometry();
    sg.setAttribute("position", new THREE.BufferAttribute(new Float32Array(SKID_SEGS * 4 * 3), 3));
    sg.setAttribute("aAlpha", new THREE.BufferAttribute(new Float32Array(SKID_SEGS * 4), 1));
    const sidx: number[] = [];
    for (let i = 0; i < SKID_SEGS; i++) {
      const b = i * 4;
      sidx.push(b, b + 1, b + 2, b + 1, b + 3, b + 2);
    }
    sg.setIndex(sidx);
    this.skidMesh = new THREE.Mesh(sg, new THREE.ShaderMaterial({
      uniforms: {},
      vertexShader: `
        attribute float aAlpha;
        varying float vAlpha;
        void main() {
          vAlpha = aAlpha;
          gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
        }`,
      fragmentShader: `
        varying float vAlpha;
        void main() { gl_FragColor = vec4(0.03, 0.03, 0.04, vAlpha * 0.72); }`,
      transparent: true,
      depthWrite: false,
      polygonOffset: true,        // sits ON the ribbon; without this it z-fights
      polygonOffsetFactor: -2,
      polygonOffsetUnits: -2,
    }));
    this.skidMesh.frustumCulled = false;
    this.skidMesh.userData.noMerge = true;
    this.group.add(this.skidMesh);
  }

  /** Wipe every mark and particle (dismount / new session). */
  reset(): void {
    for (const p of this.smoke) p.life = 0;
    for (const p of this.sparks) p.life = 0;
    this.skidAge.fill(-1);
    this.lastSkid = null;
    const a = this.skidMesh.geometry.getAttribute("aAlpha") as THREE.BufferAttribute;
    (a.array as Float32Array).fill(0);
    a.needsUpdate = true;
  }

  update(dt: number, st: KartFxState | null): void {
    if (st) this.emit(dt, st);
    this.age(dt);
    this.flush();
  }

  private emit(dt: number, st: KartFxState): void {
    const fx = Math.sin(st.yaw), fz = Math.cos(st.yaw);   // forward
    // Side vector, LEFT of travel — matches the track's (sx,sz) convention and
    // therefore railSide's sign. Used symmetrically for the two wheels, so the
    // handedness only actually matters for the spark side.
    const rx = Math.cos(st.yaw), rz = -Math.sin(st.yaw);
    // Rear axle, half a unit back and a wheel's width either side.
    const bx = st.x - fx * 0.5, bz = st.z - fz * 0.5;
    const slip = Math.min(1, st.latSlip / 7);
    // A wheel offset laterally on a banked corner is higher or lower than the
    // kart's centre by off*sin(bank). Without this the outside wheel's marks
    // bury themselves under the ribbon on every banked corner.
    const sb = Math.sin(st.bank);
    const WHEEL = 0.42;

    // ── Smoke: only once the tyres are genuinely lit up ──
    if (slip > 0.22) {
      const rate = (st.drifting ? 46 : 20) * slip;
      let n = rate * dt;
      // Fractional rate — carry the remainder as probability so low rates still
      // emit rather than rounding to zero every frame.
      let count = Math.floor(n);
      if (Math.random() < n - count) count++;
      n = count;
      for (let i = 0; i < n; i++) {
        const side = Math.random() < 0.5 ? -1 : 1;
        const p = this.smoke[this.smokeIdx = (this.smokeIdx + 1) % SMOKE_MAX];
        p.x = bx + rx * side * WHEEL + (Math.random() - 0.5) * 0.2;
        p.y = st.y + 0.12 + side * WHEEL * sb;
        p.z = bz + rz * side * WHEEL + (Math.random() - 0.5) * 0.2;
        // Kicked backwards off the tyre, then it drifts up and spreads.
        p.vx = -fx * (1.4 + 2.2 * st.speedFrac) + (Math.random() - 0.5) * 1.1;
        p.vy = 0.5 + Math.random() * 0.7;
        p.vz = -fz * (1.4 + 2.2 * st.speedFrac) + (Math.random() - 0.5) * 1.1;
        p.max = p.life = 0.7 + Math.random() * 0.6;
        p.size = 0.5 + Math.random() * 0.4;
      }
    }

    // ── Skid marks: a quad per wheel per step while sliding ──
    if (slip > 0.18 && st.speedFrac > 0.08) {
      const lx = bx + rx * -WHEEL, lz = bz + rz * -WHEEL;
      const rrx = bx + rx * WHEEL, rrz = bz + rz * WHEEL;
      if (this.lastSkid) {
        // 0.155 clears the ribbon top (which sits 0.14 above the kart's y),
        // then each wheel tracks the banked surface at its own offset.
        const yL = st.y + 0.155 - WHEEL * sb;
        const yR = st.y + 0.155 + WHEEL * sb;
        this.pushSkid(this.lastSkid.lx, this.lastSkid.lz, lx, lz, yL, rx, rz);
        this.pushSkid(this.lastSkid.rx, this.lastSkid.rz, rrx, rrz, yR, rx, rz);
      }
      this.lastSkid = { lx, lz, rx: rrx, rz: rrz };
    } else {
      this.lastSkid = null; // break the trail so it doesn't join across a gap
    }

    // ── Sparks: rail contact ──
    if (st.railHit && st.speedFrac > 0.12) {
      const side = st.railSide || 1;
      const cx = st.x + rx * side * 0.62, cz = st.z + rz * side * 0.62;
      const n = 2 + Math.floor(Math.random() * 3);
      for (let i = 0; i < n; i++) {
        const p = this.sparks[this.sparkIdx = (this.sparkIdx + 1) % SPARK_MAX];
        p.x = cx; p.y = st.y + 0.22 + Math.random() * 0.1; p.z = cz;
        // Thrown backwards along the wall and away from it.
        p.vx = -fx * (3 + 5 * st.speedFrac) + rx * side * (1 + Math.random() * 2.5) + (Math.random() - 0.5);
        p.vy = 1.2 + Math.random() * 2.4;
        p.vz = -fz * (3 + 5 * st.speedFrac) + rz * side * (1 + Math.random() * 2.5) + (Math.random() - 0.5);
        p.max = p.life = 0.28 + Math.random() * 0.3;
        p.size = 0.1 + Math.random() * 0.1;
      }
    }
  }

  private pushSkid(ax: number, az: number, bx2: number, bz2: number, y: number, rx: number, rz: number): void {
    const i = this.skidIdx = (this.skidIdx + 1) % SKID_SEGS;
    const w = 0.13;
    const pos = this.skidMesh.geometry.getAttribute("position") as THREE.BufferAttribute;
    const arr = pos.array as Float32Array;
    const b = i * 12;
    arr[b + 0] = ax - rx * w; arr[b + 1] = y; arr[b + 2] = az - rz * w;
    arr[b + 3] = ax + rx * w; arr[b + 4] = y; arr[b + 5] = az + rz * w;
    arr[b + 6] = bx2 - rx * w; arr[b + 7] = y; arr[b + 8] = bz2 - rz * w;
    arr[b + 9] = bx2 + rx * w; arr[b + 10] = y; arr[b + 11] = bz2 + rz * w;
    pos.needsUpdate = true;
    this.skidAge[i] = 0;
  }

  private age(dt: number): void {
    for (const p of this.smoke) {
      if (p.life <= 0) continue;
      p.life -= dt;
      p.x += p.vx * dt; p.y += p.vy * dt; p.z += p.vz * dt;
      p.vx *= 1 - 2.2 * dt; p.vz *= 1 - 2.2 * dt; // air drag; smoke stalls fast
      p.vy += 0.35 * dt;                          // and then rises
    }
    for (const p of this.sparks) {
      if (p.life <= 0) continue;
      p.life -= dt;
      p.x += p.vx * dt; p.y += p.vy * dt; p.z += p.vz * dt;
      p.vy -= 14 * dt; // heavy gravity — sparks arc and die
    }
    const SKID_LIFE = 14;
    const alpha = this.skidMesh.geometry.getAttribute("aAlpha") as THREE.BufferAttribute;
    const aArr = alpha.array as Float32Array;
    let dirty = false;
    for (let i = 0; i < SKID_SEGS; i++) {
      if (this.skidAge[i] < 0) continue;
      this.skidAge[i] += dt;
      const a = this.skidAge[i] >= SKID_LIFE ? 0 : 1 - this.skidAge[i] / SKID_LIFE;
      if (a <= 0) this.skidAge[i] = -1;
      const b = i * 4;
      aArr[b] = aArr[b + 1] = aArr[b + 2] = aArr[b + 3] = a;
      dirty = true;
    }
    if (dirty) alpha.needsUpdate = true;
  }

  private flush(): void {
    const write = (pts: THREE.Points, src: Particle[], grow: number) => {
      const pos = pts.geometry.getAttribute("position") as THREE.BufferAttribute;
      const al = pts.geometry.getAttribute("aAlpha") as THREE.BufferAttribute;
      const sz = pts.geometry.getAttribute("aSize") as THREE.BufferAttribute;
      const pa = pos.array as Float32Array, aa = al.array as Float32Array, sa = sz.array as Float32Array;
      for (let i = 0; i < src.length; i++) {
        const p = src[i];
        const t = p.life > 0 ? p.life / p.max : 0;
        pa[i * 3] = p.x; pa[i * 3 + 1] = p.y; pa[i * 3 + 2] = p.z;
        aa[i] = t <= 0 ? 0 : Math.min(1, t * 1.6) * 0.5;   // fade in fast, out slow
        sa[i] = p.size * (1 + grow * (1 - t));              // smoke swells as it dies
      }
      pos.needsUpdate = true; al.needsUpdate = true; sz.needsUpdate = true;
    };
    write(this.smokePts, this.smoke, 1.8);
    write(this.sparkPts, this.sparks, 0);
  }

  dispose(): void {
    for (const o of [this.smokePts, this.sparkPts, this.skidMesh]) {
      o.geometry.dispose();
      (o.material as THREE.Material).dispose();
    }
    this.tex.dispose();
  }
}
