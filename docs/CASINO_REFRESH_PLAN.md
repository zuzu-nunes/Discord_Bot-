# Casino Experience — Refresh Plan (2026-07-24)

Audit of `activity/src/games/casino_experience/` (~22.5k lines, three.js r169).
Covers **memory/lifecycle**, **performance**, **cheap visual upgrades**, and
**file splitting**. Every finding below was verified against the source, not
inferred.

Baseline note: this code has already had several optimisation passes (shadow
`autoUpdate=false`, half-res GTAO, floor prewarm, static merging, light culling,
snapshot identity stability). The items here are what those passes did **not**
cover.

---

## Frame-performance work (2026-07-25) — measured, not guessed

**Result: 165 FPS across all three presets, from 138 (Low) and 47 (High).**

Everything below was found by measurement after three wrong guesses in a row
(shadow map size, bloom cost, avatar merging). The instrument came first:
`Shift+P` reports the CPU/GPU split, and `window.__ceCensus(true)` groups the
frame's draws by source and material.

| | before | after |
|---|---|---|
| Low | 138 FPS, `sub` 5.4 ms, 1103 draws | 165 |
| High | 47 FPS, `sub` 18.4 ms, 3307 draws | 165 |

Both tiers were **CPU-bound on draw submission** — `sim` was 0.5 ms throughout,
so none of it was simulation. Everything that mattered was draw-call count.

**What actually moved the needle**

1. **GTAO re-rendered the whole scene** for its own depth G-buffer. High was
   drawing the world three times a frame (beauty, GTAO, shadow map) — 3307 vs
   Low's 1103, almost exactly 3×. `setGBuffer()` takes the beauty pass's depth
   and skips it. Single biggest win.
2. **877 duplicate materials.** Decor mints materials per prop, so hundreds of
   objects rendered identically but couldn't batch — the merge keys on material
   identity. One colour had 56 instances; plain white `MeshBasic` had 100.
   Deduplicating by appearance took the merge from 1743 buckets to 1047.
3. **Static decor avatars**: 953 part draws → 171. `buildAvatar` merges per rigid
   joint so limbs can swing; decor avatars never animate, so they bake to one
   mesh each.

**What was reverted, and why it's worth remembering**

*InstancedMesh for repeated props* looked obviously right and was a straight
regression. `mergeSceneStatics` already collapses a whole material bucket into
ONE mesh; splitting it by geometry emits one InstancedMesh per shape plus a
merged remainder, so a bucket of 10 shapes went from 1 draw call to 10. It
optimised resident geometry memory in a scene that has been draw-call bound its
whole life. **Check which resource is scarce before trading one for another.**

*receiveShadow in the merge key* saved five buckets out of 1052. Cast and receive
are almost perfectly correlated here, so removing one axis collapsed nothing.
Kept for correctness, but it was not a perf fix.

## Frame pacing: two stutter bugs (2026-07-25)

Reported as "elevators are jittery" and "go karts seem stuttery too". Two
independent causes, neither one a throughput problem — the frame rate was fine
at 165 the whole time. **Smoothness and framerate are different problems**, and
the whole optimisation pass above was measuring only the second one.

**1. `THREE.Clock.getElapsedTime()` is not a read.** It calls `getDelta()`
internally, which advances `oldTime`. The scene calls it ~70 times a frame and
derived `dt` from `clock.getDelta()` once. So `dt` measured only the slice since
the *last* of those 70 calls — it undercounted every frame by however much work
ran after the final read, and wobbled as that work varied. Everything `dt`
drives inherited the wobble; the elevator, a constant-rate move toward a fixed
target, is just where it was most visible.

Fixed with `FrameClock` in `scene/sceneUtils.ts`: same API surface, but time
advances exactly once per frame in `tick()`, and reads are pure. All ~70 call
sites now also agree on "now" within a frame, which is what they already assumed.

**2. The kart sim renders its fixed-timestep state directly.** `STEP` is 1/60s;
a 165 FPS frame is 1/165s. The accumulator therefore fires a substep roughly one
frame in three — the kart's position did not change on the other two, then
jumped a full step (~0.4u at top speed). **This judder gets worse the faster the
machine is**, which is why it surfaced only after the framerate work landed.

Fixed with render interpolation: `KartSim` keeps the previous substep's pose and
exposes `rx/ry/rz/ryaw` interpolated at `acc / STEP`. `x/y/z/yaw` stay the
authoritative sim state (tests and lap logic read those); everything visual —
mesh, avatar, camera anchor, pose broadcast — reads the `r*` pair.

Regression tests in `karting.test.ts` (render pose must change on frames too
short to consume a substep, and must never overshoot the sim) and
`scene/sceneUtils.test.ts` (reads must not advance the clock).

