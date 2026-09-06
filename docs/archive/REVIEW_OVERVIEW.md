# Code Review Overview

**Last reviewed:** 2026-03-28 (all improvement phases complete)
**Reviewed by:** Claude Code (comprehensive automated review)
**Scope:** All cogs, utilities, tests, and configuration

## File Quality Summary

| File | Lines | Issue Severity | Rating |
|------|-------|---------------|--------|
| `main.py` | ~125 | Low | Good |
| `cogs/leaderboard.py` | ~2,577 | Medium | Needs work |
| `cogs/casino.py` | ~2,843 | Medium | Needs work |
| `cogs/trivia.py` | ~891 | Low | Good |
| `cogs/music.py` | ~1,775 | Medium | Needs work |
| `cogs/poker.py` | ~711 | Low | Good |
| `cogs/lottery.py` | ~343 | Low-Medium | Acceptable |
| `cogs/rpg.py` | ~471 | High | Incomplete |
| `utils/ServerLeaderboard.py` | ~788 | Medium | Acceptable |
| `utils/GamblingAudit.py` | ~327 | Low | Good |
| `utils/GameMgmt.py` | ~81 | None | Excellent |

## Strengths

- Well-designed utility layer (`GamblingAudit`, `GameMgmt`) with clean APIs
- Good cog separation of concerns and cross-cog contract design
- Solid poker state machine with proper locking
- Comprehensive trivia state management
- Good test fixture patterns in `conftest.py`
- Thorough CLAUDE.md/AGENTS.md documentation

## Top Priority Items

1. Move hardcoded Discord IDs to environment/config (security)
2. Add input bounds validation across all commands (security)
3. Add file write error handling in persistence layer (reliability)
4. Add locks to music queue operations (concurrency)
5. Replace silent `except Exception: pass` with logging (debuggability)
6. Expand test coverage beyond poker and lottery (quality)

## Checklist Documents

- [Security Checklist](SECURITY_CHECKLIST.md) — Vulnerabilities and hardening tasks
- [Architecture Checklist](ARCHITECTURE_CHECKLIST.md) — Structural improvements and refactoring
- [Performance Checklist](PERFORMANCE_CHECKLIST.md) — Optimization opportunities
- [Testing Checklist](TESTING_CHECKLIST.md) — Coverage gaps and test plan
- [Feature Gaps](FEATURE_GAPS.md) — Incomplete features and TODOs

## Active Improvement Plan

See [agent-progress-plans/MASTER_PLAN.md](agent-progress-plans/MASTER_PLAN.md) for the phased attack plan (7 phases, 33 tasks) with full context and a resume prompt for new agents.

## Keeping These Docs Current

AI agents (Claude, Gemini, Copilot, etc.) working on this codebase should:
1. Check relevant checklists before starting work
2. Mark items as completed (`[x]`) when addressed
3. Add new items discovered during development
4. Update the "Last reviewed" date in this file when doing a review pass
