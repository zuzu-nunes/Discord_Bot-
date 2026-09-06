# Master Improvement Plan

**Created:** 2026-03-28
**Status:** All phases complete
**Last updated:** 2026-03-28 (all phases complete)

---

## Resume Prompt for AI Agents

> You are picking up an improvement plan for a Python Discord bot (discord.py 2.7.1) with JSON-file persistence. The bot lives at the repo root and has cogs (leaderboard, casino, trivia, music, poker, lottery, rpg), utility modules (ServerLeaderboard, GamblingAudit, GameMgmt), and tests (pytest, async). Read this document fully, then check the "Current Status" section to see which phase/task to work on next. Before starting any task, read the relevant source files and the corresponding checklist doc in `docs/`. After completing a task, update both this document (mark the task `[x]`, update "Current Status") and the matching checklist doc. Commit your changes with a descriptive message. **Never push to remote** — a human will review and push. See `AGENTS.md` and `CLAUDE.md` for full project conventions.

---

## Project Context

### What this bot is
A Discord bot serving a single server with economy, gambling games, trivia, music playback, poker, lottery, and an early-stage RPG system. All data is persisted in JSON files — there is no database.

### Repository layout
```
main.py                          # Entrypoint, cog loader, event loop setup
cogs/
  leaderboard.py  (~2,577 lines) # Economy, social score, shop, admin, channel enforcement
  casino.py       (~2,843 lines) # All gambling games (12+ games)
  trivia.py       (~891 lines)   # Trivia state machine with steal phase
  music.py        (~1,775 lines) # yt-dlp + FFmpeg playback, queue, UI
  poker.py        (~711 lines)   # Texas Hold'em with turn timers
  lottery.py      (~343 lines)   # Daily lottery draws
  rpg.py          (~471 lines)   # AI-generated quests via Gemini API
utils/
  ServerLeaderboard.py (~788 lines) # User data, currency, social score (asyncio.Lock)
  GamblingAudit.py     (~327 lines) # Audit log with O(1) ID lookup, auto-purge
  GameMgmt.py          (~81 lines)  # Game enable/disable state
tests/
  conftest.py          # Fixtures: FakeInteraction, FakeMessage, FakeMember, etc.
  test_poker.py        # 4 tests
  test_lottery.py      # 9 tests
docs/
  REVIEW_OVERVIEW.md         # File quality ratings and priority summary
  SECURITY_CHECKLIST.md      # 11 vulnerability/hardening items
  ARCHITECTURE_CHECKLIST.md  # 12 structural improvement items
  PERFORMANCE_CHECKLIST.md   # 9 optimization items
  TESTING_CHECKLIST.md       # 15 test coverage items
  FEATURE_GAPS.md            # 13 incomplete/missing feature items
```

### Key conventions
- All JSON writes go through utility modules behind `asyncio.Lock`
- Every gambling command must: (1) `_ensure_allowed_channel`, (2) `_check_game_enabled`, (3) update balance via ServerLeaderboard, (4) log via GamblingAudit
- Cog load order matters: leaderboard must load before casino/trivia
- User-facing responses use embeds; plain text only for quick errors
- Economy constants live in `utils/ServerLeaderboard.py`
- Cross-cog access via `self.lb` property (`bot.get_cog('Leaderboard')`)

### Git rules
- Commits encouraged (descriptive messages)
- **Never push to remote** — human reviews and pushes all changes

---

## Phases

### Phase 1: Data Safety and Reliability
**Goal:** Ensure the bot doesn't lose or corrupt user data. These are the highest-impact, lowest-risk changes — they harden existing code without changing behavior.

**Estimated scope:** utils/ and main.py only (minimal blast radius)

- [x] **1.1 — Atomic JSON writes**
  - **Files:** `utils/ServerLeaderboard.py`, `utils/GamblingAudit.py`, `utils/GameMgmt.py`
  - **What:** Replace direct `json.dump()` to target file with write-to-temp-then-rename pattern. Use `tempfile.NamedTemporaryFile(delete=False)` + `os.replace()`.
  - **Why:** If the bot crashes mid-write, the JSON file is left in a half-written state and the bot can't restart. Atomic rename prevents this entirely.
  - **Test:** Verify existing tests still pass. Add a test that simulates interrupted write.
  - **Checklist refs:** Architecture > "Implement atomic writes", Security > "Missing write error handling"

- [x] **1.2 — Write error handling**
  - **Files:** `utils/ServerLeaderboard.py`, `utils/GamblingAudit.py`, `utils/GameMgmt.py`
  - **What:** Wrap all `_save_data()` / file-write methods in try/except. Log the error. Do NOT silently swallow — re-raise or set a dirty flag so the next write retries.
  - **Why:** Disk-full or permission errors currently cause silent data loss.
  - **Checklist refs:** Security > "Missing write error handling"

- [x] **1.3 — JSON corruption recovery on load**
  - **Files:** `utils/ServerLeaderboard.py`, `utils/GamblingAudit.py`, `utils/GameMgmt.py`
  - **What:** Wrap `json.load()` in try/except `json.JSONDecodeError`. If corrupted, log a warning, attempt to load from `.bak` file (see 1.4), or fall back to empty state.
  - **Why:** A corrupted JSON file currently prevents the bot from starting at all.
  - **Checklist refs:** Security > "JSON file corruption recovery"

- [x] **1.4 — Startup data backups**
  - **Files:** `main.py` or a new `utils/backup.py`
  - **What:** On startup (before cogs load), copy each JSON data file to `data/backups/<filename>.<timestamp>.json`. Keep last 5 backups per file.
  - **Why:** Insurance against corruption. Pairs with 1.3 — if main file is corrupt, load the backup.
  - **Checklist refs:** Architecture > "Add data backup on startup"

**Commit after Phase 1 is complete.**

---

### Phase 2: Security Hardening
**Goal:** Close the security gaps that could allow exploits, data leaks, or abuse.

**Estimated scope:** cogs/leaderboard.py, cogs/poker.py, cogs/rpg.py, utils/

- [x] **2.1 — Externalize hardcoded IDs**
  - **Files:** `cogs/leaderboard.py`, possibly `.env` or new `config.json`
  - **What:** Move `ALLOWED_TEXT_CHANNEL_IDS`, `ADMIN_USER_IDS`, and any other hardcoded Discord IDs to environment variables or a config file loaded at startup. Keep the current values as defaults/fallback.
  - **Why:** Hardcoded IDs leak server structure into version control and require code changes to update.
  - **Checklist refs:** Security > "Hardcoded Discord IDs in source"

- [x] **2.2 — Input bounds validation**
  - **Files:** `cogs/poker.py` (RaiseModal), `cogs/casino.py` (all bet inputs), `cogs/lottery.py` (ticket amounts)
  - **What:** Add min/max validation to all numeric user inputs. Poker raises should be bounded by table stakes. Bets should be bounded by balance. Lottery purchases should have a sane cap.
  - **Why:** Unbounded inputs can crash the bot or create absurd economic states.
  - **Checklist refs:** Security > "No input bounds on poker raises"

- [ ] **2.3 — Validate AI-generated quest JSON** *(SKIPPED — see note)*
  - **Files:** `cogs/rpg.py`
  - **What:** Before calling `existing_quests.update(new_quest_data)`, validate the response against an expected schema (required keys, value types, reasonable string lengths). Reject and log malformed responses.
  - **Why skipped:** The RPG cog's Gemini API integration is planned to be replaced with a local LLM in the near future. Adding validation to code that's about to be swapped out isn't a good use of time. Revisit this task when the LLM backend is finalized — the validation itself would be pure Python (no extra libraries), just structural checks on the returned dict.
  - **Checklist refs:** Security > "Unvalidated AI-generated JSON in RPG"

- [x] **2.4 — Per-user API rate limiting for RPG**
  - **Files:** `cogs/rpg.py`
  - **What:** Add a per-user cooldown (e.g., 3 quests/day per user) in addition to the existing server-wide daily cap.
  - **Why:** One user can currently consume the entire server's daily Gemini API quota.
  - **Checklist refs:** Security > "No per-user rate limiting on API calls"

- [x] **2.5 — Audit `allow_negative` callers**
  - **Files:** `utils/ServerLeaderboard.py`, all cogs that call `modify_currency`
  - **What:** Grep for all uses of `allow_negative=True`. For each, verify it's intentional and add a comment explaining why. If any are bugs, fix them.
  - **Why:** Unintended negative balances break the economy.
  - **Checklist refs:** Security > "`allow_negative` parameter in `modify_currency()`"

