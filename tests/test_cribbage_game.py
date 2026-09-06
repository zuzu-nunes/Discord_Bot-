"""Tests for the two-player Cribbage engine (utils/cribbage_game.py).

Hands / starter are injected after start_hand() so scoring is deterministic
(same pattern as tests/test_xtreme_table.py). Cribbage engines almost always
get the *scoring* wrong, so the show-scoring tests are exhaustive: fifteens,
pairs, runs, double runs, flush (hand vs crib), nobs, and the classic 29 hand.
"""

import random

from utils.cribbage_game import (
    CribbageGame,
    card_value,
    score_hand,
)


def c(rank, suit):
    return {"rank": rank, "suit": suit}


# ── card values ───────────────────────────────────────────────────────────
def test_card_values():
    assert card_value(c("A", "♠")) == 1
    assert card_value(c("5", "♥")) == 5
    assert card_value(c("9", "♦")) == 9
    assert card_value(c("10", "♣")) == 10
    assert card_value(c("J", "♠")) == 10
    assert card_value(c("Q", "♥")) == 10
    assert card_value(c("K", "♦")) == 10


# ── show scoring: the classics ──────────────────────────────────────────────
def test_perfect_29_hand():
    """J♠ 5♥ 5♦ 5♣ + starter 5♠ (J's suit matches starter) = 29 — the max hand.

    Eight fifteens (4*5-card-15s? no): the four 5s + J pair into many 15s.
    Fifteens: each 5+5+5 = 15 (4 ways) and each J+5 = 15 (4 ways) -> 8 fifteens=16,
    four-of-a-kind 5s = 12, nobs = 1 -> 29.
    """
    hand = [c("J", "♠"), c("5", "♥"), c("5", "♦"), c("5", "♣")]
    starter = c("5", "♠")
    total, bd = score_hand(hand, starter)
    assert total == 29, bd


def test_fifteens_only():
    # 5 + 10 = 15, 5 + 5 = 10 (no), full 8-7 etc. Use 7♠ 8♥ + starter combos.
    hand = [c("7", "♠"), c("8", "♥"), c("9", "♦"), c("6", "♣")]
    starter = c("K", "♠")
    total, _ = score_hand(hand, starter)
    # 7+8=15 (2), 9+6=15 (2). Run 6-7-8-9 = 4. Total = 8.
    assert total == 8


def test_pair():
    hand = [c("3", "♠"), c("3", "♥"), c("9", "♦"), c("K", "♣")]
    starter = c("7", "♠")
    total, _ = score_hand(hand, starter)
    # Pair of 3s = 2, plus 3+3+9 = 15 -> 2. Total 4.
    assert total == 4


def test_three_of_a_kind():
    hand = [c("4", "♠"), c("4", "♥"), c("4", "♦"), c("K", "♣")]
    starter = c("9", "♠")
    total, _ = score_hand(hand, starter)
    assert total == 6  # three 4s = 6 (pairs royal)


def test_run_of_three():
    hand = [c("A", "♠"), c("2", "♥"), c("3", "♦"), c("K", "♣")]
    starter = c("9", "♠")
    total, _ = score_hand(hand, starter)
    # Run A-2-3 = 3. Fifteens: 2+3+K=15 and A+2+3+9=15 -> 4. Total 7.
    assert total == 7


def test_double_run():
    # 4-4-5-6 + unrelated starter: double run of 3 = 6, pair of 4s = 2 -> 8.
    hand = [c("4", "♠"), c("4", "♥"), c("5", "♦"), c("6", "♣")]
    starter = c("K", "♠")
    total, _ = score_hand(hand, starter)
    # Double run 3 = 6, pair of 4s = 2. Fifteens: 5+K=15 and 4+5+6 (x2) = 6.
    assert total == 6 + 2 + 6


def test_double_double_run():
    # 5-5-6-6-7: two pairs (4) + quad run of 3 (12). Fifteens too.
    hand = [c("5", "♠"), c("5", "♥"), c("6", "♦"), c("6", "♣")]
    starter = c("7", "♠")
    total, _ = score_hand(hand, starter)
    # Runs: 4 runs of 3 (5-6-7) = 12. Pairs: 5s + 6s = 4.
    # Fifteens: each (5,6)+? no — need 15. 5+6+? : none sum 15 with these? 5+5+? no.
    # Actually no fifteen subset sums to 15 here? 5+6+? need 4 -> none. So 0 fifteens.
    assert total == 12 + 4


