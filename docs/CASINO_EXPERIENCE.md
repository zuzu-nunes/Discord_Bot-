# Casino Experience

A walkable, multiplayer 3D casino world for the Discord Activity (three.js,
procedural geometry, code-split behind the `🎲 Casino Experience` Home tile).
Players roam a four-storey casino tower + rooftop, an east nightclub annex, and
a full Las Vegas Blvd strip with themed venues, playing the Activity's games
in-world and seeing each other live.

## World

- **Casino tower** (x[-44,44] z[-36,56], 4 floors + open rooftop): gaming hall,
  bars on every floor, diner/kitchen, restrooms, high-limit rooms, arcade,
  quick-play/sportsbook, entertainment wing (The Arena wrestling ring, Orbital
  Golf, Pet Lounge), penthouse/VIP level, Sky Garden rooftop with a swimmable
  pool. Grand atrium with glass elevators (live floor screens + travel dings)
  and stairs; east **dance-club annex** (one club per floor).
- **Las Vegas Blvd** (south): The Rusty Anchor dive bar, Sapphire strip club
  (stage, private rooms, MP-synced performers), **The Nugget** casino (two
  gambling floors, ~110 machines, Gold Rush Bar), **Apex Indoor Karting**
  (72×115×15 hall), The Starlite movie theater, First Lucky Bank, plus a real
  T-intersection with signal-controlled NPC traffic (curved turns, staggered
  green launches, hard T-junction containment) and pedestrian signals.
- Layout is data-driven: `layout.ts` (rooms/walls/stairs/lifts) feeds
  `building.ts` (geometry+colliders), NPC pathing, and the **minimap** (M).

## Multiplayer (`/ws/casino_floor`, cogs/activity_api.py)

One presence room: 12 Hz snapshots carry every player's pose/look/anim plus
server-owned subsystems. Reconnects rebind by uid (`_mp_reconnect`).

- **Proximity chat** (Enter/T): server-clamped free text, delivered within 28u
  on the same floor; speech balloons + fading log.
- **Shared blackjack tables** (`blackjack2` hall, `nug_t0_0` Nugget): a real
  multi-seat state machine — betting window → turn-based acting (timers) →
  dealer plays once → per-player settlement via `_settle_simple`
  ("visualblackjack" audit key). Sit/bet/act/leave over the floor socket;
  disconnect refunds/parks correctly.
- **Kart races** (Apex): race_join opens a 15s lobby (creator picks 1-10 laps,
  max 6 racers), grid slots + input hold until GO, client-reported laps,
  standings + podium in the snapshot. Kart poses broadcast (`kart` flag) so
  everyone sees riders. **Ghost replays**: your best lap re-runs as a hologram
  kart (localStorage frames) on solo laps.
- **Strip club sync**: server stripper roster (engageable floor girls, roaming
  + sidewalk girls with waypoint routes that wait for WALK signals), exclusive
  engagement, act poses mirrored to observers, private-room spectator
  tips/comments.

## Karting (karting.ts)

Multi-level spline track (Catmull-Rom, curvature-aware ribbon width that
pinches at hairpins), ground oval + elevated deck with an over/under, neon rail
toppers, start gantry, infield dressing. `KartSim`: fixed-60Hz point-mass
arcade physics (virtual stick, speed-scaled steering, track-forward facing
clamp, collide-and-slide rails, hands-off track-follow assist), **drift** on
Space/Shift, ~24 u/s top speed. Lap timing via checkpoint fractions; best lap
persisted. Constants derived from PolyTrack + Shopify Drive teardowns.

## NPCs & interactions

Room-aware wandering patrons, waitresses, hookers, dealers (substances),
roaming strippers, spectators — and **bartenders behind every bar** (casino
floors, rooftop, Rusty Anchor, Sapphire, the Nugget's Gold Rush Bar) pacing
their back-bar strip and greeting approaching players. In-world felt games
(blackjack/baccarat/roulette/craps/war/high-low/coinflip/slots/VP/mines/
plinko) run at the tables via `ce-table-hud` + keyboard. Seats, bathrooms
(with towel-toss minigame), fire alarms, vices (drinks/substances with buzz/
heat), emotes, avatar customizer (server-relayed look).

Interaction contract: the E key falls through scene-truth methods
(`mountKart()`, `engageRoamer()` return whether they acted) — cached React
flags must never consume a keypress on a silent no-op.

## Performance architecture

Merged static geometry per (floor, material) with **venue-interior region
culling** (windowless interiors hide beyond 45u), frozen matrices with an
explicit wake list (movers MUST be registered — see render gotchas memory),
distance-tiered NPC animation LOD, avatars baked per rigid joint with vertex
colors into one shared material (~13 meshes/2 materials each), floor-aware
light culling with prewarmed shader programs that **re-warm after PBR texture
streaming settles**, 30Hz-capped moving shadow pass, dynamic resolution with
dead-band (held while karting), quality tiers (⚙️ panel), Shift+P perf overlay,
corner spinner during background warm-up.

## Dev notes

- Engine modules (scene/karting/decor/building/avatars) force a **full page
  reload on HMR** — hot-patching a live scene instance leaves mixed module
  versions (ghost state). No React StrictMode (double-mount built the world
  twice and churned the socket).
- Venue resize cascade (grep "apex"): decor block, scene STRIP_CAM_ROOMS +
  ALARM_ZONES, layout WORLD, Minimap STREET_VENUES, skyline keep-out, alarm/
  exit tables. Keep ≥1 alarm+pull per room when walls change.
- Dropped floor-socket sends log `[ce] ws DROP`; engage traces at debug level.

## Future

- Race Bucks payouts (needs audit/economy flow), kart engine audio.
- More shared table games on the blackjack table engine.
- Club-annex bars still have static tenders (no walkable strip).
- Pool-light raise (phantom speculars root fix) + micro-GC batch (OPEN_ISSUES).
