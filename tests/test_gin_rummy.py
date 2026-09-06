"""Tests for the Gin Rummy engine (utils/gin_rummy.py).

Deterministic: hands are injected via ``start_hand(hands=..., upcard=...,
stock=...)`` so no shuffling matters except for the seeded AI self-play test.
"""

import random

import pytest

from utils.gin_rummy import (
    GinRummyGame,
    best_arrangement,
    card_value,
    compute_layoffs,
    deadwood_value,
    ai_take_turn,
)


def C(rank, suit):
    return {"rank": rank, "suit": suit}


# ── best_arrangement / deadwood ─────────────────────────────────────────────
def test_card_values_aces_low_faces_ten():
    assert card_value(C("A", "♠")) == 1
    assert card_value(C("5", "♥")) == 5
    assert card_value(C("10", "♦")) == 10
    assert card_value(C("J", "♣")) == 10
    assert card_value(C("Q", "♠")) == 10
    assert card_value(C("K", "♥")) == 10


def test_best_arrangement_simple_run():
    # A-2-3 of spades is a valid run; remaining card is deadwood.
    cards = [C("A", "♠"), C("2", "♠"), C("3", "♠"), C("9", "♥")]
    melds, dead_cards, dead_val = best_arrangement(cards)
    assert len(melds) == 1
    assert len(melds[0]) == 3
    assert {c["rank"] for c in melds[0]} == {"A", "2", "3"}
    assert dead_cards == [C("9", "♥")]
    assert dead_val == 9


def test_best_arrangement_set():
    cards = [C("7", "♠"), C("7", "♥"), C("7", "♦"), C("2", "♣")]
    melds, dead_cards, dead_val = best_arrangement(cards)
    assert len(melds) == 1
    assert len(melds[0]) == 3
    assert dead_val == 2


def test_best_arrangement_set_vs_run_conflict():
    # 7♠ 7♥ 7♦ 7♣ is a 4-set; 7♣ 8♣ 9♣ is a run that wants the 7♣.
    # Optimal: use the SET of three 7s (♠♥♦) + the run 7♣8♣9♣ — but the 7♣ can
    # only be in ONE meld. Best deadwood-minimizing partition:
    #   set {7♠,7♥,7♦} + run {... needs 7♣8♣9♣ but 7♣ free} -> use 7♣8♣9♣ run
    #   and set {7♠,7♥,7♦}. Both melds, zero overlap -> 0 deadwood.
    cards = [
        C("7", "♠"), C("7", "♥"), C("7", "♦"),
        C("7", "♣"), C("8", "♣"), C("9", "♣"),
    ]
    melds, dead_cards, dead_val = best_arrangement(cards)
    assert dead_val == 0
    assert dead_cards == []
    assert len(melds) == 2


def test_best_arrangement_overlap_forces_choice():
    # Only three 7s (♠♥♦) plus 7♣ would be needed for the run, but we don't have
    # 7♣ here — we have the run 8♣9♣10♣ wanting nothing from the set.
    # Construct a genuine conflict: 5♣6♣7♣ run and 7♣7♦7♥ set both want 7♣.
    cards = [
        C("5", "♣"), C("6", "♣"), C("7", "♣"),  # run option
        C("7", "♦"), C("7", "♥"),               # set option (needs 7♣ too)
        C("K", "♠"),
    ]
    melds, dead_cards, dead_val = best_arrangement(cards)
    # The 7♣ can only be in one meld. Two mutually exclusive partitions:
    #   run 5-6-7♣ -> deadwood 7♦+7♥+K = 7+7+10 = 24
    #   set 7♣7♦7♥ -> deadwood 5♣+6♣+K = 5+6+10 = 21  (optimal)
    # The optimizer must pick the SET to minimize deadwood.
    assert dead_val == 21
    assert len(melds) == 1
    assert {c["rank"] for c in melds[0]} == {"7"}


def test_deadwood_value_helper():
    cards = [C("A", "♠"), C("2", "♠"), C("3", "♠"), C("K", "♥"), C("5", "♦")]
    assert deadwood_value(cards) == 15  # K(10) + 5(5)


def test_best_arrangement_full_gin_hand():
    # A full 10-card gin hand: 0 deadwood.
    cards = [
        C("A", "♠"), C("2", "♠"), C("3", "♠"),        # run
        C("4", "♥"), C("5", "♥"), C("6", "♥"),        # run
        C("9", "♦"), C("9", "♣"), C("9", "♥"), C("9", "♠"),  # 4-set
    ]
    melds, dead_cards, dead_val = best_arrangement(cards)
    assert dead_val == 0
    assert dead_cards == []


