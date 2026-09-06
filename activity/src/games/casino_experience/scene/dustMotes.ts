// Airborne dust: a single additive Points cloud that drifts around the player.
//
// OFF BY DEFAULT. First time this ran in front of anyone the verdict was "white
// dots floating around the screen almost like slow falling snow" — which is a
// fair description of what the settings below actually produce. Additive points
// on a dark interior read as particles, not as air. Making it convincing needs
// them far smaller and dimmer than this, dense enough to suggest a medium rather
// than countable specks, and probably confined to the light pools instead of
// filling a box around the camera. Left in, off, as a starting point for that
// rather than deleted.
//
// One draw call, no per-frame buffer uploads, no lights, no shadow interaction —
// and it does more for "this is a dim room with light hanging in it" than any
// amount of extra geometry. Dark interiors read as flat because nothing occupies
// the space BETWEEN surfaces; motes give the volume something to catch light on,
// which is the look the fixtures were already reaching for.
//
// The cloud is centred on the player rather than fixed to the world. A
// world-fixed field would need either an enormous point count or shader-side
// wrapping to avoid the player walking out of it; centring means a small count
// always lands where it's visible. The cost is that motes travel with you, which
// is only detectable if you fix on one while sprinting — mitigated by keeping
// them dim, small, and slowly rotating so there's no rigid parallax lock.

import * as THREE from "three";

/** Soft round falloff, so each mote is a fuzzy speck rather than a hard square. */
function moteTexture(): THREE.CanvasTexture {
  const s = 32;
  const c = document.createElement("canvas");
  c.width = c.height = s;
  const g = c.getContext("2d")!;
  const grad = g.createRadialGradient(s / 2, s / 2, 0, s / 2, s / 2, s / 2);
  grad.addColorStop(0, "rgba(255,255,255,1)");
  grad.addColorStop(0.4, "rgba(255,255,255,0.35)");
  grad.addColorStop(1, "rgba(255,255,255,0)");
  g.fillStyle = grad;
  g.fillRect(0, 0, s, s);
  return new THREE.CanvasTexture(c);
}

export interface DustMotes {
  points: THREE.Points;
  /** Re-centre on the player and advance the drift. Call once per frame. */
  step(dt: number, x: number, y: number, z: number): void;
  setEnabled(on: boolean): void;
}

/** `half` = half-extent of the cube the motes occupy, in world units. */
export function makeDustMotes(count = 900, half = 14): DustMotes {
  const pos = new Float32Array(count * 3);
  for (let i = 0; i < count; i++) {
    pos[i * 3] = (Math.random() * 2 - 1) * half;
    // Biased toward eye level and above: dust reads best backlit against the
    // upper air, and motes down at ankle height just clutter the floor.
    pos[i * 3 + 1] = Math.random() * half * 0.9 + 0.4;
    pos[i * 3 + 2] = (Math.random() * 2 - 1) * half;
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  // The cloud moves with the player every frame, so a fitted bounding sphere
  // would be wrong the moment it does. Make it big enough to never frustum-cull
  // the whole cloud out from under itself.
  geo.boundingSphere = new THREE.Sphere(new THREE.Vector3(), half * 2);

  const mat = new THREE.PointsMaterial({
    map: moteTexture(),
    size: 0.045,
    sizeAttenuation: true,
    transparent: true,
    opacity: 0.5,
    depthWrite: false,       // never occlude anything — this is atmosphere
    blending: THREE.AdditiveBlending,
    fog: true,               // far motes fade into the fog instead of hanging in it
    color: 0xffe9c8,         // warm, to sit with the interior fixtures
  });

  const points = new THREE.Points(geo, mat);
  points.frustumCulled = false; // it's always around the camera by construction
  points.renderOrder = 2;       // draw after opaque geometry
  points.matrixAutoUpdate = true;

  let t = 0;
  return {
    points,
    step(dt, x, y, z) {
      if (!points.visible) return;
      t += dt;
      // Follow the player, sunk slightly so the cloud straddles eye level.
      points.position.set(x, y - 1.0, z);
      // Slow collective rotation + bob. Animating the whole object instead of
      // the individual points keeps this at one matrix update per frame — no
      // 900-element buffer re-upload — and for dust the difference is invisible.
      points.rotation.y = t * 0.02;
      points.position.y += Math.sin(t * 0.25) * 0.15;
    },
    setEnabled(on) { points.visible = on; },
  };
}