## Apex Karting v4 (2026-07-25)

Track doubled and the venue rebuilt around it. Numbers first: **414u -> 844.5u**,
a **17s lap -> 35s**, two levels -> three, hall **72x115x15 -> 72x169x18**.

**Design the constraint test before the thing it constrains.** `trackGeometry.test.ts`
was written first, and run against the *shipped v3 track* it failed four ways:
a corner of radius **2.91 against a 3.4 half-width** (the ribbon folded through
itself and was being silently pinched to 2.47 to hide it), a ribbon edge 0.05u
through the east wall, a climb clipping the bathroom block, and an over/under
0.001u short of its own clearance rule. None of that was visible by eye. The
guard now covers corner radius, grade, containment, keep-outs, over/under
clearance, banking sign, banking smoothness, floor clearance and loop continuity.

**Recurring lesson: hairpins are radius-limited by the room you give them.** A
180° in a bay of depth D cannot exceed radius D/2, and Catmull-Rom only follows a
circle if the *neighbouring* points lie on its tangents. Three separate corners
had to be rebuilt on true arcs with aligned approaches. Two were then re-centred
to claim more room — the north hairpin moved 2u west for r=9 instead of 5.4, and
the mid deck's turn was given the whole north bay, which it can have because at
y6 it flies over reception.

Also fixed, all found by tests rather than inspection:
- Banking "smoothing" averaged each sample with `i±6` only — six interleaved
  subsequences that never mix, so it wasn't smoothing at all.
- Banking pivots about the centreline, dropping the inside edge ~0.8u into a
  floor the ground sections clear by 0.14u. Each sample now lifts by its own
  bank drop (inside stays at grade, outside rides high) — zero on straights.
- Infield props were hand-placed against the v3 spline and several landed on the
  v4 track. One shared clearance guard now checks every prop against every
  ribbon below its top.

