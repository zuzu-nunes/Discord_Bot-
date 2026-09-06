"""Tests for the Activity poker engine (utils/poker_table.py).

treys is stubbed by tests/conftest.py: Deck.draw returns sequential ints and
Evaluator.evaluate returns min(hand) (lower = better), so the player holding the
lowest card int wins at showdown — deterministic enough to drive full hands.
"""

from utils.poker_table import (
    PokerTable,
    PHASE_PREFLOP,
    PHASE_FLOP,
    PHASE_SHOWDOWN,
)


def two_player_table(stack=1000):
    t = PokerTable(small_blind=10, big_blind=20)
    t.seat("A", "Alice", 1, stack)
    t.seat("B", "Bob", 2, stack)
    return t


def test_start_hand_posts_blinds_and_deals():
    t = two_player_table()
    assert t.can_start()
    assert t.start_hand()
    assert t.phase == PHASE_PREFLOP
    # Heads-up: dealer is SB. Blinds posted -> pot = sb + bb.
    assert t.pot == 30
    for p in t.players:
        assert len(p["hole"]) == 2
    # Someone is to act preflop.
    assert t.to_act in ("A", "B")


def test_fold_awards_pot_immediately():
    t = two_player_table(stack=1000)
    t.start_hand()
    actor = t.to_act
    other = "B" if actor == "A" else "A"
    res = t.act(actor, "fold")
    assert res["ok"]
    assert t.phase == PHASE_SHOWDOWN
    assert t.last_result["type"] == "folds"
    # Winner reclaims the pot; total chips conserved (2000 across both).
    assert sum(p["stack"] for p in t.players) == 2000
    assert t.get(other)["stack"] == 1010  # won the 10 SB they didn't post


def test_check_through_to_showdown_conserves_chips():
    t = two_player_table(stack=1000)
    t.start_hand()
    # Preflop: SB completes by calling, BB checks -> flop.
    a = t.to_act
    t.act(a, "call")
    b = t.to_act
    r = t.act(b, "check")
    assert r["ok"]
    assert t.phase == PHASE_FLOP
    # Check down flop, turn, river.
    guard = 0
    while t.phase != PHASE_SHOWDOWN and guard < 50:
        guard += 1
        cur = t.to_act
        res = t.act(cur, "check")
        assert res["ok"], res
    assert t.phase == PHASE_SHOWDOWN
    assert sum(p["stack"] for p in t.players) == 2000
    # Exactly one (or tied) winner recorded.
    assert t.last_result["type"] == "showdown"
    assert len(t.last_result["board"]) == 5


def test_raise_reopens_action_and_call_matches():
    t = two_player_table(stack=1000)
    t.start_hand()
    a = t.to_act
    # Raise to 60 total.
    res = t.act(a, "raise", 60)
    assert res["ok"], res
    assert t.current_bet == 60
    b = t.to_act
    assert b != a  # action passed to the other player
    res = t.act(b, "call")
    assert res["ok"]
    # Both put in 60 preflop -> pot 120, betting round ends -> flop.
    assert t.pot == 120
    assert t.phase == PHASE_FLOP


def test_cannot_act_out_of_turn():
    t = two_player_table()
    t.start_hand()
    not_turn = "B" if t.to_act == "A" else "A"
    res = t.act(not_turn, "check")
    assert not res["ok"]


def test_private_state_hides_other_hole_cards():
    t = two_player_table()
    t.start_hand()
    st = t.state_for("A")
    assert len(st["your_hole"]) == 2
    # Public player list never includes hole cards.
    assert all("hole" not in p for p in st["players"])


def test_unseat_during_hand_resolves():
    t = two_player_table()
    t.start_hand()
    t.unseat("A")
    # Only Bob remains -> hand resolves, Bob holds all chips.
    assert len(t.players) == 1
    assert t.players[0]["pid"] == "B"
    assert t.phase == PHASE_SHOWDOWN


def test_three_players_blinds_and_order():
    t = PokerTable(10, 20)
    for pid, uid in [("A", 1), ("B", 2), ("C", 3)]:
        t.seat(pid, pid, uid, 1000)
    assert t.start_hand()
    assert t.pot == 30  # sb + bb
    # Everyone dealt in.
    assert all(len(p["hole"]) == 2 for p in t.players)
    assert t.phase == PHASE_PREFLOP