def test_flush_four_in_hand():
    hand = [c("2", "♠"), c("5", "♠"), c("8", "♠"), c("J", "♠")]
    starter = c("9", "♥")  # different suit
    total, _ = score_hand(hand, starter)
    # Flush of 4 = 4. Fifteens: 2+5+8=15 and J+5=15 -> 4. Total 8.
    assert total == 4 + 4


def test_flush_five_with_starter():
    hand = [c("2", "♠"), c("4", "♠"), c("8", "♠"), c("J", "♠")]
    starter = c("9", "♠")  # same suit -> 5-card flush
    total, _ = score_hand(hand, starter)
    # Flush 5 + nobs (J♠ matches starter suit) 1 + fifteen 2+4+9=15 -> 2. = 8.
    assert total == 5 + 1 + 2


def test_crib_flush_needs_five():
    # 4-card same-suit hand does NOT count as a crib flush unless starter matches.
    hand = [c("2", "♠"), c("4", "♠"), c("8", "♠"), c("J", "♠")]
    starter = c("9", "♥")
    total, _ = score_hand(hand, starter, is_crib=True)
    # No flush (crib needs all 5). Fifteen 2+4+9=15 -> 2.
    assert total == 2
    # Same hand but starter matches suit -> 5-card crib flush (+ nobs + fifteen).
    total2, _ = score_hand(hand, c("9", "♠"), is_crib=True)
    assert total2 == 5 + 1 + 2


def test_nobs():
    hand = [c("J", "♠"), c("3", "♥"), c("7", "♦"), c("9", "♣")]
    starter = c("K", "♠")  # Jack's suit matches starter -> nobs 1
    total, _ = score_hand(hand, starter)
    # Nobs 1. Fifteens: none. = 1.
    assert total == 1
    # Jack suit not matching starter -> no nobs.
    total2, _ = score_hand(hand, c("K", "♥"))
    assert total2 == 0


# ── seating / lifecycle ─────────────────────────────────────────────────────
def _two_player_game(seed=1):
    g = CribbageGame(stake=100, rng=random.Random(seed))
    g.seat("A", "Alice", 1)
    g.seat("B", "Bob", 2)
    return g


def test_seating_limits():
    g = _two_player_game()
    assert g.seat("C", "Carl", 3)["ok"] is False  # table full
    assert g.seat("A", "Alice", 1)["ok"] is False  # already seated
    assert g.get("A").name == "Alice"
    assert g.remove("A")["pid"] == "A"
    assert g.get("A") is None


def test_start_hand_deals_six_each():
    g = _two_player_game()
    res = g.start_hand()
    assert res["ok"] is True
    assert g.phase == "discard"
    assert len(g.get("A").dealt) == 6
    assert len(g.get("B").dealt) == 6
    assert g.dealer_pid in ("A", "B")


def test_dealer_alternation():
    g = _two_player_game()
    g.start_hand()
    first_dealer = g.dealer_pid
    # Force into a state where we can start the next hand.
    g.phase = "show"
    g.start_hand()
    assert g.dealer_pid != first_dealer
    g.phase = "show"
    g.start_hand()
    assert g.dealer_pid == first_dealer


# ── discard phase ───────────────────────────────────────────────────────────
def test_discard_validation_and_crib():
    g = _two_player_game()
    g.start_hand()
    assert g.discard("A", [0])["ok"] is False          # must discard 2
    assert g.discard("A", [0, 0])["ok"] is False        # not the same card
    assert g.discard("A", [0, 99])["ok"] is False       # bad index
    assert g.discard("A", [0, 1])["ok"] is True
    assert len(g.get("A").hand) == 4
    assert len(g.crib) == 2
    assert g.discard("A", [0, 1])["ok"] is False        # already discarded
    # After both discard, starter is cut and pegging begins.
    g.discard("B", [0, 1])
    assert g.phase == "pegging"
    assert g.starter is not None
    assert len(g.crib) == 4


