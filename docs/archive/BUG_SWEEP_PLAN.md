# Bug Sweep & Consistency Audit — April 2026

**Created:** 2026-04-08
**Scope:** Fix bugs, race conditions, missing validations, and inconsistencies across the entire bot codebase. Feature suggestions are secondary — the focus is on hardening what already exists.

---

## Phase 1: Critical Currency & Race Condition Bugs

These issues can cause players to lose or duplicate currency. Fix first.

- [x] **1.1 — Xtreme Hold'em quick-join currency loss** (`cogs/xtreme_holdem.py:126-132`)
  Currency is deducted BEFORE acquiring the lobby lock. If the lobby closes between deduct and lock acquisition, the player loses their money with no refund. Move deduction inside the lock, after verifying the lobby is still active.

- [x] **1.2 — ~~Xtreme Hold'em pending players not refunded on table closure~~** (`cogs/casino_views/xtreme_holdem_views.py:1404-1415`)
  False positive — pending players in the continue view haven't been charged yet (charge happens on "Continue" click). Cleanup of `_active_xtreme_players` is sufficient.

- [x] **1.3 — ~~Xtreme Hold'em continue-join modal deduct-before-lock~~** (`cogs/casino_views/xtreme_holdem_views.py:1104-1134`)
  False positive — deduction at line 1122 is already inside the `async with cv._lock:` block (line 1104). No fix needed.

- [x] **1.4 — ~~Poker continue button doesn't deduct currency~~** (`cogs/poker.py:818-839`)
  By design — poker defers deduction to settlement in `resolve_winner()`. Balance is checked at join and re-checked at deal. Existing TODO at lines 1153-1159 documents the TOCTOU. Proper escrow fix is a larger refactor tracked separately.

- [x] **1.5 — BaccaratBetView missing race condition protection** (`cogs/casino_views/quick_games.py:363-412`)
  No `_lock` or `_game_over` flag — double-clicking a bet button can trigger multiple `_run_baccarat` calls, each deducting the bet and potentially crediting payouts. Add `_game_over` flag and `asyncio.Lock`.

- [x] **1.6 — ~~VideoPoker double-or-nothing currency race~~** (`cogs/casino_views/poker_views.py:218-262`)
  False positive — all currency modifications and `_finalize_double` are called inside `async with self._lock:` (line 226). The `_game_over` flag prevents re-entry. No fix needed.

- [x] **1.7 — ~~Baccarat bet deducted after view, not before~~** (`cogs/casino.py:3115-3184`)
  By design — deducting before bet selection would charge players who time out. The double-click risk is now handled by the `_game_over` lock added in 1.5.

---

## Phase 2: State Machine & Concurrency Bugs

Race conditions that can corrupt game state or cause hangs.

- [x] **2.1 — Music: unprotected queue access from thread pool** (`cogs/music.py:1319-1335`)
  `play_next()` runs in an audio thread callback and directly modifies `self.queue` and `self.current_song` without any lock. Meanwhile, async code (shuffle, skip, queue display) uses `_queue_lock`. Schedule `play_next` work onto the event loop with `asyncio.run_coroutine_threadsafe()` instead.

- [x] **2.2 — Music: `current_song` accessed from multiple threads** (`cogs/music.py:1334,1404`)
  Read from async tasks and written from thread pool. Move all mutations to async context per 2.1.

- [x] **2.3 — Trivia: `_steal_phase_active` read without lock** (`cogs/trivia.py:333`)
  `handle_answer()` checks this flag outside `_result_lock`, allowing a requester to answer during steal phase. Guard the read with the lock.

- [x] **2.4 — ~~Trivia: streak dict modified outside lock~~** (`cogs/trivia.py:235, 392-405`)
  False positive — `_result_lock` gates `_result_processed`/`_steal_phase_active` so only one path (steal vs requester answer) can modify streaks. Safe under asyncio's cooperative model.

- [x] **2.5 — ~~Trivia: slot leak when view creation fails~~** (`cogs/trivia.py:992-993`)
  False positive — the check covers realistic failure modes (view not created, or message send failed). The countdown task has its own exception handler (line 219) that releases the slot on crash.

- [x] **2.6 — ~~Trivia: TriviaAllView missing `on_timeout()`~~** (`cogs/trivia.py:795-798`)
  False positive — `on_timeout` exists at line 795, cancels the countdown task and calls `_finalize_timeout()`.

- [x] **2.7 — ~~Poker: raise button releases lock before modal~~** (`cogs/poker.py:248-258`)
  False positive — `RaiseModal.on_submit()` calls `process_action()` which re-acquires the lock and re-validates turn ownership at line 278. Auto-fold between modal and submit is correctly rejected.

