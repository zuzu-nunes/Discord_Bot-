"""Tests for the Liar's Dice (Perudo) engine.

Determinism is achieved by setting players' dice directly after start_game /
next_round, so bid/call outcomes don't depend on the rng. A final test drives a
fully seeded random game to completion with simple legal-move bots.
"""

from __future__ import annotations

import random

import pytest

from utils.liars_dice import LiarsDiceTable, STARTING_DICE


# ── helpers ─────────────────────────────────────────────────────────────
def make_table(n: int, rng=None) -> LiarsDiceTable:
    t = LiarsDiceTable(rng=rng or random.Random(1))
    for i in range(n):
        assert t.seat(f"p{i}", f"Name{i}", 1000 + i)["ok"]
    return t


def set_dice(t: LiarsDiceTable, mapping: dict[str, list[int]]) -> None:
    """Force exact dice for the named players (others untouched)."""
    for pid, dice in mapping.items():
        p = t.get(pid)
        p["dice"] = list(dice)
        p["dice_count"] = len(dice)


# ── seating / start ─────────────────────────────────────────────────────
def test_seat_limits():
    t = LiarsDiceTable(rng=random.Random(0))
    assert t.seat("a", "A", 1)["ok"]
    # min players
    assert not t.start_game()["ok"]
    assert t.seat("a", "A2", 2)["error"]  # dup
    for i in range(2, 9):
        assert t.seat(f"p{i}", f"N{i}", i)["ok"]
    # now 8 seated (a + p2..p8)
    assert len(t.players) == 8
    assert t.seat("over", "Over", 99)["error"]  # full


def test_start_game_rolls_five_each():
    t = make_table(3, rng=random.Random(7))
    assert t.start_game()["ok"]
    assert t.phase == "bidding"
    assert t.round_no == 1
    for p in t.players:
        assert p["dice_count"] == STARTING_DICE
        assert len(p["dice"]) == STARTING_DICE
        assert all(1 <= d <= 6 for d in p["dice"])
    assert t.turn in {p["pid"] for p in t.players}
    assert t.current_bid is None


def test_cannot_start_twice():
    t = make_table(2)
    t.start_game()
    assert not t.start_game()["ok"]
    assert not t.seat("x", "X", 5)["ok"]  # no seating after start


# ── bid validation ──────────────────────────────────────────────────────
def test_bid_must_be_your_turn():
    t = make_table(2, rng=random.Random(3))
    t.start_game()
    starter = t.turn
    other = next(p["pid"] for p in t.players if p["pid"] != starter)
    assert not t.bid(other, 2, 3)["ok"]
    assert t.bid(starter, 2, 3)["ok"]


def test_opening_bid_cannot_be_aces():
    t = make_table(2)
    t.start_game()
    assert not t.bid(t.turn, 2, 1)["ok"]


def test_raise_rules_quantity_and_face():
    t = make_table(2, rng=random.Random(5))
    t.start_game()
    a = t.turn
    b = t.get(t._next_alive(a))["pid"]
    assert t.bid(a, 3, 4)["ok"]
    # not a raise: lower quantity
    assert not t.bid(b, 2, 5)["ok"]
    # not a raise: same q, lower face
    assert not t.bid(b, 3, 3)["ok"]
    # not a raise: same q, same face
    assert not t.bid(b, 3, 4)["ok"]
    # valid: same q, higher face
    assert t.bid(b, 3, 5)["ok"]
    # valid: higher q, any face
    assert t.bid(a, 4, 2)["ok"]


def test_switch_to_aces_needs_half_ceiling():
    t = make_table(2, rng=random.Random(11))
    t.start_game()
    a = t.turn
    b = t.get(t._next_alive(a))["pid"]
    assert t.bid(a, 5, 4)["ok"]  # ceil(5/2) = 3
    assert not t.bid(b, 2, 1)["ok"]
    assert t.bid(b, 3, 1)["ok"]


def test_switch_from_aces_needs_double_plus_one():
    t = make_table(2, rng=random.Random(13))
    t.start_game()
    a = t.turn
    b = t.get(t._next_alive(a))["pid"]
    # open with non-ace then switch to aces to set an aces current bid
    assert t.bid(a, 4, 3)["ok"]      # ceil(4/2)=2
    assert t.bid(b, 2, 1)["ok"]      # now aces bid, q=2
    # leaving aces needs q >= 2*2+1 = 5
    assert not t.bid(a, 4, 6)["ok"]
    assert t.bid(a, 5, 6)["ok"]


def test_face_and_quantity_bounds():
    t = make_table(2)
    t.start_game()
    a = t.turn
    assert not t.bid(a, 2, 7)["ok"]
    assert not t.bid(a, 0, 3)["ok"]
    assert not t.bid(a, 999, 3)["ok"]  # exceeds total dice (10)


