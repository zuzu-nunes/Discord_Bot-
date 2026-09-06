// The casino scene package.
//
// Was a single 7.7k-line scene.ts. This index keeps `from "./scene"` resolving
// exactly as before, so the split stays invisible to importers and can continue
// one module at a time instead of as one big-bang rename.
//
//   CasinoScene.ts  — the engine: renderer, composer, frame loop, world state
//   gameProps.ts    — cards / plinko / slots / mines / dice / coin / roulette
//   overlays.ts     — speech bubbles, elevator floor plate
//   avatarExtras.ts — emote poses, vice props, tray, adult body extras
//   dustMotes.ts    — the airborne dust cloud
//   sceneUtils.ts   — angle + seat math, disposeGroup
//
// systems/ holds the per-system simulation, written as free functions over the
// scene (`stepTraffic(sc, dt)`) rather than methods — see the note on the class
// for why. frame() stays the readable orchestrator that calls them in order.
//
//   stripclub.ts  roster, acts, jiggle, bill rain   npcs.ts       patrons, wander, stairs
//   bathrooms.ts  stalls, sinks, towel toss         machines.ts   in-world gambling props
//   traffic.ts    signals, cars, neon flicker       elevators.ts  cabs, chimes, doors
//   fx.ts         fireworks, fires, nightclub       karting.ts    karts, ghosts, races
//   camera.ts     follow, clamp, focus framing
//
// Methods reachable from outside scene/ keep a one-line delegator on the class,
// so this package's public surface is unchanged by the split.

export * from "./CasinoScene";
export { EMOTES } from "./avatarExtras";
