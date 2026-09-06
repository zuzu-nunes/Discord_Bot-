"""Tests for the Activity Blackjack engine's SPLIT and INSURANCE parity.

These tests exercise the engine in ``utils/blackjack_game.py`` with rigged
decks/hands (same injection style as ``tests/test_simple_games.py``). They cover
split eligibility and flow, double-after-split policy, the split-aces rule,
insurance offering/timing/payouts, combined net math, ``total_wagered``
accounting, and backward-compatible single-hand ``state()`` fields.

Draw order note: the engine draws via ``deck.pop()`` (from the END of the list),
so a draw queue ``[a, b, c]`` is consumed as ``c`` then ``b`` then ``a``. The
``setup`` helper takes ``draws`` in *draw order* and reverses it internally so
tests read naturally.
"""

from utils.blackjack_game import BlackjackGame, _rank_value
from utils.casino_logic.cards import calculate_bj_score
from utils.ServerLeaderboard import BLACKJACK_INSURANCE_PAYOUT


def card(r, s="♠"):
    return {"rank": r, "suit": s}


def setup(player, dealer, draws=None, bet=100):
    """Build a game with explicit initial hands and a controlled draw queue.

    ``draws`` is a list of cards in the order they should be dealt; it is
    reversed so ``deck.pop()`` yields them front-to-back.
    """
    g = BlackjackGame(bet)
    g.resolved = False
    g.result = None
    g.phase = "player"
    g.player = list(player)
    g.dealer = list(dealer)
    g.deck = list(reversed(draws or []))
    return g


# ── split eligibility ─────────────────────────────────────────────────────────
def test_can_split_pair_same_rank():
    g = setup([card("8"), card("8")], [card("10"), card("7")])
    assert g.can_split() is True
    assert g.state()["can_split"] is True


def test_can_split_ten_value_mixed_ranks():
    # J and K both have rank value 10 -> splittable (mirrors the command).
    g = setup([card("J"), card("K")], [card("10"), card("7")])
    assert g.can_split() is True


def test_cannot_split_non_pair():
    g = setup([card("8"), card("9")], [card("10"), card("7")])
    assert g.can_split() is False
    assert g.state()["can_split"] is False


def test_cannot_split_after_hit():
    g = setup([card("8"), card("8")], [card("10"), card("7")], draws=[card("2")])
    g.hit()
    assert g.can_split() is False


def test_cannot_split_twice():
    g = setup(
        [card("8"), card("8")],
        [card("10"), card("7")],
        draws=[card("3"), card("4")],  # one card to each split hand
    )
    g.split()
    assert g.can_split() is False
    assert g.is_split is True


def test_rank_value_helper():
    assert _rank_value("A") == 11
    assert _rank_value("K") == 10
    assert _rank_value("J") == 10
    assert _rank_value("7") == 7


# ── split flow & accounting ───────────────────────────────────────────────────
def test_split_total_wagered_includes_second_bet():
    g = setup([card("8"), card("8")], [card("10"), card("7")], draws=[card("3"), card("4")])
    g.split()
    assert g.total_wagered == 200  # original 100 + split 100
    assert g.split_bet == 100


def test_split_plays_hands_sequentially():
    # hand1 gets card "3", hand2 gets card "4". Then hand1 stands -> active hand2.
    g = setup([card("8"), card("8")], [card("10"), card("7")], draws=[card("3"), card("4")])
    g.split()
    assert g.active_hand == 0
    assert g.state()["active_hand"] == 0
    g.stand()  # stand hand 1
    assert g.active_hand == 1
    assert g.resolved is False  # hand 2 still in play
    g.stand()  # stand hand 2 -> dealer plays, resolve
    assert g.resolved is True
    assert len(g.result["hands"]) == 2


def test_split_separate_win_loss_accounting():
    # Hand1 = 8+10 = 18 (win vs 17). Hand2 = 8+6 = 14 then stand (loss vs 17).
    g = setup(
        [card("8"), card("8")],
        [card("10"), card("7")],  # dealer 17, stands
        draws=[card("10"), card("6")],  # hand1 <- 10, hand2 <- 6
    )
    g.split()
    g.stand()  # hand 1 (18) stands
    g.stand()  # hand 2 (14) stands -> dealer 17
    hands = g.result["hands"]
    assert hands[0]["outcome"] == "win"
    assert hands[0]["net"] == 100
    assert hands[1]["outcome"] == "loss"
    assert hands[1]["net"] == -100
    # Combined: +100 - 100 = 0 net; overall outcome push (1 win, 1 loss).
    assert g.result["net"] == 0
    assert g.result["outcome"] == "push"


def test_split_push_refunds_only_that_hand():
    # Hand1 = 8+9 = 17 (push vs 17). Hand2 = 8+10 = 18 (win vs 17).
    g = setup(
        [card("8"), card("8")],
        [card("10"), card("7")],
        draws=[card("9"), card("10")],  # hand1 <- 9, hand2 <- 10
    )
    g.split()
    g.stand()
    g.stand()
    hands = g.result["hands"]
    assert hands[0]["outcome"] == "push"
    assert hands[0]["net"] == 0
    assert hands[0]["return"] == 100  # only that hand's bet refunded
    assert hands[1]["outcome"] == "win"
    assert hands[1]["net"] == 100
    assert g.result["net"] == 100


