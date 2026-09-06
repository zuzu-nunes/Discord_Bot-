import { describe, it, expect, beforeAll } from "vitest";
import * as THREE from "three";
import { cubeDropBelowCentre, rollDice } from "./scene/systems/machines";
import type { CasinoScene } from "./scene/CasinoScene";
import { floorBaseY } from "./layout";

// The craps dice fall under a real integrator (gravity + restitution) instead of
// a canned arc. cubeDropBelowCentre is the piece that decides where the felt is
// for a die that is mid-tumble, and getting it wrong is invisible in code review
// but glaring in the world: the die sinks through the table on every roll.
describe("dice: cube support below centre", () => {
  const H = 0.13; // die half-edge
  const M = new THREE.Matrix4();
  const q = new THREE.Quaternion();
  const drop = (e: THREE.Euler) => cubeDropBelowCentre(q.setFromEuler(e), H, M);

  it("is the half-edge when the die lies flat on a face", () => {
    expect(drop(new THREE.Euler(0, 0, 0))).toBeCloseTo(H, 6);
    // Any quarter turn is still face-down — the pips change, the height doesn't.
    for (const e of [
      new THREE.Euler(Math.PI / 2, 0, 0),
      new THREE.Euler(0, 0, Math.PI / 2),
      new THREE.Euler(Math.PI, 0, 0),
      new THREE.Euler(0, 1.234, 0), // pure yaw never lifts a flat die
    ]) expect(drop(e)).toBeCloseTo(H, 6);
  });

  it("is half·√2 balanced on an edge and half·√3 on a corner", () => {
    expect(drop(new THREE.Euler(0, 0, Math.PI / 4))).toBeCloseTo(H * Math.SQRT2, 6);
    expect(drop(new THREE.Euler(Math.PI / 4, 0, 0))).toBeCloseTo(H * Math.SQRT2, 6);
    // Corner-down: tilt 45° then lean by atan(1/√2) — the body diagonal vertical.
    const corner = new THREE.Euler(Math.atan(Math.SQRT1_2), 0, Math.PI / 4);
    expect(drop(corner)).toBeCloseTo(H * Math.sqrt(3), 5);
  });

  it("never reports less than the half-edge, at any orientation", () => {
    // The floor test uses this value directly, so an under-report at ANY angle is
    // a frame of die clipped into the felt.
    for (let i = 0; i < 400; i++) {
      const e = new THREE.Euler(Math.random() * 7, Math.random() * 7, Math.random() * 7);
      const d = drop(e);
      expect(d).toBeGreaterThanOrEqual(H - 1e-9);
      expect(d).toBeLessThanOrEqual(H * Math.sqrt(3) + 1e-9);
    }
  });
});

