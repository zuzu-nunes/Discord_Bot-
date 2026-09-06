// In-world gambling-machine choreography: dealing cards to the felt, the
// roulette spin, dice, coin flip, slot reels, plinko drops and the mines board.
//
// Free functions over CasinoScene rather than methods — see the note on the
// class. `sc` is the scene; `s` is avoided because the bodies already use it.




import * as THREE from "three";
import { CasinoScene } from "../CasinoScene";
import { makeNameSprite } from "../../avatars";
import { floorBaseY } from "../../layout";
import { playSoundThrottled } from "../../../../sounds";
import { PLINKO_DY, PLINKO_PITCH, PLINKO_ROWS, PLINKO_TOP, ROUL_ORDER, SLOT_SYMBOLS, coinFaceTexture, dieFaceTexture, makeCard3D, makeRouletteWheel, minesCursorTexture, minesTileTexture, plinkoMultTexture, slotSymbolTexture } from "../gameProps";

/** Lay cards on a table felt for an in-world game (e.g. War). Clears prior cards.
 *  `scale` shrinks a card so wide layouts (Video Poker's 5-card row) fit the felt.
 *  dx/dz are TABLE-LOCAL (dz>0 = the player's side): the whole layout rotates
 *  with the focused table's facing so the row runs along the felt's long axis. */
export function dealCards(sc: CasinoScene, x: number, z: number, floor: number, cards: { card: { rank: string; suit: string } | null; dz: number; dx?: number; label?: string; scale?: number }[]) {
  clearTableCards(sc);
  const group = new THREE.Group();
  group.position.set(x, floorBaseY(floor) + 1.07, z);
  group.rotation.y = sc.tableFocus?.ry ?? 0; // match the table prop's facing
  for (const c of cards) {
    const m = makeCard3D(c.card, c.scale ?? 1);
    m.position.set(c.dx ?? 0, 0, c.dz);
    group.add(m);
    sc.tableCards.push(m);
    if (c.label) {
      const tag = makeNameSprite(c.label);
      tag.scale.multiplyScalar(0.6);
      // Float well above the card so the label doesn't cover it.
      tag.position.set(c.dx ?? 0, 1.25, c.dz);
      group.add(tag);
      sc.tableCards.push(tag);
    }
  }
  sc.scene.add(group);
  // The group carries no GPU resources itself — clearTableCards removes it from
  // the scene and disposes the tracked meshes/sprites individually.
  sc.tableCards.push(group);
}

export function clearTableCards(sc: CasinoScene) {
  for (const m of sc.tableCards) {
    sc.scene.remove(m);
    if (m instanceof THREE.Sprite) {
      // Sprites share a global geometry — only dispose the per-sprite material/texture.
      m.material.map?.dispose();
      m.material.dispose();
    } else if (m instanceof THREE.Mesh) {
      m.geometry.dispose();
      const mat = m.material as THREE.MeshStandardMaterial;
      mat.map?.dispose(); mat.dispose();
    }
  }
  sc.tableCards.length = 0;
}

/** Lay the placed craps bets out on the far half of the felt: one labelled chip
 *  stack per spot, tallest stack = biggest bet, so the layout reads at a glance
 *  before you roll. Kept clear of the near side, which is where the dice land.
 *
 *  Rides `sc.tableCards` (the craps table deals no cards, so the array is free)
 *  purely to reuse its per-object dispose — these build canvas label sprites and
 *  per-stack materials that all have to be freed. */