def test_split_credit_invariant():
    # credit = total_wagered + net must equal sum of per-hand returns
    # (this is what _settle_simple(profit_only=True) credits back).
    g = setup(
        [card("8"), card("8")],
        [card("10"), card("7")],
        draws=[card("10"), card("6")],
    )
    g.split()
    g.stand()
    g.stand()
    credit = g.total_wagered + g.result["net"]
    expected = sum(h["return"] for h in g.result["hands"])
    assert credit == expected


# ── double after split ────────────────────────────────────────────────────────
def test_double_after_split_not_allowed():
    g = setup([card("8"), card("8")], [card("10"), card("7")], draws=[card("3"), card("4")])
    g.split()
    assert g.can_double() is False
    assert g.state()["can_double"] is False
    res = g.double()
    assert res["ok"] is False


# ── split aces special case ───────────────────────────────────────────────────
def test_split_aces_one_card_each_auto_resolve():
    # Splitting aces: one card to each hand, then auto-stand and resolve.
    g = setup(
        [card("A"), card("A")],
        [card("10"), card("7")],  # dealer 17
        draws=[card("9"), card("10")],  # hand1 <- 9 (20), hand2 <- 10 (21)
    )
    g.split()
    assert g.resolved is True  # resolved immediately, no further action needed
    hands = g.result["hands"]
    assert hands[0]["score"] == 20
    assert hands[1]["score"] == 21
    # A 21 from split aces is a normal win, NOT a 3:2 natural.
    assert hands[1]["outcome"] == "win"
    assert hands[1]["net"] == 100


# ── insurance offering & timing ───────────────────────────────────────────────
def test_insurance_offered_only_vs_ace():
    g = setup([card("9"), card("9")], [card("A"), card("7")])
    assert g.can_insure() is True
    assert g.state()["can_insure"] is True

    g2 = setup([card("9"), card("9")], [card("10"), card("7")])
    assert g2.can_insure() is False


def test_insurance_not_offered_after_action():
    g = setup([card("9"), card("9")], [card("A"), card("7")], draws=[card("2")])
    g.hit()
    assert g.can_insure() is False


def test_insurance_only_once():
    g = setup([card("9"), card("9")], [card("A"), card("7")])
    g.insure()
    assert g.insured is True
    assert g.can_insure() is False
    assert g.insure()["ok"] is False


def test_insurance_does_not_end_hand():
    g = setup([card("9"), card("9")], [card("A"), card("7")])
    g.insure()
    assert g.resolved is False
    assert g.phase == "player"


def test_insurance_added_to_total_wagered():
    g = setup([card("9"), card("9")], [card("A"), card("7")])
    g.insure()
    assert g.insurance_bet == 50  # bet // 2
    assert g.total_wagered == 150  # 100 main + 50 insurance


# ── insurance win / loss ──────────────────────────────────────────────────────
def test_insurance_win_dealer_blackjack():
    # Dealer Ace + King = natural blackjack. Insurance pays 2:1.
    g = setup([card("9"), card("9")], [card("A"), card("K")])
    g.insure()
    g.stand()
    ins = g.result["insurance"]
    assert ins["taken"] is True
    assert ins["outcome"] == "win"
    # Net insurance component = payout - stake = (50 * 2) - 50 = +50.
    assert ins["net"] == g.insurance_bet * BLACKJACK_INSURANCE_PAYOUT - g.insurance_bet
    assert ins["net"] == 50


def test_insurance_loss_no_dealer_blackjack():
    # Dealer Ace + 6 (17, no blackjack). Insurance lost.
    g = setup([card("9"), card("9")], [card("A"), card("6")])
    g.insure()
    g.stand()
    ins = g.result["insurance"]
    assert ins["outcome"] == "loss"
    assert ins["net"] == -50


def test_insurance_net_folded_into_result_net_loss():
    # Player 18 vs dealer natural BJ: main hand loses (-100), insurance wins (+50).
    g = setup([card("9"), card("9")], [card("A"), card("K")])
    g.insure()
    g.stand()
    # Dealer has natural blackjack -> player 18 loses main bet, insurance wins.
    assert g.result["hands"][0]["outcome"] == "loss"
    assert g.result["net"] == -100 + 50  # main loss + insurance win
    # Credit invariant.
    credit = g.total_wagered + g.result["net"]
    main_return = g.result["hands"][0]["return"]
    ins_payout = g.result["insurance"]["payout"]
    assert credit == main_return + ins_payout


