"""Tests for the Activity Xtreme Hold'em engine (utils/xtreme_holdem_game.py).

Hands are constructed directly (overriding the dealt cards) so payouts are
deterministic and exercise the reused evaluate_holdem_hand + paytables.
"""

import random

from utils.casino_logic.side_bets import evaluate_hole_card_bonus
from utils.xtreme_holdem_game import XtremeHoldemGame


def c(rank, suit):
    return {"rank": rank, "suit": suit}


def game(player, dealer, community, ante=100, trips=0, hcb=0, spades=0, spin=0, seed=0):
    # Seed the rng so the bonus wheel/spin are deterministic in tests.
    g = XtremeHoldemGame(ante, trips, hcb, spades, spin, rng=random.Random(seed))
    g.player, g.dealer, g.community = player, dealer, community
    # hcb_mult is computed in __init__ from the original random hole cards;
    # recompute it for the overridden hole cards.
    g.hcb_mult = evaluate_hole_card_bonus(player[0], player[1]) if hcb else 0
    return g


def test_win_pair_dealer_not_qualified():
    # Player pair of aces; dealer high card -> dealer doesn't qualify (ante pushes).
    g = game(
        [c("A", "♠"), c("A", "♥")],
        [c("2", "♦"), c("7", "♣")],
        [c("K", "♠"), c("Q", "♥"), c("9", "♦"), c("3", "♣"), c("5", "♠")],
    )
    g.decide("play4")
    r = g.result
    assert r["outcome"] == "win"
    assert r["dealer_qualifies"] is False
    assert r["ante_result"] == 0  # pushed
    assert r["blind_result"] == 0  # pair < straight
    assert r["play_result"] == 400  # 4x ante
    assert r["net"] == 400


def test_fold_loses_ante_and_blind():
    g = game(
        [c("2", "♠"), c("7", "♥")],
        [c("A", "♦"), c("A", "♣")],
        [c("K", "♠"), c("Q", "♥"), c("9", "♦"), c("3", "♣"), c("5", "♠")],
    )
    g.decide("check")
    g.decide("check")
    g.decide("fold")
    r = g.result
    assert r["outcome"] == "fold"
    assert r["net"] == -200  # -ante - blind


def test_straight_pays_blind_bonus():
    g = game(
        [c("9", "♠"), c("8", "♥")],
        [c("A", "♠"), c("A", "♦")],
        [c("7", "♦"), c("6", "♣"), c("5", "♠"), c("K", "♥"), c("2", "♣")],
    )
    g.decide("play4")
    r = g.result
    assert r["outcome"] == "win"
    assert r["player_rank"] == "straight"
    assert r["dealer_qualifies"] is True  # pair of aces
    assert r["ante_result"] == 100
    assert r["blind_result"] == 100  # straight pays 1x
    assert r["play_result"] == 400
    # A straight is a qualifying hand, so the free Bonus Wheel fires on the win.
    wheel = r["side"]["wheel"]
    assert wheel["triggered"] and wheel["bonus"] == wheel["mult"] * 100
    assert r["net"] == 600 + wheel["bonus"]


def test_trips_side_bet_pays():
    g = game(
        [c("Q", "♠"), c("Q", "♥")],
        [c("A", "♠"), c("K", "♦")],
        [c("Q", "♦"), c("2", "♣"), c("7", "♠"), c("9", "♥"), c("3", "♣")],
        trips=50,
    )
    g.decide("play4")
    r = g.result
    assert r["player_rank"] == "three_of_a_kind"
    assert r["trips_result"] == 150  # 50 * 3
    # Three-of-a-kind win also triggers the free Bonus Wheel.
    wheel = r["side"]["wheel"]
    assert wheel["triggered"]
    assert r["net"] == 400 + 150 + wheel["bonus"]


def test_hole_card_bonus_pays_on_pocket_aces():
    g = game(
        [c("A", "♠"), c("A", "♥")],
        [c("2", "♦"), c("7", "♣")],
        [c("K", "♠"), c("Q", "♥"), c("9", "♦"), c("3", "♣"), c("5", "♦")],
        hcb=10,
    )
    g.decide("play4")
    hcb = g.result["side"]["hcb"]
    assert hcb["mult"] == 30  # AA pays 30
    assert hcb["result"] == 300


def test_spadez_pays_five_spades():
    # A♠ K♠ (hole) + 2♠ (dealer) + Q♠ 9♠ (community) = 5 spades -> 3x
    g = game(
        [c("A", "♠"), c("K", "♠")],
        [c("2", "♠"), c("7", "♦")],
        [c("Q", "♠"), c("9", "♠"), c("4", "♥"), c("3", "♣"), c("5", "♦")],
        spades=20,
    )
    g.decide("play4")
    sp = g.result["side"]["spades"]
    assert sp["count"] == 5 and sp["mult"] == 3
    assert sp["result"] == 60  # 20 * 3


def test_bonus_spin_triggers_on_pocket_pair():
    g = game(
        [c("A", "♠"), c("A", "♥")],
        [c("2", "♦"), c("7", "♣")],
        [c("K", "♠"), c("Q", "♥"), c("9", "♦"), c("3", "♣"), c("5", "♦")],
        spin=10, seed=3,
    )
    g.decide("play4")
    spin = g.result["side"]["spin"]
    assert spin["triggered"] is True
    assert spin["mult"] in (5, 10, 20, 50, 100, 250, 500)
    assert spin["result"] == spin["bet"] * spin["mult"] - spin["bet"]


def test_bonus_spin_lost_when_not_triggered():
    # No pocket pair and a non-qualifying flop -> the spin stake is lost.
    g = game(
        [c("A", "♠"), c("K", "♥")],
        [c("2", "♦"), c("7", "♣")],
        [c("9", "♦"), c("4", "♣"), c("J", "♠"), c("3", "♥"), c("5", "♦")],
        spin=10,
    )
    g.decide("play4")
    spin = g.result["side"]["spin"]
    assert spin["triggered"] is False and spin["result"] == -10


def test_trips_loses_when_no_qualifying_hand():
    g = game(
        [c("2", "♠"), c("7", "♥")],
        [c("9", "♦"), c("9", "♣")],
        [c("K", "♠"), c("Q", "♥"), c("J", "♦"), c("4", "♣"), c("3", "♠")],
        trips=50,
    )
    g.decide("play4")
    assert g.result["trips_result"] == -50


def test_hidden_dealer_until_resolved():
    g = game(
        [c("A", "♠"), c("A", "♥")],
        [c("2", "♦"), c("7", "♣")],
        [c("K", "♠"), c("Q", "♥"), c("9", "♦"), c("3", "♣"), c("5", "♠")],
    )
    st = g.state()
    assert st["dealer"][0]["rank"] == "?"
    assert st["community"] == []  # preflop hides community
    g.decide("play4")
    st2 = g.state()
    assert st2["dealer"][0]["rank"] == "2"  # revealed after resolve
    assert len(st2["community"]) == 5