Shipped alongside: kerbs, tyre smoke / skid marks / rail sparks (three
pre-allocated meshes, three draw calls flat), rebuilt audio (convolution hall
reverb, throttle shaping timbre, slip-proportional scrub, panned rivals), pit
garages / jumbotron / banners / spectator gantry / marshals, and race-craft
(sector splits, live delta against your best lap's timeline, slipstream, speed FOV).

## Remaining work, ranked (as of 2026-07-25)

At 165 FPS across all presets this is headroom work, not rescue work. Ranked by
value per unit of risk. Nothing here is required.

### Worth doing

**1. Texture atlas for signage / screens — the last big draw-call win.**
173 of the 1047 merge buckets are white materials each carrying a *unique*
texture (`MeshBasic#ffffff` 94, `MeshStandard#ffffff` 79) — signs, screens,
posters, wall art. They can never share a material, so they can never merge.
Baking those canvases into one atlas and rewriting UVs would collapse ~173 draws
to a handful, and cut the texture count (393) hard at the same time. Real
project: touches visuals, needs verification, but it's the single largest
remaining structural saving.

**2. NPC distance LOD — DONE (`fc7a7a9`).** Beyond 30u an NPC renders as one
baked mesh instead of ~13 jointed ones, built lazily on first crossing, with
posing skipped while collapsed. Measured effect on the visible census: avatar
part 191 -> 223 total but far fewer per NPC (the count rose because the LOD swap
happens at 30u and the spawn view holds more NPCs); the real saving is that each
distant one costs 1-3 draws instead of 13.

**3. Grade pass fold — NOT DONE, deliberately.**
Folding the grade `ShaderPass` into `OutputPass` saves one fullscreen pass
(~0.1ms). `OutputPass` rebuilds its shader from renderer tone-mapping state, so
patching it is fragile, and it is a colour-pipeline risk for a gain that stopped
mattering once the frame was no longer CPU-bound. Revisit only if profiling says
fullscreen passes are the wall.

**4. Selective bloom — tried twice, reverted twice. Do not attempt a third time
without a way to see the result.**
`8950125` was reverted for cost: correct occlusion needed a depth prepass, i.e.
two extra full-scene renders. `e61fa26` fixed that by sharing the beauty-pass
`DepthTexture` — and was reverted for LOOK. Emitters render at full resolution
while the blur steps at quarter-res texel spacing, so the effective radius is 4x
what the constant says; distant neon smeared into blobs that bled over
everything near them.

What it needs: a real downsample chain (full -> half -> quarter) instead of one
undersampled 9-tap jump, a much smaller radius, and eyes on the output. The
approach is sound and the plumbing now exists; the tuning is not something that
can be reasoned about from source.

### Only if a specific problem shows up

- **`castShadow` normalisation** — halves the ~160-bucket floor×cast tail. Free
  on Low (shadows off), costs shadow-pass work on Medium/High. Small.
- **The 368 lone-bucket props** — one-of-a-kind meshes with nothing to merge
  with. Only fixable by accepting cross-floor merging (which breaks per-floor
  frustum culling) or by making the props share materials.
- **Sprite/label batching** — only ~33 visible draws. Not worth it.
- **Geometry attribute normalisation — RULED OUT.** Measured: exactly **1** mesh
  in the whole scene fails to merge on attribute signature. Don't revisit.

### Loose ends — all closed (`14eee27`, `75f87c1`, `2540d98`)

- **Texture audit diagnostic** — it could never fire. It tested `t.needsUpdate`,
  which on `THREE.Texture` is a SETTER WITH NO GETTER, so the read always yielded
  `undefined`. It also only walked `scene`, missing `labelScene` where every
  sprite lives. Now checks `version > 0 && !image`, walks both scenes, covers
  eleven slots. **A diagnostic that cannot fire is worse than none — its silence
  reads as an all-clear**, which is why those warnings went unexplained for a
  whole session.
- **`getSubstanceState()` 400** — fixed, but note the first fix was WRONG. I added
  `?as_user` by pattern-matching the other GETs; `handle_substance_state` reads
  `query["user_id"]` directly instead of using the shared as_user helper, so it
  still 400'd with a parameter attached. Sends `user_id` now.
- **`subMenu` "safety"** — removed. Nothing set it and nothing rendered it; safety
  items are sold from inside the bar and dealer menus, so no feature was missing,
  just a dead state inviting someone to implement it.
- **Sign textures** — `signTexture(text, colour)` is pure and was minting a canvas
  per call across 27 sites with heavily repeating text. Cached by content, which
  compounds with the material dedup.

### Still open

- `CasinoExperience.tsx` is 1950 lines and `scene/CasinoScene.ts` 3450. Further
  splitting hits prop-threading costs; going further wants a React context,
  which is a design decision rather than a refactor.

---

## A. Memory & lifecycle

### A1. 57 module-level materials/geometries are disposed on exit — HIGH value, LOW effort

`disposeGroup()` (`scene.ts:7501`) frees any material/geometry not tagged
`userData.shared`. The `Map`-based caches (`_emissiveCache`, `_csmMatCache`,
`_neonMatCache`, `_artTexCache`, …) are all correctly tagged. The **plain
module-level consts are not**:

| File | Untagged | Total | Examples |
|---|---|---|---|
| `decor.ts` | 31 | 52 | `WOOD`, `GOLD`, `VELVET`, `CHROME`, `PORCELAIN`, `STALL_MAT`, `ALARM_RED` |
| `building.ts` | **26** | 26 | `WALL_MAT`, `CEIL_MAT`, `DIM_CARPET`, `RAIL_MAT`, `LIFT_*`, `FIXTURE_GEO` |

`App.tsx:297` unmounts the component on Back **without a page reload**, so the
module (and its now-disposed consts) survives into the next visit.

**Effect** — not a crash (three re-uploads from `texture.source.data` and
re-links programs on next use), but on every re-entry the whole building +
decor material set pays a fresh GPU upload and shader link. That is precisely
the cost `prewarmFloors()` exists to avoid, so **the second visit is
measurably worse than the first**. It also silently drops the streamed PBR maps
that `applyPbrRelief()` attaches onto these very consts (`WOOD`, `CHROME`, …).

**Fix** — tag all 57 with `userData.shared = true`, matching the existing
convention and its inline comments.

**Guard** — add `sharedResources.test.ts` (mirrors the existing
`mergeStatics.test.ts` pattern): parse the module source, assert every
column-0 `new THREE.*Material/Geometry/Texture` binding has a matching
`.userData.shared` assignment. Stops this regressing again — it's how the gap
opened in the first place.

### A2. `_pbrIdleCbs` retains dead scenes — MEDIUM value, LOW effort

`onPbrStreamIdle(cb)` (`pbrTextures.ts:110`) pushes a closure capturing the
`CasinoScene` into a module array that is only drained by
`_pbrManager.onLoad`. If the queue never drains (a 404 on any map, or exit
mid-stream) the array holds a **whole dead scene per visit**. The
`if (!this.disposed)` guard prevents the work but not the retention.

**Fix** — return an unsubscribe handle; call it in `dispose()`.

### A3. Unguarded post-unmount timers in the React component — MEDIUM value, LOW effort

`CasinoExperience.tsx` has 24 `useEffect`s but only 12 cleanup returns, and
~35 bare `window.setTimeout(() => setNotice(""), …)`-style calls with no
cancellation. Not a hard leak (React 18 dropped the warning), but they keep the
component closure — and through it `sceneRef` — alive past unmount.

**Fix** — one `useManagedTimeout()` hook that registers ids and clears them all
on unmount. Mechanical find-and-replace.

The main mount effect (`:637-647`) is correctly written — WS close, interval
clear, `scene.dispose()`. No change needed there.

### A4. Re-entry regression test — MEDIUM value, LOW effort

Add a test that mounts → unmounts → mounts and asserts
`renderer.info.memory.geometries/textures` returns to its post-first-mount
baseline. This is the check that would have caught A1 and A2.

---

## B. Performance

### B1. Zero `InstancedMesh` in the entire experience — HIGHEST value, MEDIUM effort

Confirmed: `grep -c InstancedMesh` returns **0** across `scene.ts`, `decor.ts`,
`building.ts`, `karting.ts`.

Repetition is handled by `mergeSceneStatics()` (`building.ts:95`), which clones
each mesh's geometry, bakes the world matrix into it, and merges. That gets
draw calls down — but it **duplicates vertex data once per copy**. With 192
stations (each a multi-mesh cabinet/table) plus hundreds of chairs, stools,
bottles, lamp poles and signal heads, this is the largest single block of
resident GPU memory in the scene, and the per-copy `clone().applyMatrix4()`
is a large slice of build time.

**Fix** — introduce `instancing.ts` with an `InstancedProp` helper. For props
that are *geometrically identical and differ only by transform* (slot cabinets,
stools, chairs, lamp poles, palm trunks, signal housings, bottles), emit one
`InstancedMesh` instead of merging.

- Draw calls: same as merged (1 per prop type).
- Geometry memory: **1× instead of N×**.
- Build time: no clone/merge pass at all.
- Culling: set a manual `boundingSphere`; keep per-floor splits so
  `cullFloorLights`/`cullInteriorStatics` still work.

Keep `mergeSceneStatics` for the genuinely one-off geometry (walls, floors,
trim) where it's the right tool. Migrate prop types one at a time — each is
independently verifiable against the perf overlay's draw-call counter.

### B2. Shadow frustum is ~4× coarser than it needs to be — HIGH value, LOW effort

`scene.ts:1271-1277`: one `DirectionalLight`, `mapSize 1024²`, ortho box
`x ∈ [-44, 70]` (114 units) by `z ∈ [-60, WORLD.maxZ]`.

That's **~11 cm of world per shadow texel**. With `PCFSoftShadowMap` on top,
every shadow in the building is a soft blob — which is why shadows currently
read as "dirt under furniture" rather than as contact.

**Fix** — make the shadow camera *follow the player* with a tight ~30-unit box,
snapped to the texel grid to prevent shimmer:

```
const texel = 30 * 2 / 1024;
cam.position.x = Math.round(px / texel) * texel;  // snap, don't crawl
```

~3 cm/texel — **4× sharper shadows at identical cost**. This is the single
best-value item in the whole audit: it is a pure visual win with zero added
per-frame work, and it composes with the existing `needsUpdate` gating (the
frustum only needs recentring on the frames the shadow map already re-renders).

### B3. Per-frame allocations in hot methods — LOW value, LOW effort

`new THREE.Vector3` inside `stepDynRes` (4), `stepDryerFx` (5), `stepStripper`
(3), `stepActLock` (3), `stepNeon` (2), `stepTableAnims` (2),
`cullInteriorStatics` (1). Most sit behind conditionals so they're not all
per-frame, but they're free to hoist to module-scope scratch vectors — the file
already uses that idiom (`PEE_UP`, `wp` in `mergeSceneStatics`).

### B4. React re-render pressure — MEDIUM value, MEDIUM effort

78 `useState` + 33 `useRef` in a **2859-line single component**, driven by a
12 Hz WebSocket snapshot. Prior work stabilised snapshot object identity
(`:502-505`), which was the acute fix, but every remaining state write still
re-renders the entire 2859-line tree.

**Fix** — falls out of the file split (D2): once the HUD, minimap, menus and
overlays are separate memoised components, a `setOcc`/`setFloor` write from the
80 ms pose timer re-renders one small subtree instead of everything.

### B5. Transparent materials bypass merging — LOW value, MEDIUM effort

`mergeSceneStatics` skips `transparent` materials (`building.ts:110`); there are
29 such sites. Where a material is transparent only for a *cutout* (signage,
foliage, grilles), switching to `alphaTest` makes it opaque and mergeable — the
codebase already uses exactly this trick for CSM faceplates
(`decor.ts:4707`, "alphaTest (no `transparent`) keeps it opaque"). Apply the
same treatment to the other cutout materials.

---

## C. Visual upgrades (little to no perf cost)

### C1. There is currently NO antialiasing at all — HIGHEST visual value, LOW effort

`scene.ts:989` sets `antialias: false` (correctly — MSAA can't touch the
composer's HalfFloat target), but **no AA pass was ever added to compensate**.
Verified: no `SMAAPass`, `FXAA`, `TAARenderPass` or `SSAARenderPass` anywhere in
the experience.

So every edge in the scene is hard-aliased — and this scene is *full* of the
worst case for aliasing: thin neon strips, railings, sign blades, slot-cabinet
edges, distant strip facades. Crawling edges on a moving camera are the loudest
"this looks like a hobby project" signal a 3D scene can send.

**Fix** — `SMAAPass` (present at
`node_modules/three/examples/jsm/postprocessing/SMAAPass.js`), inserted after
the grade shader and before `OutputPass`. ~0.3 ms at 1080p, no temporal
artefacts, no extra passes over geometry.

Tie it to quality: on for `medium`/`high`. For `low`, prefer raising
`pixelRatioCap` slightly over adding the pass.

**This is the highest visual-return change available and should ship first.**

### C2. AgX tone mapping for the neon — HIGH value, LOW effort (needs an A/B)

Currently `ACESFilmicToneMapping` (`:1004`). ACES desaturates saturated
highlights hard toward white — so the hot pink/cyan neon this scene is built
around washes out to pale grey-pink exactly where it should be most vivid.

r169 ships `THREE.AgXToneMapping` (verified at `three.module.js:64`), which
holds hue far better into the highlights. For a neon-soaked Vegas interior it is
the more appropriate curve, and it's a **one-line change**.

Caveat: AgX is lower-contrast overall, so `BRIGHT_EXPOSURE` (1.55) will need
retuning, and the existing warning in `reference_casino_render_gotchas` about
the `OutputPass` ACES curve applies — `decor.ts`'s pure RED/YEL/GRN signal hues
were picked *against the ACES response* and must be re-checked. Ship it behind
the Graphics panel as a toggle first, compare, then pick a default.

### C3. Selective bloom — MEDIUM value, MEDIUM effort

One global `UnrealBloomPass` at threshold 0.92 (`:1054`), deliberately tuned
high so skin and bright reflective surfaces don't glow. That threshold is doing
a job a layer mask should do. Putting true emitters on a bloom layer would let
the threshold drop a long way, so neon gets a real, generous halo while
everything else stays clean.

### C4. Anisotropy is hardcoded, sometimes to 4 — LOW value, TRIVIAL effort

Eight sites set `anisotropy` to a literal 4 or 8, with no
`renderer.capabilities.getMaxAnisotropy()` clamp. The `4`s
(`building.ts:237`, `decor.ts:3691`, `decor.ts:4698`, `scene.ts:7148`) are the
ones that matter — those textures are viewed at grazing angles (the carpet
comment at `building.ts:312` already identifies the problem and fixes it only
there). Centralise as `setAniso(t)` and clamp to device max.

### C5. Additional cheap atmosphere — MEDIUM value, LOW effort

- **Dust motes / light shafts** near the spot fixtures: one `Points` cloud with
  an additive sprite, ~2k points, one draw call. Enormous atmosphere-per-cost in
  a dark interior, and it sells the volumetric feel the lighting is aiming at.
- **A second, warmer PMREM env** for interior floors. Currently one env is
  PMREM'd from `buildCasinoEnv()` for the whole world including the night
  street. Swapping env per floor in `cullFloorLights` is nearly free and would
  noticeably warm the interiors.

---

## D. File splitting

The two god-files are the real long-term maintenance cost.

### D1. `scene.ts` — 7,522 lines, **272 methods on one class**

Method families (by line count): `misc` 150 methods/~3,425 lines, `step*` 37/~1,785,
`update*` 20/~612, `build*` 5/~453, `spawn*` 5/~296, `apply*` 7/~263, `set*` 17/~206.

`CasinoScene` owns rendering, input, camera, collision, NPCs, traffic, doors,
elevators, bathrooms, strippers, gambling-machine animation, fireworks, audio
routing and the nightclub. It cannot be split by inheritance without pain, but
it splits cleanly **by system**, using a shared context object:

```
scene/
  CasinoScene.ts        // renderer, composer, frame(), dispose, quality  (~800)
  systems/
    traffic.ts          // stepTraffic, stepCars, signals              (~600)
    npcs.ts             // spawnNpcs, stepNpcs, stepRoamers            (~700)
    strippers.ts        // stepStripper (396 lines alone), acts        (~900)
    machines.ts         // stepMachines, spinSlotReels, stepRoulette   (~600)
    elevators.ts        // updateElevatorSystem, stepDoors             (~400)
    bathrooms.ts        // stepBathrooms, stepPeeFx, stepDryerFx       (~450)
    camera.ts           // updateCamera (147), cinema push/shake       (~250)
    fx.ts               // fireworks, fountains, fires, spills, bills  (~500)
  textures.ts           // the ~12 canvas-texture factories at :6933+  (~400)
```

Each system module exports `step<System>(ctx, dt)` taking a narrow context
interface rather than the whole class. `frame()` stays the readable
orchestrator it already is. **Do this incrementally, one system per commit**,
running `python -m pytest -q` and the existing scene tests each time — a
big-bang split of a 7.5k-line live engine is how you lose a week.

### D2. `CasinoExperience.tsx` — 2,859 lines in a *single component*

Worst maintainability offender in the experience: 78 `useState`, 33 `useRef`,
24 `useEffect` in one function body.

```
CasinoExperience.tsx       // shell: scene mount, WS, routing        (~400)
hooks/
  useFloorSocket.ts        // WS connect/reconnect/snapshot            (~300)
  useCasinoScene.ts        // scene lifecycle + pose timer             (~200)
  useManagedTimeout.ts     // the A3 fix                               (~40)
ui/
  Hud.tsx                  // notice/toast/occupancy/floor/compass
  GraphicsPanel.tsx        // quality + brightness (SliderRow/SwatchRow live here)
  CustomizePanel.tsx       // avatar look
  ChatOverlay.tsx
  ElevatorPanel.tsx
  InWorldGames.tsx         // War / Baccarat felt UIs
```

This split is what makes **B4** real — memoised leaf components mean the 12 Hz
pose timer stops re-rendering the world.

### D3. `decor.ts` — 4,909 lines, 121 top-level functions

Already well-factored internally; it just needs partitioning by venue. Largest:
`buildStrip` 478, `buildRooftop` 267, `buildSafety` 201, `buildBank` 176,
`buildCourtyard` 144, `buildStreet` 141, `buildBathroom` 137.

```
decor/
  materials.ts    // the shared consts + caches (do this WITH fix A1)
  props.ts        // makePlant, makeSlotCabinet, small reusables
  interior.ts     // casino floor, VIP pit, dance club, bathrooms
  strip.ts        // buildStrip, facades, venues
  street.ts       // signals, crosswalks, lamps, traffic furniture
  rooftop.ts      // buildRooftop, sky bar
  safety.ts       // buildSafety — alarms, exit signs, wayfinding
```

Splitting `materials.ts` out first is the natural companion to A1: it puts every
shared resource in one file where the "must be tagged `shared`" rule is
self-evident and the new test has an obvious target.

---

## Suggested order

Sequenced so the highest-value, lowest-risk items land first and nothing depends
on a refactor that hasn't happened yet.

| # | Item | Value | Effort | Risk | Status |
|---|---|---|---|---|---|
| 1 | **C1** SMAA — the scene has no AA today | ★★★★★ | XS | none | **done** `02e7cd4` |
| 2 | **B2** player-following shadow frustum | ★★★★★ | S | none | **done** `738b475` |
| 3 | **A1** tag shared resources + guard test | ★★★★ | S | none | **done** `3f028b6` |
| 4 | **A2/A3** pbr-idle unsubscribe, managed timeouts | ★★★ | S | none | **done** `6b91334` |
| 5 | **C2** AgX A/B behind the Graphics toggle | ★★★★ | S | needs colour re-tune | **done** `209c35d` |
| 6 | **D3** split `decor/materials.ts` out | ★★★ | S | none | **done** `8b7d998` |
| 7 | **B1** InstancedMesh for repeated props | ★★★★★ | M | verify per prop type | open |
| 8 | **C5** dust motes + per-floor env | ★★★ | S | none | open |
| 9 | **D1/D2** system + component splits | ★★★★ | L | do incrementally | seam laid `62ceda8` |
| 10 | **C3/B5/B3/C4** selective bloom, alphaTest, scratch vectors, aniso | ★★ | M | none | open |

Items 1–6 shipped 2026-07-24. Antialiasing and sharp shadows alone change how
the whole experience reads. Items 7 and 9 are the structural investments.

Also shipped alongside: pass disposal in `CasinoScene.dispose()` (three's
`EffectComposer.dispose()` never touches the passes you add), and a 50% cut to
the crosswalk APS audio.

---

## Batch 2 — status (2026-07-24)

| Item | Status |
|---|---|
| **B1** InstancedMesh for repeated props | **done** `74ca5f1` |
| **C5a** dust motes | **done** `bbb7854` |
| **C4** anisotropy clamp + shadow bias re-tune | **done** `9c13a5d` |
| **D3** decor.ts → `decor/` package (19 modules, acyclic) | **done** `cb0db78`, `b20a1be` |
| **D2** Graphics + Customize panels → `ui/` | **done** `7eedcbc` |
| **B5** alphaTest cutouts | **dropped** — see below |
| **B3** scratch vectors | **dropped** — see below |
| **C5b** per-location env map | **done** `70e4541` |
| **C3** selective bloom | **done** `8950125` |
| **D1** CasinoScene.ts system split | **done** `e4098f8`, `1e554df`, `e9e2514` |

### The CasinoExperience split

3,174 → **1,950** lines. What came out:

    hooks/useInWorldGames.ts  636   every at-the-felt game + its state
    ui/FeltHud.tsx            262   the felt HUD (shared table + single player)
    ui/SubstanceMenus.tsx     180   drinks, dealer, medbay, chaos toast
    ui/GraphicsPanel.tsx      157   quality settings
    ui/CustomizePanel.tsx     128   avatar customiser
    ui/KartHud.tsx            104   kart prompt, telemetry, race board
    inWorldConstants.ts        26   game option tables
    hooks/useManagedTimeout.ts 31   unmount-safe setTimeout

Boundaries came from dependency analysis, not the section comments — those stop
matching reality past the blackjack block. Every `ui/` component is memo'd, which
is the point beyond file size: each used to re-render on every 12 Hz floor
snapshot just by sharing a component body with the HUD.

**Method note.** Qualifying free identifiers with the props object was done by
regex, and it ran inside string literals too — silently rewriting twelve
`className="ce-race-*"` values in KartHud. It typechecks; the styling just stops
applying. Every extracted component's `ce-*` class names are now resolved against
`casino_experience.css` as a check. Three don't resolve (`ce-bath-prompt`,
`ce-np-text`, `ce-vice-prompt`) but they predate this work.

**What's left, and why it stops here.** ~1,350 lines of logic (strip club,
karting, bathroom, alarm, chat, elevator, the 77-line socket) plus ~600 lines of
proximity-prompt JSX. The ratios have turned: the socket needs 11 dependencies
for 77 lines, and the prompt HUD would need ~25 props. That's the point where
prop-threading costs more than it returns — going further wants a context, which
is a design change rather than a move.

