# Poker Tests

This folder contains a lightweight async test harness for `cogs/poker.py`.

## What is covered

- Fold flow no-stall behavior (`process_action` -> `advance_turn`)
- Street progression through river/showdown (`advance_stage`)
- Deferred settlement creates per-player audit rows only after hand completion
- Settlement abort path with no side effects when a loser cannot cover debit
- Mid-settlement failure rollback with no final audit rows

## Notes

- Tests stub `treys` in `tests/conftest.py`, so they can run before `treys` is installed.
- Discord interactions are faked; tests do not connect to Discord.

## Run

```powershell
python -m pytest -q
```

Run only poker tests:

```powershell
python -m pytest -q tests/test_poker.py
```