export function showCrapsBets(
  sc: CasinoScene, x: number, z: number, floor: number,
  bets: { label: string; color: number; amount: number }[],
) {
  clearTableCards(sc);
  if (!bets.length) return;
  const group = new THREE.Group();
  group.position.set(x, floorBaseY(floor) + 1.06, z);
  group.rotation.y = sc.tableFocus?.ry ?? 0;
  const most = Math.max(...bets.map((b) => b.amount));
  const span = Math.min(2.1, bets.length * 0.3);
  bets.forEach((b, i) => {
    const bx = bets.length === 1 ? 0 : -span / 2 + (i / (bets.length - 1)) * span;
    // One geometry + material per STACK, and only the bottom chip is tracked for
    // disposal — clearTableCards frees whatever it's handed, so handing it the
    // same shared resource once per chip would dispose it five times over.
    const geo = new THREE.CylinderGeometry(0.085, 0.085, 0.022, 16);
    const mat = new THREE.MeshStandardMaterial({ color: b.color, roughness: 0.5, metalness: 0.15 });
    // Stack height is RELATIVE to the biggest bet on the table, so the tallest
    // stack is always 5 chips and the rest read as fractions of it.
    const n = Math.max(1, Math.min(5, Math.ceil((b.amount / most) * 5)));
    for (let k = 0; k < n; k++) {
      const chip = new THREE.Mesh(geo, mat);
      chip.position.set(bx, 0.012 + k * 0.023, -0.72);
      group.add(chip);
      if (k === 0) sc.tableCards.push(chip); // the rest ride the group
    }
    // makeNameSprite is single-line, so the spot name is trimmed of its odds
    // (already on the HUD button) to keep the felt label short.
    const tag = makeNameSprite(`${b.label.split(" ·")[0]} ${b.amount.toLocaleString()}`);
    tag.scale.multiplyScalar(0.42);
    tag.position.set(bx, 0.4, -0.72);
    group.add(tag);
    sc.tableCards.push(tag);
  });
  sc.scene.add(group);
  sc.tableCards.push(group);
}

/** Start a roulette spin at a table: build the wheel and animate it so pocket
 *  `num` (and the ball) settle under the +z pointer over ~4s. */
export function spinRoulette(sc: CasinoScene, x: number, z: number, floor: number, num: number) {
  clearRoulette(sc);
  const built = makeRouletteWheel();
  built.group.position.set(x, floorBaseY(floor) + 1.05, z);
  built.group.rotation.y = sc.tableFocus?.ry ?? 0; // pointer toward the seated player
  sc.scene.add(built.group);
  const N = ROUL_ORDER.length;
  const idx = Math.max(0, ROUL_ORDER.indexOf(num));
  const angleIdx = (idx / N) * Math.PI * 2;
  // Pocket i sits at world angle −a_i (clockwise layout); rotating the disc by R
  // moves it to (−a_i + R). Land pocket idx at angle 0 (+z, the pointer) →
  // R = +a_idx (plus whole turns). Ball counter-spins and also ends at +z
  // (multiple of 2π), so it rests over the winning pocket.
  sc.roulette = {
    group: built.group, disc: built.disc, ballPivot: built.ballPivot, dispose: built.dispose,
    t: 0, dur: 4.0, discTo: Math.PI * 2 * 6 + angleIdx, ballTo: -Math.PI * 2 * 4,
  };
}

export function stepRoulette(sc: CasinoScene, dt: number) {
  const r = sc.roulette;
  if (!r) return;
  r.t = Math.min(r.t + dt, r.dur);
  const p = r.t / r.dur;
  const e = 1 - Math.pow(1 - p, 3); // ease-out cubic
  r.disc.rotation.y = r.discTo * e;
  r.ballPivot.rotation.y = r.ballTo * e;
}

export function clearRoulette(sc: CasinoScene) {
  const r = sc.roulette;
  if (!r) return;
  sc.scene.remove(r.group);
  r.dispose();
  sc.roulette = null;
}

// Dice throw constants. Tuned so a roll travels most of the felt and is
// completely still ~0.3s before the result toast lands (see rollCrapsBet).
const DICE_G = 9.5;          // gravity, scene units/s²
const DICE_REST = 0.46;      // coefficient of restitution (bounce height kept)
const DICE_FRICTION = 0.7;   // tangential speed kept per impact
const DICE_SPIN_KEEP = 0.5;  // angular speed kept per impact
const DICE_DUR = 1.4;        // hard stop — everything is at rest by here
const DICE_SETTLE = 0.28;    // final rock-flat onto the rolled face
const DICE_STOP = 0.3;       // impact speed below which it stops bouncing and settles

/** How far a cube's lowest point sits below its centre at orientation `q` — the
 *  box support along −y, `half·(|ex.y| + |ey.y| + |ez.y|)`. That's `half` flat on
 *  a face, `half·√2` balanced on an edge and `half·√3` on a corner.
 *
 *  This is the whole reason a tumbling die stays ON the felt: rest it at a fixed
 *  half-edge and it ploughs through the surface every time it turns. Exported so
 *  the test can pin the three cases. `scratch` is reused — the dice loop calls
 *  this a few hundred times per roll and must not allocate. */
