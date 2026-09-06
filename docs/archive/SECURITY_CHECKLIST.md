# Security Checklist

**Last updated:** 2026-03-28

## Critical

- [x] **Hardcoded Discord IDs in source** — `cogs/leaderboard.py` has `ALLOWED_TEXT_CHANNEL_IDS` and `ADMIN_USER_IDS` hardcoded. Move to `.env` or a `config.json` loaded at startup. *Fixed 2026-03-28: Moved to `data/config.json` with fallback defaults.*
- [ ] **Unvalidated AI-generated JSON in RPG** — `cogs/rpg.py` merges Gemini API responses directly into `data/quests.json` via `existing_quests.update(new_quest_data)`. Validate schema before writing. Malformed API responses could corrupt the quest file.
- [x] **Missing write error handling** — `utils/ServerLeaderboard.py` `_save_data()` does `json.dump()` with no try/except. If disk is full or permissions change, data is silently lost. Same applies to `GamblingAudit` and `GameMgmt` save paths. *Fixed 2026-03-28: All three utilities now use atomic writes with error logging.*

## High

- [x] **No input bounds on poker raises** — `cogs/poker.py` `RaiseModal` converts user input to int but doesn't enforce min/max. A user could enter astronomically large numbers. Add bounds validation.
- [x] **No per-user rate limiting on API calls** — `cogs/rpg.py` has a daily server-wide limit for Gemini API but no per-user throttle. A single user could consume the entire daily quota.
- [x] **`allow_negative` parameter in `modify_currency()`** — Audited all callers. Both uses (poker settlement rollback, dispatch mission penalty) are intentional and bounded. Comments added. *Audited 2026-03-28.*

## Medium

- [x] **Silent exception swallowing** — Multiple `except Exception: pass` blocks (e.g., `cogs/poker.py` `update_table_message`). Replace with specific exception types and add logging.
- [ ] **No admin permission decorators** — Admin commands rely solely on hardcoded ID checks. Add `@commands.check()` decorators as a defense-in-depth layer.
- [x] **JSON file corruption recovery** — If any JSON data file is corrupted (e.g., partial write during crash), the bot fails to start with no recovery path. Add try/except on load with backup/fallback to empty state. *Fixed 2026-03-28: All three utilities now recover from corruption via .bak files or empty-state fallback.*

## Low

- [ ] **Lottery quick-pick deduplication** — `cogs/lottery.py` generates random numbers without guaranteeing uniqueness within a single purchase. Use `random.sample()` or check for duplicates.
- [ ] **No HTTPS/TLS validation on yt-dlp URLs** — Music cog passes user-provided URLs to yt-dlp without URL scheme validation. Consider restricting to known domains.
