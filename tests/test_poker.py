import pytest

from tests.conftest import FakeInteraction


@pytest.mark.asyncio
async def test_fold_does_not_stall_and_round_advances(poker_env):
    env = poker_env([1, 2, 3], buy_in=100)
    view = env["view"]

    # P1 folds; action should pass cleanly to P2.
    await view.process_action(FakeInteraction(1), "fold")
    assert view.stage == 0
    assert view.turn_order[view.current_turn_index] == 2

    # Remaining players check through preflop; stage should move to flop.
    await view.process_action(FakeInteraction(2), "call")
    await view.process_action(FakeInteraction(3), "call")
    assert view.stage == 1


@pytest.mark.asyncio
async def test_river_to_showdown_records_audit_rows(poker_env):
    env = poker_env([1, 2], buy_in=100)
    view = env["view"]
    leaderboard_cog = env["leaderboard_cog"]

    # Four betting rounds of check/check to trigger showdown.
    for _ in range(4):
        await view.process_action(FakeInteraction(1), "call")
        await view.process_action(FakeInteraction(2), "call")

    assert view.stage == 4
    assert len(view.board) == 5
    assert all(isinstance(card, int) for card in view.board)

    # Deferred settlement should create one audit row per participant.
    assert len(leaderboard_cog.audit_rows) == 2
    deltas = sorted(int(row["amount_delta"]) for row in leaderboard_cog.audit_rows)
    assert deltas == [-100, 100]


@pytest.mark.asyncio
async def test_settlement_aborts_without_audit_on_insufficient_balance(poker_env):
    env = poker_env(
        [1, 2],
        buy_in=100,
        balances={1: 10_000, 2: 50},
    )
    view = env["view"]
    leaderboard_cog = env["leaderboard_cog"]
    server_leaderboard = env["server_leaderboard"]

    await view.resolve_winner(FakeInteraction(1), active_uids=[1, 2], reason="showdown")

    # No settlement side effects means no transaction IDs were generated.
    assert leaderboard_cog.audit_rows == []
    assert server_leaderboard.modify_calls == []


@pytest.mark.asyncio
async def test_partial_settlement_failure_rolls_back_and_skips_audit(poker_env):
    env = poker_env([1, 2], buy_in=100, balances={1: 10_000, 2: 10_000})
    view = env["view"]
    leaderboard_cog = env["leaderboard_cog"]
    server_leaderboard = env["server_leaderboard"]

    start_balances = dict(server_leaderboard.balances)

    # Winner payout will fail after loser debit succeeds, forcing rollback.
    server_leaderboard.fail_users_once.add(1)

    await view.resolve_winner(FakeInteraction(1), active_uids=[1, 2], reason="showdown")

    assert leaderboard_cog.audit_rows == []
    assert server_leaderboard.balances == start_balances
    assert any(call[2] is True for call in server_leaderboard.modify_calls)

