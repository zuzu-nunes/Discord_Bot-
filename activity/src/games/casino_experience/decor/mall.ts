// Anime-mode boulevard: the road becomes a pedestrian mall with a stream.
//
// This is the ONE place anime mode re-LAYOUTS the world instead of re-skinning
// it (see the note in CLAUDE.md). Everywhere else the rule holds — same
// colliders, same stations, same walkable shape in both styles — because a
// multiplayer world where two players disagree about what is solid is a bug.
// Here the divergence is the point and was asked for explicitly: with the cars
// gone there is no reason for a six-lane road, and a car-free boulevard that
// still has lane markings, signal heads and NO PARKING signs reads as a street
// someone forgot to finish rather than as a place to walk.
//
// What that costs, written down so it isn't rediscovered:
//   * Colliders differ between styles. The signal poles and sign posts are gone
//     in anime, and the stream's trees and lanterns are new. Collision is
//     resolved per client, so a vegas player and an anime player disagree about
//     a handful of poles. Nothing desyncs — positions are broadcast, not
//     collisions — but a remote player can appear to stand inside a lantern.
//   * The stream is WALKABLE. No colliders on the water, the bed, the bank kerbs
//     or the bridge decks: it's an ankle-deep rill you wade, the kerbs are the
//     same 0.2-ish lip the road kerbs already were, and a fenced-off channel
//     down the middle of a mall would cut the boulevard in half.
//   * Server-side sidewalk roamers walk this space on routes authored for the
//     road. Their `wait` nodes were dropped (cogs/activity_api.py) so they no
//     longer pause at kerbs for a signal that isn't there.

import * as THREE from "three";
import { STONE_TILE, stoneMaterial, surfacePlane } from "../animeInteriors";
import { markShared } from "../sharedResources";
import { handAuthored } from "../worldStyle";
import { GRANITE, TIMBER, makeSakuraTree, makeStoneLantern } from "./anime";
import { AddCollider } from "./types";

/** The stream runs along the boulevard's old centreline. Keep these in step with
 *  ROAD_Z / RX / RLEN in buildStreet — they describe the same piece of ground. */
export const STREAM_Z = -78;
export const STREAM_HALF = 1.9;
/** Where the mall crosses the water. The first three are the old crosswalk
 *  lines (x = ±11) and the cross-street mouth (x = 0), so the routes people and
 *  roamers already walk still land on a bridge; the rest set the rhythm. */
export const BRIDGE_XS = [-96, -62, -30, -11, 0, 11, 34, 66, 100] as const;
const BRIDGE_HALF = 2.0;      // half the deck's span along x
const MOUTH_HALF = 9;         // the cross-street bridge is as wide as the street

// ── Materials ───────────────────────────────────────────────────────────────
// All hand-authored: these are anime-only, so applyAnimeGrade must leave them
// alone or it pushes every desaturated one toward pink (see worldStyle.ts).

/** Wet stream bed — dark, and NOT the mall paving, so the channel reads as a
 *  recess even though every surface here is really a stacked plane. */
export const STREAM_BED = new THREE.MeshStandardMaterial({ color: 0x2b3038, roughness: 0.55, metalness: 0.05, envMapIntensity: 0.4 });
/** Shallow moving water. Translucent enough that the bed and the stones in it
 *  show through — opaque water at ankle depth reads as a blue path. */
export const STREAM_WATER = new THREE.MeshStandardMaterial({
  color: 0x86c6e8, roughness: 0.06, metalness: 0.0,
  transparent: true, opacity: 0.42,
  emissive: 0x1d3c52, emissiveIntensity: 0.35, envMapIntensity: 1.0,
  side: THREE.DoubleSide,
});
/** Bank kerb + bridge deck + stepping stones — one material so the whole
 *  waterway collapses into a single merged draw. */
export const STREAM_STONE = new THREE.MeshStandardMaterial({ color: 0x767268, roughness: 0.82, metalness: 0.0 });
markShared(STREAM_BED, STREAM_WATER, STREAM_STONE);
handAuthored(STREAM_BED, STREAM_WATER, STREAM_STONE);

/** Is `x` inside a bridge deck (so the bank kerb must break for it)? */
export function onBridge(x: number): boolean {
  return BRIDGE_XS.some((bx) => Math.abs(x - bx) < (bx === 0 ? MOUTH_HALF : BRIDGE_HALF) + 0.35);
}