Also spotted: `subMenu` has a `"safety"` member with no JSX branch anywhere,
while `purchaseSafetyItem` is still wired up. Either the menu was lost or it's
reachable another way. Worth a look.

### The CasinoScene split

`scene.ts` was 7,683 lines / 272 methods. `CasinoScene.ts` is now **3,450**, with
nine system modules under `scene/systems/`:

    stripclub 1383   npcs 654   bathrooms 437   machines 395   traffic 377
    fx 209   elevators 209   camera 202   karting 186

Systems are **free functions over the scene** (`stepTraffic(sc, dt)`), not
methods. That's what makes the split possible at all: the alternative is a
hand-written context interface listing most of 202 fields. The cost is that class
members lose `private` and become package-internal, which is documented on the
class. Methods reachable from outside `scene/` keep a one-line delegator, so the
public surface — and `CasinoExperience.tsx` — is unchanged.

`npcs` and `stripclub` still import each other (shared pose/jiggle helpers).
Verified safe: no module-level initializer reads across it, and ES modules hoist
function declarations. Worth breaking if either module grows more shared
helpers; not worth churn today.

### Dropped after checking them properly

**B5 (alphaTest).** I costed this off a count of `transparent: true` without
looking at what those materials were. Checked: nearly all are genuine
translucency — glass, water, additive glows, opacity < 1 — not cutouts. The real
cutouts (CSM faceplates) already use `alphaTest`. Maybe 3 single-mesh signs
qualify, worth ~2 draw calls. Not worth the risk.