# ── layoffs ──────────────────────────────────────────────────────────────────
def test_layoff_extends_run_and_set():
    knocker_melds = [
        [C("4", "♥"), C("5", "♥"), C("6", "♥")],            # run
        [C("9", "♦"), C("9", "♣"), C("9", "♥")],            # set
    ]
    defender_deadwood = [C("7", "♥"), C("9", "♠"), C("K", "♠")]
    remaining, laid_off = compute_layoffs(defender_deadwood, knocker_melds)
    # 7♥ extends the run; 9♠ completes the set; K♠ stays.
    assert C("7", "♥") in laid_off
    assert C("9", "♠") in laid_off
    assert remaining == [C("K", "♠")]


# ── game flow / knock validation ─────────────────────────────────────────────
def _new_game():
    g = GinRummyGame(rng=random.Random(0))
    g.seat("d", "Dealer", 100)       # dealer (first seat)
    g.seat("n", "NonDealer", 200)    # non-dealer (acts first)
    return g


def test_knock_rejected_when_deadwood_over_ten():
    g = _new_game()
    # Non-dealer hand of 10 with high deadwood; give an 11th via stock draw.
    nd_hand = [
        C("A", "♠"), C("2", "♠"), C("3", "♠"),  # run (0)
        C("K", "♥"), C("Q", "♦"), C("J", "♣"),
        C("10", "♠"), C("9", "♥"), C("8", "♦"), C("7", "♣"),
    ]
    dealer_hand = [C(r, "♣") for r in ["2", "4", "6", "8", "10"]] + \
                  [C(r, "♦") for r in ["3", "5", "7", "9", "J"]]
    g.start_hand(hands={"n": nd_hand, "d": dealer_hand},
                 upcard=C("5", "♥"),
                 stock=[C("Q", "♠"), C("K", "♠"), C("A", "♥"), C("2", "♥")])
    # Non-dealer passes upcard, dealer passes, non-dealer draws stock.
    assert g.pass_upcard("n")["ok"]
    assert g.pass_upcard("d")["ok"]
    assert g.phase == "draw" and g.turn == "n"
    g.draw("n", "stock")  # draws Q♠ -> hand has loads of deadwood
    # Try to knock by discarding index 0 — deadwood will be way over 10.
    res = g.discard_card("n", 0, knock=True)
    assert res["ok"] is False
    assert "deadwood" in res["error"].lower()


def test_knock_succeeds_and_scores_difference():
    g = _new_game()
    # Knocker (non-dealer): two runs + small deadwood = 5 after discard.
    nd_hand = [
        C("A", "♠"), C("2", "♠"), C("3", "♠"),
        C("4", "♥"), C("5", "♥"), C("6", "♥"),
        C("7", "♦"), C("8", "♦"), C("9", "♦"),
        C("5", "♣"),  # deadwood 5
    ]
    # Defender: high deadwood, no melds easily.
    d_hand = [
        C("K", "♠"), C("K", "♥"), C("K", "♦"),  # set (0)
        C("Q", "♣"), C("J", "♠"), C("10", "♥"),
        C("9", "♠"), C("8", "♣"), C("7", "♥"), C("6", "♦"),
    ]
    g.start_hand(hands={"n": nd_hand, "d": d_hand},
                 upcard=C("2", "♥"),
                 stock=[C("3", "♣"), C("4", "♣"), C("5", "♦"), C("6", "♣")])
    g.pass_upcard("n")
    g.pass_upcard("d")
    g.draw("n", "stock")  # draws 3♣ (now 11 cards)
    # Discard the 3♣ (index 10) to knock with deadwood 5 (the 5♣).
    res = g.discard_card("n", 10, knock=True)
    assert res["ok"] and res.get("knocked")
    r = g.result()
    assert r["gin"] is False and r["undercut"] is False
    assert r["winner_uid"] == 200  # non-dealer knocker
    # Defender deadwood after layoffs; knocker deadwood 5.
    assert g.result_data["knocker_deadwood"] == 5
    assert r["points"] == g.result_data["defender_deadwood"] - 5
    assert r["points"] > 0


def test_gin_awards_bonus_and_no_layoff():
    g = _new_game()
    # Non-dealer gin: 10 melded + an extra card to discard for 0 deadwood.
    nd_hand = [
        C("A", "♠"), C("2", "♠"), C("3", "♠"),
        C("4", "♥"), C("5", "♥"), C("6", "♥"),
        C("9", "♦"), C("9", "♣"), C("9", "♥"), C("9", "♠"),
    ]
    # Defender has deadwood that COULD lay off onto knocker melds — but gin
    # forbids layoffs, so it must all count.
    d_hand = [
        C("7", "♠"), C("8", "♣"), C("J", "♦"),   # all deadwood: 7+8+10
        C("Q", "♣"), C("K", "♦"), C("10", "♠"),
        C("6", "♦"), C("5", "♦"), C("4", "♦"),    # run 4-5-6 ♦ (0)
        C("2", "♥"),
    ]
    g.start_hand(hands={"n": nd_hand, "d": d_hand},
                 upcard=C("3", "♥"),
                 stock=[C("4", "♣"), C("5", "♣"), C("6", "♣"), C("7", "♣")])
    g.pass_upcard("n")
    g.pass_upcard("d")
    g.draw("n", "stock")  # draws 4♣ as the 11th card
    # Discard the drawn 4♣ (index 10) -> gin (0 deadwood).
    res = g.discard_card("n", 10, knock=True)
    assert res["ok"]
    r = g.result()
    assert r["gin"] is True
    assert r["winner_uid"] == 200
    # No layoffs on gin.
    assert g.result_data["laid_off"] == []
    # Points = defender deadwood + 25.
    assert r["points"] == g.result_data["defender_deadwood"] + 25


