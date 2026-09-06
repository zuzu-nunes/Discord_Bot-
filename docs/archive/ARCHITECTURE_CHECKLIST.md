# Architecture Checklist

**Last updated:** 2026-03-28

## Refactoring

- [ ] **Split large cogs into submodules** — `cogs/leaderboard.py` (~2,577 lines) and `cogs/casino.py` (~2,843 lines) are unwieldy. Consider splitting into `leaderboard/{economy,shop,admin,social}.py` and `casino/{cards,dice,misc}.py` with a shared base.
- [x] **Centralize magic numbers** — Timeouts, multipliers, and thresholds are scattered across cogs. Create a `utils/constants.py` (or add to existing utils) so they're discoverable and configurable.
- [x] **Extract embed builder helpers** — Multiple cogs repeat the same `discord.Embed(color=..., title=...)` patterns for win/loss/error results. A shared `utils/embeds.py` with `build_result_embed()`, `build_error_embed()` would reduce duplication.
- [x] **Standardize naming conventions** — Mix of `game`, `game_name`, `game_key` for the same concept across cogs. Pick one and use it consistently.

## Concurrency

- [x] **Add lock to music queue operations** — `cogs/music.py` `self.queue` and `self.current_song` are modified by multiple async paths without a lock. Add an `asyncio.Lock` to protect queue mutations.
- [ ] **Review ServerLeaderboard lock granularity** — Single lock for all operations is safe but coarse. Consider per-user or per-operation locks if contention becomes measurable.
- [x] **Document TOCTOU windows** — `cogs/poker.py` `_can_commit()` checks balance then commits separately. The lock covers this, but document the assumption so future changes don't break it.

## Data Layer

- [x] **Add JSON schema versioning** — Data files have no version field. Ad-hoc migrations (e.g., lottery `entries` -> `tickets`) are fragile. Add a `"schema_version"` field and a migration runner.
- [x] **Implement atomic writes** — Write to a temp file then rename, instead of writing directly to the data file. Prevents corruption on crash mid-write. *Fixed 2026-03-28.*
- [x] **Add data backup on startup** — Copy current JSON files to `data/backups/` before the bot starts modifying them. Simple insurance against corruption. *Fixed 2026-03-28: `utils/backup.py` + call in `main.py`.*

## Cog Dependencies

- [x] **Formalize cross-cog interface** — Casino/Trivia depend on Leaderboard via `bot.get_cog('Leaderboard')`, which returns `None` if load order changes. Consider adding startup validation that required cogs are loaded.
- [ ] **RPG cog integration** — `cogs/rpg.py` is partially integrated. It needs proper channel enforcement, audit logging, and game management gating like other game cogs.
