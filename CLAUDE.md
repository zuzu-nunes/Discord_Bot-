# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) and other AI agents working with this repository.

## Commands

```bash
pip install -r requirements.txt      # Install dependencies
python main.py                       # Run bot (needs .env with DISCORD_TOKEN / DEV_DISCORD_TOKEN)
python -m pytest -q                  # Run all tests
python -m pytest -q tests/test_X.py  # Run a single test file
```

FFmpeg must be on PATH for music playback. Deployment: see `docs/DEPLOY_GUIDE.md`.

## Architecture

Python Discord bot (discord.py 2.7.1) with JSON-file persistence (no database). `DEBUG_MODE` in `main.py` controls token and prefix (`!!` debug, `!` prod).

**Cogs** (load order matters — leaderboard must load before casino/trivia/rpg):
- `cogs/leaderboard.py` — Economy, social score, shop/inventory, admin, channel enforcement, audit/refund, insult (LLM)
- `cogs/casino.py` — Gambling command handlers (thin facade). Delegates to Leaderboard via `self.lb`.
- `cogs/trivia.py` — Trivia state machine (streaks, cooldowns, steal phase). Delegates via `self.lb`.
- `cogs/music.py` — yt-dlp + FFmpeg playback, queue, now-playing UI, idle disconnect
- `cogs/radio.py` — GTA-style endless radio stations (`!radio`). Seed GTA V/IV + Saints Row 2/The Third stations resolve full-station mixes via yt-dlp search (cached in `data/radio_stations.json`); custom stations import from YouTube playlists. Shares the voice client with Music: `Music._enqueue_single_track`/`_stop` call `Radio.release_voice_for_music()`; radio silences the music queue via the `_seeking` guard. Seed lineup lives in `utils/radio_stations.py` — adding a new game means adding its label to `GAME_ORDER`/`GAME_COLOURS` in `cogs/radio.py` too, or its stations won't show in `!radio list`.
  - A session is **not** bound to a command `ctx`: `RadioSession.origin` is a real `ctx` from chat or a `Music._ExternalPlaybackCtx(guild, channel, prefix)` from the Activity, and the after-callbacks / chapter watcher read it off the session. Both entry points funnel through `start_station()` / `stop_station()`.
  - The radio has its **own presence sounds**, not the music jingles: `RADIO_TUNE_SOUND_PATH` (a dial sweep, played non-blocking so it covers the yt-dlp resolve, cut short by `_stop_presence_sound` when the station starts) and `RADIO_OFF_SOUND_PATH` (played *blocking* before `_schedule_disconnect`, because the idle timer treats a playing voice client as still busy). Both constants live in `cogs/music.py`. `_play_station_track` therefore asks `Music._is_idle(vc)`, not `vc.is_playing()` — otherwise the radio's own sweep reads as "someone stole the voice client" and aborts the broadcast.
  - Activity surface: `stations_payload()` / `state_for(guild)` / `tune_external(member, query)` / `off_external(guild)`. The on-air payload is folded into `/api/music/state` as `radio` (one poll covers queue + radio), and `/api/music/control` with `stop` routes to `off_external` — a bare `vc.stop()` just makes the radio re-tune itself.