export function cubeDropBelowCentre(q: THREE.Quaternion, half: number, scratch: THREE.Matrix4): number {
  const e = scratch.makeRotationFromQuaternion(q).elements;
  return half * (Math.abs(e[1]) + Math.abs(e[5]) + Math.abs(e[9]));
}

/** Roll two 3D dice onto a craps felt. They are thrown underarm from the
 *  player's edge and fall under gravity, bouncing with a real coefficient of
 *  restitution, so both the arc heights AND the gaps between them shrink the way
 *  a thrown die's do. Each one then rocks flat onto the face the server rolled.
 *
 *  Replaces a canned |cos| arc, which got two things visibly wrong:
 *
 *  - **A tumbling cube's lowest point is not its half-edge below centre.** It is
 *    h·√2 balanced on an edge and h·√3 on a corner, so parking the centre at a
 *    fixed h sank the die through the felt on every tumble. The floor test here
 *    uses the exact box support along −y, h·(|ex.y|+|ey.y|+|ez.y|), which is
 *    right for any orientation and is what makes a die rock on a corner.
 *  - **Spin has to stop when the die does.** Easing the tumble to zero across
 *    the whole animation left the dice turning while they sat on the felt, and
 *    spread the bounces evenly instead of letting them bunch up at the end. */
export function rollDice(sc: CasinoScene, x: number, z: number, floor: number, d1: number, d2: number) {
  clearTableAnims(sc);
  const junk: { dispose: () => void }[] = [];
  const push = <T extends { dispose: () => void }>(o: T): T => { junk.push(o); return o; };
  const group = new THREE.Group();
  group.position.set(x, 0, z);
  group.rotation.y = sc.tableFocus?.ry ?? 0; // dice fly in from the player's side
  const H = 0.13;                            // die half-edge
  const feltY = floorBaseY(floor) + 1.05;    // felt surface (the group sits at y=0)
  // Standard die: opposite faces sum to 7. Box material order is [+x,-x,+y,-y,+z,-z].
  const faceMats = [3, 4, 1, 6, 2, 5].map((v) => push(new THREE.MeshStandardMaterial({ map: push(dieFaceTexture(v)), roughness: 0.45 })));
  const geo = push(new THREE.BoxGeometry(H * 2, H * 2, H * 2));
  // Inner-mesh euler that brings pip face `v` to the top (+y) once the holder is level.
  const TOP: Record<number, [number, number, number]> = {
    1: [0, 0, 0], 2: [-Math.PI / 2, 0, 0], 3: [0, 0, Math.PI / 2],
    4: [0, 0, -Math.PI / 2], 5: [Math.PI / 2, 0, 0], 6: [Math.PI, 0, 0],
  };
  const rnd = (a: number, b: number) => a + Math.random() * (b - a);
  const dice = [d1, d2].map((v, i) => {
    const die = new THREE.Mesh(geo, faceMats);
    die.rotation.set(...TOP[v]);
    const holder = new THREE.Group();
    holder.add(die);
    const side = i === 0 ? -1 : 1;
    // Table-local — the group carries the table position + facing. Released just
    // off the player's (+z) edge, fanned outward so the pair separates on the way
    // down rather than tracking each other across the felt.
    holder.position.set(side * 0.16, feltY + rnd(0.68, 0.82), 1.2 + i * 0.08);
    holder.quaternion.setFromEuler(new THREE.Euler(rnd(0, 6.283), rnd(0, 6.283), rnd(0, 6.283)));
    group.add(holder);
    return {
      holder,
      vel: new THREE.Vector3(side * rnd(0.28, 0.45), rnd(0.4, 0.8), -rnd(1.25, 1.55)),
      spin: new THREE.Vector3(rnd(-18, 18), rnd(-12, 12), rnd(-18, 18)), // rad/s
      restQ: new THREE.Quaternion(), // orientation at the moment it gave up bouncing
      settle: -1,                    // ≥0 once it's rocking flat; -1 while airborne
    };
  });
  sc.scene.add(group);
  // Scratch objects — the substep loop runs ~320×/roll and must not allocate.
  const MAT = new THREE.Matrix4();
  const DQ = new THREE.Quaternion();
  const AX = new THREE.Vector3();
  const FLAT = new THREE.Quaternion(); // identity: holder level, inner face up
  const support = (q: THREE.Quaternion) => cubeDropBelowCentre(q, H, MAT);
  const beginSettle = (d: typeof dice[number]) => {
    d.restQ.copy(d.holder.quaternion);
    d.settle = 0;
  };
  let t = 0;
  sc.tableAnims.push({
    group,
    step: (dt) => {
      if (t >= DICE_DUR) return;
      // Fixed substeps: at these speeds a bounce resolved only on 60 Hz frame
      // boundaries tunnels straight through the felt.
      let left = Math.min(dt, 0.05);
      while (left > 1e-5) {
        const h = Math.min(left, 1 / 240);
        left -= h;
        t += h;
        for (const d of dice) {
          if (d.settle >= 0) {
            // Rock flat onto the rolled face, pivoting on whatever corner or edge
            // it stopped on. The height is DERIVED from the live orientation, not
            // lerped toward the flat rest: slerping out of a corner pose passes
            // through orientations that stand TALLER than either end, so a linear
            // drop buries the die in the felt on the way down. This also lands it
            // exactly at feltY + H, since a level die's support is H.
            d.settle = Math.min(1, d.settle + h / DICE_SETTLE);
            const e = 1 - Math.pow(1 - d.settle, 3);
            d.holder.quaternion.slerpQuaternions(d.restQ, FLAT, e);
            d.holder.position.y = feltY + support(d.holder.quaternion);
            continue;
          }
          d.vel.y -= DICE_G * h;
          d.holder.position.addScaledVector(d.vel, h);
          const w = d.spin.length();
          if (w > 1e-4) {
            AX.copy(d.spin).divideScalar(w);
            DQ.setFromAxisAngle(AX, w * h);
            d.holder.quaternion.premultiply(DQ).normalize();
          }
          const floorY = feltY + support(d.holder.quaternion);
          // Clamp whenever a corner is inside the felt, but only BOUNCE when the
          // die is actually falling into it. A die rising off a bounce keeps
          // tumbling, and a substep that swings a corner down faster than the
          // centre rises will dip it through the surface — clamping only on the
          // way down let those frames poke out under the table.
          if (d.holder.position.y < floorY) {
            d.holder.position.y = floorY;
          }
          if (d.holder.position.y <= floorY && d.vel.y < 0) {
            const impact = -d.vel.y;
            d.vel.y = impact * DICE_REST;
            d.vel.x *= DICE_FRICTION;
            d.vel.z *= DICE_FRICTION;
            d.spin.multiplyScalar(DICE_SPIN_KEEP);
            if (impact > 0.4) playSoundThrottled("chip", 55);
            if (impact < DICE_STOP) beginSettle(d); // out of energy — stop bouncing
          }
        }
        // Two dice must not come to rest inside each other.
        const a = dice[0].holder.position, b = dice[1].holder.position;
        const dx = b.x - a.x, dz = b.z - a.z;
        const dist = Math.hypot(dx, dz), min = H * 2.25;
        if (dist > 1e-4 && dist < min) {
          const shove = (min - dist) / 2, nx = dx / dist, nz = dz / dist;
          a.x -= nx * shove; a.z -= nz * shove;
          b.x += nx * shove; b.z += nz * shove;
        }
        // Backstop: a die that somehow still has energy must land anyway — the
        // result toast is about to name a face, so one had better be showing.
        if (t > DICE_DUR - DICE_SETTLE) for (const d of dice) if (d.settle < 0) beginSettle(d);
      }
      if (t >= DICE_DUR) {
        for (const d of dice) { d.holder.quaternion.copy(FLAT); d.holder.position.y = feltY + H; }
      }
    },
    dispose: () => junk.forEach((j) => j.dispose()),
  });
}