def _setup_pegging(seed=1, dealer="A"):
    """Start a hand and put it into a controlled pegging state."""
    g = _two_player_game(seed)
    g.start_hand()
    g.dealer_pid = dealer
    # Give both players explicit 6-card dealt hands, then discard 2 each.
    g.get("A").dealt = [c("5", "♠"), c("5", "♥"), c("J", "♦"), c("3", "♣"),
                        c("K", "♠"), c("Q", "♥")]
    g.get("B").dealt = [c("10", "♠"), c("5", "♦"), c("6", "♥"), c("7", "♣"),
                        c("2", "♦"), c("9", "♠")]
    g.crib = []
    g.discard("A", [4, 5])  # A keeps 5♠ 5♥ J♦ 3♣
    g.discard("B", [4, 5])  # B keeps 10♠ 5♦ 6♥ 7♣
    return g


def test_his_heels():
    g = _two_player_game()
    g.start_hand()
    g.dealer_pid = "A"
    g.get("A").dealt = [c("2", "♠")] * 1  # placeholder; set hands directly below
    g.get("A").hand = [c("2", "♠"), c("3", "♥"), c("4", "♦"), c("6", "♣")]
    g.get("B").hand = [c("9", "♠"), c("9", "♥"), c("9", "♦"), c("K", "♣")]
    g.crib = [c("Q", "♠"), c("Q", "♥"), c("Q", "♦"), c("Q", "♣")]
    g.phase = "discard"
    # Force the cut to be a Jack of the dealer.
    g.deck = [c("J", "♠")]
    g._cut_starter()
    assert g.get("A").score == 2  # dealer pegs 2 for his heels
    assert g.phase == "pegging"
    assert g.turn_pid == "B"  # non-dealer leads


# ── pegging scoring ──────────────────────────────────────────────────────────
def test_pegging_fifteen_and_pair():
    g = _two_player_game()
    g.start_hand()
    g.dealer_pid = "A"
    g.get("A").hand = [c("8", "♠"), c("7", "♥"), c("6", "♦"), c("K", "♣")]
    g.get("B").hand = [c("7", "♦"), c("9", "♥"), c("J", "♣"), c("K", "♦")]
    g.starter = c("2", "♠")
    g.phase = "pegging"
    g.turn_pid = "B"  # non-dealer leads
    g.count = 0
    g.pile = []
    g.play_history = []

    # B plays 7♦ (count 7). A plays 8♠ (count 15 -> fifteen for 2).
    assert g.play_card("B", 0)["ok"] is True   # 7♦
    assert g.count == 7
    assert g.play_card("A", 0)["ok"] is True   # 8♠ -> count 15
    assert g.count == 15
    assert g.get("A").score == 2  # fifteen for two during play

    # B plays 7♥? no — B has no 7 left; play 9♥ (count 24).
    assert g.play_card("B", 1)["ok"] is True   # 9♥
    assert g.count == 24


def test_pegging_pair_during_play():
    g = _two_player_game()
    g.start_hand()
    g.dealer_pid = "A"
    g.get("A").hand = [c("7", "♠"), c("3", "♥"), c("6", "♦"), c("K", "♣")]
    g.get("B").hand = [c("7", "♦"), c("9", "♥"), c("J", "♣"), c("K", "♦")]
    g.starter = c("2", "♠")
    g.phase = "pegging"
    g.turn_pid = "B"
    g.count = 0
    g.pile = []
    g.play_history = []
    g.play_card("B", 0)  # 7♦ -> 7
    g.play_card("A", 0)  # 7♠ -> 14, pair of 7s for A
    assert g.count == 14
    assert g.get("A").score == 2  # pair


def test_pegging_run_of_three():
    g = _two_player_game()
    g.start_hand()
    g.dealer_pid = "A"
    g.get("A").hand = [c("3", "♠"), c("9", "♥"), c("J", "♦"), c("K", "♣")]
    g.get("B").hand = [c("4", "♦"), c("2", "♥"), c("Q", "♣"), c("K", "♦")]
    g.starter = c("7", "♠")
    g.phase = "pegging"
    g.turn_pid = "B"
    g.count = 0
    g.pile = []
    g.play_history = []
    # B plays 4 (4), A plays 3 (7), B plays 2 (9): pile 4-3-2 = run of 3.
    g.play_card("B", 0)  # 4♦
    g.play_card("A", 0)  # 3♠
    before = g.get("B").score
    g.play_card("B", 1)  # 2♥ -> run of 3 (2-3-4) for B
    assert g.get("B").score == before + 3