**B3 (scratch vectors).** The earlier micro-GC pass already covered the hot
paths. Of 5 remaining `new THREE.Vector3` calls in `step*` methods, 3 fire only
on a spill event and 2 only while actively peeing. Nothing per-frame.

### Resolved after being deferred

**C5b (per-location env map) — shipped.** The blocker was real: there was no
reliable indoor/outdoor signal, and a hand-maintained room list would rot as the
casino gets extended. Fixed by adding the signal rather than working around it —
`RoomSpec.outdoor`, deliberately separate from the structural `open` flag, plus
`insideVenueInterior()` for the windowless venues that sit outside the ROOMS grid.
`outdoorRooms.test.ts` guards the flags so the drift concern doesn't come back.

Note it ended up per-*location*, not per-floor: floor 0 spans both the gaming
hall and the open plaza, so a per-floor swap was never going to be right.

**C3 (selective bloom) — shipped, and the revised cost held.** three's own
approach (darken every non-bloom material, render the scene again at full res,
restore) really is unaffordable here. What shipped renders three quarter-res
passes instead: a colour-masked depth pass so emitters can be occluded by walls,
the emitters alone, then a separable blur added back.

Two non-obvious requirements surfaced while building it, both of which produce
convincing-looking output when skipped:
  - without the depth prepass, neon blooms *through* walls;
  - using an `overrideMaterial` for that prepass forces `depthWrite` on for
    everything, so dust motes, strobe cones, flames and glass start occluding
    the neon behind them. Masking colour writes via `renderer.state` keeps each
    material's own depth behaviour.

