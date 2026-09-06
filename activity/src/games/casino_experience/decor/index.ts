// The casino decor package.
//
// Was a single 4.9k-line decor.ts holding 200 top-level declarations. Split by
// what each part of the world IS, so a change to the strip doesn't mean scrolling
// past the rooftop. This index is the public face — `from "./decor"` resolves
// here, so nothing outside the package had to change.
//
//   materials.ts  global palette + the emissive/neon caches
//   props.ts      reusable prop builders (plants, chairs, cabinets…)
//   signage.ts    neon sign textures + the live kart-world handle
//   entry.ts      buildDecor — the one entry point that assembles everything
//
//   floors.ts     per-floor interior dressing        rooftop.ts    open-air roof level
//   courtyard.ts  the outdoor plaza                  bank.ts       the walkable bank
//   street.ts     Las Vegas Blvd: palms, signals,    strip.ts      venue facades, sliding
//                 crosswalks, filler facades                       doors, interiors
//   danceclub.ts  the club annex                     skylounge.ts  floor-2 bar + disco
//   wayfinding.ts hung + circulation signage         wing.ts       ring / golf / pet lounge
//   dining.ts     bar, diner, booths, kitchen        bathrooms.ts  stalls, sinks, fixtures
//   pit.ts        VIP pit, roped tables, slot banks  art.ts        framed wall art, plants
//   safety.ts     fire alarms, strobes, exit kit
//
// Modules export everything so siblings can reach across; only the names below
// are meant for consumers outside the package.

export { buildDecor } from "./entry";
export { kartWorld, signTexture } from "./signage";
export { CASHIER_POS } from "./skylounge";
export { makeCrumpledTowel, type BathroomHandles, type BathroomFixture, type BathroomTrash } from "./bathrooms";
export { type StripDoorHandle } from "./strip";