- [x] **2.6 — Replace silent exception swallowing**
  - **Files:** All cogs (grep for `except Exception`)
  - **What:** Replace `except Exception: pass` with specific exception types and add `logging.exception()` or `logging.warning()` calls.
  - **Why:** Silent failures make bugs invisible. Logging them enables diagnosis.
  - **Checklist refs:** Security > "Silent exception swallowing"

**Commit after Phase 2 is complete.**

---

### Phase 3: Concurrency Fixes
**Goal:** Close race condition windows that could corrupt state or cause unexpected behavior.

**Estimated scope:** cogs/music.py, cogs/poker.py, utils/ServerLeaderboard.py

- [x] **3.1 — Music queue lock**
  - **Files:** `cogs/music.py`
  - **What:** Add an `asyncio.Lock` (e.g., `self._queue_lock`) and acquire it in all methods that read/modify `self.queue` or `self.current_song`. Key paths: play, skip, stop, clear, shuffle, remove, queue display.
  - **Why:** Simultaneous skip + play or clear + add can corrupt the queue.
  - **Checklist refs:** Architecture > "Add lock to music queue operations"

- [x] **3.2 — Document poker TOCTOU assumptions**
  - **Files:** `cogs/poker.py`
  - **What:** Add comments to `_can_commit()` and `_do_commit()` explaining that the table lock must be held for the entire check-then-act sequence. Add an assertion or guard if the lock isn't held.
  - **Why:** Future changes could accidentally break the lock discipline and introduce balance exploits.
  - **Checklist refs:** Architecture > "Document TOCTOU windows"

- [x] **3.3 — Cross-cog dependency validation**
  - **Files:** `cogs/casino.py`, `cogs/trivia.py`, `cogs/rpg.py`
  - **What:** In each cog's `cog_load()` or first command invocation, verify that `bot.get_cog('Leaderboard')` returns a valid cog. If not, log a fatal error and disable the cog gracefully.
  - **Why:** If cog load order changes accidentally, `self.lb` returns `None` and every command crashes.
  - **Checklist refs:** Architecture > "Formalize cross-cog interface"

**Commit after Phase 3 is complete.**

---

### Phase 4: Performance Optimization
**Goal:** Eliminate unnecessary work on hot paths without changing behavior.

**Estimated scope:** utils/, cogs/music.py

- [x] **4.1 — Optimize audit log transaction counting**
  - **Files:** `utils/GamblingAudit.py`
  - **What:** Maintain a `_recent_counts` dict (user_id -> deque of timestamps) updated on each `record_result()`. `get_recent_transaction_count()` reads from this instead of scanning the full log.
  - **Why:** Current O(n) scan runs on every gambling command. With a growing audit log this gets slower over time.
  - **Checklist refs:** Performance > "O(n) audit log scans"

- [x] **4.2 — Cache leaderboard stats summary**
  - **Files:** `utils/ServerLeaderboard.py`
  - **What:** Add a `_stats_cache` with a dirty flag. Set dirty on any `record_game_result()` call. `summarize_game_stats()` returns cached result if not dirty.
  - **Checklist refs:** Performance > "Full leaderboard rebuild on stats request"

- [x] **4.3 — Pagination bounds checking**
  - **Files:** `cogs/music.py` (queue display), `cogs/leaderboard.py` (leaderboard pages)
  - **What:** Clamp page numbers to valid range before slicing. Return "no more pages" message instead of empty/error.
  - **Checklist refs:** Performance > "Pagination without bounds checking"