/** Toss a big gold coin over the table: it spins in the air and lands flat with
 *  `side` face-up (~2s). Clears the previous toss. */
export function flipCoin(sc: CasinoScene, x: number, z: number, floor: number, side: "heads" | "tails") {
  clearTableAnims(sc);
  const junk: { dispose: () => void }[] = [];
  const push = <T extends { dispose: () => void }>(o: T): T => { junk.push(o); return o; };
  const group = new THREE.Group();
  const restY = floorBaseY(floor) + 1.05 + 0.03;
  const edge = push(new THREE.MeshStandardMaterial({ color: 0x9a7a28, roughness: 0.35, metalness: 0.75 }));
  const heads = push(new THREE.MeshStandardMaterial({ map: push(coinFaceTexture("heads")), roughness: 0.4, metalness: 0.35 }));
  const tails = push(new THREE.MeshStandardMaterial({ map: push(coinFaceTexture("tails")), roughness: 0.4, metalness: 0.35 }));
  // Cylinder material groups are [side, top(+y), bottom(−y)].
  const coin = new THREE.Mesh(push(new THREE.CylinderGeometry(0.34, 0.34, 0.05, 40)), [edge, heads, tails]);
  group.add(coin);
  group.position.set(x, restY, z);
  group.rotation.y = sc.tableFocus?.ry ?? 0; // flip axis horizontal on screen
  sc.scene.add(group);
  const dur = 2.0;
  // Whole flips end heads-up (the cap that started up stays up); a half turn
  // more ends tails-up.
  const totalRot = Math.PI * 2 * 5 + (side === "tails" ? Math.PI : 0);
  let t = 0;
  sc.tableAnims.push({
    group,
    step: (dt) => {
      t = Math.min(t + dt, dur);
      const p = t / dur, e = 1 - Math.pow(1 - p, 3);
      coin.rotation.x = totalRot * e;
      // Toss arc: up ~1.5 units, back on the felt by ~85% of the animation
      // (the ease-out spin is nearly done by then, so it settles rather than snaps).
      const a = Math.min(p / 0.85, 1);
      group.position.y = restY + Math.sin(a * Math.PI) * 1.5;
    },
    dispose: () => junk.forEach((j) => j.dispose()),
  });
}