# ── wild ones counting ──────────────────────────────────────────────────
def test_wild_ones_count_toward_face():
    t = make_table(2, rng=random.Random(2))
    t.start_game()
    a = t.turn
    b = t.get(t._next_alive(a))["pid"]
    set_dice(t, {a: [5, 5, 1, 3, 4], b: [5, 1, 2, 2, 6]})
    # bid: 5 fives. fives: two 5s (a) + one 5 (b) = 3, plus wild ones: two = 5.
    assert t.bid(a, 5, 5)["ok"]
    assert t.call(b)["ok"]
    assert t.last_reveal["actual_count"] == 5
    assert t.last_reveal["stood"] is True
    # caller b loses a die because bid stood
    assert t.get(b)["dice_count"] == STARTING_DICE - 1


def test_ones_not_wild_on_aces_bid():
    t = make_table(2, rng=random.Random(4))
    t.start_game()
    a = t.turn
    b = t.get(t._next_alive(a))["pid"]
    set_dice(t, {a: [1, 1, 4, 4, 4], b: [1, 2, 3, 4, 5]})
    # open non-ace, then switch to an aces bid of 4 (ceil(3/2)=2 <= 4, legal).
    assert t.bid(a, 3, 4)["ok"]
    assert t.bid(b, 4, 1)["ok"]
    # aces bid of 4 ones: actual ones = 2 (a) + 1 (b) = 3 < 4, bid fails.
    assert t.call(a)["ok"]
    assert t.last_reveal["actual_count"] == 3
    assert t.last_reveal["stood"] is False
    # bidder b loses a die because bid failed
    assert t.get(b)["dice_count"] == STARTING_DICE - 1


# ── calling outcomes ────────────────────────────────────────────────────
def test_call_bid_stands_caller_loses():
    t = make_table(2, rng=random.Random(8))
    t.start_game()
    a = t.turn
    b = t.get(t._next_alive(a))["pid"]
    set_dice(t, {a: [3, 3, 3, 6, 6], b: [3, 5, 5, 5, 5]})
    assert t.bid(a, 3, 3)["ok"]  # threes = 3 + 1 = 4 >= 3 stands
    assert t.call(b)["ok"]
    assert t.last_reveal["stood"] is True
    assert t.last_reveal["loser_pid"] == b
    assert t.get(b)["dice_count"] == 4
    assert t.get(a)["dice_count"] == 5
    assert t.phase == "reveal"


def test_call_bid_fails_bidder_loses():
    t = make_table(2, rng=random.Random(9))
    t.start_game()
    a = t.turn
    b = t.get(t._next_alive(a))["pid"]
    set_dice(t, {a: [2, 2, 4, 4, 5], b: [3, 3, 4, 5, 6]})
    # bid 5 sixes: sixes = 1 (b) + 0 wild ones = 1 < 5 fails
    assert t.bid(a, 5, 6)["ok"]
    assert t.call(b)["ok"]
    assert t.last_reveal["stood"] is False
    assert t.last_reveal["loser_pid"] == a
    assert t.get(a)["dice_count"] == 4


def test_cannot_call_first():
    t = make_table(2)
    t.start_game()
    assert not t.call(t.turn)["ok"]


# ── round flow / elimination ────────────────────────────────────────────
def test_loser_starts_next_round():
    t = make_table(3, rng=random.Random(6))
    t.start_game()
    a = t.turn
    b = t.get(t._next_alive(a))["pid"]
    c = t.get(t._next_alive(b))["pid"]
    set_dice(t, {a: [6, 6, 6, 6, 6], b: [2, 2, 2, 2, 2], c: [3, 3, 3, 3, 3]})
    # a bids 8 sixes (sixes=5 from a, fails) -> a loses, a should start next.
    assert t.bid(a, 8, 6)["ok"]
    assert t.call(b)["ok"]
    assert t.last_reveal["loser_pid"] == a
    assert t.next_round()["ok"]
    assert t.turn == a
    assert t.round_no == 2


def test_eliminated_loser_handoff_clockwise():
    t = make_table(3, rng=random.Random(10))
    t.start_game()
    a = t.turn
    b = t.get(t._next_alive(a))["pid"]
    c = t.get(t._next_alive(b))["pid"]
    # Force a down to 1 die so the next loss eliminates them.
    t.get(a)["dice_count"] = 1
    set_dice(t, {a: [6], b: [2, 2, 2, 2, 2], c: [3, 3, 3, 3, 3]})
    assert t.bid(a, 5, 6)["ok"]  # only one 6 exists, fails
    assert t.call(b)["ok"]
    assert t.last_reveal["eliminated"] is True
    assert not t.get(a)["alive"]
    assert t.next_round()["ok"]
    # a eliminated; next alive clockwise after a is b
    assert t.turn == b


def test_two_player_elimination_wins_game():
    t = make_table(2, rng=random.Random(14))
    t.start_game()
    a = t.turn
    b = t.get(t._next_alive(a))["pid"]
    t.get(a)["dice_count"] = 1
    set_dice(t, {a: [6], b: [2, 2, 2, 2, 2]})
    assert t.bid(a, 4, 6)["ok"]  # fails, a eliminated
    assert t.call(b)["ok"]
    assert t.phase == "gameover"
    assert t.winner == b
    res = t.result()
    assert res["winner_uid"] == t.get(b)["uid"]
    assert res["rankings"][0]["pid"] == b
    assert res["rankings"][1]["pid"] == a


