"""Tests for Xtreme Hold'em lobby system and TablePlayerState model."""

import asyncio
import types

import pytest

from tests.conftest import (
    FakeInteraction,
    FakeMember,
    FakeMessage,
    FakeServerLeaderboard,
    FakeLeaderboardCog,
)
from utils.casino_logic.models import TablePlayerState


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_player(uid: int, ante: int, trips: int = 0, spades: int = 0,
                 hcb: int = 0, spin: int = 0) -> TablePlayerState:
    member = FakeMember(uid, f"Player{uid}")
    deduct = {"success": True, "amount_changed": -(ante * 2 + trips + spades + hcb + spin),
              "previous_balance": 100_000, "new_balance": 100_000 - (ante * 2 + trips + spades + hcb + spin)}
    return TablePlayerState(member, ante, trips, spades, hcb, spin, deduct)


# ===================================================================
# 1. TablePlayerState.total_wagered calculation
# ===================================================================

class TestTablePlayerStateTotalWagered:
    """Verify total_wagered = ante*2 + trips + spades + hcb + spin."""

    def test_ante_only(self):
        p = _make_player(1, ante=1000)
        assert p.total_wagered == 2000  # ante + blind

    def test_all_side_bets(self):
        p = _make_player(1, ante=500, trips=100, spades=200, hcb=300, spin=50)
        expected = 500 * 2 + 100 + 200 + 300 + 50
        assert p.total_wagered == expected

    def test_no_bets(self):
        p = _make_player(1, ante=0)
        assert p.total_wagered == 0

    def test_large_ante(self):
        p = _make_player(1, ante=500_000, trips=100_000)
        assert p.total_wagered == 500_000 * 2 + 100_000

    def test_blind_equals_ante(self):
        p = _make_player(1, ante=750)
        assert p.blind == 750
        assert p.total_wagered == 1500


# ===================================================================
# 2. TablePlayerState stores bet components correctly
# ===================================================================

class TestTablePlayerStateFields:
    """Verify bet component storage and initial state."""

    def test_stores_all_bets(self):
        p = _make_player(1, ante=500, trips=100, spades=200, hcb=300, spin=50)
        assert p.ante == 500
        assert p.blind == 500
        assert p.trips_bet == 100
        assert p.spades_bet == 200
        assert p.hcb_bet == 300
        assert p.spin_bet == 50

    def test_initial_play_bet_zero(self):
        p = _make_player(1, ante=500)
        assert p.play_bet == 0

    def test_initial_not_folded(self):
        p = _make_player(1, ante=500)
        assert p.folded is False

    def test_initial_bet_phase_none(self):
        p = _make_player(1, ante=500)
        assert p.bet_phase is None

    def test_initial_hole_cards_empty(self):
        p = _make_player(1, ante=500)
        assert p.hole_cards == []

    def test_deduct_result_stored(self):
        p = _make_player(1, ante=500)
        assert p.deduct_result["success"] is True


# ===================================================================
# 3. reset_for_next_round recalculates total_wagered
# ===================================================================

class TestResetForNextRound:
    """Verify round reset restores clean state and recalculates total."""

    def test_total_wagered_recalculated(self):
        p = _make_player(1, ante=500, trips=100)
        # Simulate mid-round state changes
        p.play_bet = 1500
        p.folded = True
        p.bet_phase = "river"
        p.hole_cards = [{"rank": "A", "suit": "s"}, {"rank": "K", "suit": "s"}]

        new_deduct = {"success": True}
        p.reset_for_next_round(new_deduct)

        assert p.total_wagered == 500 * 2 + 100
        assert p.play_bet == 0
        assert p.folded is False
        assert p.bet_phase is None
        assert p.hole_cards == []
        assert p.deduct_result is new_deduct


# ===================================================================
# 4. Lobby leave refunds total_wagered correctly
# ===================================================================

class TestLobbyLeaveRefund:
    """
    Verify that when a player leaves the lobby, the refund amount
    equals their total_wagered (ante*2 + side bets).
    """

    @pytest.fixture
    def env(self):
        balances = {1: 100_000, 2: 100_000}
        sl = FakeServerLeaderboard(balances)
        lb = FakeLeaderboardCog(sl)
        return sl, lb

    async def test_single_leave_refund_matches_total_wagered(self, env):
        sl, lb = env
        p = _make_player(1, ante=1000, trips=500, spades=200)

        # Simulate the deduction that happened when joining
        await sl.modify_currency(1, -p.total_wagered)
        balance_after_deduction = sl.balances[1]

        # Simulate what the leave button does: refund total_wagered
        await sl.modify_currency(1, p.total_wagered)

        assert sl.balances[1] == 100_000  # fully restored
        assert p.total_wagered == 1000 * 2 + 500 + 200

    async def test_host_cancel_refunds_all_players(self, env):
        sl, lb = env
        p1 = _make_player(1, ante=1000, trips=500)
        p2 = _make_player(2, ante=2000, hcb=300)

        # Deduct from both
        await sl.modify_currency(1, -p1.total_wagered)
        await sl.modify_currency(2, -p2.total_wagered)

        # Simulate host cancel: refund all players via total_wagered
        players = [p1, p2]
        for p in players:
            await sl.modify_currency(p.member.id, p.total_wagered)

        assert sl.balances[1] == 100_000
        assert sl.balances[2] == 100_000


