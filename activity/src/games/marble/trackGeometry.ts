import * as THREE from "three";

const UP = new THREE.Vector3(0, 1, 0);

/** Just enough of a piece to walk the course graph. */
export type SpinePiece =
  | { kind: "tube"; path: number[][]; next?: number[] }
  | { kind: "funnel"; cx: number; cz: number; y_top: number; y_hole: number; next?: number[] }
  | { kind: "pool"; cx: number; cz: number; y_water: number; next?: number[] };

/**
 * The camera's reference line down the course: follow only the PRIMARY route
 * (`next[0]`) at each fork. Walking every piece instead would zig-zag the spine
 * back and forth between the two branches of a split.
 *
 * A server on an older build sends pieces with no `next` links at all — the
 * course used to be a flat chain. Fall through to the following index there
 * instead of throwing; an old server mid-deploy must not take the race screen
 * down. `seen` also stops a malformed graph from looping forever.
 */
export function buildSpine(pieces: SpinePiece[]): THREE.Vector3[] {
  const spine: THREE.Vector3[] = [];
  const seen = new Set<number>();
  let i: number | undefined = 0;
  while (i != null && i >= 0 && i < pieces.length && !seen.has(i)) {
    seen.add(i);
    const p: SpinePiece = pieces[i];
    if (p.kind === "tube") for (const pt of p.path) spine.push(new THREE.Vector3(pt[0], pt[1], pt[2]));
    else if (p.kind === "funnel") {
      spine.push(new THREE.Vector3(p.cx, p.y_top, p.cz));
      spine.push(new THREE.Vector3(p.cx, p.y_hole, p.cz));
    } else spine.push(new THREE.Vector3(p.cx, p.y_water, p.cz));
    i = p.next ? p.next[0] : i + 1;
  }
  return spine;
}

export interface ChannelResult {
  geo: THREE.BufferGeometry;
  edgeA: THREE.Vector3[];   // left open edge, for the rail
  edgeB: THREE.Vector3[];   // right open edge
}

/**
 * Sweep an open half-pipe channel along `pts` — the marbles ride visibly inside
 * it, the way a real marble run reads, instead of being hidden in a closed pipe.
 *
 * `gapDeg` is how much of the top is cut away (0 = a fully enclosed tube, which
 * is what the near-vertical drop shafts use). The radius lerps from `r0` to `r1`
 * so a wide landing trough can neck down into a normal chute.
 *
 * The ring frame is built from world up projected perpendicular to the tangent,
 * so the opening always faces upward. On a vertical section that projection
 * collapses — there the previous frame is carried forward rather than emitting
 * NaNs, which would silently delete the piece.
 */
export function channelGeometry(
  pts: THREE.Vector3[], r0: number, r1: number, gapDeg: number,
): ChannelResult {
  const N = pts.length;
  const RS = gapDeg > 0 ? 16 : 20;
  const half = THREE.MathUtils.degToRad(gapDeg) / 2;
  const a0 = -Math.PI + half, a1 = Math.PI - half;
  const pos = new Float32Array(N * (RS + 1) * 3);
  const idx: number[] = [];
  const up = new THREE.Vector3(), right = new THREE.Vector3(), tan = new THREE.Vector3();
  const prevUp = new THREE.Vector3(0, 1, 0);
  const edgeA: THREE.Vector3[] = [], edgeB: THREE.Vector3[] = [];

  for (let i = 0; i < N; i++) {
    const a = pts[Math.max(0, i - 1)], b = pts[Math.min(N - 1, i + 1)];
    tan.copy(b).sub(a);
    if (tan.lengthSq() < 1e-9) tan.set(0, -1, 0);
    tan.normalize();
    up.copy(UP).addScaledVector(tan, -UP.dot(tan));
    if (up.lengthSq() < 1e-4) up.copy(prevUp); else up.normalize();
    prevUp.copy(up);
    right.crossVectors(tan, up).normalize();
    if (!isFinite(right.x)) right.set(1, 0, 0);
    const r = r0 + (r1 - r0) * (N > 1 ? i / (N - 1) : 0);
    for (let j = 0; j <= RS; j++) {
      const th = a0 + (a1 - a0) * (j / RS);
      const c = Math.cos(th), s = Math.sin(th);
      const o = (i * (RS + 1) + j) * 3;
      pos[o] = pts[i].x + (-up.x * c + right.x * s) * r;
      pos[o + 1] = pts[i].y + (-up.y * c + right.y * s) * r;
      pos[o + 2] = pts[i].z + (-up.z * c + right.z * s) * r;
      if (j === 0) edgeA.push(new THREE.Vector3(pos[o], pos[o + 1], pos[o + 2]));
      if (j === RS) edgeB.push(new THREE.Vector3(pos[o], pos[o + 1], pos[o + 2]));
    }
    if (i > 0) {
      for (let j = 0; j < RS; j++) {
        const c = i * (RS + 1) + j, p = (i - 1) * (RS + 1) + j;
        idx.push(p, c, p + 1, p + 1, c, c + 1);
      }
    }
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  geo.setIndex(idx);
  geo.computeVertexNormals();
  return { geo, edgeA, edgeB };
}
