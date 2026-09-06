# Open Issues

**Last updated:** 2026-08-12

All remaining unchecked items consolidated from the individual checklists. When you fix one, mark it `[x]` here and update the date above. Completed checklists have been archived to `docs/archive/`.

---

## Security

- [ ] **Unvalidated AI-generated JSON in RPG** — `cogs/rpg.py` merges Gemini/Ollama responses directly into quest data. Validate schema before writing. *(Deferred: RPG LLM backend still evolving.)*
- [ ] **No admin permission decorators** — Admin commands rely solely on config-based ID checks. Add `@commands.check()` decorators as defense-in-depth.
- [x] **Lottery quick-pick deduplication** — Both purchase paths now use `random.sample()` over the full 100,000 number space (`cogs/lottery.py` and the Activity's `/api/lottery/buy`), so a batch can't collide with itself. *(Fixed 2026-07-29.)*
- [ ] **No HTTPS/TLS validation on yt-dlp URLs** — Music cog passes user URLs to yt-dlp without scheme validation. Consider restricting to known domains.

## Architecture

- [x] **Lottery: draws silently lost to downtime** — `@tasks.loop(time=…)` only fires while the process is alive, and nothing reconciled afterwards. Live data showed `rollover_count: 9` across 52 nights (43 draws never ran), so the pot was ~21.5M short of its injections and the 14-night must-be-won guarantee had **never once fired** — hence "nobody ever wins". Added a persisted `last_draw_date` plus a boot-time `catch_up_missed_draws()` that credits the missed injections and rollovers (capped at `MAX_CATCHUP_NIGHTS`, tickets never resolved retroactively). *(Fixed 2026-07-29.)*
- [x] **Lottery: fabricated win odds** — `!lottery` / `!ticket` / the Activity all multiplied the holder's *share* of tickets by the dead `LOTTERY_WIN_ROLL_RANGE`, showing a single-ticket holder **3.333%** against real odds of **0.001%**, and the embed claimed the jackpot "hits roughly once a month". Replaced with `jackpot_chance()` (`1-(1-1/100000)^n`) and a guaranteed-payout countdown; the constant is gone. *(Fixed 2026-07-29.)*
- [x] **Lottery: the 10× multiplier did nothing** — It appended ten copies of the *same* number; identical tickets share one 1-in-100,000 chance and the draw dedupes exact winners by user, so the 50,000-Buck buff only boosted consolation prizes despite the shop promising "10 entries". Now buys ten distinct Quick Picks in both purchase paths. *(Fixed 2026-07-29.)*
- [x] **Lottery: non-atomic state writes / fatal load** — `open(…, 'w')` truncated before writing, and `json.load` had no error handling, so a crash mid-write made the cog fail to load and the bot booted with **no lottery at all**. Now atomic (temp + `os.replace`, `.bak` retained), tolerant on load, non-raising on save (an `OSError` escaping the draw loop is retryable in discord.py and would re-run the draw). Both loops gained `.error` handlers that `restart()`, and a winning draw aborts before mutating state if the Leaderboard cog is missing. *(Fixed 2026-07-29.)*
- [x] **Lottery: stale pot in the Activity** — Home and the Lottery screen fetched once on mount, so the jackpot went stale the moment anyone else bought in, and stayed stale through the nightly draw. Shared `useLotteryState` hook now polls and re-polls across the draw boundary. *(Fixed 2026-07-29.)*
- [ ] **Lottery: draw still gated on announcement channels** — `daily_draw` returns before `_run_draw` when no channel resolves (deleted channel, revoked perms, unavailable guild), so the pot doesn't grow that night. The catch-up above heals it on the next restart, but a long-running bot with a broken channel still stalls. State mutation should move into `_run_draw` with announcing best-effort.

- [x] **Casino help/registry drift for unfinished games** — Removed premature `threecardpoker` / `caribbeanstud` exposure from help, game toggles, and default stats until those commands actually ship. *(Fixed 2026-04-05.)*
- [x] **Xtreme Hold'em table could get stuck after folds/timeouts** — Fixed folded-player showdown handling, serialized settlement, deferred spin animations until after showdown, and guaranteed `_active_xtreme_players` cleanup on success, timeout, and resolution errors. *(Fixed 2026-04-05.)*
- [ ] **Split large cogs into submodules** — `cogs/leaderboard.py` (~4,338 lines) and `cogs/casino.py` (~7,123 lines) are still past comfortable review size. The casino split is partially done — `cogs/casino_views/` and `utils/casino_logic/` are extracted — remaining work is `cogs/leaderboard.py`. Historical plan at `docs/archive/COG_SPLIT_PLAN.md`.
- [ ] **Review ServerLeaderboard lock granularity** — Single lock for all operations is safe but coarse. Consider per-user or per-operation locks if contention becomes measurable.
- [ ] **RPG cog integration** — `cogs/rpg.py` is partially integrated. Needs proper channel enforcement, audit logging, and game management gating like other game cogs.

## Performance

- [x] **Casino Activity freezes / FPS thrash while walking** — Dynamic resolution flipped the internal pixel ratio near the fps threshold every frame; each change reallocated the whole post-stack (composer + GTAO + bloom mips), a GPU stall. Rewrote `stepDynRes` with a wide dead-band (~40–58 fps), once-per-second evaluation, and a settle cooldown so it can't thrash. Also added an in-experience **⚙️ Graphics** panel (Low/Medium/High presets + AO/bloom/shadows/dynamic-res toggles, persisted) so low-power machines can drop the expensive passes. *(Fixed 2026-06-27.)*
- [x] **Casino stair-crossing freeze (5s+)** — Floor changes swap the visible point-light set, re-keying every visible material's shader program; the one-shot 900ms prewarm lost the race to the first climb and was invalidated by async-streamed PBR maps (each landed map mints a new program key). Prewarm now warms nearest floors first and re-runs after the PBR streaming queue drains (shared LoadingManager); a corner "loading" spinner (onBusy) shows during warm-up. Walking shadow depth pass capped at 30 Hz. *(Fixed 2026-07-05.)*
- [x] **Casino static-geometry LOD** — merged statics now bucket windowless venue INTERIORS per region and the scene hides whole merged interiors beyond 45u (3 Hz cull); shells/roofs stay always-on. *(Done 2026-07-05, sweep round 4.)*
- [x] **Casino: raise the invisible room-light pool to fixture height** — pools moved from y≈5 to base+8.1 (fixture height) with decay-aware intensity/range compensation; speculars now align with visible fixtures. *(Done 2026-07-05.)*
- [x] **Casino: micro-GC hitches** — cullRoomLights literals, npcPickTarget ring-sampler Vector3s, and the per-frame kart input literal all use scratch objects now (maybeWinReaction's filter runs every 16-40s — left as-is). *(Done 2026-07-05.)*
- [ ] **Casino: avatar instancing / material atlas** — ~40 avatars × ~37 unmergeable meshes each is the remaining draw-call floor; a shared-atlas instanced build is the only structural win left. Needs its own dedicated pass with visual regression checks (touches outfit/nude/anatomy variants). Distance-based animation LOD (full ≤20u, 30 Hz to 38u, 15 Hz beyond) shipped 2026-07-05 (sweep round 4).
- [ ] **Backfill on every new user** — `seed_transactions_from_game_stats()` runs O(games) for every new user entry. Could batch or defer.
- [x] **yt-dlp extraction hangs** — Single-track `extract_info` now has a 60s timeout (logged when it fires; playlists already had 180s), and a mid-track playback error retries the same song once with a fresh extraction before skipping. FFmpeg stderr is captured to a temp file so playback errors log the real cause (the exception alone is just "exited with code 8" — the 403 only appears on stderr, which is also what the in-channel 403 alert now keys off). The image also ships `deno` so yt-dlp has a JS runtime for YouTube signature solving (without one it falls back to the ANDROID_VR client, which YouTube intermittently 403-blocks). *(Fixed 2026-08-12.)*
- [ ] **No caching of extracted URLs** — Each play command re-extracts the stream URL. A short-lived cache (5-10 min TTL) would speed up replays.
- [ ] **Audit log read/write scalability** — `server_gambling_log.json` grows unbounded (31-day purge). Full-file rewrite on every transaction. Consider append-only or chunked format.
- [ ] **Full-file rewrite on every leaderboard change** — `_save_data()` serializes the entire user database on every currency change. Consider batched/debounced writes.
- [ ] **Startup data loading** — All JSON files loaded synchronously at import time. Consider async loading in `cog_load()` hooks.
- [ ] **No connection pooling for yt-dlp** — Each extraction spawns a new process. A process pool could help on busy servers.
- [ ] **Casino Experience refresh (perf + graphics + file splits)** — 2026-07-24 audit found: no antialiasing pass at all (`antialias:false` with no SMAA to compensate), a ~11 cm/texel shadow frustum, zero `InstancedMesh` usage, 57 untagged module-level materials freed by `disposeGroup` on exit, and two god-files (`scene.ts` 7.5k lines / 272 methods, `CasinoExperience.tsx` 2.9k lines in one component). Full findings + sequenced work order in **`docs/CASINO_REFRESH_PLAN.md`**.

## Feature Gaps

- [ ] **RPG sell_item is skeletal** — `sell_item` command exists but inventory integration with leaderboard shop is incomplete.
- [ ] **Shop items not usable** — `SHOP_ITEMS` defined but many items have no `!use` implementation.
- [ ] **Poker state not persisted** — Bot crash mid-game loses all poker state. Players lose committed chips with no recovery.
- [ ] **Music queue not persisted** — Queue lost on restart. No resume after crash/reboot.
- [ ] **Crash recovery for games** — Checkpoint active game state (poker, trivia) to file for restore on restart.
- [ ] **Event/webhook logging** — Send important events (large wins, admin actions, errors) to a Discord webhook.
- [ ] **Equipment/inventory system** — RPG equipment integrated with shop.
- [ ] **Quest difficulty scaling** — Scale quest difficulty based on user level.
- [ ] **Quest history and completion tracking** — Track which quests users have completed.

## Activity ↔ Command Parity (review 2026-06-06)

Fixed in the 2026-06-06 parity sweep: winnings-buff multiplier now applies to all
activity settlements (was: none), per-game win/loss stats recorded, XH bonus
wheels animated, buff banners, pre-bet balance validation, trivia double-submit
glitch, theme background coverage, XH tips + open hands. Remaining gaps:

- [ ] **Generic `/economy/wager` + `/economy/settle` endpoints skip winnings buffs** — these client-driven endpoints (used by trusted activity flows) credit client-computed payouts with no `_get_winnings_multiplier` pass. Audit which games still use them (drivingsim?) and either migrate them to server-authoritative handlers or apply buffs at settle.
- [ ] **Curse consumption semantics differ (deliberately)** — prefix commands fetch the multiplier before the result, so a pending ☠️ curse burns on ANY gamble (even a loss); the activity only consumes it when there are winnings to void (`_apply_winnings_buffs` skips non-positive nets — also keeps admin refunds from eating curses). Player-favorable for the cursed; revisit if curse-dodging via the activity becomes a thing.
- [ ] **Push counts as a loss in activity game stats** — `_settle_simple` records `record_game_result(net > 0)`, so pushes increment losses. Commands are inconsistent per game (roulette: same; coinflip: records the raw flip). Consider a third "push" bucket if stats ever surface it.
- [ ] **`rank` / Profile display names for `visual*` game keys** — activity games now record win/loss stats, but verify `game_display_names` (rank command) and `game_emojis` (`_render_audit_summary`) in `cogs/leaderboard.py` cover all `visual*` keys so the new stats render with proper labels.
- [ ] **Achievements/milestones not evaluated on activity wins** — command games run `AchievementManager` milestone checks; activity settlements don't. Big-win/streak achievements are unreachable from the activity.
- [ ] **Multiplayer XH bonus wheels animate only for your own seat** — other players' triggered spins show as result chips, not theatre. Could broadcast a "wheel event" so the whole table watches each spin.
- [ ] **Multiplayer poker (visualpoker) applies no buffs — correct as-is** — PvP pot money, matches the prefix poker cog which also applies none. Documented so nobody "fixes" it into a money printer.

## Testing

- [ ] **Snapshot testing for embeds** — Future enhancement: snapshot tests for complex embed objects.

## Assistant / AI

- [ ] **Voice path (Phase 13 seam)** — `_build_reply(target, user_text) → str` seam added to `cogs/assistant.py`; calling it from a voice path requires voice channel join/leave logic and wiring `TTSBackend.synthesize()` → `discord.py PCMAudio`. TTS module lives at `/home/<you>/tts_module/`.
- [x] **mem0ai/chromadb not yet installed** — Packages installed; `nomic-embed-text` pulled. *(Fixed.)*
- [x] **Bot-speech polluting user memories** — `store()` call now passes only the user's message to Mem0, preventing assistant replies from being extracted as user facts. Memory store wiped clean on 2026-06-03. *(Fixed.)*
- [x] **No in-session conversation history** — Added per-user history deque (10 messages / 5 exchanges) in `AssistantMemory`. Prepended to chat_messages before every Ollama call. *(Fixed.)*
- [x] **`generate_chat()` missing num_ctx / num_predict** — Added `num_ctx=8192, num_predict=500` defaults; callers can override via `options=` kwarg. *(Fixed.)*
- [ ] **Memory degrades on model change** — Swapping `OLLAMA_MODEL` or `OLLAMA_EMBED_MODEL` orphans existing ChromaDB embeddings. Clear `data/assistant_memory/` when changing models.