// Drives the real rollDice rig frame by frame. The roll is randomised, so every
// assertion below is swept over many throws rather than trusted once.
describe("dice: the throw itself", () => {
  const H = 0.13;
  const FLOOR = 0;
  const FELT = floorBaseY(FLOOR) + 1.05;
  const TOAST_AT = 1.6; // when rollCrapsBet announces the result

  beforeAll(() => {
    // The setup stub returns null from getContext; the die-face textures draw for
    // real. A no-op 2d context is enough — CanvasTexture only wraps the element.
    const ctx = new Proxy({}, {
      get: () => () => undefined,
      set: () => true,
    }) as unknown as CanvasRenderingContext2D;
    HTMLCanvasElement.prototype.getContext = (() => ctx) as unknown as typeof HTMLCanvasElement.prototype.getContext;
  });

  /** Roll d1/d2 and step the rig at `fps` until `until` seconds. */
  function throwDice(d1: number, d2: number, until = TOAST_AT, fps = 60) {
    const sc = {
      scene: new THREE.Scene(),
      tableAnims: [] as CasinoScene["tableAnims"],
      tableFocus: { ry: 0.7 },
    } as unknown as CasinoScene;
    rollDice(sc, 4, -9, FLOOR, d1, d2);
    const anim = sc.tableAnims[0];
    const holders = anim.group.children as THREE.Group[];
    const q = new THREE.Quaternion(), m = new THREE.Matrix4();
    let deepest = 0; // worst penetration below the felt, over the whole flight
    for (let f = 0; f < Math.ceil(until * fps); f++) {
      anim.step(1 / fps);
      for (const h of holders) {
        const low = h.position.y - cubeDropBelowCentre(q.copy(h.quaternion), H, m);
        deepest = Math.min(deepest, low - FELT);
      }
    }
    return { holders, deepest, anim };
  }

  it("never lets a die sink through the felt while it tumbles", () => {
    for (let d1 = 1; d1 <= 6; d1++) {
      const { deepest } = throwDice(d1, 7 - d1);
      // A hair of tolerance for the substep landing just past the surface.
      expect(deepest).toBeGreaterThan(-0.002);
    }
  });

  it("is completely still, face-up and flat by the time the result lands", () => {
    for (let i = 0; i < 12; i++) {
      const { holders } = throwDice(1 + (i % 6), 1 + ((i + 3) % 6));
      for (const h of holders) {
        // Holder level ⇒ the inner mesh's pre-set face is the one showing.
        expect(h.quaternion.angleTo(new THREE.Quaternion())).toBeLessThan(1e-6);
        expect(h.position.y).toBeCloseTo(FELT + H, 6);
      }
    }
  });

  it("leaves the pair apart, on the felt, in front of the player", () => {
    for (let i = 0; i < 12; i++) {
      const { holders } = throwDice(3, 4);
      const [a, b] = holders.map((h) => h.position);
      expect(Math.hypot(b.x - a.x, b.z - a.z)).toBeGreaterThan(H * 2); // not interpenetrating
      for (const p of [a, b]) {
        // Thrown from the +z edge away from the player — must come to rest on the
        // felt, not skitter off the far side or stall on the near rail.
        expect(p.z).toBeLessThan(1.0);
        expect(p.z).toBeGreaterThan(-0.9);
        expect(Math.abs(p.x)).toBeLessThan(1.1);
      }
    }
  });

  it("bounces with shrinking hops rather than an even canned arc", () => {
    // Sample one die's height every frame and find the local maxima between
    // contacts. Real restitution makes each hop lower AND shorter-lived than the
    // last; the old |cos| arc spaced its contacts evenly by construction.
    const sc = {
      scene: new THREE.Scene(), tableAnims: [] as CasinoScene["tableAnims"], tableFocus: { ry: 0 },
    } as unknown as CasinoScene;
    rollDice(sc, 0, 0, FLOOR, 2, 5);
    const anim = sc.tableAnims[0];
    const die = anim.group.children[0] as THREE.Group;
    const q = new THREE.Quaternion(), m = new THREE.Matrix4();
    const clearance: number[] = [];
    for (let f = 0; f < Math.ceil(TOAST_AT * 240); f++) {
      anim.step(1 / 240);
      clearance.push(die.position.y - cubeDropBelowCentre(q.copy(die.quaternion), H, m) - FELT);
    }
    const contacts: number[] = [];
    for (let i = 1; i < clearance.length - 1; i++) {
      if (clearance[i] < 0.004 && clearance[i] <= clearance[i - 1] && clearance[i] <= clearance[i + 1]) {
        if (!contacts.length || i - contacts[contacts.length - 1] > 8) contacts.push(i);
      }
    }
    // Height reached between each pair of contacts. Once the die is down and
    // rocking flat, clearance just hovers at ~0 and throws off spurious minima —
    // those aren't hops, so only segments that actually left the felt count.
    const hops = contacts.slice(1)
      .map((c, i) => Math.max(...clearance.slice(contacts[i], c)))
      .filter((apex) => apex > 0.001);
    expect(hops.length).toBeGreaterThanOrEqual(2); // it actually bounces
    // Restitution: the die is losing energy, so it ends up nowhere near the
    // height it started at. Asserted end-to-end rather than pair by pair — this
    // metric is the LOWEST CORNER's clearance, and a die rotating toward flat
    // mid-flight lifts that corner without gaining any energy, so two adjacent
    // small hops can legitimately tie or invert. The overall decay cannot.
    expect(hops[hops.length - 1]).toBeLessThan(hops[0] / 3);
  });
});
