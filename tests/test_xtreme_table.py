"""Tests for the multiplayer Xtreme Hold'em table (utils/xtreme_table.py).

Cards are overridden after the deal so showdowns are deterministic; verifies the
stage-synced decision flow and that each seat is settled vs the shared dealer
using the same resolve_hand rules as the solo game.
"""

import random

from utils.xtreme_table import XtremeTable


def c(rank, suit):
    return {"rank": rank, "suit": suit}


def test_single_seat_table_works():
    t = XtremeTable(random.Random(1))
    t.seat("A", "Alice", 1, 100, 0)
    assert t.can_start()
    assert t.start_hand() == ["A"]
    assert t.stage == "preflop"
    t.decide("A", "play")  # solo seat plays -> straight to showdown
    assert t.stage == "showdown"
    assert t.get("A")["result"] is not None


def test_two_seats_stage_synced_full_hand():
    t = XtremeTable(random.Random(2))
    t.seat("A", "Alice", 1, 100, 0)
    t.seat("B", "Bob", 2, 100, 0)
    assert set(t.start_hand()) == {"A", "B"}

    # Deterministic cards.
    t.get("A")["hole"] = [c("A", "♠"), c("A", "♥")]  # pair aces
    t.get("B")["hole"] = [c("2", "♠"), c("7", "♥")]  # junk
    t.dealer = [c("K", "♦"), c("K", "♣")]  # pair kings (qualifies)
    t.community = [c("Q", "♥"), c("J", "♦"), c("9", "♣"), c("4", "♠"), c("3", "♥")]

    # Preflop: A plays (locks), B checks -> both decided -> flop.
    t.decide("A", "play")
    assert t.stage == "preflop"  # still waiting on B
    t.decide("B", "check")
    assert t.stage == "flop"
    # Flop: A is locked (no decision); B checks -> river.
    t.decide("B", "check")
    assert t.stage == "river"
    # River: B must play or fold; B plays -> showdown.
    t.decide("B", "play")
    assert t.stage == "showdown"

    ra = t.get("A")["result"]
    rb = t.get("B")["result"]
    # A: pair aces beats dealer pair kings; played 4x preflop; dealer qualifies.
    assert ra["outcome"] == "win"
    assert ra["net"] == 500  # play 400 + ante 100 + blind 0
    # B: junk loses to pair kings; played 1x river; dealer qualifies.
    assert rb["outcome"] == "loss"
    assert rb["net"] == -300  # -play 100 - ante 100 - blind 100


def test_river_cannot_check():
    t = XtremeTable(random.Random(3))
    t.seat("A", "Alice", 1, 100, 0)
    t.start_hand()
    t.decide("A", "check")  # preflop check
    # solo seat: preflop check -> advances to flop, check -> river
    t.decide("A", "check")
    assert t.stage == "river"
    res = t.decide("A", "check")
    assert res["ok"] is False  # must play or fold on the river


def test_fold_resolves_as_loss():
    t = XtremeTable(random.Random(4))
    t.seat("A", "Alice", 1, 100, 0)
    t.start_hand()
    t.decide("A", "check")
    t.decide("A", "check")
    t.decide("A", "fold")
    assert t.stage == "showdown"
    assert t.get("A")["result"]["outcome"] == "fold"
    assert t.get("A")["result"]["net"] == -200  # lose ante + blind


def test_hands_visible_to_other_players_pre_showdown():
    """Hands are open information at the table (everyone plays vs the house)."""
    t = XtremeTable(random.Random(5))
    t.seat("A", "Alice", 1, 100, 0)
    t.seat("B", "Bob", 2, 100, 0)
    t.start_hand()
    state_for_b = t.state_for("B")
    alice_row = next(p for p in state_for_b["players"] if p["pid"] == "A")
    assert alice_row["hole"] == t.get("A")["hole"]
    assert len(alice_row["hole"]) == 2


def test_set_tips_toggle():
    t = XtremeTable(random.Random(6))
    t.seat("A", "Alice", 1, 100, 0, tips=True)
    assert t.get("A")["tips"] is True
    t.set_tips("A", False)
    assert t.get("A")["tips"] is False
    t.set_tips("A", True)
    assert t.get("A")["tips"] is True


# ── bonus-wheel hold ─────────────────────────────────────────────────────
# A hand that triggers a wheel owes that player ~4s of animation. Until it
# lands, nobody at the table may deal the next hand out from under them.

def _showdown_with_wheel(spin=True, wheel=False):
    """Two seats; A's resolved hand triggered the given bonus wheel(s)."""
    t = XtremeTable(random.Random(7))
    t.seat("A", "Alice", 1, 100, 0)
    t.seat("B", "Bob", 2, 100, 0)
    t.start_hand()
    t.decide("A", "play")
    t.decide("B", "play")
    assert t.stage == "showdown"
    # Overwrite whatever the deal produced so the trigger is deterministic.
    for p in t.players:
        p["result"]["side"] = {}
    side = {}
    if spin:
        side["spin"] = {"triggered": True, "label": "20x", "mult": 20, "result": 2000, "bet": 100}
    if wheel:
        side["wheel"] = {"triggered": True, "label": "5x", "mult": 5, "bonus": 500}
    t.get("A")["result"]["side"] = side
    t._hold_wheels()
    return t


def test_wheel_hold_blocks_the_next_deal():
    t = _showdown_with_wheel()
    assert [p["pid"] for p in t.wheel_holders()] == ["A"]
    assert t.can_start() is True      # betting controls stay up…
    assert t.can_deal() is False      # …but the deal waits
    assert t.start_hand() == []
    assert t.hand_no == 1


def test_wheel_hold_released_when_that_client_reports_in():
    t = _showdown_with_wheel()
    t.clear_wheel_hold("A")
    assert t.wheel_holders() == []
    assert t.can_deal() is True
    assert t.start_hand() != []


def test_wheel_hold_expires_on_its_own_if_the_client_never_reports():
    t = _showdown_with_wheel()
    later = t.get("A")["wheel_until"] + 0.01
    assert t.wheel_holders(later) == []
    assert t.can_deal(later) is True


def test_two_wheels_hold_longer_than_one():
    one = _showdown_with_wheel(spin=True)
    two = _showdown_with_wheel(spin=True, wheel=True)
    assert two.get("A")["wheel_until"] > one.get("A")["wheel_until"]


def test_seats_without_a_trigger_are_not_held():
    t = _showdown_with_wheel()
    assert t.get("B")["wheel_until"] == 0.0
    # A player who leaves takes their hold with them.
    t.remove("A")
    assert t.can_deal() is True


def test_state_reports_who_the_table_is_waiting_on():
    t = _showdown_with_wheel()
    st = t.state_for("B")
    assert st["wheel_wait"]["names"] == ["Alice"]
    assert st["wheel_wait"]["ms"] > 0
    t.clear_wheel_hold("A")
    assert t.state_for("B")["wheel_wait"] is None


def test_a_new_hand_clears_every_stale_hold():
    t = _showdown_with_wheel()
    t.clear_wheel_hold("A")
    t.start_hand()
    assert all(p["wheel_until"] == 0.0 for p in t.players)
