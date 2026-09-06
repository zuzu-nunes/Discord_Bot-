# Activity Earning Plan

Earn Bucks for time spent playing real games (Overwatch, Apex, etc.) detected via Discord Rich Presence. **Design only — not yet implemented.**

## Goal

Reward members for being active in tracked games while connected to Discord. Tick payouts on a fixed cadence (e.g. every 15 min) for as long as their `member.activities` shows the tracked game.

---

## Feasibility — verified

- Discord exposes activities via `member.activities` (list of `Activity` / `Game` / `Spotify` / `CustomActivity`).
- `on_presence_update(before, after)` fires when a user starts/stops/switches activities.
- The activity has a `name` (e.g. `"Overwatch 2"`) and a `start` datetime when set by Rich Presence.
- Bot currently runs with `discord.Intents.default()` + `message_content` + `voice_states` (`main.py:38–41`). **`presences` is OFF.**

### Required change to bot setup

```python
intents.presences = True   # privileged intent
intents.members  = True    # already on via default? verify — needed to read activities reliably
```

Both must also be enabled in the **Discord Developer Portal → Bot → Privileged Gateway Intents**. Bot is under 100 guilds so no Discord approval workflow required.

---

## Anti-abuse strategy

Pure "playing X" detection is gameable — Steam/Battle.net keep broadcasting Rich Presence while a user AFKs in menus or alt-tabs out. Mitigations, in order of importance:

1. **Daily cap per user.** Hard ceiling on Bucks earned per UTC day from activity (e.g. 5,000). Past the cap, tracking continues for stats but no payout.
2. **Status must be `online` or `dnd`.** Skip ticks when `member.status` is `idle` or `offline`. Discord auto-flips to idle after ~10 min of OS inactivity, which is exactly the AFK signal we want.
3. **Voice-channel bonus (×1.5).** Don't *require* voice (kills solo-queue players) but pay 1.5× during ticks where the user is in any guild voice channel. Check `member.voice` at tick time, not start-of-session, so leaving VC mid-session correctly drops the bonus on the next tick.
4. **Tick cadence enforced server-side.** Don't trust client timestamps. Award only at fixed intervals from when *we* observed the activity start.
5. **Single activity per tick.** If a user has Overwatch + Spotify simultaneously, only the highest-priority *game* counts (ignore listening/streaming/custom).
6. **Allowlist only.** Don't pay for arbitrary games — explicit whitelist of titles + aliases.

---

## Payout rates — locked

**Decisions made 2026-05-05:**

| Knob | Value |
|---|---|
| Base rate | **300 Bucks / 15 min** (1,200/hr) |
| Daily cap | **5,000 Bucks/day** from activity earning |
| Voice multiplier | **×1.5 while in any guild voice channel** (ships day 1) |
| Tick cadence | 15 min, server-clocked from observed activity start |
| Daily reset | **UTC midnight** (calendar day, not rolling 24h) |
| Streaming activity | Not paid (gameplay only) |

Context for calibration:

| Earning source | Rough rate |
|---|---|
| Daily reward | 100/day (+ tier bonus) |
| Trivia base correct | 50/question (15s cooldown → ceiling ~12k/hr if perfect & no streak gates) |
| Trivia 5-streak jackpot | +1,000 |
| Trivia 10-streak jackpot | +5,000 |
| `!gamble` fair flip | 2.0× expected value (penalty 1.10× during farm window) |
| **Activity earning (gameplay)** | **300/15min** → ~4hr 10min to hit cap |
| **Activity earning (in VC)** | **450/15min** → ~2hr 50min to hit cap |

The cap applies to *total* daily activity earnings (base + voice multiplier combined). All numbers should live as constants in `utils/ServerLeaderboard.py` next to `DAILY_REWARD_AMOUNT`:

```python
ACTIVITY_PAYOUT_PER_TICK   = 300
ACTIVITY_TICK_MINUTES      = 15
ACTIVITY_DAILY_CAP         = 5_000
ACTIVITY_VOICE_MULTIPLIER  = 1.5
```

---

## Architecture

### New cog: `cogs/activity_earning.py`

Responsibilities:
- Subscribe to `on_presence_update`.
- Maintain in-memory `dict[user_id, ActiveSession]` of users currently playing tracked games.
- Background `tasks.loop(minutes=15)` that walks active sessions, validates status/activity still match, awards Bucks, logs to audit, persists.
- Persist session start times so a bot restart doesn't reset everyone's progress.

### New utility: `utils/activity_tracker.py`

Pure-ish module:
- `TRACKED_GAMES: dict[str, GameConfig]` — canonical names + aliases.
- `match_game(activity_name: str) -> str | None` — resolve raw Rich Presence name → canonical key.
- `ActiveSession` dataclass: `user_id, game_key, started_at, last_paid_at, total_paid_today`.
- Loaded/saved via `data/activity_sessions.json` (gitignored like all data files).

### New game keys

Add to `KNOWN_GAMES` in `utils/GameMgmt.py`:
- `activity_earn` — single key for the whole feature, so admins can `!games disable activity_earn`.