def test_undercut_defender_is_dealer():
    g = _new_game()
    nd_hand = [
        C("A", "♠"), C("2", "♠"), C("3", "♠"),
        C("4", "♥"), C("5", "♥"), C("6", "♥"),
        C("7", "♦"), C("8", "♦"), C("9", "♦"),
        C("10", "♣"),  # deadwood 10
    ]
    d_hand = [
        C("K", "♠"), C("K", "♥"), C("K", "♦"),
        C("Q", "♣"), C("Q", "♠"), C("Q", "♥"),
        C("J", "♦"), C("J", "♣"), C("J", "♠"),
        C("A", "♥"),  # deadwood 1
    ]
    g.start_hand(hands={"n": nd_hand, "d": d_hand},
                 upcard=C("5", "♦"),
                 stock=[C("2", "♣"), C("3", "♣"), C("4", "♣"), C("6", "♣")])
    g.pass_upcard("n")
    g.pass_upcard("d")
    g.draw("n", "stock")
    res = g.discard_card("n", 10, knock=True)
    assert res["ok"]
    r = g.result()
    assert r["undercut"] is True
    assert r["winner_uid"] == 100  # dealer/defender wins
    # knocker deadwood 10, defender deadwood 1 -> diff 9 + 25 bonus = 34
    assert g.result_data["knocker_deadwood"] == 10
    assert g.result_data["defender_deadwood"] == 1
    assert r["points"] == (10 - 1) + 25


def test_layoff_reduces_defender_deadwood():
    g = _new_game()
    # Knocker knocks with deadwood; defender can lay off onto knocker's run.
    nd_hand = [
        C("4", "♥"), C("5", "♥"), C("6", "♥"),  # run
        C("9", "♦"), C("9", "♣"), C("9", "♠"),  # set
        C("A", "♠"), C("2", "♠"), C("3", "♠"),  # run
        C("8", "♣"),  # deadwood 8
    ]
    d_hand = [
        C("K", "♠"), C("K", "♥"), C("K", "♦"),  # set 0
        C("Q", "♣"), C("Q", "♠"), C("Q", "♥"),  # set 0
        C("7", "♥"),   # CAN lay off onto knocker's 4-5-6♥ run
        C("9", "♥"),   # CAN lay off onto knocker's 9-set
        C("2", "♦"), C("4", "♦"),  # deadwood 2 + 4 = 6
    ]
    g.start_hand(hands={"n": nd_hand, "d": d_hand},
                 upcard=C("5", "♦"),
                 stock=[C("3", "♣"), C("6", "♣"), C("7", "♣"), C("8", "♦")])
    g.pass_upcard("n")
    g.pass_upcard("d")
    g.draw("n", "stock")  # 3♣ added
    res = g.discard_card("n", 10, knock=True)  # discard drawn 3♣, knock w/ deadwood 8
    assert res["ok"]
    detail = g.result_data
    # Defender's 7♥ and 9♥ should be laid off.
    laid = {(c["rank"], c["suit"]) for c in detail["laid_off"]}
    assert ("7", "♥") in laid
    assert ("9", "♥") in laid
    # Remaining defender deadwood = 2♦ + 4♦ = 6 (less than before layoff).
    assert detail["defender_deadwood"] == 6
    assert detail["defender_deadwood_before_layoff"] > 6


# ── first-upcard pass/pass flow ─────────────────────────────────────────────
def test_first_upcard_pass_pass_flow():
    g = _new_game()
    nd_hand = [C(r, "♠") for r in ["A", "2", "3", "4", "5"]] + \
              [C(r, "♥") for r in ["A", "2", "3", "4", "5"]]
    d_hand = [C(r, "♦") for r in ["A", "2", "3", "4", "5"]] + \
             [C(r, "♣") for r in ["A", "2", "3", "4", "5"]]
    g.start_hand(hands={"n": nd_hand, "d": d_hand},
                 upcard=C("K", "♠"),
                 stock=[C("6", "♠"), C("7", "♠"), C("8", "♠")])
    assert g.phase == "first_upcard"
    assert g.turn == "n"  # non-dealer first
    # Non-dealer passes -> dealer's option.
    assert g.pass_upcard("n")["ok"]
    assert g.turn == "d"
    # Dealer passes -> non-dealer draws from stock, normal play begins.
    assert g.pass_upcard("d")["ok"]
    assert g.phase == "draw"
    assert g.turn == "n"
    assert g.discard[-1] == C("K", "♠")  # upcard still on pile (nobody took it)


