"""Tests for the shared Xtreme Hold'em strategy tips (utils/xtreme_tips.py).

Two things matter here beyond "a string comes out":

* **Determinism.** The multiplayer state is re-broadcast on every table event
  and the tip is recomputed each time, so a random phrasing pick would make the
  tip box flicker. Variety is hashed off the cards instead.
* **Stickiness.** Once a seat commits at a given ante multiplier it must keep
  the tip it committed on for the rest of the hand, even as the table walks on
  to the next stage — and it must survive a reconnect, which is why the freeze
  lives on the server-side seat rather than in the client.
"""

import random

import pytest

from utils import xtreme_tips as tips
from utils.xtreme_table import XtremeTable


def c(rank, suit="♠"):
    return {"rank": rank, "suit": suit}


RANKS = ["2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A"]
SUITS = ["♠", "♥", "♦", "♣"]


def _deck(seed):
    rng = random.Random(seed)
    d = [{"rank": r, "suit": s} for s in SUITS for r in RANKS]
    rng.shuffle(d)
    return d


# ── basic strategy correctness ───────────────────────────────────────────

@pytest.mark.parametrize("hole, expected", [
    ([c("A", "♠"), c("A", "♥")], "play"),      # pocket aces
    ([c("7", "♠"), c("7", "♥")], "play"),      # mid pair
    ([c("3", "♠"), c("3", "♥")], "play"),      # smallest raising pair
    ([c("2", "♠"), c("2", "♥")], "check"),     # the one pair that checks
    ([c("A", "♠"), c("2", "♦")], "play"),      # any ace raises
    ([c("K", "♠"), c("5", "♦")], "play"),      # K-5 offsuit is the threshold
    ([c("K", "♠"), c("4", "♦")], "check"),     # K-4 offsuit is under it
    ([c("K", "♠"), c("2", "♠")], "play"),      # any suited king
    ([c("Q", "♠"), c("8", "♦")], "play"),
    ([c("Q", "♠"), c("7", "♦")], "check"),
    ([c("Q", "♠"), c("6", "♠")], "play"),
    ([c("J", "♠"), c("10", "♦")], "play"),
    ([c("J", "♠"), c("9", "♦")], "check"),
    ([c("J", "♠"), c("8", "♠")], "play"),
    ([c("9", "♠"), c("4", "♦")], "check"),
])
def test_preflop_follows_basic_strategy(hole, expected):
    assert tips.preflop_action(hole)[0] == expected


def test_flop_raises_hidden_pairs_and_big_flush_draws_only():
    hole = [c("K", "♠"), c("7", "♥")]
    flop = [c("K", "♦"), c("4", "♣"), c("2", "♥")]
    assert tips.flop_action(hole, flop) == ("play", "top_pair")

    # Pair sits on the board — shared with the dealer, so it isn't a raise.
    assert tips.flop_action([c("9", "♠"), c("3", "♥")],
                            [c("Q", "♦"), c("Q", "♣"), c("2", "♥")])[0] == "check"

    # Four to a flush headed by a big card raises; a small one checks.
    assert tips.flop_action([c("A", "♠"), c("4", "♠")],
                            [c("K", "♠"), c("9", "♠"), c("2", "♥")]) == ("play", "big_flush_draw")
    assert tips.flop_action([c("5", "♠"), c("4", "♠")],
                            [c("K", "♠"), c("9", "♠"), c("2", "♥")]) == ("check", "small_flush_draw")


def test_river_folds_air_and_calls_hidden_pairs():
    board = [c("K", "♦"), c("9", "♣"), c("4", "♥"), c("2", "♠"), c("7", "♦")]
    assert tips.river_action([c("Q", "♠"), c("J", "♥")], board)[0] == "fold"
    assert tips.river_action([c("K", "♠"), c("3", "♥")], board)[0] == "play"
    # A pair that lives entirely on the board is a fold — you're on a kicker.
    paired = [c("Q", "♦"), c("Q", "♣"), c("4", "♥"), c("2", "♠"), c("7", "♦")]
    assert tips.river_action([c("9", "♠"), c("3", "♥")], paired)[0] == "fold"


# ── determinism + variety ────────────────────────────────────────────────