/** Show/hide a slot cabinet's decorative attract-mode reel drums (by station id).
 *  The in-world slots rig replaces them with real landable reels during play. */
export function setMachineDrumsVisible(sc: CasinoScene, sid: string, v: boolean) {
  for (const m of sc.machines) {
    if (m.sid !== sid) continue;
    for (const d of m.drums) (d.parent ?? d).visible = v;
  }
}

/** Spin the in-world slot reels on cabinet `sid`: three hexagonal symbol drums
 *  replace the attract drums and ease out one after another (left to right,
 *  ~1.1/1.6/2.1s) so each lands with the server's symbol facing the player. */
export function spinSlotReels(sc: CasinoScene, x: number, z: number, floor: number, ry: number, sid: string, reels: string[]) {
  clearTableAnims(sc);
  const junk: { dispose: () => void }[] = [];
  const push = <T extends { dispose: () => void }>(o: T): T => { junk.push(o); return o; };
  setMachineDrumsVisible(sc, sid, false);
  const group = new THREE.Group();
  group.position.set(x, floorBaseY(floor), z);
  group.rotation.y = ry; // match the cabinet prop's facing
  // One material per symbol, shared across the three drums.
  const mats = new Map(SLOT_SYMBOLS.map((s) => [s, push(new THREE.MeshBasicMaterial({ map: push(slotSymbolTexture(s)) }))]));
  const facetGeo = push(new THREE.PlaneGeometry(0.27, 0.3)); // chord 0.28 + overlap hides seams
  const capGeo = push(new THREE.CircleGeometry(0.31, 18));
  const capMat = push(new THREE.MeshStandardMaterial({ color: 0x101218, roughness: 0.6, metalness: 0.3 }));
  const APO = 0.2425; // hexagon apothem for the 0.28 chord
  const spins: { spinner: THREE.Group; to: number; dur: number }[] = [];
  reels.forEach((sym, i) => {
    const drum = new THREE.Group();
    drum.position.set(-0.3 + i * 0.3, 1.35, 0.52); // the attract drums' spots
    const spinner = new THREE.Group();
    // Facet k (symbol k) at base angle k·60° up from the front; a facet's own
    // -θ tilt and the spinner's +θ landing rotation cancel exactly, so the
    // landed symbol is perfectly upright facing out of the window.
    SLOT_SYMBOLS.forEach((s2, k) => {
      const a = (k / SLOT_SYMBOLS.length) * Math.PI * 2;
      const f = new THREE.Mesh(facetGeo, mats.get(s2)!);
      f.position.set(0, Math.sin(a) * APO, Math.cos(a) * APO);
      f.rotation.x = -a;
      spinner.add(f);
    });
    for (const sx of [-0.145, 0.145]) {
      const cap = new THREE.Mesh(capGeo, capMat);
      cap.position.x = sx;
      cap.rotation.y = sx > 0 ? Math.PI / 2 : -Math.PI / 2;
      drum.add(cap);
    }
    drum.add(spinner);
    group.add(drum);
    const k = Math.max(0, SLOT_SYMBOLS.indexOf(sym));
    // Land facet k at the front after 2+i extra whole turns; staggered stops.
    spins.push({ spinner, to: (k / SLOT_SYMBOLS.length) * Math.PI * 2 + Math.PI * 2 * (2 + i), dur: 1.1 + i * 0.5 });
  });
  // Gold payline ticks in the gaps beside/between the drums, marking the front
  // row (the result) — two facet rows are visible, so the payline needs a cue.
  const tickGeo = push(new THREE.BoxGeometry(0.08, 0.035, 0.012));
  const tickMat = push(new THREE.MeshStandardMaterial({ color: 0xffd24a, emissive: 0xcc9a20, emissiveIntensity: 0.5 }));
  for (const tx of [-0.5, -0.15, 0.15, 0.5]) {
    const tick = new THREE.Mesh(tickGeo, tickMat);
    tick.position.set(tx, 1.35, 0.79);
    group.add(tick);
  }
  sc.scene.add(group);
  let t = 0;
  sc.tableAnims.push({
    group,
    step: (dt) => {
      t += dt;
      for (const s of spins) {
        const p = Math.min(t / s.dur, 1);
        s.spinner.rotation.x = s.to * (1 - Math.pow(1 - p, 3));
      }
    },
    dispose: () => { junk.forEach((j) => j.dispose()); setMachineDrumsVisible(sc, sid, true); },
  });
}