# ===================================================================
# 5. Continue view: pending players haven't been charged
# ===================================================================

class TestContinueViewPendingSemantics:
    """
    In XtremeHoldemContinueView, _pending holds player IDs that
    haven't committed (and haven't been charged) for the next round.
    Only when they click Continue does the deduction happen.
    Verify the data model supports this: a pending player's previous
    bets are stored but no currency change has occurred yet.
    """

    async def test_pending_players_not_charged(self):
        """Simulate the continue view state: previous players are in _pending
        and their bets are stored, but no currency deduction has happened."""
        sl = FakeServerLeaderboard({1: 50_000, 2: 50_000})

        p1 = _make_player(1, ante=1000, trips=500)
        p2 = _make_player(2, ante=2000)

        # These represent the previous round's bets, stored for re-use
        previous_bets = {
            p.member.id: (p.ante, p.trips_bet, p.spades_bet, p.hcb_bet, p.spin_bet)
            for p in [p1, p2]
        }
        pending = {p.member.id for p in [p1, p2]}

        # At this point, no deduction for the next round has happened
        assert sl.balances[1] == 50_000
        assert sl.balances[2] == 50_000
        assert 1 in pending
        assert 2 in pending

        # Simulate player 1 clicking Continue (deduction happens now)
        bets = previous_bets[1]
        ante, trips, spades, hcb, spin = bets
        total_cost = ante * 2 + trips + spades + hcb + spin
        result = await sl.modify_currency(1, -total_cost)
        assert result["success"] is True
        pending.discard(1)

        # Player 1 charged, player 2 still untouched
        assert sl.balances[1] == 50_000 - total_cost
        assert sl.balances[2] == 50_000
        assert 1 not in pending
        assert 2 in pending

    async def test_pending_player_insufficient_funds(self):
        """A pending player who can't afford to continue is not charged."""
        sl = FakeServerLeaderboard({1: 100})  # very low balance

        p = _make_player(1, ante=1000)  # would need 2000

        bets = (p.ante, p.trips_bet, p.spades_bet, p.hcb_bet, p.spin_bet)
        total_cost = p.ante * 2 + p.trips_bet + p.spades_bet + p.hcb_bet + p.spin_bet

        result = await sl.modify_currency(1, -total_cost)
        assert result["success"] is False
        assert sl.balances[1] == 100  # unchanged


# ===================================================================
# 6. Quick-join deduction atomicity (lock semantics)
# ===================================================================

class TestQuickJoinLockSemantics:
    """
    The lobby uses an asyncio.Lock so that the started/cancelled check
    and the currency deduction happen atomically. If the lobby closes
    between the check and the deduction, the player shouldn't lose money.

    We test this by simulating the lock-protected flow: check state,
    then deduct only if not started/cancelled.
    """

    async def test_deduction_skipped_when_lobby_closed(self):
        """If the lobby is already started, deduction must not happen."""
        sl = FakeServerLeaderboard({1: 50_000})
        lock = asyncio.Lock()
        started = True  # lobby already started

        async with lock:
            if started:
                # Player gets rejected, no deduction
                pass
            else:
                await sl.modify_currency(1, -5000)

        assert sl.balances[1] == 50_000  # no money lost

    async def test_deduction_happens_when_lobby_open(self):
        """Normal case: lobby open, deduction proceeds."""
        sl = FakeServerLeaderboard({1: 50_000})
        lock = asyncio.Lock()
        started = False

        async with lock:
            if started:
                pass
            else:
                result = await sl.modify_currency(1, -5000)
                assert result["success"] is True

        assert sl.balances[1] == 45_000

    async def test_concurrent_join_and_start_serialized(self):
        """Two coroutines accessing the lock are serialized properly."""
        sl = FakeServerLeaderboard({1: 50_000})
        lock = asyncio.Lock()
        started = False
        results = {}

        async def try_join():
            async with lock:
                if started:
                    results["join"] = "rejected"
                else:
                    r = await sl.modify_currency(1, -5000)
                    results["join"] = "ok" if r["success"] else "failed"

        async def start_lobby():
            nonlocal started
            async with lock:
                started = True
                results["start"] = "done"

        # Start lobby first, then join attempt
        await start_lobby()
        await try_join()

        assert results["start"] == "done"
        assert results["join"] == "rejected"
        assert sl.balances[1] == 50_000  # not charged


# ===================================================================
# 7. Continue-view leave refunds committed, skips pending
# ===================================================================

class TestContinueViewLeave:
    """
    In the continue view, leaving as a committed player triggers a
    refund of total_wagered. Leaving as a pending player triggers no
    refund (they haven't been charged).
    """

    async def test_committed_player_refunded(self):
        sl = FakeServerLeaderboard({1: 50_000})

        # Player commits (deduction happens)
        p = _make_player(1, ante=1000, trips=200, spades=100)
        total = p.total_wagered
        await sl.modify_currency(1, -total)
        assert sl.balances[1] == 50_000 - total

        # Player leaves -> refund
        await sl.modify_currency(1, total)
        assert sl.balances[1] == 50_000

    async def test_pending_player_no_refund_needed(self):
        sl = FakeServerLeaderboard({1: 50_000})
        pending = {1}

        # Player is pending (never charged), leaves
        pending.discard(1)

        # Balance unchanged, no modify_currency call needed
        assert sl.balances[1] == 50_000
        assert 1 not in pending