Add `activity_earn` to `GamblingAudit._NON_GAMBLING_KEYS` so it doesn't pollute the `!house` profit calc.

### Game allowlist (initial)

Start small, grow on request:
```
"Overwatch 2"     → overwatch
"Overwatch"       → overwatch
"Apex Legends"    → apex
"Counter-Strike 2"→ cs2
"VALORANT"        → valorant
"League of Legends"→ lol
"Marvel Rivals"   → rivals
"Fortnite"        → fortnite
"Minecraft"       → minecraft
"Rocket League"   → rocketleague
```

Stored in `utils/activity_tracker.py` as a constant; admin command `!activity addgame "<name>" <key>` to grow it without code changes (write-through to `data/config.json`).

---

## Commands to add

All prefix-only (slash command limit is hit per CLAUDE.md):

| Command | Purpose |
|---|---|
| `!activity` | Show your current session (game, elapsed, Bucks earned this session, daily-cap remaining) |
| `!playtime [@user]` | Show today / week / all-time playtime per game |
| `!gameleaderboard [game]` | Top 10 players by hours in a game (or overall) |
| `!activity games` | List tracked games + payout rate |
| `!activity addgame <name> <key>` | Admin — extend allowlist |
| `!activity removegame <key>` | Admin — remove from allowlist |
| `!activity stats` | Admin — total Bucks paid out today/week from activity earning |

---

## Data model

`data/activity_sessions.json`:
```json
{
  "active": {
    "<user_id>": {
      "game_key": "overwatch",
      "started_at": "2026-05-05T19:30:12Z",
      "last_paid_at": "2026-05-05T19:45:12Z",
      "guild_id": 123456
    }
  },
  "daily": {
    "<user_id>": {
      "date": "2026-05-05",
      "earned": 1200,
      "by_game": {"overwatch": 800, "apex": 400}
    }
  },
  "lifetime": {
    "<user_id>": {
      "overwatch": {"seconds": 14400, "bucks": 7200},
      "apex": {"seconds": 3600, "bucks": 1800}
    }
  }
}
```

Writes go behind `asyncio.Lock` per the data-boundary rule.

---

## Implementation steps

1. **Intent flip.** Enable `presences` + `members` in Developer Portal *first*; bot will fail to start with privileged intents requested but not granted.
2. **`utils/activity_tracker.py`** — constants, dataclasses, JSON load/save behind a lock.
3. **`cogs/activity_earning.py`** — presence handler + background payout loop + commands.
4. **Wire into Leaderboard** — payouts go through `ServerLeaderboard.add_balance` (or equivalent) so tier bonuses / spam penalties stay consistent.
5. **Audit log** — every payout logs via `GamblingAudit.record_result(game_key="activity_earn", ...)`. Add `activity_earn` to `_NON_GAMBLING_KEYS`.
6. **Game registry** — add `activity_earn` to `KNOWN_GAMES`, `DEFAULT_STATES`, `data/game_states.json`, `_build_default_game_stats`.
7. **Help / cmdhelp** — update `HelpView._economy_embed` (it's an income source, not casino) and `!cmdhelp` output.
8. **Tests** — `tests/test_activity_earning.py` covering: tick math, daily cap, AFK skip (idle status), game switch resets `last_paid_at`, allowlist matching with aliases.
9. **Docs** — add a row to the `docs/` table in `CLAUDE.md`; create `docs/ACTIVITY_EARNING_GUIDE.md` if behavior gets complex enough to need user-facing docs.

---

## Game-switch behavior — locked

**Carry over partial ticks.** If a user switches tracked-game → tracked-game (e.g. Overwatch → Apex) mid-tick:

1. Compute pro-rata payout for elapsed time on the old game: `(elapsed_seconds / 900) * 300 * voice_mult`.
2. Round down to nearest whole Buck. Apply daily cap.
3. Log to audit as a normal activity payout for the old game.
4. Start a fresh session on the new game with `started_at = now`.

If a user switches tracked → untracked (or stops gaming entirely), pay out the partial tick the same way and clear the session. This requires the presence handler to resolve session changes synchronously, not just on the 15-min loop.

**Edge cases to handle:**
- User flicker-switches between two games every 30s — the daily cap absorbs abuse, but log a warning if a user generates >20 sessions/hr.
- Bot restart with active sessions — on startup, treat persisted `started_at` as authoritative; pay the next tick at `started_at + N*15min` rather than restart-time.

## Acknowledged risks (accepted)

- **Anti-collusion**: 5 friends idling Overwatch in queue together still triggers payouts. Daily cap bounds it.
- **Rich Presence spoofing**: custom RPC clients can claim any game. Daily cap limits the payoff per account.
- **AAA launchers** (Battle.net, Steam) keep broadcasting after gameplay ends. The `idle` status check catches most of this; the cap catches the rest.

---

## Estimated effort

~4–6 hours including tests and help-page updates. Single-cog feature, no schema changes to existing data files.
