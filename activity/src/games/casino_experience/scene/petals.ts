// Anime mode's falling cherry blossom — a single Points cloud of petals that
// drifts down around the player whenever they're under the open sky.
//
// Built on the same principle as dustMotes: ONE draw call, one object matrix
// updated per frame, no per-particle buffer traffic on the CPU→GPU path. The
// difference is that petals have to actually FALL, and a rigid-body cloud that
// only rotates would read as a swarm rather than as blossom coming down. So the
// position buffer IS updated here — but it's ~450 petals × 3 floats, which is a
// 5 KB upload per frame, an order of magnitude cheaper than the geometry it
// drifts past, and it buys the one motion the whole style depends on.
//
// The field is centred on the player and WRAPS: a petal that falls out of the
// bottom of the box reappears at the top with a fresh x/z, so a small count
// always lands where it can be seen without the player ever outrunning it.
//
// Visible only outdoors — the scene toggles it as the player crosses the
// threshold, since indoor petals would be nonsense and cost frames for it.

import * as THREE from "three";

/** Soft five-lobed petal sprite. Drawn once into a small canvas and reused by
 *  every particle — Points can only take one texture, so the variation has to
 *  come from colour and motion instead of shape. */
function petalTexture(): THREE.CanvasTexture {
  const s = 64;
  const c = document.createElement("canvas");
  c.width = c.height = s;
  const g = c.getContext("2d")!;
  const r = s * 0.42;
  g.translate(s / 2, s / 2);
  // Teardrop with the notched tip, matching the 2D theme backdrop's petal so the
  // menu and the world agree on what a petal looks like.
  g.beginPath();
  g.moveTo(0, -r * 0.9);
  g.bezierCurveTo(r * 0.85, -r * 0.5, r * 0.7, r * 0.6, r * 0.22, r);
  g.quadraticCurveTo(0, r * 0.72, -r * 0.22, r);
  g.bezierCurveTo(-r * 0.7, r * 0.6, -r * 0.85, -r * 0.5, 0, -r * 0.9);
  g.closePath();
  const grad = g.createLinearGradient(0, -r, 0, r);
  grad.addColorStop(0, "rgba(255,255,255,0.75)");
  grad.addColorStop(1, "rgba(255,255,255,1)");
  g.fillStyle = grad;
  g.fill();
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

export interface PetalFall {
  points: THREE.Points;
  /** Advance the fall and re-centre on the player. Call once per frame. */
  step(dt: number, x: number, y: number, z: number): void;
  setEnabled(on: boolean): void;
}
// No dispose(): the cloud lives in the scene graph, and CasinoScene.dispose()
// runs disposeGroup() over the whole scene — none of this is tagged shared, so
// the geometry, material and canvas texture are all freed there. Same contract
// as dustMotes.

/** `half` = half-extent of the box the petals occupy around the player. */
export function makePetalFall(count = 320, half = 16): PetalFall {
  const pos = new Float32Array(count * 3);
  const col = new Float32Array(count * 3);
  // Per-petal motion parameters, kept in plain arrays rather than objects: the
  // step loop touches every one of them every frame, and a flat Float32Array is
  // both cache-friendly and free of per-particle allocation.
  const fall = new Float32Array(count);      // m/s downward
  const swayAmp = new Float32Array(count);
  const swayFreq = new Float32Array(count);
  const swayPhase = new Float32Array(count);
  const drift = new Float32Array(count);     // steady crosswind, m/s

  const TOP = half * 1.15;
  const tint = new THREE.Color();
  // The blossom tints, minus the palest. The canopy can carry a near-white pink
  // because it's a big lit mass; a 20cm sprite at that tint is just a white
  // speck, and against a night street it reads as dust or snow rather than as
  // blossom. The saturated end of the same palette is what makes a petal
  // recognisable as a petal at this size.
  const TINTS = [0xffb8d4, 0xff9ec7, 0xe887b0];

  const seed = (i: number) => {
    pos[i * 3] = (Math.random() * 2 - 1) * half;
    pos[i * 3 + 1] = Math.random() * TOP;
    pos[i * 3 + 2] = (Math.random() * 2 - 1) * half;
    fall[i] = 0.55 + Math.random() * 0.85;
    swayAmp[i] = 0.35 + Math.random() * 0.9;
    swayFreq[i] = 0.5 + Math.random() * 1.1;
    swayPhase[i] = Math.random() * Math.PI * 2;
    drift[i] = 0.18 + Math.random() * 0.4;
    tint.setHex(TINTS[(Math.random() * TINTS.length) | 0]);
    col[i * 3] = tint.r; col[i * 3 + 1] = tint.g; col[i * 3 + 2] = tint.b;
  };
  for (let i = 0; i < count; i++) seed(i);

  const geo = new THREE.BufferGeometry();
  const posAttr = new THREE.BufferAttribute(pos, 3);
  posAttr.setUsage(THREE.DynamicDrawUsage);
  geo.setAttribute("position", posAttr);
  geo.setAttribute("color", new THREE.BufferAttribute(col, 3));
  // The cloud is re-centred on the player every frame, so a fitted bounding
  // sphere would be stale the instant it moved. Oversize it and never cull.
  geo.boundingSphere = new THREE.Sphere(new THREE.Vector3(), half * 2.2);

  const tex = petalTexture();
  const mat = new THREE.PointsMaterial({
    map: tex,
    // Big enough to show its shape. A real petal is ~2cm, but a 2cm sprite is
    // sub-pixel at any useful distance — this is sized to be READ, the same
    // trade every falling-leaf effect makes.
    size: 0.32,
    sizeAttenuation: true,
    transparent: true,
    opacity: 0.92,
    vertexColors: true,
    // Petals are OPAQUE objects catching light, not glowing ones — additive
    // blending (which dustMotes uses) would turn them into pink fireflies.
    depthWrite: false,
    fog: true,
  });

  const points = new THREE.Points(geo, mat);
  points.frustumCulled = false;
  points.renderOrder = 2;
  points.matrixAutoUpdate = true;
  points.visible = false;

  let t = 0;
  return {
    points,
    step(dt, x, y, z) {
      if (!points.visible) return;
      t += dt;
      points.position.set(x, y - 1.4, z);
      for (let i = 0; i < count; i++) {
        const iy = i * 3 + 1;
        pos[iy] -= fall[i] * dt;
        if (pos[iy] < -2.5) {
          // Recycle from the top with fresh x/z, so the field never develops
          // visible columns where petals fell from the same spot repeatedly.
          pos[iy] = TOP;
          pos[i * 3] = (Math.random() * 2 - 1) * half;
          pos[i * 3 + 2] = (Math.random() * 2 - 1) * half;
        }
        // Crosswind plus a per-petal sway. Wrapping x keeps the box full while
        // everything in it slides steadily downwind.
        pos[i * 3] += (drift[i] + Math.sin(t * swayFreq[i] + swayPhase[i]) * swayAmp[i]) * dt;
        if (pos[i * 3] > half) pos[i * 3] -= half * 2;
        pos[i * 3 + 2] += Math.cos(t * swayFreq[i] * 0.7 + swayPhase[i]) * swayAmp[i] * 0.5 * dt;
        if (pos[i * 3 + 2] > half) pos[i * 3 + 2] -= half * 2;
        else if (pos[i * 3 + 2] < -half) pos[i * 3 + 2] += half * 2;
      }
      posAttr.needsUpdate = true;
    },
    setEnabled(on) { points.visible = on; },
  };
}