- `cogs/rpg.py` — AI-generated quests (Ollama/Gemini), RPG shop. Delegates via `self.lb`.
- `cogs/xtreme_holdem.py` — Xtreme Hold'em command, lobby/table lifecycle, persistent tables with continue system
- `cogs/poker.py` — Texas Hold'em via `treys`, state machine with turn timers
- `cogs/lottery.py` — Daily lottery draws, multi-channel announcements
  - **A `tasks.loop(time=...)` only fires while the process is alive.** Every 8 PM ET that passes during downtime is a draw that never happened, and each one silently cost a `LOTTERY_DAILY_INJECTION` *and* a `rollover_count` increment — which is what kept the must-be-won guarantee (`LOTTERY_MUST_WIN_ROLLOVERS`) from ever firing. `last_draw_date` (ET, ISO) is stamped by `_run_draw`, and `catch_up_missed_draws()` runs from `before_daily_draw` to credit the gap (capped at `MAX_CATCHUP_NIGHTS`). It credits pot + rollovers only — **tickets are never resolved retroactively**. Any new early-return in `daily_draw` must leave `last_draw_date` alone so the next boot reclaims that night.
  - Jackpot odds are a real 1-in-`LOTTERY_NUMBER_SPACE` exact match: use `jackpot_chance()` / `format_jackpot_chance()`. Never reintroduce a "share of tickets × 1/N" formula — that's independent of how many tickets you bought.
  - **You must not be able to BUY the jackpot.** Quick Picks inside one order are drawn without replacement, so an order the size of the number space *is* the number space — a guaranteed win. At the old 5 digits that was 10M Bucks outright, or ~1M via the 10× `lotto_boost` (which multiplies the batch), against a 21M pot. Two independent defences now: `LOTTERY_DIGITS = 7` (10M combinations, a billion Bucks to cover) and `LOTTERY_MAX_TICKETS_PER_DRAW = 1000` per player per draw. The cap is checked **before any money moves**, counted against tickets **already held** (`_ticket_allowance`), and applied **after** the boost multiplier — all three matter, and it must be enforced on both buy paths (`!buyticket` and `/api/lottery/buy`).
  - `compute_draw` derives the exact-match depth from `len(winning_number)`, not a constant — it hardcoded 5, so widening the Quick Pick sent jackpot tickets down the consolation branch and `KeyError`d on a missing tier. `LOTTERY_CONSOLATION_PRIZES` must cover depths `1..DIGITS-1` and must NOT contain `DIGITS` (that's the jackpot); `test_lottery_edge.py::TestConsolationTiersMatchTheWidth` pins it.
  - Widening `LOTTERY_DIGITS` re-issues in-flight tickets (`_migrate_ticket_width`) — suffix matching compares trailing digits, so a narrow ticket left in the pot could never reach the jackpot depth while still having cost full price.
  - **Widening the space moves the economy, not just the exploit.** Jackpot EV per ticket is `pot / NUMBER_SPACE`, so 5→7 digits cut it 100×: the game went from ~+126% player edge at a 21M pot to a ~72% house edge, and an organic jackpot is now a ~1-in-10M shot that will realistically only pay via the must-be-won rolldown (`LOTTERY_MUST_WIN_ROLLOVERS`, now 10 nights). If it needs re-tuning the dials are `LOTTERY_MUST_WIN_ROLLOVERS` (payout cadence), `LOTTERY_DIGITS`, and the consolation table — in that order.
  - The `lotto_boost` 10× buys **distinct** Quick Picks. Duplicating one number does nothing for the jackpot (the draw dedupes exact winners by user); it only inflated consolation payouts.
  - Unlike every other feature, this cog owns its own JSON. `save_data()` is atomic (temp + `os.replace`, keeps a `.bak`) and **must not raise** — an `OSError` escaping the draw loop is in discord.py's retryable set and would re-run the whole draw. Both loops have `.error` handlers that `restart()`.
  - The Activity's pot must stay live: `useLotteryState` (`activity/src/screens/useLotteryState.ts`) polls and re-polls across the draw boundary. Fetch-on-mount leaves the main menu advertising a jackpot that's already been won.
  - **Promotions.** Half price on Sunday/Monday ET (`current_ticket_price()` — never charge `data["ticket_price"]` directly; the draw still scales prizes off the full base price) and **Free Ticket Sunday**: every non-bot member of a guild with a lottery channel is auto-enrolled with one free Quick Pick, no claim step. `promo_state()` is the single source for both, shared by the embeds and `/api/lottery`. `grant_free_tickets()` is intentionally called from three places (the Sunday 10 AM loop, cog startup, and defensively from `_run_draw`) and is idempotent per draw via `last_free_ticket_date` — one scheduled loop is exactly what downtime ate before. The draw-time caller **must** pass `for_date`: at 8 PM sharp `next_draw_date()` has already rolled to tomorrow. Announcement is channel-only — no DMs, by request.
- `cogs/enforcement.py` — Nickname enforcement (rename tokens), periodic checks, enforcement audit log
- `cogs/overwatch.py` — Overwatch info cog (hero lookup, meta stats, maps, player profiles, counters, quiz). Uses OverFast API via `utils/overwatch_api.py`.
- `cogs/activity_api.py` — Opt-in aiohttp web server for the Discord Activity (embedded web app). Wraps `Leaderboard`/`Economy` for the `activity/` client. Only starts when `ACTIVITY_API_SECRET` is set. See `docs/DISCORD_ACTIVITY_PLAN.md` and `activity/` (Vite+React client).
- `cogs/assistant.py` — Summon-only roast/chat assistant (`!ai`, `!roast`, `!forgetme`, @mention). Gated to allowed channels via Leaderboard helper. LLM via `utils/llm.generate_chat`, memory via `utils/assistant_memory.AssistantMemory`.

**Overwatch utility modules:**
- `utils/overwatch_api.py` — `OverwatchAPI` async client with `TTLCache` for OverFast API
- `utils/overwatch_embeds.py` — All embed builder functions for OW commands
- `utils/overwatch_constants.py` — Colors, hero aliases, stat helpers, `resolve_hero()`

**Casino view modules** (extracted from `cogs/casino.py`, imported via `cogs/casino_views/__init__.py`):
- `cogs/casino_views/complex_games.py` — `BlackjackView`
- `cogs/casino_views/quick_games.py` — `HighLowView`, `PickDoorView`, `BaccaratBetView`
- `cogs/casino_views/skill_views.py` — `HorseRaceView`, `MinesView`, `HangmanView`, `ScratchCardView`, `mines_multiplier()`
- `cogs/casino_views/poker_views.py` — `VideoPokerView`, `PaiGowView`
- `cogs/casino_views/coinflip_view.py` — `CoinFlipView`
- `cogs/casino_views/xtreme_holdem_views.py` — `XtremeHoldemJoinModal`, `XtremeHoldemLobbyView`, `XtremeHoldemTableView`, `XtremeHoldemContinueView`, `XtremeHoldemContinueJoinModal`, `XtremeHoldemView`
- `cogs/casino_views/duel_view.py` — `DuelView` (PvP best-of-3 high card)
- `cogs/casino_views/wordle_view.py` — `WordleView`, `WordleGuessModal` (daily word puzzle)
- `cogs/casino_views/play_again_view.py` — `PlayAgainView` (reusable replay button)

**Casino logic modules** (pure functions extracted from `cogs/casino.py`):
- `utils/casino_logic/cards.py` — `calculate_bj_score`, `format_hand`, `calculate_baccarat_score`
- `utils/casino_logic/poker_hands.py` — `evaluate_holdem_hand`, `evaluate_paigow_low`, `set_paigow_house_way`, `evaluate_three_card_hand`, `evaluate_video_poker_hand`, `evaluate_deuces_wild_hand`, `evaluate_bonus_poker_hand`
- `utils/casino_logic/side_bets.py` — `evaluate_hole_card_bonus`, `flop_qualifies_for_spin`, `hole_cards_are_pair`
- `utils/casino_logic/models.py` — `TablePlayerState`
- `utils/scratch_game.py` — Activity scratch card engine: `tier_catalogue()`, `play(tier, bet)` — wraps scratch_math grid generators; pure logic (no balances/buffs)
- `utils/video_poker_game.py` — Activity video poker engine: `deal()`, `draw()`, `double_or_nothing()` — three variants (Jacks/Better, Deuces Wild, Bonus Poker); pure logic reusing casino_logic evaluators
- `utils/marble_game.py` — Activity Marble Race: server-side 3D rigid-body physics. Courses are a **graph** of pieces (`piece["next"]`), so they FORK into two routes that rejoin; piece kinds are `tube` (with `r2` taper, `steep`/`catch`/`branch`/`finish` flags), `funnel` and `pool`. `simulate()` is 3-5s of pure Python — call it via `asyncio.to_thread`, never on the event loop. Client renders `course_geometry()` + `paths()` + `finish_times()`; it decides nothing. Four traps, each of which cost a round of debugging:
  - **Wide→narrow joins must line the FLOORS up (or taper), not the axes.** Marbles ride the floor of a wide piece, so an axis-aligned narrow mouth sits metres over their heads and they sail past it into the void.
  - **A hand-off must `_seat_into` the new piece.** A successor accepted via the wide-bore tolerance can be *outside* the narrow piece it was just assigned to; ordinary containment then rejects it every step and it falls through the world forever.
  - **`yaw_rate_deg` is degrees per METRE** — turn radius is `180/(pi*rate)`. 60 is a 0.95m radius, i.e. the chute coiling around an axis thinner than itself. `MAX_YAW_RATE` clamps it; keep sweeping turns at 2-5.
  - **Nothing may slope uphill.** Any marble arriving slow rolls back into the dip and parks there for the rest of the race.
  - `_rescue`/`_unstick` are backstops that should never fire (real money rides on the result); if a sweep shows them firing, the geometry is wrong. `tests/test_marble_game.py` asserts no piece interpenetrates another and the finish sits in clear ground.
  - **Two tiers.** `STANDARD_COURSES` run ~1000-1260m and ~55s to the last marble over the line; `MEGA_COURSES` (`odyssey`/`spiral`/`labyrinth`/`skyfall`) run ~1900-2400m and ~113s — deliberately about double, which `test_a_mega_race_lasts_about_twice_a_standard_one` pins. Both are in the random pool, so a real race can land on either; `course_tier()` and the `tier` field in `course_geometry()` are what the client labels it with. Time is NOT proportional to length — helixes and funnels buy far more seconds per metre than forks or jumps do, so lengthen a course with coils if you want it slower.
  - **To make a course longer, grow it DOWNWARD.** `helix()`, `drop_shaft()` and `funnel()` add track in a footprint barely wider than the bore; straights, `jump()` troughs and `fork()` branches eat map, and a course that grows outward folds back over itself and trips the interpenetration test. Courses run ~1000-1250m / ~60s (they were ~450m / ~25s); `test_courses_do_not_sprawl_off_the_map` is the guard on the footprint. `helix(turns, pitch, spin)` picks its own length from the turn rate and flattens the coil if a turn wouldn't clear the one above it.
  - **Free cam** (`C`, or the 🎥 button): an ORBIT, never a fly-cam — the camera always has a focus point that tracks the pack until you pan off it (`WASD`/`Q`/`E`) and `R` snaps it back, so "lost somewhere in a kilometre of course" isn't a reachable state. `MarbleScene.setFreeCam()` seeds the orbit from wherever the auto camera currently is so the view never jumps, and toggling back clears `_camReady` so the auto camera re-seats instead of lerping across the map. `freeCamRef` in `MarbleRace.tsx` exists because the scene-mount effect must not re-run (and rebuild the whole track) on a camera-mode change.
  - Race length feeds two budgets: the one-shot course payload is ~400-600KB (which is why `RENDER_FPS` is 24, and `MEGA_RENDER_FPS` only 16 — the client lerps between frames, so the rate buys payload, not smoothness), and `MARBLE_COUNTDOWN` has to cover that transfer plus a kilometre of client-side tube meshing before playback starts. `MAX_RACE_SECONDS` is a stuck-marble backstop, not a target.
  - **A new race means a new course, so the scene must be REBUILT, not resynced.** `MarbleScene` builds its track, spine, finish gate and marbles once in the constructor; `resync()` only swaps playback data. Reusing a scene across races therefore renders the *previous* course while playing the current one's paths — marbles running down an invisible track. `MarbleRace.tsx` keys this on `start_at` via `builtForRef`. It bites in admin test mode (racing → over → racing with the canvas still mounted); the normal lobby flow unmounts in between and hides it.
  - **Restart the bot after touching `utils/marble_game.py`.** Courses are generated server-side and Python doesn't hot-reload, so a running dev bot serves the courses it started with while Vite hot-reloads the client's labels around them — which reads as "the change did nothing".

- `utils/apologies_game.py` — Activity **Apologies** engine (a Sorry!-style race, 2-4 players, ante pot to the winner). Pure logic; the room/money live in `cogs/activity_api.py` (`/ws/apologies`, `_ap_*` helpers) and follow the ante-pot template (`_party_settle_shares` / `_party_forfeit` / `_mp_reconnect`).
  - **The engine enumerates every legal move; the client only ever echoes back a move `id`.** `play()` re-enumerates before matching, so an id that isn't currently legal is rejected — the client decides nothing, which is what keeps a wagered game honest. Each move also carries `effects` (final destination *after* any slide, plus who gets bumped) purely so the UI can preview it.
  - **Board geometry is defined twice and must agree**: the server owns track indices 0..59 in four 15-square quadrants (`START_EXIT[c] = 15c+4`, `HOME_ENTRY[c] = START_EXIT[c]-2`); `activity/src/games/apologies/geometry.ts` owns only *where a square is drawn*, on the perimeter of a 16x16 grid (which is exactly 60 cells, one quadrant per edge). Inside-the-ring furniture is defined once for colour 0 and rotated — a quarter turn is `(r,c) -> (c, 15-r)`, and the track walk is rotationally symmetric, so there are no per-colour special cases.
  - A pawn's journey is **64 steps** (58 track + 5 safety + 1 into Home) and Home needs an **exact count** — overshoots are illegal, not truncated. Slides fire on *any* landing (normal move, backward, Sorry!, either half of an 11-swap) and sweep **every** pawn on the chute including the slider's own; that self-bump is real Sorry! and the move preview tags it, so don't "fix" it.
  - **Game length is the design constraint, not the rules.** 4 players × 4 pawns runs ~190 moves (~20 min with a wager locked up), so the host may pick 2/3/4 pawns; 4 is the classic default. Pawn count is fixed at construction (it decides how many pawns each `seat()` creates), so changing it **rebuilds** the game and is lobby-only. A 45s turn clock with server-side `auto_play()` is what stops an AFK player stranding other people's money — the timer is keyed on `f"{turn}:{turns_taken}"` so draw+play share ONE deadline rather than getting 45s each.
  - Two rulings worth not re-deriving: drawing a **2 always grants another draw**, even when the 2 was unplayable (so `draw()`'s forfeit branch passes `extra_turn`), and Start/safety are sanctuaries — a pawn there can't be bumped, swapped, or hit by Sorry!.

**Casino Experience world styles** (`activity/src/games/casino_experience/`):
- `worldStyle.ts` — the `"vegas" | "anime"` flag, plus the machinery that recolours the world for it. A module-level flag (not a threaded parameter) because the decor package is ~20 modules of builders called in one pass, and the style is constant for the life of a scene — switching **rebuilds** the scene (`sceneEpoch` in `CasinoExperience.tsx` is the mount effect's only dependency).
  - `tintable(mat, animeHex)` wraps a shared-material declaration to register its anime colour; `applyStylePalette(style)` swaps between the recorded baselines. It also marks the material shared, so a `tintable(...)` declaration satisfies `sharedResources.test.ts` on its own.
  - `applyAnimeGrade(scene)` is the catch-all for materials declared *inside* builders (venue wall paint, carpets, asphalt) that can't be registered at module load. Runs after `buildWorld()`, before `mergeSceneStatics()`. **It reasons in sRGB explicitly** — three's working space is linear, where an ordinary dark wall colour has L≈0.02 and falls under any near-black cutoff, so a bare `getHSL()` silently no-ops on most of the world.
- `decor/anime.ts` — anime-only props: sakura trees, chōchin, torii, noren, kawara eaves, hip roofs, machiya shopfronts, stone lanterns, kakejiku scrolls, byōbu screens, zabuton. All `handAuthored(...)` so the grade leaves them alone.
- `animeInteriors.ts` — the interior SURFACES (tatami, shoji, plank ceiling, dark boards, nobedan stone, engawa boards, raked karesansui gravel, plus the `PLASTER_*` venue wall tones). A leaf module: `building.ts` and `decor/` already import each other, and that cycle must not be deepened. Each surface picks a **whole material** per style rather than swapping maps on a shared one — module singletons outlive the scene, so per-style mutation leaks between scenes. `WALL_MAT` is the one exception (referenced by identity in the merge pass); its map swap is keyed by style, because the set-once guard runs once per PAGE while the style changes under it.
  - `surfacePlane(w, d, tile, mat, up)` scales the **geometry's** UVs, never the texture's `repeat` — these materials are singletons shared by every surface using them, so one caller setting `repeat` retiles everyone else's floor. Same reason `pit.ts` has its own `tileUV()` for discs.
  - `rakedGravelTexture()` is drawn for a `RingGeometry` (whose UVs map the ring's bounding square to 0..1, so a circle in the texture is a circle in the world) and is deliberately **not** tileable.
- A material whose colour lives in a generated MAP (wainscot, marble) can't be `tintable()`d — multiplying a dark map by a pale colour only darkens, and a warm-tinted marble is still marble. Those need two materials. This is why the lobby patches, the walkway ring, the VIP medallion, the colonnade shafts and the bank floor each carry an explicit anime branch.
- **Floors laid OVER the building's floor bypass the style selector.** `building.ts`'s `interiorFloor()` only covers slabs it lays itself; `buildLobbyFloors`, the atrium walkway ring and the Nugget's upper-floor slab are separate meshes on top and each needed its own branch. When adding a floor patch anywhere, ask which of the two it is.
- `avatars.ts` `OUTFITS` indices are persisted per player and broadcast over the floor socket: **append only, never reorder**.
- **Canvas in Activity tests**: `activity/src/test/setup.ts` installs a no-op 2D context (jsdom defines `getContext` but returns null). Procedural texture builders can therefore be *called* in vitest, so the geometry around them is testable — but the textures come out blank. Nothing in vitest can check what a texture LOOKS like; put a scratch page on the dev server and eyeball it.
- **Anime mode is a RE-SKIN, never a re-layout — with ONE deliberate exception.** No collider, station, seat, room or kart waypoint moves; `makeStreetPalm`/`makePlant` swap their *contents* at the same anchor with the same footprint. Added props (torii, lanterns) get no colliders, so both styles walk identically.
  - **The exception is the boulevard** (`decor/mall.ts`): anime replaces the road with a pedestrian mall — no cars (`traffic.setupCars` returns early), no signals/crosswalks/road signs (all three builders return early), one stone plaza over road + both pavements, and a walkable stream down the old centreline with bridges at `BRIDGE_XS`. Colliders therefore DIFFER between styles here (sign posts gone, bank trees/lanterns added). Collision resolves per client, so nothing desyncs, but a remote player can appear to stand inside a lantern. Don't "fix" this back.
  - The stream has **no colliders at all** — it's an ankle-deep rill you wade, and its bridges are flat causeways, not arches, precisely because nothing there is solid.
  - `BRIDGE_XS` must keep x = ±11 and x = 0: those are the server's sidewalk-roamer crossings, and the cross-street mouth.
  - The server's roamer `wait` nodes were **removed in both styles** (`cogs/activity_api.py`) — world style is client-only, so the server can't vary routes by it, and a roamer waiting at an invisible kerb reads as a frozen NPC. `_SIGNAL_PHASES` / `_ped_walking` still run for the vegas lamps.
  - `crosswalkAudio.ts` is **silent in anime** (no crossing to signal). `activity/public/sounds/cuckoo.ogg` is now unreferenced.
- `stripShell()` in `decor/street.ts` is the choke point every street venue goes through — put per-venue anime dressing there, not in the five venue blocks.
- Kerbside greenery lives on the **kerb** side of each sidewalk (`NROW`/`SROW`), with `blocksDoor()` / `blocksSignal()` keep-outs. `DOOR_KEEPOUTS` must stay in sync with the `dc`/`doorW` args the venue blocks pass to `stripShell`.

**Utility modules** (data boundary — cogs must use these, never edit JSON directly):
- `utils/ServerLeaderboard.py` — User stats, currency, social score; writes behind `asyncio.Lock`
- `utils/GamblingAudit.py` — Audit log with O(1) ID lookup; auto-purges >31 days
- `utils/EnforcementAudit.py` — Enforcement action log with EF- prefixed IDs; auto-purges >31 days
- `utils/GameMgmt.py` — Per-game enable/disable state; `KNOWN_GAMES` is source of truth
- `utils/llm.py` — Local LLM abstraction (Ollama): quest generation, text generation, health checks, `generate_chat()` for multi-turn conversation with system prompt
- `utils/assistant_memory.py` — Mem0-backed per-user memory store for the roast assistant. Scoped by Discord user_id; uses Ollama LLM + `nomic-embed-text` embedder + local ChromaDB. Config in one place (`_MEM0_CONFIG`). Methods: `search`, `store`, `delete_all`. Requires `ollama pull nomic-embed-text`.
- `utils/achievements.py` — Achievement definitions, `AchievementManager`, milestone evaluation
- `utils/wordle_words.py` — Curated 5-letter word bank for daily Wordle
- `utils/minecraft_links.py` — JSON store mapping discord uid ↔ Minecraft UUID (`data/minecraft_links.json`), strictly one-to-one in both directions since money moves between the two identities. Owned by the **Economy** cog as `self.mc_links`; `!mclink` / `!mcunlink` manage it. Takes a UUID rather than a username on purpose — names change and are re-issued.
- `utils/mc_idempotency.py` — key → stored-response records for the Minecraft bridge (`data/mc_idempotency.json`, 72h). Compares a hash of the *meaningful* request fields, not raw bytes: the protocol doesn't guarantee stable JSON key ordering across retries.
- `utils/steam_links.py` — JSON store mapping discord uid → SteamID64 (`data/steam_links.json`). Owned by the Leaderboard cog as `self.steam_links`; shared with the Activity API via `self.lb`.
- `utils/steam_api.py` — Async Steam Web API client (`resolve` vanity→id64, `get_summary`, `get_owned_games`) with TTL cache. Owned by Leaderboard as `self.steam_api`. Needs `STEAM_API_KEY` (optional — `configured` flag; degrades cleanly). Powers `!steam` + the Custom Wheel shared-games feature.
- `utils/wheel_presets.py` — Per-user **saved Custom Wheels** (`data/wheel_presets.json`, 5 slots each). Owned by the ActivityAPI cog as `self.wheel_presets`. The wheel lobby is in-memory and dies when the last player leaves, so this store is the only thing that survives a restart — server-side rather than localStorage because Discord's embedded webview partitions/clears storage per client and a save on one device isn't "come back another day". Saving is open to anyone (a copy into their own private slots, and re-using a name **overwrites** that slot instead of consuming one); loading is wheelmaster-only and `find`/`delete` are always scoped by uid, so a guessed id can't reach someone else's save. Slot writes happen OUTSIDE `wheel_lock` (they touch JSON, like `shared_games`) and refresh only the caller — saved lists are private, so `_wheel_send_state` replaces the broadcast. `load_wheel` clears `room["spin"]` (the old target indexes the old items); the client drops its result banner on a null spin.
- **Wheel themes live in three places** — `ActivityAPI.WHEEL_THEMES`, `THEMES`/`THEME_ORDER` in `activity/src/games/custom_wheel/themes.ts`, and a `.cw-theme-<key>` CSS class. A key the server accepts but the client lacks renders an unstyled lobby, and saved wheels store a theme, so `test_wheel_theme_keys_match_the_client_palettes` asserts all three agree. Within one palette keep every segment on the **same side** of `text`'s lightness — the wheel paints all labels in that one color, so a palette mixing pale and near-black slices hides half of them (`themes.test.ts` guards this).
- `utils/build_meta.py` — Single source of truth for **bot version** + **lines of code**, shared by the `!loc`/`!host` commands and the Activity "About the Bot" page. The live container ships **without git**, so the image build stamps `build_info.json` (git commit + UTC build time + one-time LOC count) via `python -m utils.build_meta` in the `Containerfile`; `get_version_info()`/`format_version()`/`get_loc()` read that stamp at runtime (falling back to env vars, then live git in dev, then `"unknown"` — never raises). When changing the build, keep the `--build-arg GIT_COMMIT/GIT_BRANCH` flags in `rebuild.sh` + `docs/DEPLOY_GUIDE.md`.

## Key Contracts

- **Channel enforcement**: `Leaderboard._ensure_allowed_channel()` gates all game/music commands. Must be called at every command/button entry point.
- **Gambling flow**: Every gambling command must (1) `_ensure_allowed_channel`, (2) `_check_game_enabled(ctx, game_key)`, (3) update balance via `ServerLeaderboard`, (4) log via `GamblingAudit.record_result(...)`. The `game_key` must match across `_check_game_enabled`, `KNOWN_GAMES`, and audit log entries.
- **House profit exclusions**: Non-gambling audit entries (bank, shop, etc.) are excluded from `!house` via `GamblingAudit._NON_GAMBLING_KEYS`. When adding a new non-gambling `game_key` that logs to the audit, add it to that frozenset.
- **Concurrency**: All JSON writes use `asyncio.Lock`. Trivia is single-active-question global. Music queue/current_song are process-global; UI caches are per-guild.
- **Cross-cog access**: Casino, Trivia, RPG access Leaderboard helpers via `self.lb` (a property returning `bot.get_cog('Leaderboard')`).
- **Enforcement flow**: Rename tokens in Leaderboard's `!use` command call `Enforcement.register_rename()`. The Enforcement cog's background task checks every 2 hours for violations and deducts social score via `ServerLeaderboard.modify_social_score()`.
- **Shop buff state**: Per-user shop buff fields live in `entry["buffs"]` on the user record (`utils/ServerLeaderboard.py:DEFAULT_BUFFS`). Helpers: `get_buffs()`, `set_buff(**fields)`, `consume_immunity()`, `consume_inventory_item()`. All buff timers are unix timestamps; `0.0` = inactive. Curse and luck_charm are layered into `get_winnings_multiplier()`. Loan defaults are swept hourly by `_loan_default_loop` in the Leaderboard cog. The active Pandora's Pact event lives in-memory at `Leaderboard._active_pact`; read it via `Leaderboard.get_active_pact()`.
- **DM-allowed shop items**: `curse`, `heist`, `bounty` may be invoked via DM by passing a numeric user_id instead of a `@mention`. See `Leaderboard.DM_ALLOWED_USE_ITEMS` and the `_resolve_dm_target` helper.
- **Minecraft economy bridge**: `utils/mc_economy.py` implements the Open MCEconomic API (spec in the SUM mod repo, `docs/OPEN_MCECONOMIC_API_SPECIFICATION`), letting a Minecraft server treat this bot as the authority for player **bank accounts**. Mounted on the Activity API's app under `/api/economic/v1`; inert unless `MC_ECONOMY_SECRET` is set. The Minecraft wallet and the Discord wallet stay separate — only the bank is shared. **Minecraft money must never reach game stats**: audit entries use the `minecraft` key (in `_NON_GAMBLING_KEYS`), ledger entries use `minecraft_*` transaction types (invisible to every type-filtered aggregation in `cogs/economy.py`), and per-game win/loss counters are never touched. Setup: `docs/OPEN_MCECONOMIC_API_SETUP.tex`/`.pdf`. Architecture: `docs/MINECRAFT_ECONOMY.md`. `!mclink` / `!mcunlink` manage account links; `!mclink help` explains UUIDs.
- **Activity economy API**: `cogs/activity_api.py` runs in-process so it shares the single `ServerLeaderboard` lock (no cross-process race). Auth via `_resolve_user`: shared `ACTIVITY_API_SECRET` (trusted) **or** a validated Discord OAuth2 token (derives `user_id`, never trusts client-supplied ids for money). Activity games use the `visualxtremeholdem` / `visualpoker` / `drivingsim` game keys. Bank writes delegate to `Economy.deposit_funds()` / `withdraw_funds()`.
- **Reloading the Activity iframe is not free.** The Embedded App SDK posts exactly ONE handshake, from its constructor, and `ready()` then waits on the READY event with **no timeout and no retry anywhere in it** — so a handshake the Discord client doesn't answer hangs forever. That's the risk in any in-place `location.reload()` (what the "Update available" toast does): the client still has an RPC connection registered against this `frame_id` from before the reload. `readyWithHandshakeRetry` in `discord.ts` re-posts the handshake between bounded attempts, since re-posting is the one thing the SDK will never do for us. Consequences: `setupDiscord()` shares one in-flight boot and **discards a failed one** (a retry must not build a second `DiscordSDK` against the same frame), and a boot failure offers **Reconnect** (re-runs boot in place, `bootAttempt` in `App.tsx`) *before* Reload — a reload is what broke, so offering only that was a loop.
- **`index.html` must never be cached; `/assets/` should be cached forever.** It's the only unhashed file served and it names the hashed bundles, which a redeploy deletes — a cached copy boots into a blank frame asking for chunks that are gone. aiohttp sets **no `Cache-Control` at all** on `FileResponse`/`add_static`, leaving it to browser heuristics and Discord's proxy; `handle_index` now sends `no-store` and `_static_cache_middleware` pins `/assets/` as `immutable` (safe: the filename carries the content hash).
- **Standalone web (guest mode)**: the Activity is normally launched from Discord, but the public URL is reachable directly — where the Embedded App SDK can't run (it needs the `frame_id` query param the Discord client adds), which used to fail the boot with a raw SDK error. `isStandaloneWeb()` (`activity/src/discord.ts`) detects that case *before* any handshake is attempted and `App` shows `WebLanding` — a sign-in page whose "Sign in with Discord" is deliberately **disabled** (web OAuth isn't built) plus a "Skip sign-in" that calls `startGuestSession()`. A guest session is identity-free on purpose: empty `userId`, empty `accessToken`, `mock: false`, `guest: true`, and `authedFetch` sends **no** Authorization header for it, so only genuinely public routes (`/about`, `/version`) answer. The UI restriction is a courtesy, not the boundary — the API is, since every economy route resolves identity from a credential. Two lists must stay in sync: `GUEST_SCREENS` in `App.tsx` (enforces it; `renderScreen` falls back to Home) and `GUEST_TILE_KEYS` in `Home.tsx` (decides which tiles appear). Anything a guest can reach must be backed by an unauthenticated endpoint, and Home skips every personal fetch when `session.guest` — otherwise it's a 401 storm on a loop.
- **Activity session P&L** (`activity/src/sessionStats.ts`): a client-side ledger of the running session, fed from exactly ONE place — `WalletPill.apply()` hands every authoritative balance to `observeBalance(balance, screen)` and the difference from the previous observation is booked against that screen. That single hook is why the running total needs no per-game wiring, and why **new games get session tracking for free**; don't add a second feed. Consequences to keep straight: a `swing` is one balance movement, NOT a round (a game that debits a stake and credits a payout separately shows two), so never relabel it "rounds played"; `net` is exact. The reconciliation fetch fired by a screen change is attributed to the screen just *left*, so money settled on the way out (cashing a stack) lands on the game that settled it. State lives in `sessionStorage` minus the previous-balance baseline, which is deliberately **not** persisted — restoring it would turn a reload into one giant bogus swing. Screen names/classification come from `activity/src/gameTiles.ts` (`TILES` extracted out of `Home.tsx` so non-UI code can label a screen without importing the Home screen); `isWagerScreen()` is what separates gambling P&L from bank/shop movement in the panel.
- **Xtreme table bonus-wheel hold**: a hand that triggers a Spin/Bonus wheel owes that player ~4s of client-side animation, so `XtremeTable._showdown()` stamps `wheel_until` on every seat whose result triggered one and `can_deal()` refuses to start the next hand until they clear. `can_start()` deliberately ignores the hold (the betting controls stay up during it — only the deal waits). The client clears its own hold with a `wheeldone` message when its queue drains; the server's deadline is only the backstop for a client that crashed or was backgrounded, and `state_for` ships it as `wheel_wait: {names, ms}` so the button re-enables on its own. `_xt_start_hand` re-checks `can_deal()` because it deducts antes *before* calling `start_hand`.
- **Xtreme Hold'em tips**: every word of tip text lives in `utils/xtreme_tips.py` — ONE source for the prefix command, the Activity solo game and the Activity table, so advice can't drift between surfaces (`cogs/casino_views/xtreme_holdem_views.py` only re-exports it). Two rules: the generators must stay **deterministic** (phrasing variety is hashed off the cards via `_pick` — the MP state is re-broadcast on every table event and the live tip is recomputed each time, so `random` would make the box flicker), and the advice follows published Ultimate-Hold'em basic strategy (`preflop_action` / `flop_action` / `river_action`), which the showdown "Decision check" line also grades the played line against. **A committed tip is sticky**: `XtremeTable.decide()` stamps `locked_tip`/`locked_tip_stage` on the seat for `play` and `fold` *before* `_advance()` runs, and `tip_for(pid)` hands that back for the rest of the hand while the table walks on to the next ante stage. It lives on the seat, not the client, because the state is re-broadcast on reconnect (`_mp_reconnect`) and a client-side freeze wouldn't survive it. `start_hand()` clears it.

## Adding a New Game

1. Add key + display name to `KNOWN_GAMES` in `utils/GameMgmt.py`
2. Add default state to `DEFAULT_STATES` in the same file
3. Update `data/game_states.json` with the new key
4. Gate command with `_check_game_enabled(ctx, game_key)` after `_ensure_allowed_channel`
5. Add to `_build_default_game_stats()` in `utils/ServerLeaderboard.py`
6. Add to `game_display_names` in the `rank` command and `game_emojis` in `_render_audit_summary` (both in `cogs/leaderboard.py`)
7. Update `_casino_embed` in `HelpView` and `!cmdhelp` output

## Coding Patterns

- User-visible responses use embeds; plain text only for quick errors/status.
- Economy constants live in `utils/ServerLeaderboard.py` — reuse them, don't duplicate.
- Background work uses `bot.loop.create_task(...)`.
- New economy/social commands go in `cogs/leaderboard.py`; new gambling games in `cogs/casino.py`; new trivia modes in `cogs/trivia.py`.
- New music controls must update both `PlayerControls` and `QueueControls` view classes.
- Treat utility modules as the data boundary: mutate state only through their methods.
- **Casino import conventions**: Pure logic lives in `utils/casino_logic/`; view classes live in `cogs/casino_views/`. `cogs/casino.py` re-exports helper symbols (e.g. `calculate_bj_score`) for backward compatibility. Casino view modules must NOT import from `cogs.casino` at module level (circular import) — use `utils.casino_logic` directly, or local imports inside methods for `cogs.casino` constants like `HOLDEM_HAND_DISPLAY`.
- **Slash command limit reached**: Discord's 100-command limit for hybrid/slash commands is full. All new commands must use `@commands.command()` (prefix-only), not `@commands.hybrid_command()`.
- **Channel/admin config**: Default allowed channel IDs and admin IDs live in `utils/constants.py`. Runtime overrides are loaded from `data/config.json` and managed via `!config addchannel/removechannel/addadmin/removeadmin`.

## Testing

pytest with `asyncio_mode = auto`. Fixtures in `tests/conftest.py` stub Discord objects (`FakeInteraction`, `FakeMessage`, `FakeMember`). Write tests alongside significant features. Run `python -m pytest -q` before committing. See `docs/TESTING_GUIDE.md` for patterns and coverage details.

## Git Policy

- **Commits encouraged** — descriptive messages, commit as you work.
- **Never push to remote** — a human reviews and pushes all changes.
- **Only commit your own changes** — leave untracked/modified files you didn't touch alone.
- **Never commit JSON data files** — the entire `data/` directory is gitignored and contains live bot data.
- **Never commit changes to `DEBUG_MODE`** — leave the flag as-is regardless of task.

## Documentation Maintenance

**This optimized doc layout is intentional — maintain it to minimize agent context/token usage.**

- `CLAUDE.md` (this file) is the single source of truth for agents. Do not duplicate content in other doc files.
- `docs/OPEN_ISSUES.md` consolidates all remaining open items. Mark items `[x]` when fixed.
- `docs/archive/` holds completed checklists and plans — historical reference only.
- Detailed guides (`DEPLOY_GUIDE.md`, `TESTING_GUIDE.md`, `LOCAL_LLM_GUIDE.md`) live in `docs/` — read only when relevant.

**After making changes, always update:**
1. Help pages in `HelpView` (`cogs/leaderboard.py`: `_casino_embed`, `_economy_embed`, etc.)
2. `!cmdhelp` output if commands were added/changed/removed
3. `!buy help` / `!use help` embeds if shop items changed
4. `docs/OPEN_ISSUES.md` if you fixed or discovered issues

**When to read which doc:**
| You're working on... | Read... |
|---|---|
| Gambling / casino code | `docs/OPEN_ISSUES.md` (Security, Architecture sections) |
| Music cog | `docs/OPEN_ISSUES.md` (Performance section) |
| RPG / quest system | `docs/OPEN_ISSUES.md` (Security, Feature Gaps sections) |
| Bank / bonds / stocks | `docs/ECONOMY_GUIDE.md` |
| Enforcement / rename tokens | `docs/ENFORCEMENT_GUIDE.md` |
| Writing tests | `docs/TESTING_GUIDE.md` |
| Deployment / rebuild | `docs/DEPLOY_GUIDE.md` |
| Local LLM setup | `docs/LOCAL_LLM_GUIDE.md` |
| Shop items | `_build_buy_help_pages` (paginated) / `_build_use_help_embed` in `cogs/leaderboard.py` |