---

## Batch 2 — original proposal

Ordered by payoff. The honest read on where this stops being worth it is at the
bottom.

### Tier 1 — real, visible payoff

**B1. InstancedMesh for repeated props** *(carried over — still the biggest
single win available)*
Zero instancing in the experience today. `mergeSceneStatics` duplicates vertex
data once per copy; with 192 stations plus hundreds of chairs, stools, lamp
poles and signal heads this is the largest block of resident GPU memory and a
large slice of build time. One `InstancedMesh` per prop type: same draw calls,
1× geometry instead of N×, no clone/merge pass. Migrate one prop type per
commit against the perf overlay's draw-call counter.

**C3. Selective bloom.** The single global bloom runs at threshold 0.92,
deliberately high so skin and bright reflective surfaces don't glow — a
threshold doing a job a layer mask should do. Put true emitters on a bloom
layer and the threshold can drop a long way, so neon gets a real halo while
everything else stays clean. Pairs naturally with AgX (item 5): both are about
letting the neon actually read as neon.

**C5a. Dust motes.** One additive `Points` cloud (~2k points, one draw call)
near the spot fixtures. Enormous atmosphere-per-cost in a dark interior, and it
sells the volumetric feel the lighting is already reaching for.

**D1/D2. Continue the splits.** `scene/CasinoScene.ts` is still 7.1k lines and
272 methods; `CasinoExperience.tsx` is still 2.9k lines in one component. The
seam is laid (`scene/index.ts` re-exports, so importers never move) — the
remaining work is one system per commit: traffic, npcs, strippers, machines,
elevators, bathrooms, camera, fx. The component split is what makes B4 real:
memoised leaves mean the 12 Hz pose timer stops re-rendering the world.