def test_next_round_only_in_reveal():
    t = make_table(2)
    t.start_game()
    assert not t.next_round()["ok"]


# ── state hiding ────────────────────────────────────────────────────────
def test_state_hides_other_dice():
    t = make_table(3, rng=random.Random(15))
    t.start_game()
    a = t.turn
    st = t.state_for(a)
    assert st["your_dice"] == t.get(a)["dice"]
    for row in st["players"]:
        assert "dice" not in row  # only counts exposed
        assert "dice_count" in row
    assert st["last_reveal"] is None


def test_state_reveals_all_dice_after_call():
    t = make_table(2, rng=random.Random(16))
    t.start_game()
    a = t.turn
    b = t.get(t._next_alive(a))["pid"]
    set_dice(t, {a: [4, 4, 4, 4, 4], b: [4, 1, 1, 1, 1]})
    t.bid(a, 9, 4)  # fours = 5 + 1 + four wild ones = ... a:5, b:1+4=5 => 10>=9 stands
    t.call(b)
    st = t.state_for(b)
    assert st["last_reveal"] is not None
    assert set(st["last_reveal"]["counts"].keys()) == {a, b}
    assert st["last_reveal"]["counts"][a]["dice"] == [4, 4, 4, 4, 4]


# ── 8-player game ───────────────────────────────────────────────────────
def test_eight_player_round_turn_order():
    t = make_table(8, rng=random.Random(20))
    assert t.start_game()["ok"]
    assert len([p for p in t.players if p["alive"]]) == 8
    assert t.total_dice() == 40
    start = t.turn
    # walk a few legal bids around the table and confirm clockwise order
    seen = [start]
    q = 1
    cur = start
    for _ in range(7):
        assert t.bid(cur, q, 3)["ok"]
        q += 1
        cur = t.turn
        seen.append(cur)
    # 8 distinct players in seating order, wrapping
    order = [p["pid"] for p in t.players]
    start_idx = order.index(start)
    expected = [order[(start_idx + i) % 8] for i in range(8)]
    assert seen == expected


# ── remove mid-game ─────────────────────────────────────────────────────
def test_remove_during_waiting():
    t = make_table(3)
    assert t.remove("p1")["ok"]
    assert t.get("p1") is None
    assert len(t.players) == 2


def test_remove_current_turn_advances():
    t = make_table(3, rng=random.Random(21))
    t.start_game()
    a = t.turn
    nxt = t._next_alive(a)
    assert t.remove(a)["ok"]
    assert not t.get(a)["alive"]
    assert t.turn == nxt
    assert t.phase == "bidding"


def test_remove_until_one_left_ends_game():
    t = make_table(3, rng=random.Random(22))
    t.start_game()
    pids = [p["pid"] for p in t.players]
    assert t.remove(pids[0])["ok"]
    assert t.phase == "bidding"
    assert t.remove(pids[1])["ok"]
    assert t.phase == "gameover"
    assert t.winner == pids[2]
    assert t.result()["winner_uid"] == t.get(pids[2])["uid"]


def test_remove_unknown_player():
    t = make_table(2)
    t.start_game()
    assert not t.remove("ghost")["ok"]


# ── full seeded random bot game ─────────────────────────────────────────
def _bot_move(t: LiarsDiceTable, pid: str, rng: random.Random) -> None:
    """A simple legal-move bot. Either calls (if there's a bid) or makes the
    smallest legal raise it can find; opens with a modest bid otherwise."""
    bid = t.current_bid
    if bid is not None and rng.random() < 0.35:
        assert t.call(pid)["ok"]
        return
    # find a legal raise by scanning candidate (quantity, face) pairs
    total = t.total_dice()
    candidates = []
    if bid is None:
        for q in range(1, total + 1):
            for f in range(2, 7):
                candidates.append((q, f))
    else:
        for q in range(1, total + 1):
            for f in range(1, 7):
                candidates.append((q, f))
    rng.shuffle(candidates)
    for q, f in candidates:
        if t._validate_raise(q, f) is None:
            assert t.bid(pid, q, f)["ok"]
            return
    # no legal raise (bid already at max) -> must call
    assert t.call(pid)["ok"]


@pytest.mark.parametrize("seed", [0, 1, 2, 7, 42, 99, 123, 2024])
def test_full_random_game_to_completion(seed):
    rng = random.Random(seed)
    n = rng.randint(2, 8)
    t = make_table(n, rng=rng)
    assert t.start_game()["ok"]

    guard = 0
    while t.phase != "gameover":
        guard += 1
        assert guard < 5000, "game failed to terminate"
        if t.phase == "bidding":
            _bot_move(t, t.turn, rng)
        elif t.phase == "reveal":
            assert t.next_round()["ok"]

    res = t.result()
    assert res["winner_uid"] is not None
    assert len(res["rankings"]) == n
    assert res["rankings"][0]["uid"] == res["winner_uid"]
    # exactly one alive player at the end
    assert len([p for p in t.players if p["alive"]]) == 1
    # all ranks unique and cover 1..n
    ranks = sorted(r["rank"] for r in res["rankings"])
    assert ranks == list(range(1, n + 1))
