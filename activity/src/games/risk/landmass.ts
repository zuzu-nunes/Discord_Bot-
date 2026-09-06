// Organic landmass-blob generation for continents.
//
// For each continent we take its member territory centroids (in SVG space),
// scatter a ring of padding points around every centroid so even 2-member
// continents form a chunky shape, take the convex hull of that cloud, then
// render it as a smooth closed Catmull-Rom curve. The result reads like a
// stylized coastline rather than a polygon.

import { TERRITORIES, CONTINENTS } from "./riskmap";

export interface Pt {
  x: number;
  y: number;
}

export const VIEW_W = 1000;
export const VIEW_H = 600;

/** Normalized (0..1) centroid -> SVG coords. */
export function toSvg(x: number, y: number): Pt {
  return { x: x * VIEW_W, y: y * VIEW_H };
}

// Andrew's monotone chain convex hull.
function convexHull(points: Pt[]): Pt[] {
  const pts = points.slice().sort((a, b) => (a.x === b.x ? a.y - b.y : a.x - b.x));
  if (pts.length <= 2) return pts;
  const cross = (o: Pt, a: Pt, b: Pt) =>
    (a.x - o.x) * (b.y - o.y) - (a.y - o.y) * (b.x - o.x);
  const lower: Pt[] = [];
  for (const p of pts) {
    while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], p) <= 0)
      lower.pop();
    lower.push(p);
  }
  const upper: Pt[] = [];
  for (let i = pts.length - 1; i >= 0; i--) {
    const p = pts[i];
    while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], p) <= 0)
      upper.pop();
    upper.push(p);
  }
  lower.pop();
  upper.pop();
  return lower.concat(upper);
}

/** Closed smooth path through points using Catmull-Rom -> cubic Beziers. */
function smoothClosedPath(pts: Pt[], tension = 0.5): string {
  const n = pts.length;
  if (n === 0) return "";
  if (n === 1) {
    const { x, y } = pts[0];
    return `M ${x} ${y}`;
  }
  const k = (1 - tension) / 6;
  let d = `M ${pts[0].x.toFixed(1)} ${pts[0].y.toFixed(1)} `;
  for (let i = 0; i < n; i++) {
    const p0 = pts[(i - 1 + n) % n];
    const p1 = pts[i];
    const p2 = pts[(i + 1) % n];
    const p3 = pts[(i + 2) % n];
    const c1x = p1.x + (p2.x - p0.x) * k * 6 * 0.5;
    const c1y = p1.y + (p2.y - p0.y) * k * 6 * 0.5;
    const c2x = p2.x - (p3.x - p1.x) * k * 6 * 0.5;
    const c2y = p2.y - (p3.y - p1.y) * k * 6 * 0.5;
    d += `C ${c1x.toFixed(1)} ${c1y.toFixed(1)} ${c2x.toFixed(1)} ${c2y.toFixed(1)} ${p2.x.toFixed(1)} ${p2.y.toFixed(1)} `;
  }
  return d + "Z";
}

/** Scatter a ring of points around a centroid for padding/chunkiness. */
function scatter(c: Pt, radius: number, n: number, seed: number): Pt[] {
  const out: Pt[] = [];
  for (let i = 0; i < n; i++) {
    const a = (i / n) * Math.PI * 2 + seed * 0.7;
    // Pseudo-random radius wobble for organic edges (deterministic).
    const wob = 0.78 + 0.32 * Math.abs(Math.sin(seed * 12.9898 + i * 4.233));
    out.push({ x: c.x + Math.cos(a) * radius * wob, y: c.y + Math.sin(a) * radius * wob });
  }
  return out;
}

export interface ContinentBlob {
  slug: string;
  name: string;
  bonus: number;
  path: string;
  /** Label anchor = centroid of member nodes. */
  label: Pt;
}

/**
 * Build one smooth blob per continent. `pad` controls coastline generosity
 * (SVG units of breathing room around the outermost nodes).
 */
export function buildContinentBlobs(pad = 58): ContinentBlob[] {
  const blobs: ContinentBlob[] = [];
  let seed = 1;
  for (const [slug, cont] of Object.entries(CONTINENTS)) {
    const centroids = cont.members
      .map((m) => TERRITORIES[m])
      .filter(Boolean)
      .map((t) => toSvg(t.x, t.y));
    if (!centroids.length) continue;

    // Cloud = each centroid plus a scatter ring around it.
    const cloud: Pt[] = [];
    centroids.forEach((c, i) => {
      cloud.push(c);
      cloud.push(...scatter(c, pad, 8, seed + i));
    });
    seed += centroids.length + 1;

    const hull = convexHull(cloud);
    const path = smoothClosedPath(hull, 0.55);

    const label: Pt = {
      x: centroids.reduce((s, p) => s + p.x, 0) / centroids.length,
      y: centroids.reduce((s, p) => s + p.y, 0) / centroids.length,
    };
    blobs.push({ slug, name: cont.name, bonus: cont.bonus, path, label });
  }
  return blobs;
}
