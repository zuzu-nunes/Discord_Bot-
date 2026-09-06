# Enforcement System Guide

The enforcement system monitors and penalizes users who violate rules enforced by shop items or admin actions.

## Overview

- **Cog:** `cogs/enforcement.py`
- **Audit utility:** `utils/EnforcementAudit.py`
- **Data files:** `data/enforcement.json` (active renames + channels), `data/enforcement_log.json` (audit log)
- **Check interval:** Every 2 hours + on bot startup

## Nickname Enforcement

When a Rename Token is used via `!use rename @user NewName` or `!use rename_5day @user NewName`, the target's nickname is enforced for the token's duration.

| Token | Cost | Duration | Penalty for early change |
|---|---|---|---|
| 1-Day Rename Token (`rename`) | 250,000 Bucks | 24 hours | -15 Social Score |
| 5-Day Rename Token (`rename_5day`) | 750,000 Bucks | 5 days | -15 Social Score |

If the target changes their nickname before the enforcement period expires:
1. The bot deducts 15 social score (can go negative)
2. The nickname is forcibly restored to the enforced name
3. A violation notice is posted to all configured enforcement channels
4. An enforcement audit entry is created with an `EF-` prefixed ID

The enforcement record remains active after a violation, so changing the nick again will trigger another penalty.

## Admin Commands

| Command | Alias | Description |
|---|---|---|
| `!enforcementchannel add` | `!ec add` | Add current channel for enforcement notices |
| `!enforcementchannel remove` | `!ec remove` | Remove current channel |
| `!enforcementchannel list` | `!ec list` | Show all enforcement channels |
| `!enforcements [target] [limit] [type:<name>]` | `!eflog` | Browse enforcement audit log |
| `!forceenforcement` | `!fe` | Trigger an immediate enforcement check |

## Enforcement Types

| Type Key | Display Name | Penalty |
|---|---|---|
| `nickname_violation` | Nickname Change Violation | -15 Social Score |

New enforcement types can be added to `ENFORCEMENT_TYPES` in `cogs/enforcement.py`.

## Architecture

- Leaderboard cog's `!use rename` calls `Enforcement.register_rename()` to store the active rename
- Background task (`@tasks.loop(hours=2)`) iterates active renames and checks `member.nick`
- Violations are logged via `EnforcementAudit.record_action()` with `EF-` prefixed audit IDs
- Social score is modified via `ServerLeaderboard.modify_social_score()`
- Expired renames are silently removed from the active list