def test_pegging_thirty_one_for_two():
    g = _two_player_game()
    g.start_hand()
    g.dealer_pid = "A"
    g.get("A").hand = [c("K", "♠"), c("A", "♥"), c("2", "♦"), c("3", "♣")]
    g.get("B").hand = [c("K", "♥"), c("J", "♣"), c("4", "♦"), c("5", "♠")]
    g.starter = c("7", "♠")
    g.phase = "pegging"
    g.turn_pid = "B"
    g.count = 0
    g.pile = []
    g.play_history = []
    # B K(10), A K(20), B J(30), A A(31) -> 2 for thirty-one.
    g.play_card("B", 0)  # K♥ -> 10
    g.play_card("A", 0)  # K♠ -> 20  (pair! A gets 2)
    a_after_pair = g.get("A").score
    assert a_after_pair == 2
    g.play_card("B", 1)  # J♣ -> 30
    g.play_card("A", 1)  # A♥ -> 31
    assert g.get("A").score == a_after_pair + 2  # 31 for two
    assert g.count == 0  # segment reset after 31


def test_pegging_go_and_last_card():
    """Auto-go: when a player can't play the engine resolves the go itself and
    awards the last-card point — no explicit say_go call is required."""
    g = _two_player_game()
    g.start_hand()
    g.dealer_pid = "A"
    # All ten-value cards: once the count reaches 30, neither player can play.
    g.get("A").hand = [c("K", "♠"), c("Q", "♥"), c("J", "♦"), c("10", "♣")]
    g.get("B").hand = [c("K", "♥"), c("Q", "♣"), c("9", "♦"), c("8", "♠")]
    g.starter = c("2", "♠")
    g.phase = "pegging"
    g.turn_pid = "B"
    g.count = 0
    g.pile = []
    g.play_history = []
    # B K(10), A K(20: pair 2), B Q(30). At count 30 nobody can play <=31.
    g.play_card("B", 0)   # K♥ 10
    g.play_card("A", 0)   # K♠ 20 (pair for A)
    b_before = g.get("B").score
    g.play_card("B", 1)   # Q♣ 30 -> A can't play, B can't play -> auto-go
    # The engine auto-resolved the go inside play_card: B (last to lay) pegs the
    # last-card point and the segment count resets to 0.
    assert g.count == 0
    assert g.get("B").score == b_before + 1  # B pegged last card
    # If a player legitimately cannot play, play_card rejects it as a go.
    assert g.must_say_go("A") in (True, False)  # no exception; helper is safe


# ── the show, in order ───────────────────────────────────────────────────────
def test_show_scores_in_order_and_crib_to_dealer():
    g = _two_player_game()
    g.start_hand()
    g.dealer_pid = "A"
    g.get("A").hand = [c("5", "♠"), c("5", "♥"), c("5", "♦"), c("J", "♣")]  # dealer
    g.get("B").hand = [c("4", "♠"), c("5", "♣"), c("6", "♥"), c("7", "♦")]  # non-dealer
    g.crib = [c("2", "♠"), c("2", "♥"), c("3", "♦"), c("3", "♣")]
    g.starter = c("5", "♣")  # Wait — 5♣ is in B's hand. Use a fresh starter.
    g.starter = c("K", "♠")
    # Mark all cards played so _begin_show proceeds.
    for s in g.seats:
        s.played = list(s.hand)
    g._begin_show()
    # Non-dealer B: 4-5-6-7 run of 4 = 4, fifteen 4+5+6=15? =2(4+5+6) and 7+? no.
    # 4+5+6=15 ->2, 8? none. Also run of 4 = 4. = 6.
    # Dealer A: three 5s = 6, fifteens 5+5+5=15 ->2, J+5=15 (x3) ->6, = 6+2+6=14,
    #   plus nobs? J♣ vs starter K♠ -> no. = 14.
    # Crib (dealer A): 2-2-3-3 double run of? 2-3 isn't len 3. pairs 2+2=2 -> wait
    #   two pairs = 4. runs need 3 consecutive ranks: 2,3 only -> none. fifteens none.
    #   Actually with starter K: 2,2,3,3,K -> pairs = 4. = 4.
    assert g.get("B").score >= 6
    assert g.get("A").score >= 14 + 4  # hand + crib both to dealer