def test_tips_are_deterministic_so_the_box_does_not_flicker():
    hole = [c("A", "♠"), c("10", "♠")]
    flop = [c("K", "♦"), c("9", "♣"), c("4", "♥")]
    board = flop + [c("2", "♠"), c("7", "♦")]
    for fn, args in ((tips.preflop_tip, (hole,)),
                     (tips.flop_tip, (hole, flop)),
                     (tips.river_tip, (hole, board))):
        first = fn(*args, ante=100)
        assert all(fn(*args, ante=100) == first for _ in range(5))


def test_the_same_verdict_is_phrased_many_different_ways():
    """The complaint was that tips 'repeat off basic templates'. Sample a lot of
    hands and make sure the text genuinely varies rather than filling one mould."""
    pre, flop_texts, river_texts = set(), set(), set()
    for seed in range(120):
        d = _deck(seed)
        hole = [d.pop(), d.pop()]
        board = [d.pop() for _ in range(5)]
        pre.add(tips.preflop_tip(hole, ante=100))
        flop_texts.add(tips.flop_tip(hole, board[:3], ante=100))
        river_texts.add(tips.river_tip(hole, board, ante=100))
    assert len(pre) > 60
    assert len(flop_texts) > 40
    assert len(river_texts) > 20
    # And every one of them stays short enough for the activity's tip card.
    for t in pre | flop_texts | river_texts:
        assert len(t.split("\n")) <= 3
        assert len(t) < 420


def test_suits_with_and_without_the_emoji_selector_agree():
    """The command game deals '♠️' (variation selector), the activity deals
    '♠'. Same card — the tips must not read them as different suits."""
    plain = [c("A", "♠"), c("10", "♠")]
    emoji = [c("A", "♠️"), c("10", "♠️")]
    assert tips.hole_label(plain) == tips.hole_label(emoji) == "A-10 suited"


def test_showdown_recap_counts_spades_from_either_suit_spelling():
    hole = [c("A", "♠️"), c("K", "♠️")]
    dealer = [c("Q", "♠️"), c("J", "♠️")]
    board = [c("9", "♠️"), c("2", "♥️"), c("3", "♦️"), c("4", "♣️"), c("5", "♥️")]
    recap, _ = tips.build_showdown_tips(
        p_hand_name="high_card", d_hand_name="high_card", dealer_qualifies=False,
        won=True, folded=False, play_bet=400, ante=100, blind=100, trips_bet=0,
        spades_bet=100, hcb_bet=0, hcb_mult=0, spin_bet=0, spin_triggered=False,
        player_cards=hole, all_cards=hole + dealer + board, community=board,
    )
    assert "5 spades" in recap


def test_showdown_strategy_grades_the_decision_not_the_result():
    """A losing hand played correctly must not be told it played badly."""
    hole = [c("A", "♠"), c("K", "♦")]          # a 4x raising hand
    board = [c("2", "♥"), c("7", "♣"), c("9", "♦"), c("4", "♠"), c("3", "♥")]
    _, strategy = tips.build_showdown_tips(
        p_hand_name="high_card", d_hand_name="one_pair", dealer_qualifies=True,
        won=False, folded=False, play_bet=400, ante=100, blind=100, trips_bet=0,
        spades_bet=0, hcb_bet=0, hcb_mult=0, spin_bet=0, spin_triggered=False,
        player_cards=hole, all_cards=hole + [c("5", "♣"), c("5", "♦")] + board,
        community=board,
    )
    assert "Decision check" in strategy
    assert "book play" in strategy or "exactly right" in strategy or "correct line" in strategy


def test_showdown_tips_still_work_without_the_community_kwarg():
    recap, strategy = tips.build_showdown_tips(
        p_hand_name="one_pair", d_hand_name="high_card", dealer_qualifies=False,
        won=True, folded=False, play_bet=100, ante=100, blind=100, trips_bet=0,
        spades_bet=0, hcb_bet=0, hcb_mult=0, spin_bet=0, spin_triggered=False,
        player_cards=[c("A", "♠"), c("K", "♦")],
        all_cards=[c("A", "♠"), c("K", "♦")],
    )
    assert isinstance(recap, str) and isinstance(strategy, str)


# ── the stickiness fix ───────────────────────────────────────────────────