# ── combined: split + insurance ───────────────────────────────────────────────
def test_split_with_insurance_lost():
    # Dealer Ace + 7 = 18 (no BJ -> insurance lost).
    # Hand1 = pair 9 + 10 = 19 (win), Hand2 = 9 + 2 = 11 then stand (loss vs 18).
    g = setup(
        [card("9"), card("9")],
        [card("A"), card("7")],  # 18
        draws=[card("10"), card("2")],  # hand1 <- 10 (19), hand2 <- 2 (11)
    )
    g.insure()  # insurance available before split (dealer Ace, no action)
    assert g.total_wagered == 150  # 100 main + 50 insurance
    g.split()
    assert g.total_wagered == 250  # + 100 split bet
    g.stand()  # hand 1 (19)
    g.stand()  # hand 2 (11)
    hands = g.result["hands"]
    assert hands[0]["outcome"] == "win"   # 19 vs 18
    assert hands[1]["outcome"] == "loss"  # 11 vs 18
    assert g.result["insurance"]["outcome"] == "loss"
    # net = +100 (h1) - 100 (h2) - 50 (insurance) = -50
    assert g.result["net"] == 100 - 100 - 50
    # credit invariant across both hands + insurance
    credit = g.total_wagered + g.result["net"]
    expected = sum(h["return"] for h in hands) + g.result["insurance"]["payout"]
    assert credit == expected


def test_cannot_insure_after_split():
    # Mirrors the command: insurance blocked once split.
    g = setup(
        [card("9"), card("9")],
        [card("A"), card("7")],
        draws=[card("3"), card("4")],
    )
    g.split()
    assert g.can_insure() is False


# ── natural / dealer-peek flow ────────────────────────────────────────────────
class _RiggedRNG:
    """An RNG whose shuffle leaves the deck so the constructor deals the rigged
    hands. The constructor pops from the END, dealing player0, player1, dealer0,
    dealer1 in that order, so we order the tail accordingly."""

    def __init__(self, player, dealer):
        self._order = [dealer[1], dealer[0], player[1], player[0]]  # popped last-first

    def shuffle(self, deck):
        # Place the rigged four cards at the end (so they are popped first), the
        # rest in front. Identity-match the dicts already in deck.
        deck.sort(key=lambda c: 0 if c in self._order else 1)
        # Move rigged cards to the tail in the exact pop order.
        for target in self._order:
            deck.remove(next(c for c in deck if c["rank"] == target["rank"] and c["suit"] == target["suit"]))
        deck.extend(self._order)


def test_natural_auto_resolves_when_dealer_not_ace():
    player = [card("A", "♠"), card("K", "♥")]
    dealer = [card("10", "♦"), card("7", "♣")]
    g = BlackjackGame(100, rng=_RiggedRNG(player, dealer))
    assert calculate_bj_score(g.player) == 21
    assert g.resolved is True  # auto-resolved at deal (dealer upcard not Ace)
    assert g.result["outcome"] == "blackjack"
    assert g.result["net"] == 150


def test_natural_left_open_when_dealer_shows_ace():
    # When the dealer's upcard is an Ace, a player natural is NOT auto-resolved
    # at deal time so the cog can offer insurance first.
    player = [card("A", "♠"), card("K", "♥")]
    dealer = [card("A", "♦"), card("9", "♣")]
    g = BlackjackGame(100, rng=_RiggedRNG(player, dealer))
    assert calculate_bj_score(g.player) == 21
    assert g.resolved is False
    assert g.can_insure() is True


def test_natural_vs_dealer_ace_resolves_on_stand():
    # Player natural, dealer shows Ace, dealer does NOT have blackjack.
    g = setup([card("A"), card("K")], [card("A"), card("9")])  # dealer 20, no BJ
    g.stand()
    assert g.resolved is True
    # Resolved via the standard (non-natural) path: 21 beats 20.
    assert g.result["hands"][0]["outcome"] == "win"
    assert g.result["net"] == 100


# ── backward compatibility ────────────────────────────────────────────────────
def test_state_keeps_single_hand_fields():
    g = setup([card("10"), card("9")], [card("10"), card("7")])
    st = g.state()
    # Old fields still present.
    assert "player" in st
    assert "player_score" in st
    assert st["player_score"] == 19
    assert "can_double" in st
    assert st["bet"] == 100
    assert st["dealer"][1] == {"rank": "?", "suit": "?"}  # hole card hidden
    # New fields added (not renamed).
    assert "hands" in st and isinstance(st["hands"], list) and len(st["hands"]) == 1
    assert "active_hand" in st
    assert "can_split" in st
    assert "can_insure" in st
    assert "insured" in st


def test_result_keeps_legacy_fields():
    g = setup([card("10"), card("10")], [card("10"), card("7")])
    g.stand()
    r = g.result
    for key in ("outcome", "net", "player_score", "dealer_score", "total_wagered"):
        assert key in r
    # New breakdown added.
    assert "hands" in r
    assert "insurance" in r


def test_single_hand_double_still_works():
    g = setup([card("5"), card("6")], [card("10"), card("7")], draws=[card("9")])
    g.double()
    assert g.total_wagered == 200
    assert g.resolved is True
    assert g.result["hands"][0]["outcome"] == "win"  # 20 vs 17
    assert g.result["net"] == 200  # doubled bet won
