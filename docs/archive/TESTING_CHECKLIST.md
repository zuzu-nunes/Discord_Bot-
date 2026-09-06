# Testing Checklist

**Last updated:** 2026-03-28 (Phase 12 complete)

## Current Coverage

**311 tests across 10 test files.** Baseline measured at ~61% statement coverage.

- `tests/test_poker.py` — 4 tests: fold, round advancement, basic flows
- `tests/test_lottery.py` — 9 tests: draw, tickets, edge cases
- `tests/test_economy.py` — 5 tests: negative balance scenarios, allow_negative enforcement
- `tests/test_rng_distribution.py` — 28 tests: coinflip/roulette/slots fairness, blackjack scoring, streak analysis
- `tests/test_server_leaderboard.py` — 22 tests: user CRUD, currency, social score, RPG stats, schema versioning
- `tests/test_gambling_audit.py` — 26 tests: record/index/purge, refund claims, transaction counting, schema versioning
- `tests/test_game_mgmt.py` — 20 tests: enable/disable, persistence, defaults, corrupt file recovery
- `tests/test_casino.py` — 95 tests: blackjack, video poker, mines, roulette, slots, craps, plinko
- `tests/test_trivia.py` — 41 tests: progress bar, rewards, streaks, cooldowns, slot claim/release
- `tests/test_music.py` — 39 tests: duration formatting, queue embed, page clamping, playlist detection, parse query
- `tests/test_integration.py` — 10 tests: cross-module flows, schema round-trips, backup utility
- `tests/test_boundaries.py` — 14 tests: zero/max-int amounts, concurrent mods, corrupted JSON recovery, backfill
- `tests/conftest.py` — Fixtures: FakeInteraction, FakeMessage, FakeMember, FakeServerLeaderboard, FakeGamblingAudit, FakeGameMgmt, real_leaderboard

## Test Suites

- [x] **Casino games** — 95 tests covering blackjack, video poker, mines, roulette, slots, craps, plinko
- [x] **ServerLeaderboard** — 22 tests covering currency, social score, RPG stats, backfill, schema versioning
- [x] **GamblingAudit** — 26 tests covering records, index, purge, refunds, transaction counting
- [x] **Trivia** — 41 tests covering progress bar, rewards, streaks, cooldowns, slot management
- [x] **Music** — 39 tests covering formatting, queue embed, pagination, playlist detection
- [x] **GameMgmt** — 20 tests covering enable/disable, persistence, defaults, error recovery

## Test Types

- [x] **Integration tests** — 10 tests: cross-module flows (leaderboard + audit), schema round-trips, backup utility
- [x] **Concurrency tests** — Parallel currency modifications and audit records (in test_boundaries.py)
- [x] **Error path tests** — Corrupted JSON recovery for all 3 utilities (in test_boundaries.py)
- [x] **Boundary tests** — Zero/max-int amounts, empty inputs, backfill (in test_boundaries.py)

## Fixtures

- [x] **`FakeServerLeaderboard` validation** — Enforces `allow_negative`, has RPG stubs
- [x] **`FakeGamblingAudit`** — record_result, get_recent_transaction_count, claim_refund_target
- [x] **`FakeGameMgmt`** — is_enabled, set_enabled
- [x] **`real_leaderboard`** — Real ServerLeaderboard backed by tmp_path

## Test Infrastructure

- [x] **CI pipeline** — GitHub Actions workflow created (`.github/workflows/test.yml`), currently set to manual trigger only pending repo owner approval
- [x] **Coverage reporting** — `pytest-cov` added to requirements, 40% threshold configured
- [ ] **Snapshot testing for embeds** — Future enhancement: snapshot tests for complex embed objects

## Documentation

- [x] **Testing guide** — `docs/TESTING_GUIDE.md` with running instructions, fixture docs, patterns, and coverage targets
