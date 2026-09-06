# Feature Gaps and Incomplete Implementations

**Last updated:** 2026-03-29

## Incomplete Features

- [x] **RPG stats are hardcoded** — `cogs/rpg.py:~289` sets `user_stats = {"strength": 12, "agility": 8, "intelligence": 15, "luck": 5}` for all users. There's a TODO comment to replace with real RPG inventory validation. Needs a progression/leveling system tied to `ServerLeaderboard`.
- [ ] **RPG sell_item is skeletal** — `cogs/rpg.py` `sell_item` command exists but inventory integration with leaderboard shop is incomplete.
- [ ] **Shop items not usable** — `cogs/leaderboard.py` defines `SHOP_ITEMS` but many items have no `!use` implementation or their effects are minimal.
- [x] **Refund mechanism has no UI** — `utils/GamblingAudit.py` has `claim_refund_target()` and `finalize_refund_invalidation()` methods, but no admin command exposes them. Need a `!refund <audit_id>` command.
- [ ] **Poker state not persisted** — If the bot crashes mid-game, all poker state (pots, hands, bets) is lost. Players lose their committed chips with no recovery.
- [ ] **Music queue not persisted** — Queue is lost on restart. No way to resume playback after a crash or reboot.

## Missing Features (Suggested)

- [ ] **Crash recovery for games** — Checkpoint active game state (poker, trivia) to a file so it can be restored on restart.
- [x] **User statistics dashboard** — A `!mystats` or `!dashboard` command showing a user's complete history across all games, win rates, streaks, etc.
- [x] **Configurable channel/admin IDs** — Move from hardcoded to a `!config` admin command or config file that can be updated at runtime.
- [x] **Cooldown system for economy commands** — Transfer has a 10-minute cooldown, daily uses a reset-window system. Admin `!resetcooldown` command can clear any cooldown (trivia, triviaall, quest, transfer, daily, dispatch) for one or all users.
- [ ] **Event/webhook logging** — Send important events (large wins, admin actions, errors) to a Discord webhook for monitoring.

## LLM Backend Migration

- [x] **Replace Gemini API with local LLM** — Ollama (`qwen2.5:3b`) is now the default backend (`USE_LOCAL_LLM = True` in `cogs/rpg.py`). Gemini path remains as a fallback. JSON validation + auto-patching of malformed nodes is in `utils/llm.py`.

## RPG System Roadmap

The RPG cog (`cogs/rpg.py`) is the least mature part of the bot. Key gaps:

- [x] Real character stats tied to user data in ServerLeaderboard
- [ ] Equipment/inventory system integrated with shop
- [x] Quest rewards that affect economy balance — `!quest` random CYOA awards +500–1000 Bucks on good endings and deducts 200–500 Bucks on bad endings. Balance floored at 0.
- [ ] Quest difficulty scaling based on user level
- [ ] Quest history and completion tracking
- [x] Proper channel enforcement and game management gating
- [x] Audit logging for quest rewards