/** Subtract the bridge decks from a full-length span, leaving the runs of bank
 *  kerb between them. Returned as [start, end] pairs in x. */
export function bankRuns(x0: number, x1: number): [number, number][] {
  const cuts = BRIDGE_XS
    .map((bx) => [bx - ((bx === 0 ? MOUTH_HALF : BRIDGE_HALF) + 0.35), bx + ((bx === 0 ? MOUTH_HALF : BRIDGE_HALF) + 0.35)] as [number, number])
    .sort((a, b) => a[0] - b[0]);
  const runs: [number, number][] = [];
  let at = x0;
  for (const [c0, c1] of cuts) {
    if (c1 <= at || c0 >= x1) continue;
    if (c0 > at) runs.push([at, c0]);
    at = Math.max(at, c1);
  }
  if (at < x1) runs.push([at, x1]);
  return runs;
}

/** A flat timber causeway over the rill, with stone abutments and rails.
 *
 *  FLAT, not arched, and deliberately so: nothing here has a collider, so an
 *  arch would be a hump players walk straight through. A causeway at deck height
 *  reads as a bridge from every angle and is honest about being walked over.
 *
 *  RAIL ORIENTATION — the thing that was wrong first time round. The stream runs
 *  along x, so you cross it walking in z. The rails therefore run along Z and
 *  stand at x = ±halfW, flanking the walker over the water. Putting them on the
 *  z-ends (the deck's long edges) fenced off the two ENTRANCES and left both
 *  sides over the water open — a barrier across the way in and no barrier where
 *  you could fall. Rails belong on the drop, not on the doorway. */
function makeBridge(x: number, halfW: number): THREE.Group {
  const b = new THREE.Group();
  const span = STREAM_HALF * 2 + 2.2;   // z extent — bank to bank, plus a landing

  // Deck boards, laid ACROSS the direction of travel the way real deck boards
  // are, so the bridge has a grain instead of being one grey plate.
  const n = Math.max(4, Math.round(span / 0.5));
  const pitch = span / n;
  for (let i = 0; i < n; i++) {
    const pz = STREAM_Z - span / 2 + (i + 0.5) * pitch;
    const plank = new THREE.Mesh(new THREE.BoxGeometry(halfW * 2, 0.14, pitch * 0.86), TIMBER);
    plank.position.set(x, 0.11, pz); plank.receiveShadow = true; b.add(plank);
  }
  // Stone abutments where the deck meets each bank — without them the boards
  // float over the kerb line with a visible gap under the end one.
  for (const s of [-1, 1] as const) {
    const ab = new THREE.Mesh(new THREE.BoxGeometry(halfW * 2 + 0.5, 0.2, 0.6), STREAM_STONE);
    ab.position.set(x, 0.1, STREAM_Z + s * (span / 2 + 0.2)); b.add(ab);
  }
  // Rails: along z, at both x edges, over the water.
  for (const s of [-1, 1] as const) {
    const railX = x + s * (halfW - 0.14);
    const rail = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.1, span), TIMBER);
    rail.position.set(railX, 0.92, STREAM_Z); b.add(rail);
    const posts = Math.max(3, Math.round(span / 1.3));
    for (let i = 0; i <= posts; i++) {
      const pz = STREAM_Z - span / 2 + (i / posts) * span;
      const post = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.82, 0.12), TIMBER);
      post.position.set(railX, 0.59, pz); b.add(post);
      const knob = new THREE.Mesh(new THREE.SphereGeometry(0.09, 8, 6), TIMBER);
      knob.position.set(railX, 1.0, pz); b.add(knob);
    }
  }
  return b;
}

/** The stream, its banks, its bridges and the planting along it.
 *
 *  `x0`/`x1` are the boulevard's ends — the same span the asphalt used to cover,
 *  so the water runs the full length of the mall and off into the distance
 *  rather than starting and stopping inside the playable area. */