- [x] **2.8 — ~~Poker: `advance_stage` index bounds edge case~~** (`cogs/poker.py:405-412`)
  False positive — `advance_turn` (line 372) calls `resolve_winner` if <=1 active players remain. `advance_stage` only runs with 2+ active players, so the loop always finds one.

- [x] **2.9 — ~~RPG: quest pool fill TOCTOU~~** (`cogs/rpg.py:641-655`)
  False positive — only one fill task runs at a time (line 633 guard), and line 655 re-checks size under lock before appending. The outer check is just an optimization to skip generation.

- [x] **2.10 — RPG: user quest gen count unprotected** (`cogs/rpg.py:741,748`)
  `_user_quest_gen_counts` has no lock. Two concurrent requests can both pass the daily limit check. Add lock protection.

- [x] **2.11 — ~~Dispatch cooldown race condition~~** (`cogs/leaderboard.py:3434-3473`)
  False positive — the outer check at 3463 is just for UX display. The real guard is in `DispatchQuestView` at line 1543-1544, which re-checks under lock before setting the cooldown.

- [x] **2.12 — Music: unresolved presence sound future** (`cogs/music.py:801-812`)
  `_stop_presence_sound()` pops the future but never resolves it. Anything awaiting it hangs. Call `future.set_result(None)` before popping.

---

## Phase 3: Missing Validations & Error Handling

Missing checks that could cause crashes, silent failures, or confusing behavior.

- [x] **3.1 — ~~Overwatch embeds: ~15 missing functions~~** (`utils/overwatch_embeds.py`, `cogs/overwatch.py:41-52`)
  False positive — all 23 functions exist in `overwatch_embeds.py`. The agent didn't read the full file. Import verified OK.

- [x] **3.2 — `load_extensions()` has no error handling** (`main.py:118-146`)
  If any cog fails to load, the exception stops all subsequent cog loads. Wrap each `load_extension` in try/except, log the failure, and continue loading the rest.

- [x] **3.3 — ~~RPG: missing channel enforcement on quest start~~** (`cogs/rpg.py:816, 374`)
  False positive — command entry has `_ensure_allowed_channel` at line 816 and button callbacks check `_is_allowed_text_channel` at line 374.

- [x] **3.4 — RPG: missing quest node validation** (`cogs/rpg.py:382-387`)
  If the LLM generates a dangling node reference, the quest crashes with `KeyError`. Validate all node references exist before starting the quest.

- [x] **3.5 — RPG: non-atomic progress file writes** (`cogs/rpg.py:576-579`)
  `_save_progress()` writes directly to the file. A crash mid-write corrupts it. Use temp file + `os.replace()` (atomic rename) like other modules do.

- [x] **3.6 — Overwatch API: missing timeout/connection error handling** (`utils/overwatch_api.py:122-123`)
  `asyncio.TimeoutError` and `aiohttp.ClientError` are not caught in `_get()`. These propagate to commands and crash them. Catch and convert to `OverwatchAPIError`.

- [x] **3.7 — ~~Overwatch API: session closure race condition~~** (`utils/overwatch_api.py:102-109`)
  Low risk — asyncio is cooperative, so `close()` and `_get()` can't truly race. The `aiohttp.ClientError` catch from 3.6 handles the edge case. Not worth the complexity of a reference count.

- [x] **3.8 — Lottery: multi-guild member lookup failure** (`cogs/lottery.py:392,429,445`)
  Draw uses only the first channel's guild to look up winners. Players from other guilds return `None`, causing `_get_audit_identity(None)` to fail. Build a user map from all guilds.

- [x] **3.9 — Lottery: audit field overflow** (`cogs/lottery.py:405-406`)
  If 30+ winners exist, the audit transaction IDs embed field exceeds Discord's 1024-char limit. Truncate or paginate.

- [x] **3.10 — Use command doesn't validate item ID against SHOP_ITEMS** (`cogs/leaderboard.py:3266-3269`)
  Any string is accepted as an item ID. Validate against `SHOP_ITEMS` keys before modifying inventory.

- [x] **3.11 — Buy command has no quantity upper limit** (`cogs/leaderboard.py:3206`)
  `!buy flex 999999999` generates a massive cost and potentially spams chat. Add a reasonable max (e.g., 100).

- [x] **3.12 — ~~Hangman timeout audit failure silently swallowed~~** (`cogs/casino_views/skill_views.py:670-701`)
  False positive — line 698-699 uses `logger.exception` which logs the full traceback. Not a silent `pass`.

- [x] **3.13 — EnforcementAudit missing backup recovery** (`utils/EnforcementAudit.py:66-78`)
  Unlike `GamblingAudit`, there's no backup file recovery. If the file corrupts, all enforcement history is lost. Port the backup logic from `GamblingAudit`.

- [x] **3.14 — ~~Refund command doesn't check audit_result success~~** (`cogs/leaderboard.py:4063`)
  False positive — line 4063 only executes if the try block at 4020-4047 succeeds without exception. If `_record_audited_transaction` fails, the except at 4048 handles it.