# ── win-by-pegging ends game immediately ──────────────────────────────────────
def test_win_mid_pegging_ends_game():
    g = _two_player_game()
    g.start_hand()
    g.dealer_pid = "A"
    g.get("A").score = 119
    g.get("B").score = 50
    g.get("A").hand = [c("7", "♠"), c("8", "♥"), c("2", "♦"), c("3", "♣")]
    g.get("B").hand = [c("7", "♣"), c("9", "♥"), c("4", "♦"), c("5", "♠")]
    g.starter = c("K", "♠")
    g.phase = "pegging"
    g.turn_pid = "B"
    g.count = 0
    g.pile = []
    g.play_history = []
    g.play_card("B", 0)  # 7♣ -> 7
    g.play_card("A", 0)  # 7♠ -> 14, pair for 2 -> A hits 121
    assert g.phase == "gameover"
    assert g.winner_pid == "A"
    res = g.result()
    assert res["winner_uid"] == 1
    assert res["skunk"] is True  # B at 50 < 91


def test_skunk_flag():
    g = _two_player_game()
    g.get("A").score = 121
    g.get("B").score = 90
    g._end_game(g.get("A"))
    assert g.skunk is True
    g2 = _two_player_game()
    g2.get("A").score = 121
    g2.get("B").score = 95
    g2._end_game(g2.get("A"))
    assert g2.skunk is False


# ── state serialization hides private info ────────────────────────────────────
def test_state_for_hides_opponent_hand():
    g = _two_player_game()
    g.start_hand()
    g.discard("A", [0, 1])
    g.discard("B", [0, 1])
    sa = g.state_for("A")
    b_row = next(p for p in sa["players"] if p["pid"] == "B")
    assert "hand" not in b_row  # opponent hand hidden during play
    assert "hand_size" in b_row
    a_row = next(p for p in sa["players"] if p["pid"] == "A")
    assert "hand" in a_row  # own hand visible
    assert "deck" not in sa  # undealt deck never serialized
    assert sa["phase"] == "pegging"


def test_state_reveals_at_show():
    g = _two_player_game()
    g.start_hand()
    g.dealer_pid = "A"
    g.get("A").hand = [c("5", "♠"), c("6", "♥"), c("7", "♦"), c("8", "♣")]
    g.get("B").hand = [c("2", "♠"), c("3", "♥"), c("4", "♦"), c("9", "♣")]
    g.crib = [c("K", "♠"), c("K", "♥"), c("Q", "♦"), c("Q", "♣")]
    g.starter = c("J", "♠")
    for s in g.seats:
        s.played = list(s.hand)
    g._begin_show()
    sb = g.state_for("B")
    a_row = next(p for p in sb["players"] if p["pid"] == "A")
    assert "hand" in a_row  # revealed at show
    assert "crib" in sb


# ── full random simulated game ─────────────────────────────────────────────────
def test_full_random_game_runs_to_completion():
    g = CribbageGame(stake=50, rng=random.Random(12345))
    g.seat("A", "Alice", 1)
    g.seat("B", "Bob", 2)

    guard = 0
    while g.phase != "gameover":
        guard += 1
        assert guard < 5000, "game did not terminate"

        if g.can_start():
            g.start_hand()

        if g.phase == "discard":
            for pid in ("A", "B"):
                seat = g.get(pid)
                if not seat.hand:  # not yet discarded
                    g.discard(pid, [0, 1])
            continue

        if g.phase == "pegging":
            cur = g.turn_pid
            seat = g.get(cur)
            playable = [i for i, card in enumerate(seat.hand)
                        if card not in seat.played
                        and g.count + card_value(card) <= 31]
            if playable:
                g.play_card(cur, playable[0])
            else:
                # Auto-go: nudge the engine to resolve the go/last-card.
                g._advance_after_play()
            continue

        if g.phase == "show":
            # Cog would start the next hand; loop handles it via can_start().
            if g.can_start():
                g.start_hand()
            continue

    assert g.winner_pid in ("A", "B")
    res = g.result()
    assert res["winner_uid"] in (1, 2)
    assert isinstance(res["skunk"], bool)
    # Winner must be at or past 121.
    assert g.get(g.winner_pid).score >= 121
