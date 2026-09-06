"""Tests for the pure lottery draw resolution (utils/lottery_draw.py)."""

from utils.lottery_draw import suffix_match_depth, compute_draw
from utils.constants import LOTTERY_CONSOLATION_PRIZES as P


def tk(uid, number):
    return {"user_id": uid, "number": number}


def test_suffix_match_depth():
    assert suffix_match_depth("12345", "12345") == 5
    assert suffix_match_depth("99345", "12345") == 3     # last 3 (…345) match
    assert suffix_match_depth("12340", "12345") == 0     # last differs
    assert suffix_match_depth("00005", "12345") == 1


def test_consolation_pays_by_depth():
    tickets = [
        tk(1, "11115"),   # last 1 (…5) → 2x
        tk(2, "11145"),   # last 2 (…45) → 5x
        tk(3, "99999"),   # no match
    ]
    plan = compute_draw(tickets, "12345", pot=1000, ticket_price=100, must_win=False)
    assert plan["consolation"][1] == 100 * P[1]
    assert plan["consolation"][2] == 100 * P[2]
    assert 3 not in plan["consolation"]
    assert plan["exact_winners"] == [] and plan["jackpot_winners"] == []
    assert plan["tier_ticket_counts"][1] == 1 and plan["tier_ticket_counts"][2] == 1


def test_exact_match_takes_jackpot():
    tickets = [tk(1, "12345"), tk(2, "12345"), tk(3, "00045")]
    plan = compute_draw(tickets, "12345", pot=9000, ticket_price=100, must_win=False)
    assert set(plan["exact_winners"]) == {1, 2}
    assert set(plan["jackpot_winners"]) == {1, 2}
    # The exact winners are not also paid consolation; the 2-digit holder is.
    assert 3 in plan["consolation"] and 1 not in plan["consolation"]
    assert plan["rolldown_tier"] is None


def test_multiple_tickets_same_player_aggregate_consolation():
    tickets = [tk(1, "11115"), tk(1, "22225"), tk(1, "11145")]  # two ×2 (…5), one ×5 (…45)
    plan = compute_draw(tickets, "12345", pot=1000, ticket_price=100, must_win=False)
    assert plan["consolation"][1] == 100 * P[1] * 2 + 100 * P[2]
    assert len(plan["consolation_tickets"][1]) == 3


def test_must_win_rolls_down_to_deepest_tier():
    tickets = [
        tk(1, "99999"),   # 0 match
        tk(2, "00005"),   # depth 1
        tk(3, "00345"),   # depth 3 (deepest holder)
    ]
    plan = compute_draw(tickets, "12345", pot=10_000_000, ticket_price=100, must_win=True)
    assert plan["exact_winners"] == []
    assert plan["rolldown_tier"] == 3
    assert plan["jackpot_winners"] == [3]
    # Rolldown winner still keeps their consolation prize.
    assert plan["consolation"][3] == 100 * P[3]


def test_must_win_no_partial_matches_splits_among_all():
    tickets = [tk(1, "99999"), tk(2, "88888")]  # nobody matches even one digit
    plan = compute_draw(tickets, "12345", pot=10_000_000, ticket_price=100, must_win=True)
    assert plan["rolldown_tier"] == "all"
    assert set(plan["jackpot_winners"]) == {1, 2}


def test_must_win_without_tickets_has_no_winners():
    plan = compute_draw([], "12345", pot=10_000_000, ticket_price=100, must_win=True)
    assert plan["jackpot_winners"] == [] and plan["participants"] == []
    assert plan["rolldown_tier"] is None


def test_non_must_win_no_exact_does_not_roll_down():
    tickets = [tk(1, "00345")]  # depth 3 but it's NOT a must-win night
    plan = compute_draw(tickets, "12345", pot=5000, ticket_price=100, must_win=False)
    assert plan["jackpot_winners"] == []        # jackpot rolls over
    assert plan["consolation"][1] == 100 * P[3]  # still wins consolation


def test_compute_draw_follows_the_ticket_width():
    """The exact-match depth comes from the winning number, not a constant —
    a 7-digit draw must treat depth 7 as the jackpot and 6 as a consolation
    tier, not blow up looking for a prize tier that doesn't exist."""
    tickets = [tk(1, "1234567"), tk(2, "0234567"), tk(3, "0000007")]
    plan = compute_draw(tickets, "1234567", pot=9000, ticket_price=100, must_win=False)
    assert plan["exact_winners"] == [1]
    assert plan["consolation"][2] == 100 * P[6]     # matched 6 trailing digits
    assert plan["consolation"][3] == 100 * P[1]     # matched 1
    assert 1 not in plan["consolation"]             # jackpot winner isn't paid twice


def test_rolldown_uses_the_deepest_tier_at_any_width():
    tickets = [tk(1, "0000007"), tk(2, "0000067"), tk(3, "9999999")]
    plan = compute_draw(tickets, "1234567", pot=9000, ticket_price=100, must_win=True)
    assert plan["rolldown_tier"] == 2               # uid 2 matched the last two
    assert plan["jackpot_winners"] == [2]