def test_first_upcard_take():
    g = _new_game()
    nd_hand = [C(r, "♠") for r in ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10"]]
    d_hand = [C(r, "♦") for r in ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10"]]
    g.start_hand(hands={"n": nd_hand, "d": d_hand},
                 upcard=C("J", "♥"),
                 stock=[C("Q", "♥"), C("K", "♥"), C("2", "♣"), C("3", "♣"), C("4", "♣")])
    assert g.take_upcard("n")["ok"]
    assert g.phase == "discard"
    assert g.turn == "n"
    assert len(g.get("n")["hand"]) == 11
    # Discard the J♥ back (index 10).
    assert g.discard_card("n", 10)["ok"]
    assert g.turn == "d"
    assert g.phase == "draw"


def test_wrong_turn_rejected():
    g = _new_game()
    nd_hand = [C(r, "♠") for r in ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10"]]
    d_hand = [C(r, "♦") for r in ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10"]]
    g.start_hand(hands={"n": nd_hand, "d": d_hand}, upcard=C("J", "♥"),
                 stock=[C("Q", "♥"), C("K", "♥")])
    # Dealer tries to act during non-dealer's upcard turn.
    res = g.take_upcard("d")
    assert res["ok"] is False
    assert "turn" in res["error"].lower()


# ── dead hand ────────────────────────────────────────────────────────────────
def test_dead_hand_when_stock_hits_two():
    g = _new_game()
    nd_hand = [C(r, "♠") for r in ["A", "2", "3"]] + \
              [C(r, "♥") for r in ["5", "7", "9", "J", "K"]] + \
              [C("2", "♦"), C("4", "♣")]
    d_hand = [C(r, "♦") for r in ["A", "3", "5"]] + \
             [C(r, "♣") for r in ["6", "8", "10", "Q", "K"]] + \
             [C("9", "♠"), C("J", "♠")]
    # Stock of just 3 cards: after non-dealer's normal discard, stock <= 2 -> dead.
    g.start_hand(hands={"n": nd_hand, "d": d_hand},
                 upcard=C("4", "♥"),
                 stock=[C("6", "♦"), C("7", "♦"), C("8", "♦")])
    g.pass_upcard("n")
    g.pass_upcard("d")
    assert g.phase == "draw" and g.turn == "n"
    g.draw("n", "stock")  # draws 6♦, stock now has 2 cards
    res = g.discard_card("n", 0)  # normal discard, NOT a knock
    assert res["ok"]
    assert res.get("dead_hand") is True
    assert g.phase == "gameover"
    r = g.result()
    assert r["winner_uid"] is None
    assert r["points"] == 0


# ── state hides opponent + stock ─────────────────────────────────────────────
def test_state_for_hides_opponent_and_stock():
    g = _new_game()
    nd_hand = [C(r, "♠") for r in ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10"]]
    d_hand = [C(r, "♦") for r in ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10"]]
    g.start_hand(hands={"n": nd_hand, "d": d_hand}, upcard=C("J", "♥"),
                 stock=[C("Q", "♥"), C("K", "♥"), C("Q", "♣")])
    st = g.state_for("n")
    assert "your_hand" in st
    assert len(st["your_hand"]) == 10
    assert st["opponent"]["hand_count"] == 10
    assert "hand" not in st["opponent"]  # opponent cards hidden
    assert st["stock_count"] == 3
    # No raw stock list in the serialized state.
    assert "deck" not in st and "stock" not in st
    assert st["discard_top"] == C("J", "♥")
    assert "your_deadwood_value" in st


# ── AI self-play ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("seed", [1, 2, 7, 13, 42])
def test_ai_plays_full_legal_game(seed):
    g = GinRummyGame(rng=random.Random(seed))
    g.seat("ai1", "AI-1", 1)
    g.seat("ai2", "AI-2", 2)
    g.start_hand()  # random deal from seeded rng
    steps = 0
    while g.phase != "gameover" and steps < 500:
        pid = g.turn
        res = ai_take_turn(g, pid)
        assert res["ok"], f"AI action failed: {res}"
        steps += 1
    assert g.phase == "gameover"
    r = g.result()
    assert r is not None
    # Either someone won (uid 1 or 2) or it's a legal draw.
    assert r["winner_uid"] in (1, 2, None)
    if r["winner_uid"] is not None:
        assert r["points"] >= 0
    else:
        assert r["points"] == 0