- [x] **3.15 — `!loadq` doesn't start playback after loading** (`cogs/music.py:2448-2465`)
  In "replace" mode, if the bot just connected and a join sound is playing, `vc.stop()` stops the join sound but nothing triggers `play_next` afterward — the join sound's `after` callback only resolves the future, it doesn't start music. For "end"/"front" modes, the same issue applies if a join sound makes `vc.is_playing()` return `True` (bypassing the `_is_idle` path). Fix: after `vc.stop()` in replace mode, also call `play_next`. For all modes, ensure playback starts even when a presence sound was interrupted.

---

## Phase 4: Async & Performance Issues

Blocking calls and patterns that degrade responsiveness.

- [x] **4.1 — GameMgmt: blocking I/O in async context** (`utils/GameMgmt.py:151-186`)
  `_save()` does synchronous file I/O called from `async set_enabled()`. Use `asyncio.to_thread()` to avoid blocking the event loop.

- [x] **4.2 — ~~GameMgmt: `is_enabled()` reads without lock~~** (`utils/GameMgmt.py:175-177`)
  Acceptable — dict `.get()` is atomic under CPython's GIL. Adding async lock overhead to every game command's hot path isn't justified for a read-only operation.

- [x] **4.3 — `backup_data_files()` runs at module import time** (`main.py:29-30`)
  Synchronous file I/O at import blocks startup. Move into the async `main()` function.

- [x] **4.4 — Music: memory leak in `_playback_tokens`** (`cogs/music.py:1325,1474`)
  Token counter per guild is incremented but never cleaned up when a guild disconnects. Add cleanup in the disconnect handler.

- [x] **4.5 — ~~Music: empty channel disconnect TOCTOU~~** (`cogs/music.py:492-499`)
  Acceptable — the check and disconnect are in the same synchronous block (no awaits between check and the disconnect decision). The inherent race with Discord's member cache isn't fixable at the bot level.

- [x] **4.6 — Hangman countdown: silent HTTP failure** (`cogs/casino_views/skill_views.py:493-514`)
  `discord.HTTPException` is caught with `pass`. Log the error and break out of the loop if the message is gone.

- [x] **4.7 — ~~Lottery: reminder times calculated at import, not daily~~** (`cogs/lottery.py:498`)
  False positive — `_build_reminder_times()` computes fixed daily times (e.g. 18:00, 18:30) from DRAW_TIME offsets. `tasks.loop(time=...)` fires at those times every day. The `date.today()` call is just for timedelta arithmetic — the resulting time is date-independent.

---

## Phase 5: Audit, Help Text & Consistency Fixes

Gaps in audit logging, incorrect documentation, and inconsistent patterns.

- [x] **5.1 — `givebucks` missing audit logging** (`cogs/leaderboard.py:2856-2877`)
  Unlike `setbucks`, admin `givebucks` has no audit trail. Add `_record_audited_transaction()` call.

- [x] **5.2 — Timeout item help text says `!buy` instead of `!use`** (`cogs/leaderboard.py:140`)
  Shop description says `!buy timeout @user` but the actual usage is `!use timeout @user`. Fix the description.

- [x] **5.3 — `setbucks` accepts negative amounts, audit logs wrong delta** (`cogs/leaderboard.py:2889, 2896`)
  Negative amounts are silently clamped to 0 by `ServerLeaderboard.set_currency()`. The audit delta then shows a confusing value. Either reject negatives with an error, or document the clamping behavior in the audit entry.

- [x] **5.4 — Enforcement: stale timestamp in violation embed** (`cogs/enforcement.py:156,244`)
  `_run_nickname_check` captures `now` at loop start, but `_build_violation_embed` calls `time.time()` fresh. Pass the captured `now` through the call chain for consistency.

- [x] **5.5 — ~~Overwatch API: stale cache served after backend errors~~** (`utils/overwatch_api.py:113-140`)
  By design — serving stale cached data during transient API errors is better than failing. TTL expiration handles eventual refresh. Adding invalidation on errors would make the bot less resilient.

- [x] **5.6 — ~~Race exotic bet validation uses `HORSE_RACING_TIERS` length~~** (`cogs/casino.py:2174-2202`)
  False positive — `_pick_race_horses()` always produces exactly `len(HORSE_RACING_TIERS)` horses (line 1934). The validation is correct.

- [x] **5.7 — Lottery: pot division remainder not distributed** (`cogs/lottery.py:422`)
  `pot // len(winner_ids)` loses the remainder. Distribute the extra bucks to the first winner(s).

- [x] **5.8 — ~~Quest generator bypasses LLM abstraction~~** (`cogs/quest_generator.py:1-9`)
  Not a runtime issue — `quest_generator.py` is a standalone utility not imported by any cog. The RPG cog uses `utils/llm.py` for Ollama or calls Gemini through its own code path.