/** Drop the Plinko ball down the pegboard at station (x,z): it hops peg to peg
 *  along the server's L/R `path` and settles in bucket `slot` (~2.5s). Also lays
 *  the 9-bucket multiplier strip for the chosen risk on the pedestal. */
export function dropPlinkoBall(sc: CasinoScene, x: number, z: number, floor: number, ry: number, path: string[], slot: number, multipliers: number[]) {
  clearTableAnims(sc);
  const junk: { dispose: () => void }[] = [];
  const push = <T extends { dispose: () => void }>(o: T): T => { junk.push(o); return o; };
  const group = new THREE.Group();
  group.position.set(x, floorBaseY(floor), z);
  group.rotation.y = ry;
  // Multiplier strip on the pedestal face (per-risk, so it's rig not prop).
  const strip = new THREE.Mesh(push(new THREE.PlaneGeometry(1.53, 0.17)), push(new THREE.MeshBasicMaterial({ map: push(plinkoMultTexture(multipliers)) })));
  strip.position.set(0, 0.45, 0.26);
  group.add(strip);
  const ball = new THREE.Mesh(
    push(new THREE.SphereGeometry(0.05, 14, 14)),
    push(new THREE.MeshStandardMaterial({ color: 0xffd24a, roughness: 0.25, metalness: 0.4, emissive: 0x664d10 })),
  );
  ball.position.set(0, PLINKO_TOP + 0.25, 0.08);
  group.add(ball);
  sc.scene.add(group);
  // Waypoints: drop-in → 8 peg hits → the bucket floor. Ball x after k rights of
  // r rows = (k − r/2)·PITCH, which is exactly a row-r peg (matches the prop).
  const pts: { x: number; y: number }[] = [{ x: 0, y: PLINKO_TOP + 0.25 }];
  let k = 0;
  for (let r = 0; r < PLINKO_ROWS; r++) {
    pts.push({ x: (k - r / 2) * PLINKO_PITCH, y: PLINKO_TOP - r * PLINKO_DY });
    if (path[r] === "R") k++;
  }
  pts.push({ x: (slot - 4) * PLINKO_PITCH, y: 0.66 });
  const durs = pts.slice(1).map((_, i) => (i === 0 ? 0.25 : i === pts.length - 2 ? 0.3 : 0.22));
  let t = 0;
  sc.tableAnims.push({
    group,
    step: (dt) => {
      t += dt;
      let acc = 0, i = 0;
      while (i < durs.length - 1 && t > acc + durs[i]) { acc += durs[i]; i++; }
      const p = Math.min((t - acc) / durs[i], 1);
      const a = pts[i], b = pts[i + 1];
      ball.position.x = a.x + (b.x - a.x) * p;
      // Each hop is a little bounce arc off the peg (rise, then drop to the next).
      ball.position.y = a.y + (b.y - a.y) * p + (i === 0 ? 0 : Math.sin(Math.PI * p) * 0.05);
    },
    dispose: () => junk.forEach((j) => j.dispose()),
  });
}

