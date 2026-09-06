"""Tests for the Activity video poker engine (utils/video_poker_game.py).

Hands are overridden directly and drawn with all-held so payouts are
deterministic against the reused evaluate_video_poker_hand + VIDEOPOKER_PAYTABLE.
"""

from utils.video_poker_game import VideoPokerGame


def c(rank, suit):
    return {"rank": rank, "suit": suit}


def test_flush_pays_six_for_one():
    g = VideoPokerGame(100)
    g.hand = [c("2", "♠"), c("5", "♠"), c("9", "♠"), c("J", "♠"), c("K", "♠")]
    g.draw([True] * 5)
    assert g.result["rank"] == "flush"
    assert g.result["multiplier"] == 6
    assert g.result["payout"] == 600
    assert g.result["net"] == 500


def test_jacks_or_better_pushes():
    g = VideoPokerGame(100)
    g.hand = [c("J", "♠"), c("J", "♥"), c("3", "♦"), c("7", "♣"), c("K", "♠")]
    g.draw([True] * 5)
    assert g.result["rank"] == "jacks_or_better"
    assert g.result["payout"] == 100
    assert g.result["net"] == 0  # 1x = push


def test_junk_is_a_loss():
    g = VideoPokerGame(100)
    g.hand = [c("2", "♠"), c("5", "♥"), c("9", "♦"), c("J", "♣"), c("K", "♠")]
    g.draw([True] * 5)
    assert g.result["rank"] == "loss"
    assert g.result["payout"] == 0
    assert g.result["net"] == -100


def test_draw_replaces_unheld_cards():
    g = VideoPokerGame(100)
    g.hand = [c("A", "♠"), c("A", "♥"), c("3", "♦"), c("7", "♣"), c("K", "♠")]
    before = list(g.hand)
    g.draw([True, True, False, False, False])  # keep the pair of aces, draw 3
    # Held cards unchanged.
    assert g.hand[0] == before[0] and g.hand[1] == before[1]
    assert g.drawn is True


def test_cannot_draw_twice():
    g = VideoPokerGame(100)
    g.draw([True] * 5)
    assert g.draw([True] * 5)["ok"] is False


# ── variants ────────────────────────────────────────────────────────────────
def test_variant_paytables_applied():
    # Four deuces in Deuces Wild is the variant's signature 200x hand.
    g = VideoPokerGame(100, variant="deuces")
    g.hand = [c("2", "♠"), c("2", "♥"), c("2", "♦"), c("2", "♣"), c("K", "♠")]
    g.draw([True] * 5)
    assert g.variant == "deuces"
    assert g.result["rank"] == "four_deuces"
    assert g.result["multiplier"] == 200
    # Four aces in Bonus Poker pays the 80x bonus (vs 25x in jacks).
    b = VideoPokerGame(100, variant="bonus")
    b.hand = [c("A", "♠"), c("A", "♥"), c("A", "♦"), c("A", "♣"), c("5", "♠")]
    b.draw([True] * 5)
    assert b.result["rank"] == "four_aces" and b.result["multiplier"] == 80
    # Unknown variant falls back to jacks.
    assert VideoPokerGame(100, variant="bogus").variant == "jacks"


# ── double or nothing ───────────────────────────────────────────────────────
def _winning_hand():
    g = VideoPokerGame(100)
    g.hand = [c("A", "♠"), c("A", "♥"), c("A", "♦"), c("A", "♣"), c("K", "♠")]  # quads
    g.draw([True] * 5)
    return g


def test_double_offer_only_on_a_win():
    win = _winning_hand()
    assert win.can_double() is True and win.phase == "double_offer"
    loss = VideoPokerGame(100)
    loss.hand = [c("2", "♠"), c("5", "♥"), c("9", "♦"), c("J", "♣"), c("K", "♠")]
    loss.draw([True] * 5)
    assert loss.can_double() is False and loss.phase == "done"


def test_double_win_doubles_payout():
    g = _winning_hand()
    base = g.payout  # 2500
    g.start_double()
    g.double_cards = [c("5", "♠"), c("K", "♥"), c("2", "♦"), c("3", "♣"), c("4", "♠")]
    res = g.double_pick(1)  # K beats 5 -> win
    assert res["outcome"] == "win"
    assert res["delta"] == base
    assert g.payout == base * 2
    assert res["continues"] is False  # MAX_DOUBLES == 1
    assert g.phase == "done"


def test_double_loss_forfeits_winnings():
    g = _winning_hand()
    base = g.payout
    g.start_double()
    g.double_cards = [c("K", "♠"), c("4", "♥"), c("2", "♦"), c("3", "♣"), c("5", "♠")]
    res = g.double_pick(1)  # 4 loses to K
    assert res["outcome"] == "loss"
    assert res["delta"] == -base
    assert g.payout == 0
    assert g.phase == "done"


def test_double_tie_keeps_winnings():
    g = _winning_hand()
    base = g.payout
    g.start_double()
    g.double_cards = [c("9", "♠"), c("9", "♥"), c("2", "♦"), c("3", "♣"), c("4", "♠")]
    res = g.double_pick(1)  # 9 ties 9
    assert res["outcome"] == "tie" and res["delta"] == 0
    assert g.payout == base


def test_collect_ends_the_double():
    g = _winning_hand()
    assert g.collect()["ok"] is True
    assert g.phase == "done"
    assert g.start_double()["ok"] is False  # can't double after collecting


def test_state_hides_player_double_cards():
    g = _winning_hand()
    g.start_double()
    st = g.state()
    assert st["phase"] == "double_pick"
    assert "dealer" in st["double"] and st["double"]["picks"] == 4
    # The four pickable cards are NOT exposed.
    assert "cards" not in st["double"]