- [x] **4.4 — Embed field limit guards**
  - **Files:** Any cog that builds embeds with dynamic field counts
  - **What:** Truncate embed fields at 25 and total content at 5,900 chars (buffer below Discord's 6,000 limit). Add a "and X more..." footer when truncated.
  - **Checklist refs:** Performance > "Embed field limits"

**Commit after Phase 4 is complete.**

---

### Phase 5: Architecture Cleanup
**Goal:** Reduce code duplication and improve maintainability.

**Estimated scope:** Broad refactoring across cogs/ and utils/

- [x] **5.1 — Centralize constants**
  - **Files:** New `utils/constants.py`, then update all cogs
  - **What:** Extract magic numbers (timeouts, multipliers, thresholds, color codes) into a single constants module. Import from there instead of inline values.
  - **Checklist refs:** Architecture > "Centralize magic numbers"

- [x] **5.2 — Extract embed builder helpers**
  - **Files:** New `utils/embeds.py`, then update cogs
  - **What:** Create `build_result_embed(title, description, color, fields)`, `build_error_embed(message)`, etc. Refactor the most common embed patterns in casino and leaderboard to use them.
  - **Checklist refs:** Architecture > "Extract embed builder helpers"

- [x] **5.3 — Standardize naming**
  - **Files:** All cogs and utils
  - **What:** Pick `game_key` as the canonical term (it's already used in GameMgmt). Rename `game`, `game_name` to `game_key` where they refer to the same concept. Use find-and-replace carefully.
  - **Checklist refs:** Architecture > "Standardize naming conventions"

- [x] **5.4 — Add JSON schema versioning**
  - **Files:** All JSON data files, all utility load/save methods
  - **What:** Add `"schema_version": 1` to each JSON file. Add a migration runner in each utility that checks the version on load and applies sequential migrations if needed.
  - **Checklist refs:** Architecture > "Add JSON schema versioning"

- [ ] **5.5 — Split large cogs (optional / deferred)**
  - **Files:** `cogs/leaderboard.py`, `cogs/casino.py`
  - **What:** Split into submodule packages. E.g., `cogs/leaderboard/__init__.py` re-exports the cog, with `economy.py`, `shop.py`, `admin.py`, `social.py` containing grouped commands.
  - **Risk:** Highest-risk refactor. Proceed with caution.
  - **Checklist refs:** Architecture > "Split large cogs into submodules"

**Commit after each sub-task in Phase 5 (these are independently deployable).**

---

### Phase 6: Feature Completion
**Goal:** Finish incomplete features and add high-value missing ones.

**Estimated scope:** cogs/rpg.py, cogs/leaderboard.py, utils/

- [x] **6.1 — Admin refund command** *(already existed)*
  - **Files:** `cogs/leaderboard.py`
  - **What:** Add `!refund <audit_id>` admin command that calls `GamblingAudit.claim_refund_target()` and credits the user. Include confirmation step.
  - **Checklist refs:** Feature Gaps > "Refund mechanism has no UI"

- [x] **6.2 — RPG cog integration**
  - **Files:** `cogs/rpg.py`
  - **What:** Add `_ensure_allowed_channel` and `_check_game_enabled` gates. Add audit logging for quest rewards. Add RPG game key to `KNOWN_GAMES` and `GameMgmt`.
  - **Checklist refs:** Architecture > "RPG cog integration", Feature Gaps > "Proper channel enforcement"

- [x] **6.3 — RPG real stats and progression**
  - **Files:** `cogs/rpg.py`, `utils/ServerLeaderboard.py`
  - **What:** Replace hardcoded stats with per-user stats stored in ServerLeaderboard user data. Add XP, leveling, and stat growth. Tie quest difficulty to user level.
  - **Checklist refs:** Feature Gaps > "RPG stats are hardcoded", RPG Roadmap items

- [x] **6.4 — Configurable channel/admin IDs at runtime**
  - **Files:** `cogs/leaderboard.py`, possibly new `data/config.json`
  - **What:** Build on 2.1 (externalized IDs) to add a `!config` admin command that can add/remove allowed channels and admin IDs at runtime, persisted to a config file.
  - **Checklist refs:** Feature Gaps > "Configurable channel/admin IDs"

- [x] **6.5 — User statistics dashboard**
  - **Files:** `cogs/leaderboard.py` or `cogs/casino.py`
  - **What:** Add `!mystats` command showing win/loss per game, total wagered, biggest win, current streak, social score trend. Render as a multi-field embed.
  - **Checklist refs:** Feature Gaps > "User statistics dashboard"

**Commit after each sub-task in Phase 6.**

---

### Phase 7: RPG LLM Backend Migration
**Goal:** Replace the Gemini API with a local LLM for quest generation to eliminate ongoing API token costs.

**Why:** The current Gemini integration incurs per-token costs that scale with usage. The RPG quest generation feature is fun but not worth an ongoing API bill. A small local model (e.g., Ollama with a quantized model, llama.cpp, or similar) can generate quest JSON without external API calls or token limits.

**Estimated scope:** `cogs/rpg.py`, possibly new `utils/llm.py`, requirements

- [x] **7.1 — Research local LLM options** *(completed — see findings below)*
  - **What:** Evaluate lightweight local LLM solutions that can run alongside the bot on the host machine. Key criteria: (a) can generate structured JSON reliably, (b) low resource footprint, (c) easy to install/run on Windows, (d) no external API keys or token costs. Candidates: Ollama, llama-cpp-python, GPT4All, etc.
  - **Recommendation: Ollama + qwen2.5:3b**
    - **Ollama** — Local model runner with HTTP API, trivial Windows install (GUI installer), native async Python client (`pip install ollama`), grammar-constrained JSON output via `format` parameter (guarantees valid JSON matching a schema). Zero RAM when idle (model auto-unloads). 50k+ GitHub stars, mature and well-maintained.
    - **qwen2.5:3b** — 3B parameter model specifically designed for structured JSON output. ~2GB disk, ~3-4GB RAM during generation, 0 when idle. 10-30 seconds per quest on CPU (acceptable for 3-10 calls/day).
    - **GPT4All** — Eliminated: no structured/constrained JSON output support.
    - **llama-cpp-python** — Capable but Windows installation is painful (C++ toolchain required, frequent build failures). Not recommended for maintainability.
    - **Fallback model:** qwen2.5:7b (~4.7GB disk, ~6-7GB RAM) if 3B quality is insufficient for quest narratives.
    - **Key risk:** 10-30 second generation time on CPU vs 2-5 seconds with Gemini. Mitigate with "Generating..." status message.
    - **Docker:** Ollama runs as a sidecar container (`ollama/ollama` image) alongside the bot in docker-compose. Bot connects via `OLLAMA_HOST=http://ollama:11434`. CPU-only is the default (no GPU flags needed). Models persist via volume mount to `/root/.ollama`. Allocate ~4-6GB RAM for the Ollama container with a 3B model.
    - **Install (local dev):** `ollama pull qwen2.5:3b` + `pip install ollama`
    - **Install (Docker):** Ollama sidecar pulls model on first use or via init container. Bot only needs `pip install ollama` (Python client).

- [x] **7.2 — Build local LLM abstraction layer**
  - **Files:** New `utils/llm.py` or similar
  - **What:** Create a simple interface (`generate_quest_json(prompt) -> dict`) that wraps the Ollama client. Use `ollama.AsyncClient` with `format='json'` for grammar-constrained output. Add JSON validation (the deferred task 2.3) — validate the response has expected keys/types before returning.
  - **Design:** Keep it minimal — one async function. Handle Ollama connection errors gracefully (log warning, return None so the cog can fall back or show an error).

- [x] **7.3 — Integrate local LLM into RPG cog**
  - **Files:** `cogs/rpg.py`
  - **What:** Add the local LLM as an alternative to Gemini in `generate_quest()`. Both backends should work — selection controlled by a constant (see 7.4). Keep the same quest JSON structure so existing quests remain compatible.

- [x] **7.4 — Make LLM backend togglable**
  - **Files:** `cogs/rpg.py`, `utils/llm.py`
  - **What:** Add a constant like `USE_LOCAL_LLM = True` (or in `data/config.json`) that switches between Ollama and Gemini backends. Different rate-limiting per backend:
    - **Gemini:** Keep the existing daily generation limit (server-wide + per-user caps) since it has API costs.
    - **Local LLM:** No daily cap, just a per-user cooldown (~60 seconds between generations) since there are no token costs.
  - **Goal:** Run both backends in parallel for real-world A/B testing. After a couple weeks of usage, evaluate quality and decide whether to remove Gemini entirely. Document this plan in the code and in AGENTS.md.
  - **Note:** Gemini removal is deferred to a future task after real-world validation of the local LLM quality.

**Commit after each sub-task in Phase 7.**

---

### Phase 8: Slash Command Parameter Audit
**Goal:** Ensure all Discord slash/hybrid command parameters have correct `required` flags so Discord's UI enforces them properly instead of treating everything as optional.

**Why:** Many command parameters (like `amount` on gambling commands) are currently marked as optional in the slash command definitions even though they're functionally required. This means Discord shows them as optional in the UI, users can omit them and hit error paths, and the bot has to handle missing-arg cases that shouldn't exist.

**Estimated scope:** All cogs with slash/hybrid commands

- [x] **8.1 — Audit all slash command parameters**
  - **Files:** All `cogs/*.py` files
  - **What:** Enumerate every `@app_commands.command`, `@commands.hybrid_command`, and `@app_commands.describe` decorator. For each parameter, determine if it's truly optional or required. Document findings.
  - **Output:** A list of parameters that need their `required` flag corrected.

- [x] **8.2 — Fix parameter definitions**
  - **Files:** All cogs with incorrect parameter flags
  - **What:** For each parameter identified in 8.1, set `required=True` in the `app_commands.describe` or parameter annotation. For parameters with sensible defaults (e.g., `amount` defaulting to "all-in"), keep them optional but document the default behavior.
  - **Risk:** Changing a parameter from optional to required is a breaking change for users who rely on the old behavior. Test each command after changing.

- [x] **8.3 — Sync and verify**
  - **What:** Run the bot in debug mode and verify the slash command UI reflects the corrected required/optional states. Confirm no regressions.
  - **Status:** Verified by bot owner (2026-03-29) — no issues found.

**Commit after Phase 8 is complete.**

---

### Phase 9: Negative Balance Economy Logic
**Goal:** Ensure the economy properly handles negative balances — players should never be excused from losses just because it would make them go negative, but they should be blocked from placing new wagers when negative.

**Why:** The current economy has `allow_negative` on only 2 code paths (poker settlement, dispatch penalty). But the design intent is broader: losses from any game (trivia -5, quest failure, etc.) should always be deducted even if the player goes negative. Only the *entry* to a game (placing a wager, buying in) should require a non-negative balance. This is a fundamental economy rule that needs consistent enforcement.

**Estimated scope:** `utils/ServerLeaderboard.py`, all game cogs

- [x] **9.1 — Define economy rules formally**
  - **What:** Document the exact rules in a code comment or constants block in `utils/ServerLeaderboard.py`:
    - **Wager/buy-in:** Requires balance >= wager amount. Reject if insufficient.
    - **Loss deduction:** Always applied, even if it takes balance negative. Player accepted the risk when they entered the game.
    - **Negative balance restriction:** Players with balance < 0 cannot enter games that require a wager/buy-in. They CAN still play free-entry games (trivia, quests).
  - **Output:** Clear rules documented in code that all cogs reference.

- [x] **9.2 — Audit all game entry points**
  - **Files:** `cogs/casino.py`, `cogs/poker.py`, `cogs/trivia.py`, `cogs/rpg.py`, `cogs/lottery.py`
  - **What:** For each game command, classify it as either:
    - **Wager-required:** Must check balance >= wager before allowing play (gamble, roulette, blackjack, slots, etc.)
    - **Free-entry with loss risk:** No upfront wager but can lose currency (trivia, some quests). Loss should always apply via `allow_negative=True`.
  - **Output:** Classification table in this plan or a code comment.

- [x] **9.3 — Implement consistent loss deduction**
  - **Files:** All cogs where losses are applied
  - **What:** Ensure every loss deduction path uses `allow_negative=True` so losses are never silently skipped. Add the `# allow_negative: <reason>` comment pattern from task 2.5.

- [x] **9.4 — Add negative-balance gate to wager commands**
  - **Files:** `cogs/casino.py`, `cogs/poker.py`, `cogs/lottery.py`
  - **What:** Add a shared helper (or use existing balance check) that rejects wager-required commands when balance < 0. Show a clear message like "You're in debt! Earn currency through trivia or quests before gambling."

- [x] **9.5 — Test negative balance scenarios**
  - **Files:** `tests/`
  - **What:** Add tests for: loss pushes balance negative, negative player blocked from wager games, negative player allowed into free-entry games, winning brings balance back to positive.

**Commit after each sub-task in Phase 9.**

---

### Phase 10: Gambling Audit System Deep Dive
**Goal:** Comprehensive review and hardening of the gambling audit system — verify every game reports correctly, all commands are accurate, and help text is thorough.

**Why:** The audit system is the backbone of economic integrity. With significant codebase changes happening across earlier phases, a dedicated pass ensures nothing slipped through and the system is production-solid.

**Estimated scope:** `utils/GamblingAudit.py`, `cogs/casino.py`, `cogs/leaderboard.py`

- [x] **10.1 — Audit trail completeness review**
  - **Files:** All game commands in `cogs/casino.py`, `cogs/poker.py`, `cogs/lottery.py`, `cogs/trivia.py`, `cogs/rpg.py`
  - **What:** Verify that every game command that modifies currency also creates an audit log entry via `GamblingAudit.record_result()`. Check that the `game` key in each audit entry matches `KNOWN_GAMES` in `GameMgmt.py`. Flag any games that modify balance without auditing.

- [x] **10.2 — Audit data accuracy verification**
  - **Files:** `utils/GamblingAudit.py`, `cogs/leaderboard.py` (gamestats/audit commands)
  - **What:** Trace the data flow from `record_result()` through to the `!gamestats` and `!audit` commands. Verify that win/loss/push counts, amounts, and per-game breakdowns are calculated correctly. Check edge cases: zero-amount bets, ties/pushes, multi-outcome games (e.g., blackjack push vs win vs bust).

- [x] **10.3 — Review `!gamestats` and `!audit` command output**
  - **Files:** `cogs/leaderboard.py`
  - **What:** Run through all filter modes and output formats. Verify: (a) all games appear in the output, (b) emoji mappings in `game_emojis` are complete, (c) pagination works correctly for large histories, (d) filters (by game, by user, by date range) work as expected.

- [x] **10.4 — Help text and documentation audit**
  - **Files:** `cogs/leaderboard.py` (HelpView, cmdhelp)
  - **What:** Review all help text for audit-related commands (`!gamestats`, `!audit`, `!rank`, `!stats`). Ensure they accurately describe available filters, sort options, and output format. Update any stale or incomplete descriptions.

- [x] **10.5 — Purge and retention logic review**
  - **Files:** `utils/GamblingAudit.py`
  - **What:** Review the auto-purge logic (>31 day entries). Verify it fires correctly, doesn't leave orphaned index entries, and that the retention window is appropriate. Check that the O(1) ID lookup index stays consistent after purges.

**Commit after Phase 10 is complete.**

---

### Phase 11: RNG Quality Review and Improvement
**Goal:** Analyze all random number generation across gambling games to identify potential streak/bias issues and improve randomness quality if warranted.

**Why:** Users have reported observing suspicious streaks — long runs of consecutive wins or losses across different players in short time windows. While Python's `random` module (Mersenne Twister) is statistically solid for game use, several factors can cause perceived or real streak patterns: (a) seeding issues, (b) using `random.random()` vs `random.choice()` vs `random.randint()` inconsistently, (c) games that share state or seed, (d) low entropy in how outcomes are generated. This phase investigates whether there's a real issue and fixes it if so.

**Estimated scope:** All game cogs, possibly new `utils/rng.py`

- [x] **11.1 — Audit all RNG usage**
  - **Files:** `cogs/casino.py`, `cogs/poker.py`, `cogs/trivia.py`, `cogs/lottery.py`
  - **What:** Catalog every call to `random.*` across all game commands. For each, document: which function is used, what it determines (outcome, card draw, multiplier, etc.), and whether the usage is correct for the game's needs. Flag any cases where the RNG approach could produce unintended correlations (e.g., multiple games sharing seed state, sequential calls producing correlated outcomes).

- [x] **11.2 — Statistical analysis of outcome distribution**
  - **What:** For the most-played games (blackjack, roulette, slots, coinflip), write a quick simulation script that runs 10,000+ rounds and checks the outcome distribution against expected probabilities. Verify the house edge matches design intent.
  - **Output:** Results documented in this plan or a `docs/RNG_ANALYSIS.md`.

- [x] **11.3 — Evaluate and implement RNG improvements**
  - **Files:** Possibly new `utils/rng.py`, game cogs
  - **What:** Based on findings from 11.1 and 11.2, decide whether improvements are needed. Options to consider:
    - **`secrets` module:** Use `secrets.randbelow()` / `secrets.choice()` for cryptographic randomness (eliminates any Mersenne Twister predictability concerns). Slightly slower but negligible for game commands.
    - **Independent `random.Random()` instances:** Give each game its own `Random()` instance so outcomes in one game can't correlate with another.
    - **Periodic reseeding:** Reseed from `os.urandom()` periodically or per-command to break any long-range correlations.
    - **Streak-aware wrapper:** A thin wrapper that monitors recent outcomes and injects additional entropy when unusual streaks are detected (controversial — this technically makes it LESS random, but may feel more "fair" to users).
  - **Decision:** Document the chosen approach and rationale. If analysis shows the current RNG is fine, document that conclusion and skip implementation.

- [x] **11.4 — Apply RNG changes to all games**
  - **Files:** All game cogs
  - **What:** If 11.3 decided on changes, apply them consistently across all games. Ensure every game uses the same improved RNG approach.

**Commit after Phase 11 is complete.**

---

### Phase 12: Comprehensive Unit Test Coverage
**Goal:** Systematic review of the entire bot to fill all unit test coverage gaps, establish coverage baselines, and document testing practices. This is the final phase — all code changes from earlier phases are complete, so tests cover the final state of the codebase.

**Why:** Current coverage is limited to poker (4 tests) and lottery (9 tests). With 7+ cogs and 3 utility modules, there are massive gaps. Doing this last means we test the finished product, not intermediate states that keep changing.

**Estimated scope:** `tests/`, all cogs and utils, new `docs/TESTING_GUIDE.md`

- [x] **12.1 — Coverage baseline measurement**
  - **What:** Add `pytest-cov` to dev requirements. Run `pytest --cov` to measure current coverage. Document the baseline per-file in a new `docs/TESTING_GUIDE.md`.

- [x] **12.2 — Fixture improvements**
  - **Files:** `tests/conftest.py`
  - **What:** (a) Add `allow_negative` enforcement to `FakeServerLeaderboard.modify_currency()`. (b) Create `FakeGamblingAudit` with `record_result()`, `get_recent_transaction_count()`. (c) Create `FakeGameMgmt` with `is_enabled()`, `set_enabled()`. Add any other helpers needed for new test suites.
  - **Checklist refs:** Testing > Fixture Improvements

- [x] **12.3 — Utility module tests**
  - **Files:** New `tests/test_server_leaderboard.py`, `tests/test_gambling_audit.py`, `tests/test_game_mgmt.py`
  - **What:** Unit tests for all public methods in the three utility modules. Focus on: currency operations, social score math, audit record creation/purge/lookup, game enable/disable, schema migration edge cases. These are pure logic tests with no Discord mocking needed.
  - **Checklist refs:** Testing > "ServerLeaderboard", "GamblingAudit", "GameMgmt"

- [x] **12.4 — Casino game logic tests**
  - **Files:** New `tests/test_casino.py`
  - **What:** Test the mathematical core of each casino game: blackjack score calculation (soft/hard aces, bust detection), roulette payout tables, slots multiplier matrices, craps bet resolution, plinko distribution. Extract pure functions where needed to make them testable.
  - **Checklist refs:** Testing > "Casino games"

- [x] **12.5 — Trivia state machine tests**
  - **Files:** New `tests/test_trivia.py`
  - **What:** Test the question lifecycle (ask -> answer/timeout -> steal phase -> resolution), streak tracking, cooldown enforcement, concurrent question prevention via the token system.
  - **Checklist refs:** Testing > "Trivia state machine"

- [x] **12.6 — Music queue operation tests**
  - **Files:** New `tests/test_music.py`
  - **What:** Test queue add/remove/clear/shuffle, playlist handling, page clamping for queue display, idle disconnect scheduling. Mock the voice client and FFmpeg.
  - **Checklist refs:** Testing > "Music queue"

- [x] **12.7 — Integration and boundary tests**
  - **Files:** New `tests/test_integration.py`, `tests/test_boundaries.py`
  - **What:** Cross-cog flows (casino command -> leaderboard update -> audit entry). Boundary cases: zero/negative/max-int inputs, empty queues, corrupted JSON recovery, missing cog dependencies, negative balance economy scenarios.
  - **Checklist refs:** Testing > "Integration tests", "Boundary tests", "Error path tests"

- [x] **12.8 — CI pipeline and coverage enforcement** *(workflow created but intentionally disabled to avoid CI costs — closed 2026-03-29)*
  - **Files:** New `.github/workflows/test.yml`
  - **What:** GitHub Actions workflow to run `pytest --cov` on push/PR. Set minimum coverage thresholds.
  - **Checklist refs:** Testing > "CI pipeline", "Coverage reporting"

- [x] **12.9 — Testing guide documentation**
  - **Files:** New `docs/TESTING_GUIDE.md`
  - **What:** Document: how to run tests, coverage targets per module, fixture usage guide, patterns for testing Discord commands (mocking ctx/interaction), and a checklist for "what to test when adding a new game/command." Final coverage numbers and per-file breakdown.
  - **Checklist refs:** Testing > all items

**Commit after each sub-task in Phase 12.**

---

### Phase 13: Docker and Requirements Consolidation
**Goal:** Create a proper Dockerfile and docker-compose setup, consolidate the duplicate requirements files, and ensure the bot (including Ollama sidecar) runs cleanly in Docker.

**Why:** The live bot runs in Docker but there's no Dockerfile in the repo. There are two requirements files (`requirements.txt` in root and `requirements/requirements.txt`) that are out of sync — the root one is loose/minimal and includes `google-generativeai`, the nested one is pinned but missing some packages. This creates confusion about which to use.

**Estimated scope:** Root-level config files, new Dockerfile, new docker-compose.yml

- [x] **13.1 — Consolidate requirements files**
  - **Files:** `requirements.txt`, `requirements/requirements.txt`
  - **What:** Merge both files into a single `requirements.txt` at the repo root. Use pinned versions from `requirements/requirements.txt` as the base, add any packages from the root file that are missing (e.g., `google-generativeai`, `ollama`). Delete `requirements/requirements.txt` and the `requirements/` directory. Update `CLAUDE.md` to reference the new path.
  - **Note:** Keep `google-generativeai` in requirements until Phase 7.4's toggle is validated and Gemini removal is approved.

- [x] **13.2 — Create Dockerfile**
  - **Files:** New `Dockerfile`
  - **What:** Python slim image, install FFmpeg (required for music cog), copy source, install requirements, set entrypoint to `python main.py`. Keep it minimal. Add a `.dockerignore` for `__pycache__`, `.env`, `.idea/`, `data/backups/`, etc.

- [x] **13.3 — Create docker-compose.yml**
  - **Files:** New `docker-compose.yml`
  - **What:** Two services:
    - `discord-bot`: builds from Dockerfile, mounts data volumes for JSON persistence, passes env vars
    - `ollama`: uses `ollama/ollama:latest`, volume mount for model storage at `/root/.ollama`, `OLLAMA_HOST` env var in bot service, appropriate memory limits
  - Include comments explaining the setup. Add an optional `ollama-pull` init service that pulls the configured model.

- [x] **13.4 — Update documentation**
  - **Files:** `CLAUDE.md`, `AGENTS.md`, `docs/REVIEW_OVERVIEW.md`
  - **What:** Add Docker setup/run instructions. Document: how to build, how to run with docker-compose, how to pull Ollama models, volume mount strategy for data persistence, environment variables needed.

**Commit after Phase 13 is complete.**

---

### Phase 14: Host Info Command
**Goal:** Add a simple admin command to identify where the bot is running.

**Estimated scope:** `cogs/leaderboard.py`

- [x] **14.1 — Add `!host` admin command**
  - **Files:** `cogs/leaderboard.py`
  - **What:** Admin-only command that returns an embed showing:
    - **Hostname** of the machine (`socket.gethostname()` or `platform.node()`)
    - **Running in Docker?** — detect via `os.path.exists('/.dockerenv')` or checking for `container` cgroup. Show a clear Yes/No indicator.
    - Optionally: Python version, OS info, uptime
  - **Gate:** Admin check + `_ensure_allowed_channel`
  - **Help:** Add to admin help section

**Commit after Phase 14 is complete.**

---

### Phase 15: Video Poker Balance Review
**Goal:** Deep investigation into whether video poker odds are correctly balanced. Users report a ~50% win rate (expected ~45.4% for optimal JoB play). A confirmed payout bug (returning bet + payout instead of just payout) was fixed in Phase 15.1.

**Why:** Multiple users complaining the game is "too easy." Even after the payout fix, need to verify the win rate itself is correct and consider whether additional balancing (e.g., push for low pairs vs 2x) is needed.

**Estimated scope:** `cogs/casino.py`, `utils/ServerLeaderboard.py`, tests

- [x] **15.1 — Fix payout calculation bug**
  - **Files:** `cogs/casino.py`
  - **What:** The `_end_game` method was computing `total_return = self.bet + effective_payout` but the paytable uses Vegas-standard total-return multipliers (1x = break even). This meant every winning hand overpaid by 1x the bet, giving players a massive edge. Fixed to `total_return = effective_payout`.
  - **Impact:** Every single winning hand was paying an extra bet. For Jacks or Better (1x), players were getting +100% profit instead of breaking even. This alone could explain the "too easy" feedback.

- [ ] **15.2 — Statistical win rate audit**
  - **What:** Run a Monte Carlo simulation (50,000+ hands) of the video poker implementation with random hold strategies AND optimal strategy. Compare observed win rate against theoretical 45.4%. If the observed rate is significantly above expected, investigate hand evaluation.
  - **Consider:** Whether Jacks or Better (1x = break even) should remain as-is, or if a "push" mechanic (like other casino games) would feel better to players.

- [ ] ~~**15.3 — Evaluate Two Pair payout**~~ *(SKIPPED — bot owner decided to monitor after payout fix first)*

- [ ] **15.4 — Player hold strategy analysis**
  - **What:** Add optional logging to track what players hold vs. discard. If players are consistently finding near-optimal strategy, the ~45% win rate is expected. If they're playing suboptimally and still hitting 50%, there may be a hand evaluation edge case.

**Commit after each sub-task.**

---

### Phase 16: Banking & Interest System
**Goal:** Add a bank system where players can deposit currency to earn interest, plus a mini bond market for additional investment options. This creates a wealth-building alternative to gambling.

**Why:** The economy currently has no savings mechanism — currency either sits idle or gets gambled. A banking system adds a "safe" wealth-building path, creates interesting decisions (gamble vs. save), and adds depth to the economy.

**Estimated scope:** New `cogs/bank.py`, new `utils/BankLedger.py`, updates to `cogs/leaderboard.py`

- [x] **16.1 — Design banking system**
  - **What:** Define core mechanics:
    - **Deposits/Withdrawals:** Move currency between wallet and bank account
    - **Interest:** Configurable rate (default 3% daily, constant in `utils/constants.py`), paid once per day at a set time
    - **Interest cap:** Maximum interest payout per day to prevent runaway wealth (e.g., cap at 10,000 Bucks/day)
    - **Deposit limits:** Optional min/max deposit amounts
    - **Withdrawal cooldown:** Optional cooldown to prevent rapid deposit/withdraw gaming
  - **Key design decisions:**
    - Interest compounds daily on deposited balance
    - Interest is only paid if the money has been deposited for a minimum duration (e.g., must be deposited before the interest tick)
    - Bank balance is separate from wallet — gambling commands use wallet only
  - **Output:** Detailed spec documented in this plan

- [x] **16.2 — Research free stock market API for virtual stock trading**
  - **What:** Investigate free/API-key-less stock data APIs (e.g., Yahoo Finance, Alpha Vantage free tier, Finnhub, Polygon.io) that could provide real-time or delayed stock prices. Goal: allow players to invest their Bucks in real stocks and track portfolio value over time.
  - **Key criteria:** No API key or free tier, reliable, reasonable rate limits for a single Discord bot, provides at minimum daily close prices
  - **Design questions:** Should this be real-time or daily snapshots? How to handle market hours? How to prevent gaming the system with after-hours news?
  - **Note:** If this feature is implemented, the banking/bonds/stocks system should likely become its own economy cog rather than living scattered across leaderboard.
  - **Output:** API recommendation, integration approach, rate limit analysis

- [x] **16.3 — Design bond system (and potential stock trading)**
  - **What:** Define bond mechanics:
    - **Bond types:** Short-term (1 day, low yield), medium (3 days), long (7 days, highest yield)
    - **Bond purchase:** Lock currency for the bond duration, earn guaranteed return at maturity
    - **Early withdrawal penalty:** Can cash out early but forfeit some/all interest
    - **Bond limit:** Maximum number of active bonds per player
    - **Yield rates:** Configurable constants, higher than savings interest to reward commitment
  - **Output:** Detailed spec documented in this plan

- [x] **16.4 — Create EconomyLedger utility**
  - **Files:** New `utils/EconomyLedger.py`
  - **What:** JSON-persisted economy data with comprehensive tracking for all financial instruments. This is the **economy's own audit/transaction system**, separate from GamblingAudit.
  - **Two-tier audit architecture:**
    - **EconomyLedger (this module):** Tracks ALL internal economy operations — interest payments, bond purchases/maturities/early-cash, stock buy/sell, dividends, internal transfers between bank sub-accounts. These do NOT touch the player's wallet balance directly.
    - **GamblingAudit (existing):** Only used for `deposit` and `withdrawal` operations, since those are the only actions that change the player's wallet balance. Use game_keys `"bank_deposit"` / `"bank_withdrawal"`.
  - **Per-user data:**
    - Bank balance (separate from wallet)
    - Active bonds list
    - Stock portfolio (active positions)
  - **Bond tracking per-bond:** `{bond_id, user_id, type, amount, purchase_timestamp, maturity_timestamp, yield_rate, status (active/matured/cashed_early)}`
  - **Stock tracking per-position:** `{position_id, user_id, ticker, shares, buy_price, buy_timestamp}` — buy-in time required for P&L calculation
  - **Economy transaction ledger:** Every internal operation gets a timestamped entry with an audit ID:
    - `{tx_id, user_id, tx_type (interest/bond_purchase/bond_maturity/bond_early_cash/stock_buy/stock_sell/...), amount, details, timestamp}`
    - O(1) ID lookup index (same pattern as GamblingAudit)
    - Auto-purge entries >31 days
  - **Technical:** `asyncio.Lock`, atomic JSON writes, schema versioning (matching existing utility patterns)

- [x] **16.5 — Implement economy cog**
  - **Files:** New `cogs/economy.py` (or `cogs/bank.py` — may grow beyond just "bank")
  - **What:** Commands:
    - `!deposit <amount>` — Move currency from wallet to bank (logs to BOTH EconomyLedger AND GamblingAudit)
    - `!withdraw <amount>` — Move currency from bank to wallet (logs to BOTH EconomyLedger AND GamblingAudit)
    - `!bank` / `!balance` — View bank balance, interest earned, active bonds, stock portfolio summary
    - `!bond <type> <amount>` — Purchase a bond (logs to EconomyLedger only — no wallet change)
    - `!bonds` — View active bonds and maturity dates
    - `!stock buy <ticker> <amount>` — Buy shares with bank balance (logs to EconomyLedger only)
    - `!stock sell <ticker> [shares]` — Sell shares back to bank balance (logs to EconomyLedger only)
    - `!stock check [ticker]` / `!portfolio` — View current stock positions and P&L
    - `!bankhistory` / `!banktx` — View recent economy transactions (similar to `!audit` for gambling)
    - `!bankaudit [tx_id]` — Look up a specific economy transaction by ID
  - **Gates:** Channel enforcement, game enabled check (game_key: "bank")
  - **Interest task:** `tasks.loop` that runs daily and pays interest to all depositors
  - **Bond maturity task:** `tasks.loop` that checks for matured bonds and pays out

- [x] **16.6 — Integration and admin hooks**
  - **Files:** `cogs/economy.py`, `utils/EconomyLedger.py`, `cogs/leaderboard.py`
  - **What:**
    - Deposit/withdrawal log to GamblingAudit (wallet change) + EconomyLedger (bank record)
    - All other economy operations (interest, bonds, stocks) log to EconomyLedger ONLY
    - Add "bank" to `KNOWN_GAMES` in GameMgmt so it can be enabled/disabled
    - Add bank balance + portfolio value to `!mystats` dashboard
    - Admin commands: `!setinterest <rate>`, `!bankstats` (total deposits, interest paid out, bonds outstanding, stock positions)

- [x] **16.7 — Tests**
  - **Files:** New `tests/test_economy_ledger.py`
  - **What:** 29 tests covering deposit/withdraw, interest (rate + cap), bond lifecycle, stock buy/sell P&L, transaction logging, economy stats, persistence.
  - **Status:** Done (2026-03-29)

- [x] **16.8 — Update 'wallet' terminology and real interest rates**
  - **Files:** `cogs/leaderboard.py`, `cogs/casino.py`, `cogs/trivia.py`, `cogs/economy.py`
  - **What:** Replaced "Balance"/"New Balance" with "Wallet"/"Wallet Balance" across all user-facing embeds. Added Banking & Bonds section to `!rates`. Bank interest now tracks real US 13-week Treasury bill rate via yfinance (cached 24h, falls back to constant).
  - **Status:** Done (2026-03-29)

**Commit after each sub-task.**

---

### Phase 17: Admin Cooldown Reset & Transfer Cooldown Tuning
**Goal:** Add a universal admin command to reset game cooldowns for any player, and tune the transfer cooldown.

**Why:** Currently only the RPG cog has an admin cooldown reset command. Trivia and transfer cooldowns have no admin override. When a cooldown glitches or an admin needs to help a player, there's no way to clear it without restarting the bot.

**Estimated scope:** `cogs/leaderboard.py` (admin command), `cogs/trivia.py`, `cogs/rpg.py`, `utils/ServerLeaderboard.py`

- [x] **17.1 — Lower transfer cooldown to 10 minutes**
  - **Files:** `utils/ServerLeaderboard.py`, `cogs/leaderboard.py`
  - **What:** Change `TRANSFER_COOLDOWN_SECONDS` from 3600 (1 hour) to 600 (10 minutes). Update help text references.
  - **Status:** Done (2026-03-29)

- [x] **17.2 — Add `!resetcooldown` admin command**
  - **Files:** `cogs/leaderboard.py`, `cogs/trivia.py`, `utils/ServerLeaderboard.py`
  - **What:** Universal admin command to reset game cooldowns:
    - `!resetcooldown <key> @player` — Reset a specific player's cooldown
    - `!resetcooldown <key>` — Reset ALL players' cooldowns for that key
    - `!resetcooldown help` — Show usage and valid cooldown keys
  - **Supported keys:** `trivia`, `triviaall`, `quest`/`rpgquest`, `transfer`, `daily`, `dispatch`
  - **Implementation:**
    - Trivia: cross-cog call to Trivia cog's new `reset_trivia_cooldown()` / `reset_triviaall_cooldown()` methods
    - Quest/transfer/daily/dispatch: new reset methods in ServerLeaderboard + `reset_all_cooldowns_for_key()` bulk helper
    - Admin help section updated, help keyword supported
  - **Status:** Done (2026-03-29)

**Commit after each sub-task.**

---

### Phase 18: AI-Generated Trivia (Ollama)
**Goal:** Add `!aitrivia` and `!aitriviaall` commands that use the local Ollama LLM to generate trivia questions on the fly, giving players a unique experience alongside the existing OpenTDB-based trivia.

**Why:** The bot already runs Ollama for RPG quests — trivia generation is a natural second use case that adds variety. AI-generated questions are never repeated and can span any topic. The trade-off is generation latency (~10-30s on CPU), but the RPG cog already has a proven pattern for handling that with loading/status messages.

**Estimated scope:** `cogs/trivia.py`, `utils/llm.py`, `utils/GameMgmt.py`, `utils/constants.py`

- [x] **18.1 — Add LLM trivia generation function to utils/llm.py**
  - **Files:** `utils/llm.py`
  - **What:** New `generate_trivia_json(prompt)` function that calls Ollama with `format="json"` and returns a validated trivia question dict. Structure:
    ```json
    {
      "question": "What is the capital of France?",
      "correct_answer": "Paris",
      "incorrect_answers": ["London", "Berlin", "Madrid"],
      "category": "Geography",
      "difficulty": "easy"
    }
    ```
  - **Prompt design:** System prompt should instruct the LLM to:
    - Generate exactly one trivia question with a clear, unambiguous correct answer
    - Randomly vary the number of answer options between 4 and 6 (AI trivia special feature)
    - Include plausible-sounding wrong answers that are definitively incorrect
    - Assign a difficulty (easy/medium/hard) that matches the question's actual difficulty
    - Pick from a wide range of categories (science, history, geography, pop culture, sports, etc.)
    - Keep questions and answers concise (no long paragraphs)
    - Ensure the correct answer is factually verifiable
  - **Validation:** Check required keys, correct_answer is a string, incorrect_answers is a list of 3-5 strings, difficulty is one of easy/medium/hard
  - **Error handling:** Store errors in `generate_trivia_json.last_error` (same pattern as quest generation)
  - **Temperature:** Use ~0.9 for variety

- [x] **18.2 — Implement `!aitrivia` command**
  - **Files:** `cogs/trivia.py`
  - **What:** New `!aitrivia` (alias `!ait`) command that functions identically to `!trivia` except:
    - Uses `generate_trivia_json()` instead of OpenTDB API for question sourcing
    - Shows Ollama loading/status messages during generation (same pattern as RPG cog):
      - `"⏳ Connecting to AI..."` if server unreachable
      - `"⏳ Loading AI model..."` if model not loaded yet
      - `"🧠 Generating trivia question..."` when generating
      - Pulsing embed with elapsed time every 5 seconds (reuse/adapt `_pulse_generating_embed` from rpg.py)
      - `"❌ Trivia Generation Failed"` on error with reason and cooldown refund
    - Supports 4-6 answer buttons (randomly chosen by the LLM) instead of always 4
    - Has its own `help` keyword: `!aitrivia help` shows how the command works, mentions the AI generation, variable answer count, etc.
  - **Scoring/streaks:** Same reward amounts, streak system, and loss penalties as regular trivia
  - **Cooldown:** Same `TRIVIA_COOLDOWN_SECONDS` (60s), tracked in a separate `_aitrivia_cooldowns` dict (so regular trivia and AI trivia cooldowns are independent)
  - **Cooldown refund:** If generation fails, refund the cooldown (same as RPG quest pattern)
  - **Steal phase:** Same steal window mechanics as regular trivia
  - **Trivia slot:** Shares the same `_claim_trivia_slot()` / `_active_trivia_token` system so only one trivia question (regular or AI) can be active at a time
  - **Embed styling:** Same embed layout as regular trivia but with an "🤖 AI Trivia" title/badge so players know it's AI-generated. Show the number of options (e.g., "5 options" in footer) as a subtle hint that this one's different.

- [x] **18.3 — Implement `!aitriviaall` command**
  - **Files:** `cogs/trivia.py`
  - **What:** AI version of `!triviaall` — anyone can answer, first correct answer wins. Same generation flow as 18.2 but with the "all" scoring model:
    - No steal phase (everyone can answer from the start)
    - First correct answer wins the reward
    - Wrong answers don't penalize
  - **Cooldown:** Same `TRIVIA_ALL_COOLDOWN_SECONDS` (45s), tracked in a separate `_aitriviaall_cooldowns` dict
  - **Help keyword:** `!aitriviaall help`
  - **Aliases:** `!aita`

- [x] **18.4 — GameMgmt and audit integration**
  - **Files:** `utils/GameMgmt.py`, `cogs/trivia.py`, `utils/constants.py`
  - **What:**
    - Add `"aitrivia"` and `"aitriviaall"` to `KNOWN_GAMES` with display names `"🤖 AI Trivia"` and `"🤖 AI Everyone Trivia"`
    - Add default enabled states to `DEFAULT_STATES` in GameMgmt.py
    - Gate both commands with `_check_game_enabled(ctx, "aitrivia")` / `_check_game_enabled(ctx, "aitriviaall")`
    - All scoring uses `GamblingAudit.record_result()` with game_key `"aitrivia"` / `"aitriviaall"`
    - All balance changes use `record_game_result()` with the correct game key
    - Ensure `!gamestats` and `!audit` correctly display AI trivia entries
  - **Add to game_states.json:** Default entries for new game keys

- [x] **18.5 — Cooldown reset integration**
  - **Files:** `cogs/leaderboard.py`, `cogs/trivia.py`
  - **What:**
    - Add `_aitrivia_cooldowns` and `_aitriviaall_cooldowns` dicts to Trivia cog
    - Add `reset_aitrivia_cooldown()` and `reset_aitriviaall_cooldown()` methods to Trivia cog
    - Register `"aitrivia"` and `"aitriviaall"` in `COOLDOWN_KEYS` on the leaderboard cog's `!resetcooldown` command
    - Update `!resetcooldown help` to list the new keys

- [x] **18.6 — Help text, cmdhelp, and documentation**
  - **Files:** `cogs/leaderboard.py` (HelpView/cmdhelp), `cogs/trivia.py`, docs/
  - **What:**
    - Add AI Trivia section to `!cmdhelp` trivia category
    - Both commands support `help` keyword showing: how it works, that questions are AI-generated, variable 4-6 options, same rewards/streaks as regular trivia, generation may take a moment
    - Update `CLAUDE.md` cog descriptions to mention AI trivia
    - Update `docs/FEATURE_GAPS.md` if there are relevant items
    - Consider adding `docs/AI_TRIVIA.md` with: design decisions, LLM prompt details, how answer count variation works, performance expectations, troubleshooting (Ollama not running, model not pulled)

- [x] **18.7 — Tests**
  - **Files:** `tests/test_trivia.py` or new `tests/test_ai_trivia.py`
  - **What:**
    - Test `generate_trivia_json()` validation logic (valid input, missing keys, wrong types, 4/5/6 answer variations)
    - Test AI trivia cooldown tracking (separate from regular trivia cooldowns)
    - Test that aitrivia/aitriviaall are gated by GameMgmt enable/disable
    - Test cooldown reset integration for aitrivia/aitriviaall keys

**Commit after each sub-task.**

---

### Phase 19: Economy Payout Balance Review
**Goal:** Audit all hardcoded (non-wager-based) payout values across the bot and evaluate whether they're balanced relative to the economy. Specifically, trivia rewards may be too low compared to gambling payouts.

**Why:** Players who choose trivia/quests over gambling should still feel rewarded. If trivia pays 10-50 Bucks while a single coinflip can pay thousands, the non-gambling activities feel pointless. A balance pass ensures all activities are worth engaging with.

**Estimated scope:** `utils/ServerLeaderboard.py` (constants), `utils/constants.py`, all cogs with fixed payouts

- [x] **19.1 — Audit all fixed payout values**
  - **Status:** Complete (2026-03-29). Full findings below.
  - **Current fixed payouts:**

    | Category | Item | Current Value | File:Line |
    |----------|------|--------------|-----------|
    | **Trivia** | Easy reward | 10 | ServerLeaderboard.py:32 |
    | | Medium reward | 30 | ServerLeaderboard.py:33 |
    | | Hard reward | 50 | ServerLeaderboard.py:34 |
    | | Loss penalty | 5 | ServerLeaderboard.py:35 |
    | | 5-streak bonus | 500 (hardcoded in trivia.py:371) | trivia.py:371 |
    | **Quest** | Min reward | 20 | ServerLeaderboard.py:27 |
    | | Max reward | 80 | ServerLeaderboard.py:28 |
    | | Success chance | 80% | ServerLeaderboard.py:26 |
    | **Daily** | Daily claim | 100 | ServerLeaderboard.py:22 |
    | **Voice** | Bucks/minute | 1 | ServerLeaderboard.py:21 |
    | **Dispatch** | Low-stakes reward | 200-400 | leaderboard.py:172-178 |
    | | Mid-tier reward | 350-750 | leaderboard.py:182-197 |
    | | High-stakes reward | 600-1200 | leaderboard.py:201-207 |
    | | Tier multipliers | 1.0x / 1.5x / 2.5x | leaderboard.py:905 |

  - **Key imbalance:** Trivia easy (10 Bucks) vs dispatch low-stakes (200-400) is a 20-40x gap for comparable effort. A player could earn more from one dispatch than 20 easy trivia questions. Quest rewards (20-80) are also quite low.

- [x] **19.2 — Audit slots emoji count vs Vegas odds**
  - **Status:** Complete (2026-03-29). Full findings below.
  - **Setup:** 8 symbols per reel (`SLOTS_SYMBOLS` in ServerLeaderboard.py:39), uniform distribution, 3 identical reels.
  - **Probabilities vs Vegas:**

    | Outcome | Bot Probability | Vegas Typical | Bot Payout |
    |---------|----------------|---------------|------------|
    | 3-of-a-kind | 1.5625% (8/512) | 1-5% | 20x |
    | 2-of-a-kind | 32.8125% (168/512) | 20-30% | 2x |
    | No match | 65.625% (336/512) | 65-75% | 0x (loss) |

  - **Expected return:** 0.96875 per unit wagered → **house edge = 3.125%**
  - **Verdict:** House edge is healthy (Vegas range: 2-15%). However, the 2-of-a-kind rate (32.8%) is above Vegas range (~20-30%), meaning players *feel* like they win often. The math is balanced but the *frequency of wins* is higher than Vegas.
  - **Options if adjustment wanted:**
    - Add more symbols (12 symbols → 2-match drops to ~22.9%, house edge rises to ~13%)
    - Add weighted symbol probabilities (rare 7s/diamonds, common fruits)
    - Keep as-is — 3.1% house edge is already reasonable

- [x] **19.3 — Propose rebalanced values**
  - **What:** Based on 19.1/19.2 findings, propose adjusted values. Key considerations:
    - **Trivia:** Bot owner wants easy base at 50 Bucks. Scale medium/hard proportionally.
    - Hard trivia should pay noticeably more than easy
    - Streak bonuses should incentivize continued play
    - Quest rewards should reflect the time investment (especially with LLM generation wait)
    - Daily claim should be enough to do something with but not inflate the economy
    - Slots: decide whether to adjust symbol count or keep as-is (3.1% edge is fine mathematically)
  - **Output:** Proposed values with rationale, presented to bot owner for approval before implementation

- [x] **19.4 — Implement approved changes**
  - **Status:** Done (2026-03-29). Trivia: 50/150/250, loss 25, streak 1000. Quest: 50-250. Slots unchanged.
  - **Files:** `utils/ServerLeaderboard.py`, `utils/constants.py`
  - **What:** Update constants to approved values. All values should remain as named constants (no magic numbers).

**Commit after each sub-task.**

---

## Current Status

**Active phase:** None — Phase 16 complete
**Next task:** Phase 15 (Video Poker monitoring) when data is available
**Pending:** None — Ollama toggle confirmed staying on local LLM (2026-03-29)
**Upcoming:** Phase 15 (Video Poker monitoring), Phase 16 (Banking & Economy System)
**Deferred:** Phase 5.5 (split large cogs) — revisit when test coverage supports safe refactoring

### Completion Tracker

| Phase | Description | Tasks | Done | Status |
|-------|-------------|-------|------|--------|
| 1 | Data Safety & Reliability | 4 | 4 | Complete |
| 2 | Security Hardening | 6 | 5 | Complete (2.3 skipped) |
| 3 | Concurrency Fixes | 3 | 3 | Complete |
| 4 | Performance Optimization | 4 | 4 | Complete |
| 5 | Architecture Cleanup | 5 | 4 | Complete (5.5 deferred) |
| 6 | Feature Completion | 5 | 5 | Complete |
| 7 | RPG LLM Backend Migration | 4 | 4 | Complete |
| 8 | Slash Command Parameter Audit | 3 | 3 | Complete |
| 9 | Negative Balance Economy Logic | 5 | 5 | Complete |
| 10 | Gambling Audit Deep Dive | 5 | 5 | Complete |
| 11 | RNG Quality Review | 4 | 4 | Complete |
| 12 | Comprehensive Unit Test Coverage | 9 | 9 | Complete |
| 13 | Docker & Requirements Consolidation | 4 | 4 | Complete |
| 14 | Host Info Command | 1 | 1 | Complete |
| 15 | Video Poker Balance Review | 4 | 1 | In Progress (15.1 done, 15.3 skipped, 15.2/15.4 pending) |
| 16 | Banking & Economy System | 8 | 8 | Complete |
| 17 | Admin Cooldown Reset | 2 | 2 | Complete |
| 18 | AI-Generated Trivia (Ollama) | 7 | 7 | Complete |
| 19 | Economy Payout Balance Review | 4 | 4 | Complete |
| **Total** | | **88** | **83** | Phase 15 monitoring only |

---

## Change Log

| Date | Agent | What changed |
|------|-------|-------------|
| 2026-03-28 | Claude Code | Created initial plan with 7 phases, 33 tasks |
| 2026-03-28 | Claude Code | Completed Phase 1: atomic writes, error handling, corruption recovery, startup backups |
| 2026-03-28 | Claude Code | Added Phase 8 (LLM migration); skipped task 2.3 (AI JSON validation) pending backend swap |
| 2026-03-28 | Claude Code | Completed Phase 2: externalized IDs, input validation, per-user RPG rate limit, allow_negative audit, exception logging |
| 2026-03-28 | Claude Code | Completed Phase 3: music queue lock, poker TOCTOU docs, cross-cog dependency validation |
| 2026-03-28 | Claude Code | Merged old Phase 4 + Phase 12 into new Phase 11 (comprehensive testing); moved to end since all code changes should complete first. Shifted Phases 5-11 up to 4-10. Total: 11 phases, 53 tasks. |
| 2026-03-28 | Claude Code | Completed Phase 4: audit log indexing, stats cache, pagination bounds, embed field guards |
| 2026-03-28 | Claude Code | Completed Phase 5 (5.5 deferred): centralized constants, embed helpers, standardized naming, JSON schema versioning |
| 2026-03-28 | Claude Code | Added Phase 11 (RNG quality review); bumped testing to Phase 12 |
| 2026-03-28 | Claude Code | Completed Phase 6: refund command (already existed), RPG integration, RPG stats/progression, runtime config, mystats dashboard |
| 2026-03-28 | Claude Code | Phase 7.1 complete: Ollama + qwen2.5:3b recommended; updated 7.2-7.4 for togglable backend; Docker confirmed viable (sidecar pattern) |
| 2026-03-28 | Claude Code | Added Phase 13 (Docker & requirements consolidation) |
| 2026-03-28 | Claude Code | Completed Phase 7: utils/llm.py (Ollama + validation), togglable backend in RPG cog, 60s cooldown for local LLM |
| 2026-03-28 | Claude Code | Completed Phase 13: consolidated requirements, updated Dockerfile, created docker-compose.yml with Ollama sidecar, updated docs |
| 2026-03-28 | Claude Code | Added Phase 14 (host info command) |
| 2026-03-29 | Claude Code | Added Phase 15 (video poker balance review) — fixed payout bug (bet+payout→payout only). Added Phase 16 (banking & interest system) design plan. Fixed lottery reminder ticket count cross-check. |
| 2026-03-29 | Claude Code | Completed Phase 17: transfer cooldown 1h→10m, universal !resetcooldown admin command (trivia, triviaall, quest, transfer, daily, dispatch) |
| 2026-03-29 | Claude Code | Added Phase 18: AI-Generated Trivia via Ollama (!aitrivia, !aitriviaall) — 7 tasks covering LLM generation, commands, GameMgmt/audit integration, cooldown reset, help/docs, tests |
| 2026-03-29 | Claude Code | Completed Phase 18: !aitrivia/!aitriviaall fully implemented. Added stock API research to Phase 16, slots emoji audit to Phase 19. |
| 2026-03-29 | Claude Code | Phase 16 complete: EconomyLedger, economy cog (deposit/withdraw/bond/stock), yfinance for stocks + real T-bill interest rate, Bank cmdhelp, wallet terminology, 29 tests, !rates banking section. |
| 2026-03-28 | Claude Code | Completed Phase 14: !host command with hostname, Docker detection, OS, Python version, uptime |
| 2026-03-28 | Claude Code | Phase 8.1-8.2: fixed 8 commands with 12 params changed from optional to required; removed dead null-check code |
| 2026-03-28 | Claude Code | Completed Phase 9: economy rules documented, trivia loss fixed (allow_negative), debt gate on 17 wager commands, 5 economy tests |
| 2026-03-28 | Claude Code | Completed Phase 10: poker added to KNOWN_GAMES + game gate, audit help text updated (6 missing games, 6 missing outcomes), gamestats describe fixed, mystats added to help, purge logic verified correct |
| 2026-03-28 | Claude Code | Completed Phase 11: audited 30 RNG calls, confirmed global state pollution, created per-cog isolated Random instances via utils/rng.py, 28 distribution tests |
| 2026-03-28 | Claude Code | Completed Phase 12: 311 total tests (from 13 baseline), fixtures improved, utility/casino/trivia/music/integration/boundary tests, CI workflow (disabled), TESTING_GUIDE.md |
| 2026-03-28 | Claude Code | ALL PHASES COMPLETE — 59/62 tasks done, 3 pending human action |