def _two_seat_table():
    t = XtremeTable(random.Random(3))
    t.seat("A", "Alice", 1, 100, tips=True)
    t.seat("B", "Bob", 2, 100, tips=True)
    t.start_hand()
    t.get("A")["hole"] = [c("A", "♠"), c("A", "♥")]
    t.get("B")["hole"] = [c("7", "♦"), c("2", "♣")]
    t.dealer = [c("K", "♦"), c("Q", "♣")]
    t.community = [c("9", "♥"), c("5", "♦"), c("3", "♣"), c("J", "♠"), c("8", "♥")]
    return t


def test_committing_freezes_the_tip_for_the_rest_of_the_hand():
    t = _two_seat_table()
    live_preflop, stage, locked = t.tip_for("A")
    assert stage == "preflop" and locked is False

    t.decide("A", "play")           # Alice commits the 4x
    frozen, stage, locked = t.tip_for("A")
    assert locked is True and stage == "preflop"
    assert frozen == live_preflop   # exactly the text she was looking at

    t.decide("B", "check")          # table walks on to the flop
    assert t.stage == "flop"
    assert t.tip_for("A") == (live_preflop, "preflop", True)
    # ...and Bob, who is still deciding, gets fresh flop advice.
    bob_tip, bob_stage, bob_locked = t.tip_for("B")
    assert bob_stage == "flop" and bob_locked is False
    assert bob_tip != live_preflop

    t.decide("B", "check")          # river
    assert t.stage == "river"
    assert t.tip_for("A") == (live_preflop, "preflop", True)

    t.decide("B", "play")           # showdown
    assert t.stage == "showdown"
    assert t.get("A")["locked_tip"] == live_preflop


def test_a_seat_that_commits_on_the_flop_keeps_the_2x_tip():
    t = _two_seat_table()
    t.decide("A", "check")
    t.decide("B", "check")
    assert t.stage == "flop"
    flop_tip_text, stage, locked = t.tip_for("A")
    assert stage == "flop" and locked is False

    t.decide("A", "play")
    t.decide("B", "check")
    assert t.stage == "river"
    assert t.tip_for("A") == (flop_tip_text, "flop", True)


def test_folding_freezes_the_tip_too():
    t = _two_seat_table()
    t.decide("A", "check")
    t.decide("B", "check")
    t.decide("A", "check")
    t.decide("B", "check")
    assert t.stage == "river"
    river_text, _, _ = t.tip_for("B")
    t.decide("B", "fold")
    assert t.tip_for("B") == (river_text, "river", True)


def test_the_freeze_is_cleared_when_the_next_hand_is_dealt():
    t = _two_seat_table()
    t.decide("A", "play")
    t.decide("B", "fold")
    assert t.stage == "showdown"
    assert t.get("A")["locked_tip"]
    t.start_hand()
    assert t.get("A")["locked_tip"] is None
    assert t.get("A")["locked_tip_stage"] is None


def test_the_frozen_tip_survives_a_reconnect_because_it_lives_on_the_seat():
    """A client-side freeze would be lost when the socket rebinds; this one is
    part of the state the server re-broadcasts, so it comes back intact."""
    from types import SimpleNamespace
    from cogs.activity_api import ActivityAPI

    t = _two_seat_table()
    t.decide("A", "play")
    frozen = t.get("A")["locked_tip"]
    t.decide("B", "check")
    assert t.stage == "flop"

    shim = SimpleNamespace(xt_table=t, _xth_phase_tip=ActivityAPI._xth_phase_tip)
    st = t.state_for("A")            # exactly what a reconnecting client is sent
    ActivityAPI._xt_attach_tips(shim, st, "A")
    assert st["your_tip"] == frozen
    assert st["your_tip_stage"] == "preflop"
    assert st["your_tip_locked"] is True

    st_b = t.state_for("B")
    ActivityAPI._xt_attach_tips(shim, st_b, "B")
    assert st_b["your_tip_locked"] is False
    assert st_b["your_tip_stage"] == "flop"


def test_a_seat_with_tips_off_gets_no_tip_at_all():
    from types import SimpleNamespace
    from cogs.activity_api import ActivityAPI

    t = _two_seat_table()
    t.set_tips("A", False)
    t.decide("A", "play")
    shim = SimpleNamespace(xt_table=t, _xth_phase_tip=ActivityAPI._xth_phase_tip)
    st = t.state_for("A")
    ActivityAPI._xt_attach_tips(shim, st, "A")
    assert "your_tip" not in st