### Tier 2 — worth doing, smaller returns

- **C5b. Per-floor environment map.** One PMREM env currently covers the whole
  world including the night street; a warmer interior env swapped in
  `cullFloorLights` is nearly free.
- **B5. `alphaTest` instead of `transparent`** on the cutout materials (signage,
  foliage, grilles) so they become opaque and mergeable — the codebase already
  uses this trick for CSM faceplates.
- **B3/C4.** Scratch vectors in the remaining `step*` allocators; centralise
  anisotropy behind a `setAniso()` clamped to device max (four sites still
  hardcode 4 on grazing-angle textures).
- **Shadow bias re-tune.** Now that texel density is ~5× tighter, the
  `-0.0004` bias was tuned for the old blurry map and can likely come down,
  tightening contact further. Needs eyes on it, not a calculation.

### Tier 3 — diminishing returns starts here

Below this line the cost/benefit inverts, and I'd want a specific reason before
picking any of it up:

- **SSR / planar reflections** on the marble walkway. `SSRPass` is one of the
  most expensive passes in three, and this scene is already fill-bound. A
  planar probe for the walkway ring alone would be cheaper but is a lot of
  machinery for one surface.
- **Avatar LOD.** Real work (rigged meshes, skinning), and `decorCull` plus the
  existing distance culls already handle the pathological cases.
- **Texture atlasing** the ~12 small canvas textures. Saves a handful of binds;
  unmeasurable next to everything above.
- **Baked vertex-colour AO** for merged statics as a cheap fake-AO on the Low
  preset. Plausible, but it's a whole bake pipeline for one preset tier.
- **Light-count reduction** by baking small point lights into emissive. Touches
  the look everywhere for a modest shader-cost win — high risk of regressing
  carefully tuned lighting.

**Where this ends.** After Tier 1, the remaining *performance* headroom is
mostly sub-millisecond, and the remaining *visual* wins get progressively more
invasive relative to what they return. The file splits are the exception — they
never stop paying off, but that's maintainability, not frames. My honest read:
finish Tier 1, cherry-pick from Tier 2, and treat Tier 3 as "only if a specific
problem shows up in profiling."
