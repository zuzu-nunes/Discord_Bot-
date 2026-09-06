# Testing Guide

Reference for writing and running tests in this Discord bot project.

---

## 1. Running Tests

```bash
# Run all tests
python -m pytest -q

# Run a single test file
python -m pytest -q tests/test_casino.py

# Run a single test class or function
python -m pytest -q tests/test_casino.py::TestBlackjackScoreEdgeCases
python -m pytest -q tests/test_poker.py::test_fold_does_not_stall_and_round_advances

# Run with coverage report
python -m pytest --cov=. --cov-report=term-missing -q

# Run with a minimum coverage threshold (fails if below)
python -m pytest --cov=. --cov-fail-under=40 -q
```

Configuration lives in `pytest.ini`:
- `testpaths = tests` -- pytest only looks in the `tests/` directory.
- `asyncio_mode = auto` -- async test functions run automatically without the `@pytest.mark.asyncio` decorator.

---

## 2. Test Structure

| File | Tests | What it covers |
|------|------:|----------------|
| `test_casino.py` | 84 | Blackjack scoring edge cases, `format_hand` rendering, card display logic, various casino game helpers |
| `test_music.py` | 53 | `_format_duration` for the music player, duration edge cases (zero, None, large values) |
| `test_trivia.py` | 38 | `_build_progress_bar` rendering, elapsed/total boundary conditions |
| `test_rng_distribution.py` | 28 | Statistical fairness checks for coinflip, slots, and other RNG-driven games |
| `test_gambling_audit.py` | 27 | `GamblingAudit.record_result`, transaction counting, refund claims, auto-purge of old entries |
| `test_server_leaderboard.py` | 23 | `ServerLeaderboard` CRUD: create entry, modify currency, edge cases around negative balances |
| `test_game_mgmt.py` | 18 | `GameMgmt.is_enabled`, `set_enabled`, default states, unknown game keys |
| `test_lottery.py` | 7 | Lottery draw logic, winner selection, pot distribution, edge cases with no entrants |
| `test_economy.py` | 5 | Economy-level integration: currency flow, balance checks |
| `test_poker.py` | 4 | Poker state machine: fold advancement, pot distribution, round transitions |

**Total: 287 tests**

### Naming conventions

- **Files:** `tests/test_<module>.py` -- one file per cog or utility module.
- **Classes:** `TestFeatureName` (e.g. `TestBlackjackScoreEdgeCases`, `TestFormatDuration`). Use classes to group related tests.
- **Functions:** `test_<description>` with snake_case (e.g. `test_four_aces`, `test_zero_elapsed`). Be specific about the scenario.

---

## 3. Fixtures

All shared fixtures live in `tests/conftest.py`.

### Discord stubs

| Fixture / Class | Purpose |
|----------------|---------|
| `FakeInteraction(user_id)` | Simulates a `discord.Interaction`. Has `.user.id`, `.response` (with `.send_message()`, `.edit_message()`, `.defer()`), and `.edit_original_response()`. Captures all sent messages in `.response.messages` and edits in `.response.edits` / `.original_edits`. |
| `FakeMessage()` | Simulates a `discord.Message`. Captures `.edit()` calls in `.edits`. Used as the `.message` attribute on views. |
| `FakeMember(user_id, display_name)` | Simulates a `discord.Member` with `.id`, `.display_name`, and `.name`. |
| `FakeResponse()` | Internal to `FakeInteraction`. Tracks whether the interaction has been responded to via `.is_done()` and `.deferred`. |

### Economy / data stubs

| Fixture / Class | Purpose |
|----------------|---------|
| `FakeServerLeaderboard(balances)` | In-memory replacement for `ServerLeaderboard`. Pass a `{user_id: balance}` dict. Supports `get_user_stats`, `modify_currency`, `record_game_result`, `get_rpg_stats`, `award_rpg_xp`. Tracks calls in `.modify_calls` and `.record_calls`. Use `.fail_users_once` to inject a one-time failure for a user. |
| `FakeGamblingAudit()` | In-memory replacement for `GamblingAudit`. Captures `record_result` calls in `._records`. Supports `get_recent_transaction_count` and `claim_refund_target`. |
| `FakeGameMgmt()` | In-memory replacement for `GameMgmt`. All games default to enabled. Use `._states` dict or `set_enabled()` to toggle. |

### Composite fixtures

| Fixture / Class | Purpose |
|----------------|---------|
| `FakeLeaderboardCog(server_leaderboard)` | Simulates the `Leaderboard` cog. Wraps a `FakeServerLeaderboard` and provides `_get_audit_identity` and `_record_audited_transaction`. |
| `FakeBot(leaderboard_cog)` | Simulates `commands.Bot`. Returns the `FakeLeaderboardCog` from `get_cog("Leaderboard")`. |
| `poker_env` (pytest fixture) | Factory fixture. Call `poker_env([1, 2, 3], buy_in=100)` to get a dict with `view` (a real `PokerTableView`), `leaderboard_cog`, `server_leaderboard`, and `members`. Wires everything together for poker state-machine tests. |
| `real_leaderboard` (pytest fixture) | Creates a real `ServerLeaderboard` instance backed by a temp JSON file (via `tmp_path`). Use this when you need to test actual file persistence. |

