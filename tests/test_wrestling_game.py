"""Tests for the 1v1 wrestling ring engine (utils/wrestling_game.py)."""

import random

from utils.wrestling_game import WrestleMatch, START_HP, MAX_ROUNDS


def make():
    return WrestleMatch("a", "Ann", "b", "Bob", rng=random.Random(1))


def test_rps_strike_beats_grapple_damages_grappler():
    m = make()
    assert m.choose("a", "strike")["ok"] is True
    assert m.choose("b", "grapple")["ok"] is True  # both chosen -> resolves
    # Bob (grappler) takes damage; Ann is unharmed.
    assert m.hp["b"] < START_HP
    assert m.hp["a"] == START_HP
    assert m.round_no == 2 and m.phase == "choosing"


def test_block_counters_strike():
    m = make()
    m.choose("a", "strike")
    m.choose("b", "block")  # block beats strike -> striker (Ann) takes counter
    assert m.hp["a"] < START_HP
    assert m.hp["b"] == START_HP


def test_same_move_is_a_clash_no_damage():
    m = make()
    m.choose("a", "strike")
    m.choose("b", "strike")
    assert m.hp["a"] == START_HP and m.hp["b"] == START_HP


def test_only_fighters_and_valid_moves():
    m = make()
    assert m.choose("zzz", "strike")["ok"] is False
    assert m.choose("a", "headbutt")["ok"] is False


def test_ko_ends_the_bout_with_a_winner():
    m = make()
    # Ann strikes, Bob grapples every round → Bob bleeds out, Ann wins.
    for _ in range(MAX_ROUNDS):
        if m.phase == "over":
            break
        m.choose("a", "strike")
        m.choose("b", "grapple")
    assert m.phase == "over"
    assert m.winner == "a" and m.loser == "b"
    assert m.ko is True
    assert m.hp["b"] == 0


def test_forfeit_awards_the_other_fighter():
    m = make()
    m.forfeit("a")
    assert m.phase == "over"
    assert m.winner == "b" and m.loser == "a"
    assert m.ko is True


def test_force_missing_auto_picks_and_resolves():
    m = make()
    m.choose("a", "strike")        # only Ann picked
    assert m.phase == "choosing"
    m.force_missing("block")       # Bob auto-blocks → block counters strike
    assert m.hp["a"] < START_HP    # Ann took the counter
    assert m.round_no == 2


def test_round_cap_decides_on_hp():
    m = make()
    # All clashes (no damage) → reaches the cap, decided on HP (a tie → "a").
    while m.phase != "over":
        m.choose("a", "block")
        m.choose("b", "block")
    assert m.phase == "over"
    assert m.winner in ("a", "b")
    assert m.ko is False


def test_state_hides_opponent_move_until_resolved():
    m = make()
    m.choose("a", "strike")
    st = m.state_for("b")
    assert st["your_move"] is None          # Bob hasn't picked
    assert st["you_are_fighter"] is True
    # Ann's chosen flag is visible, but not which move.
    fa = next(f for f in st["fighters"] if f["pid"] == "a")
    assert fa["chosen"] is True
    assert "move" not in fa