export function buildStream(g: THREE.Group, addCollider: AddCollider, x0: number, x1: number): void {
  const len = x1 - x0, cx = (x0 + x1) / 2;

  // Bed, then water above it. The bed clears the mall paving (y=0.03) by 2 cm,
  // not by the 4 mm it first had: the channel is 340 units long and viewed at
  // grazing angles down its whole length, which is the worst case for depth
  // precision — at 4 mm the bed and the paving fought all the way to the
  // horizon. Same reason the water sits a clear 4 cm over the bed.
  const bed = new THREE.Mesh(new THREE.PlaneGeometry(len, STREAM_HALF * 2 + 0.5), STREAM_BED);
  bed.rotation.x = -Math.PI / 2; bed.position.set(cx, 0.05, STREAM_Z); bed.receiveShadow = true; g.add(bed);
  const water = new THREE.Mesh(new THREE.PlaneGeometry(len, STREAM_HALF * 2), STREAM_WATER);
  water.rotation.x = -Math.PI / 2; water.position.set(cx, 0.09, STREAM_Z); g.add(water);

  // Bank kerbs, broken wherever a bridge lands.
  for (const [a, b] of bankRuns(x0, x1)) {
    for (const s of [-1, 1] as const) {
      const k = new THREE.Mesh(new THREE.BoxGeometry(b - a, 0.2, 0.36), STREAM_STONE);
      k.position.set((a + b) / 2, 0.1, STREAM_Z + s * (STREAM_HALF + 0.18)); g.add(k);
    }
  }

  for (const bx of BRIDGE_XS) g.add(makeBridge(bx, bx === 0 ? MOUTH_HALF : BRIDGE_HALF));

  // Stepping stones in the water between bridges, and boulders on the bank —
  // the thing that stops a straight channel reading as a canal. Deterministic
  // placement (no Math.random) so the stones merge byte-for-byte across reloads.
  for (let i = 0; i < 46; i++) {
    const sx = x0 + 6 + ((i * 137) % (len - 12));
    if (onBridge(sx)) continue;
    const wobble = Math.sin(i * 12.9898) * STREAM_HALF * 0.55;
    const st = new THREE.Mesh(new THREE.CylinderGeometry(0.42, 0.5, 0.14, 7), STREAM_STONE);
    st.position.set(sx, 0.09, STREAM_Z + wobble);
    st.rotation.y = i * 0.7; st.scale.set(1, 1, 0.8 + (i % 3) * 0.14); g.add(st);
  }
  for (let i = 0; i < 30; i++) {
    const sx = x0 + 11 + ((i * 211) % (len - 20));
    if (onBridge(sx)) continue;
    const side = i % 2 === 0 ? -1 : 1;
    const r = 0.35 + (i % 4) * 0.12;
    const rock = new THREE.Mesh(new THREE.DodecahedronGeometry(r, 0), GRANITE);
    rock.position.set(sx, r * 0.45, STREAM_Z + side * (STREAM_HALF + 0.75));
    rock.rotation.set(i * 0.4, i * 0.9, i * 0.2); g.add(rock);
  }

  // Cherries along both banks, staggered, plus stone lanterns between them.
  // These DO get colliders — a tree you can walk through is worse than a
  // collider that only exists in one style (see the module header).
  let n = 0;
  for (let sx = x0 + 14; sx <= x1 - 14; sx += 11) {
    if (onBridge(sx)) { n++; continue; }
    const side = n % 2 === 0 ? -1 : 1;
    const bz = STREAM_Z + side * (STREAM_HALF + 1.9);
    g.add(makeSakuraTree(sx, bz, n * 5 + 2));
    addCollider(sx - 0.42, sx + 0.42, bz - 0.42, bz + 0.42);
    // A lantern on the opposite bank, half a step along, so the two banks
    // alternate tree / light instead of mirroring each other.
    const lx = sx + 5.5, lz = STREAM_Z - side * (STREAM_HALF + 1.5);
    if (lx < x1 - 14 && !onBridge(lx)) {
      g.add(makeStoneLantern(lx, lz, 1.0));
      addCollider(lx - 0.4, lx + 0.4, lz - 0.4, lz + 0.4);
    }
    n++;
  }
}

/** Repave the road and both sidewalks as one continuous stone plaza.
 *
 *  Laid as ONE surface rather than road-plus-two-pavements: the whole point is
 *  that the kerb line stops meaning anything, and three slabs with three edges
 *  would keep drawing the old street back in. */
export function buildMallPaving(g: THREE.Group, x0: number, x1: number, z0: number, z1: number): void {
  const p = surfacePlane(x1 - x0, z1 - z0, STONE_TILE, stoneMaterial());
  p.position.set((x0 + x1) / 2, 0.03, (z0 + z1) / 2);
  g.add(p);
}