### treys stub

`conftest.py` auto-stubs the `treys` library if it is not installed. This means poker tests can run in environments without `treys` by using deterministic fake `Deck`, `Card`, and `Evaluator` classes.

---

## 4. Patterns

### Testing pure logic

Extract the logic into a standalone function or static method, then test it directly without any Discord infrastructure.

```python
# In cogs/casino.py — calculate_bj_score is a plain function
from cogs.casino import calculate_bj_score

def test_four_aces():
    assert calculate_bj_score(["A", "A", "A", "A"]) == 14
```

### Testing async methods

With `asyncio_mode = auto` in `pytest.ini`, just declare test functions as `async def`:

```python
async def test_modify_currency(real_leaderboard):
    result = await real_leaderboard.modify_currency(1, 500)
    assert result["success"] is True
    assert result["new_balance"] == 500
```

No `@pytest.mark.asyncio` decorator needed.

### Testing with temp files

Use pytest's built-in `tmp_path` fixture for anything that writes to disk:

```python
async def test_persistence(tmp_path):
    from utils.ServerLeaderboard import ServerLeaderboard
    lb = ServerLeaderboard(data_file=str(tmp_path / "data.json"))
    await lb.modify_currency(1, 100)
    # File now exists at tmp_path / "data.json"
```

The `real_leaderboard` fixture already does this for you.

### Testing Discord commands

Most command tests currently work by testing the underlying logic rather than invoking the command handler directly. When you do need to simulate a command interaction:

1. Create a `FakeInteraction` with the target user ID.
2. Wire up `FakeServerLeaderboard` / `FakeGamblingAudit` as needed.
3. Call the internal method or view callback directly.
4. Assert on `.response.messages`, `.response.edits`, or side effects on the fake leaderboard.

```python
inter = FakeInteraction(user_id=42)
# ... set up cog with fakes ...
# Call the method, then check inter.response.messages
```

Limitation: Full end-to-end command dispatch (prefix parsing, permission checks, channel enforcement) is not covered by unit tests. Those paths are validated manually or via integration testing.

---

## 5. Adding Tests for New Features

Checklist:

- [ ] **New game?** Add logic tests to `test_casino.py`. Add statistical fairness tests to `test_rng_distribution.py`. Ensure the game key is in `KNOWN_GAMES`.
- [ ] **New utility method?** Add to the corresponding utility test file: `test_server_leaderboard.py`, `test_gambling_audit.py`, or `test_game_mgmt.py`.
- [ ] **New command?** Test the underlying logic, not the Discord plumbing. If the command has a pure-logic helper, test that directly.
- [ ] **Modified economy?** Add or update tests in `test_economy.py` to verify currency flow and balance invariants.
- [ ] **New trivia mode?** Add to `test_trivia.py`.
- [ ] **New music feature?** Add to `test_music.py` (format helpers, queue logic).
- [ ] **New lottery behavior?** Add to `test_lottery.py`.

General rules:
- Every new game must go through the gambling flow: channel check, game-enabled check, balance update, audit log. Test at least the balance and audit parts.
- Use `FakeServerLeaderboard` for fast in-memory tests. Use `real_leaderboard` when testing persistence or file-level behavior.
- Keep RNG tests statistical (run N iterations, check distribution is within expected bounds) rather than asserting on specific random outcomes.

---

## 6. Coverage Targets

Current baseline (287 tests, as of Phase 12):

| Module | Approximate coverage |
|--------|---------------------|
| `utils/ServerLeaderboard.py` | ~70% |
| `utils/GamblingAudit.py` | ~75% |
| `utils/GameMgmt.py` | ~80% |
| `cogs/casino.py` | ~35% |
| `cogs/poker.py` | ~25% |
| `cogs/trivia.py` | ~20% |
| `cogs/music.py` | ~15% |
| `cogs/lottery.py` | ~20% |
| `cogs/leaderboard.py` | ~10% |

**Target:** Maintain or improve coverage from the baseline on each PR. The CI enforces a project-wide minimum of 40%.

Utility modules have the highest coverage because they are pure logic with no Discord dependencies. Cog coverage is lower because command handlers require more stubbing. Focus new test effort on:
1. Pure-logic helpers extracted from cogs.
2. State-machine transitions (poker rounds, trivia phases).
3. Edge cases in economy operations (negative balances, concurrent modifications).

---

## 7. CI

GitHub Actions workflow (`.github/workflows/test.yml`) runs on:
- Every push to `main`
- Every pull request targeting `main`

The pipeline:
1. Checks out the repo.
2. Sets up Python 3.12.
3. Installs dependencies from `requirements.txt`.
4. Runs `python -m pytest --cov=. --cov-report=term-missing -q` (prints coverage).
5. Runs `python -m pytest --cov=. --cov-fail-under=40 -q` (fails the build if total coverage drops below 40%).

The coverage threshold will increase as test coverage improves. When adding significant new code, ensure the overall coverage percentage does not regress.