export function buildMinesBoard(sc: CasinoScene, x: number, z: number, floor: number) {
  clearMinesBoard(sc);
  const junk: { dispose: () => void }[] = [];
  const push = <T extends { dispose: () => void }>(o: T): T => { junk.push(o); return o; };
  const group = new THREE.Group();
  group.position.set(x, floorBaseY(floor) + 1.08, z);
  group.rotation.y = sc.tableFocus?.ry ?? 0; // grid reads canonically on screen
  // Box material order is [+x,-x,+y,-y,+z,-z] — textured top, dark rim sides.
  const mkMats = (kind: "hidden" | "safe" | "mine"): THREE.Material[] => {
    const side = push(new THREE.MeshStandardMaterial({ color: 0x241c0e, roughness: 0.6, metalness: 0.4 }));
    const top = push(new THREE.MeshBasicMaterial({ map: push(minesTileTexture(kind)) }));
    return [side, side, top, side, side, side];
  };
  const hiddenMats = mkMats("hidden"), safeMats = mkMats("safe"), mineMats = mkMats("mine");
  const geo = push(new THREE.BoxGeometry(0.24, 0.04, 0.24));
  const tiles: THREE.Mesh[] = [];
  for (let i = 0; i < 24; i++) {
    const t = new THREE.Mesh(geo, hiddenMats);
    const [tx, tz] = CasinoScene.minesTileXZ(i);
    t.position.set(tx, 0, tz);
    group.add(t);
    tiles.push(t);
  }
  const cursor = new THREE.Mesh(
    push(new THREE.PlaneGeometry(0.3, 0.3)),
    push(new THREE.MeshBasicMaterial({ map: push(minesCursorTexture()), transparent: true })),
  );
  cursor.rotation.x = -Math.PI / 2;
  cursor.position.y = 0.035;
  group.add(cursor);
  sc.scene.add(group);
  sc.minesBoard = { group, tiles, cursor, safeMats, mineMats, junk };
}

export function setMinesTile(sc: CasinoScene, idx: number, state: "safe" | "mine") {
  const b = sc.minesBoard;
  if (!b?.tiles[idx]) return;
  b.tiles[idx].material = state === "safe" ? b.safeMats : b.mineMats;
}

export function setMinesCursor(sc: CasinoScene, idx: number) {
  const b = sc.minesBoard;
  if (!b) return;
  const [tx, tz] = CasinoScene.minesTileXZ(idx);
  b.cursor.position.x = tx;
  b.cursor.position.z = tz;
}

export function clearMinesBoard(sc: CasinoScene) {
  const b = sc.minesBoard;
  if (!b) return;
  sc.scene.remove(b.group);
  b.junk.forEach((j) => j.dispose());
  sc.minesBoard = null;
}

/** Remove the animated one-shot table props (dice / coin / slot reels). */
export function clearTableAnims(sc: CasinoScene) {
  for (const a of sc.tableAnims) { sc.scene.remove(a.group); a.dispose(); }
  sc.tableAnims.length = 0;
}

export function stepTableAnims(sc: CasinoScene, dt: number) {
  for (const a of sc.tableAnims) a.step(dt);
}

/** Keep the slot machines alive: reels spin in attract mode, marquee bulbs
 *  chase. PERF: only ±1 floor of the player animates — machines further away
 *  are invisible (the atrium void shows at most the adjacent storey), and a
 *  frozen invisible reel resumes indistinguishably. */
export function stepMachines(sc: CasinoScene, dt: number) {
  for (const m of sc.machines) {
    if (Math.abs((m.floor ?? 0) - sc.currentFloor) > 1) continue;
    m.phase += dt;
    for (const d of m.drums) d.rotation.y += (d.userData.spin as number) * dt;
    const step = Math.floor(m.phase * 8);
    for (let i = 0; i < m.bulbs.length; i++) m.bulbs[i].visible = (i + step) % 2 === 0;
  }
}