- [x] **5.9 — ~~LLM: function attribute error storage is unsafe~~** (`utils/llm.py:157,312`)
  Acceptable — callers read `last_error` immediately after the awaited call returns. Under asyncio's cooperative model, no other coroutine runs between the return and the read. The refactor to return tuples would touch 6+ call sites for minimal practical benefit.

---

## Phase 6: Test Coverage Gaps

Areas with zero or insufficient test coverage. Prioritized by risk.

- [x] **6.1 — Add RPG/Quest system tests** — `tests/test_rpg.py` (15 tests)
  Node validation, per-user gen limits, atomic save, quest pool operations.

- [x] **6.2 — Add main.py cog loading tests** — `tests/test_main.py` (4 tests)
  All expected cogs load, individual failures don't block others, leaderboard loads first.

- [ ] **6.3 — Expand poker tests for edge cases**
  Side pot scenarios, all-in with unequal stacks, concurrent timer + button interactions, raise modal re-validation.

- [x] **6.4 — Add Xtreme Hold'em tests** — `tests/test_xtreme_holdem.py` (21 tests)
  Player state, lobby leave/refund, continue view pending semantics, quick-join lock serialization.

- [ ] **6.5 — Add music cog thread-safety tests**
  Queue modifications from multiple contexts, play_next thread safety, disconnect cleanup.

- [x] **6.6 — Add enforcement backup/recovery tests** — `tests/test_enforcement_backup.py` (16 tests)
  Normal/corrupt/missing file loads, backup creation, purge logic with custom retention.

- [x] **6.7 — Add lottery multi-guild and edge case tests** — `tests/test_lottery_edge.py` (16 tests)
  Pot remainder distribution, audit truncation, multi-guild member lookup, ticket dedup.

- [x] **6.8 — Add Overwatch API failure mode tests** — `tests/test_overwatch_errors.py` (9 tests)
  Timeout/connection errors, HTTP status mapping, caching on success, cache hits bypass network.

---

## Phase 7: Low-Priority Cleanup (Nice to Have)

Items that improve code quality but aren't urgent.

- [x] **7.1 — Replace `asyncio.get_event_loop()` with `asyncio.get_running_loop()`** (`cogs/poker.py`, `cogs/casino_views/xtreme_holdem_views.py` — multiple lines)
  Deprecated API usage. Straightforward find-and-replace.

- [x] **7.2 — Lottery: handle stale in-memory data sync** (`cogs/lottery.py:507-525`)
  Reminder sync only handles disk > memory, not the reverse. Add bidirectional sync or always read from disk for reminders.

- [x] **7.3 — Rename `_ensure_not_high_roller` for clarity** (`cogs/leaderboard.py:2251-2260`)
  Name implies it ensures the user isn't a high roller, but it actually checks the channel. Rename to `_ensure_not_in_high_roller_channel`.

- [x] **7.4 — Consistent error messages across `modify_currency` / `modify_inventory`** (`utils/ServerLeaderboard.py`)
  "Insufficient funds" vs "You don't have enough of that item!" — minor but inconsistent.

- [x] **7.5 — Document `allow_negative` semantics** (`utils/ServerLeaderboard.py:1015`)
  Rename to `allow_overdraft` or add clear docstring explaining when/why games need it.

- [x] **7.6 — ~~Trivia: cooldown dicts unprotected~~** (`cogs/trivia.py:910,1011,1191,1318`)
  Acceptable — dict assignment is atomic under CPython's GIL. Adding locks to every cooldown check would add overhead with no practical benefit.

- [x] **7.7 — ~~Music: stale queue count in embed context~~** (`cogs/music.py:1030-1037`)
  Acceptable — the count is at most one song stale, which is imperceptible to users. Computing at display time would require threading the queue length through several layers.

---

## Summary

| Phase | Items | Focus |
|-------|-------|-------|
| 1 | 7 | Critical currency bugs — players can lose or duplicate money |
| 2 | 12 | State machine races — games can hang, corrupt, or leak slots |
| 3 | 15 | Missing validations — crashes, silent failures, broken cogs |
| 4 | 7 | Async/perf — blocking I/O, memory leaks, timing issues |
| 5 | 9 | Audit/help/consistency — accountability gaps, wrong docs |
| 6 | 8 | Test coverage — untested critical paths |
| 7 | 7 | Low-priority cleanup — code quality, naming, docs |
| **Total** | **65** | |

### Recommended Work Order

Start with **Phase 1** (currency bugs) — these are the highest-impact player-facing issues. Phase 2 (race conditions) is next since these cause the hardest-to-debug problems. Phase 3 (validations) includes the Overwatch cog ImportError which is a total blocker for that feature. Phases 4-7 can be tackled opportunistically.
