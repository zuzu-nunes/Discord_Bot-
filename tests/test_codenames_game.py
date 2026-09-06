"""Tests for the Codenames-style engine in utils/codenames_game.py."""

import random

import pytest

from utils.codenames_game import (
    CodenamesTable,
    ASSASSIN,
    NEUTRAL,
    STARTING_TEAM_CARDS,
    SECOND_TEAM_CARDS,
    NEUTRAL_COUNT,
    BOARD_SIZE,
)
from utils.codenames_words import WORDS


# ── helpers ──────────────────────────────────────────────────────────────
def make_table(seed=0):
    return CodenamesTable(rng=random.Random(seed))


def seat_four(t):
    """Seat 4 players: r1 (red spymaster), r2 (red guesser), b1, b2."""
    t.seat("r1", "Red SM", 1)
    t.seat("r2", "Red G", 2)
    t.seat("b1", "Blue SM", 3)
    t.seat("b2", "Blue G", 4)
    t.set_team("r1", "red")
    t.set_team("r2", "red")
    t.set_team("b1", "blue")
    t.set_team("b2", "blue")
    t.set_spymaster("r1")
    t.set_spymaster("b1")


def spymaster_of(t, team):
    return next(p["pid"] for p in t.players if p["team"] == team and p["is_spymaster"])


def guesser_of(t, team):
    return next(p["pid"] for p in t.players if p["team"] == team and not p["is_spymaster"])


def card_index(t, color, revealed=False):
    return next(i for i, c in enumerate(t.board) if c["color"] == color and c["revealed"] == revealed)


# ── word bank ──────────────────────────────────────────────────────────────
def test_word_bank_unique_uppercase_and_large():
    assert len(WORDS) >= 400
    assert len(WORDS) == len(set(WORDS))
    assert all(w == w.upper() for w in WORDS)
    assert all(" " not in w for w in WORDS)


# ── team / spymaster validation ─────────────────────────────────────────────
def test_start_requires_both_teams_with_two_and_spymasters():
    t = make_table()
    t.seat("r1", "a", 1)
    t.seat("r2", "b", 2)
    t.seat("b1", "c", 3)
    t.set_team("r1", "red")
    t.set_team("r2", "red")
    t.set_team("b1", "blue")
    # blue has only 1 player -> invalid
    res = t.start_game()
    assert res["ok"] is False

    t.seat("b2", "d", 4)
    t.set_team("b2", "blue")
    # no spymasters yet
    assert t.start_game()["ok"] is False

    t.set_spymaster("r1")
    t.set_spymaster("b1")
    assert t.start_game()["ok"] is True


def test_only_one_spymaster_per_team():
    t = make_table()
    seat_four(t)
    # second red spymaster rejected
    res = t.set_spymaster("r2")
    assert res["ok"] is False


def test_set_spymaster_requires_team():
    t = make_table()
    t.seat("p", "x", 1)
    assert t.set_spymaster("p")["ok"] is False


def test_switching_team_drops_spymaster_role():
    t = make_table()
    seat_four(t)
    assert t.get("r1")["is_spymaster"] is True
    t.set_team("r1", "blue")
    assert t.get("r1")["is_spymaster"] is False


def test_max_eight_players():
    t = make_table()
    for i in range(8):
        assert t.seat(f"p{i}", str(i), i)["ok"] is True
    assert t.seat("p8", "8", 8)["ok"] is False


# ── auto teams ──────────────────────────────────────────────────────────────
def test_auto_teams_balanced_with_spymasters():
    t = make_table()
    for i in range(6):
        t.seat(f"p{i}", str(i), i)
    assert t.auto_teams()["ok"] is True
    red = [p for p in t.players if p["team"] == "red"]
    blue = [p for p in t.players if p["team"] == "blue"]
    assert len(red) == 3 and len(blue) == 3
    assert sum(p["is_spymaster"] for p in red) == 1
    assert sum(p["is_spymaster"] for p in blue) == 1
    assert t.start_game()["ok"] is True


def test_auto_teams_needs_four():
    t = make_table()
    t.seat("a", "a", 1)
    t.seat("b", "b", 2)
    assert t.auto_teams()["ok"] is False


# ── key distribution ────────────────────────────────────────────────────────
def test_key_distribution_and_starting_team_has_nine():
    for seed in range(20):
        t = make_table(seed)
        seat_four(t)
        assert t.start_game()["ok"] is True
        assert len(t.board) == BOARD_SIZE
        colors = [c["color"] for c in t.board]
        assert colors.count(ASSASSIN) == 1
        assert colors.count(NEUTRAL) == NEUTRAL_COUNT
        start = t.starting_team
        other = "blue" if start == "red" else "red"
        assert colors.count(start) == STARTING_TEAM_CARDS
        assert colors.count(other) == SECOND_TEAM_CARDS
        # starting team is the turn team and has 9 remaining
        assert t.turn_team == start
        assert t._remaining(start) == 9
        assert t._remaining(other) == 8
        # board words are unique and drawn from WORDS
        words = [c["word"] for c in t.board]
        assert len(set(words)) == BOARD_SIZE
        assert all(w in WORDS for w in words)


# ── clue validation ─────────────────────────────────────────────────────────
def test_clue_validation():
    t = make_table()
    seat_four(t)
    t.start_game()
    sm = spymaster_of(t, t.turn_team)
    board_word = t.board[0]["word"]

    # only the active spymaster may clue
    assert t.give_clue(guesser_of(t, t.turn_team), "thing", 2)["ok"] is False
    other_sm = spymaster_of(t, "blue" if t.turn_team == "red" else "red")
    assert t.give_clue(other_sm, "thing", 2)["ok"] is False

    # board word rejected (case-insensitive)
    assert t.give_clue(sm, board_word.lower(), 1)["ok"] is False
    # multiword rejected
    assert t.give_clue(sm, "two words", 1)["ok"] is False
    # bad numbers rejected
    assert t.give_clue(sm, "valid", 10)["ok"] is False
    assert t.give_clue(sm, "valid", -1)["ok"] is False
    assert t.give_clue(sm, "valid", "x")["ok"] is False
    # empty rejected
    assert t.give_clue(sm, "  ", 1)["ok"] is False

    # valid clue accepted, moves to guessing with number+1 guesses
    assert t.give_clue(sm, "valid", 2)["ok"] is True
    assert t.phase == "guessing"
    assert t.clue["guesses_left"] == 3


def test_cannot_clue_in_guessing_phase():
    t = make_table()
    seat_four(t)
    t.start_game()
    sm = spymaster_of(t, t.turn_team)
    t.give_clue(sm, "valid", 1)
    assert t.give_clue(sm, "again", 1)["ok"] is False


# ── guess flow ──────────────────────────────────────────────────────────────
def test_own_word_continues_and_counts_down():
    t = make_table()
    seat_four(t)
    t.start_game()
    team = t.turn_team
    sm = spymaster_of(t, team)
    g = guesser_of(t, team)
    t.give_clue(sm, "clue", 2)  # 3 guesses
    own_idx = card_index(t, team)
    res = t.guess(g, own_idx)
    assert res["ok"] is True and res["result"] == "correct" and res["turn_ended"] is False
    assert t.clue["guesses_left"] == 2
    assert t.phase == "guessing"
    assert t.turn_team == team


def test_neutral_word_ends_turn():
    t = make_table()
    seat_four(t)
    t.start_game()
    team = t.turn_team
    other = "blue" if team == "red" else "red"
    sm = spymaster_of(t, team)
    g = guesser_of(t, team)
    t.give_clue(sm, "clue", 3)
    neutral_idx = card_index(t, NEUTRAL)
    res = t.guess(g, neutral_idx)
    assert res["result"] == "neutral" and res["turn_ended"] is True
    assert t.turn_team == other
    assert t.phase == "clue"


def test_enemy_word_ends_turn_and_decrements_their_remaining():
    t = make_table()
    seat_four(t)
    t.start_game()
    team = t.turn_team
    other = "blue" if team == "red" else "red"
    before = t._remaining(other)
    sm = spymaster_of(t, team)
    g = guesser_of(t, team)
    t.give_clue(sm, "clue", 3)
    enemy_idx = card_index(t, other)
    res = t.guess(g, enemy_idx)
    assert res["result"] == "enemy" and res["turn_ended"] is True
    assert t._remaining(other) == before - 1
    assert t.turn_team == other


def test_assassin_instant_loss():
    t = make_table()
    seat_four(t)
    t.start_game()
    team = t.turn_team
    other = "blue" if team == "red" else "red"
    sm = spymaster_of(t, team)
    g = guesser_of(t, team)
    t.give_clue(sm, "clue", 3)
    assassin_idx = card_index(t, ASSASSIN)
    res = t.guess(g, assassin_idx)
    assert res["result"] == "assassin"
    assert t.phase == "gameover"
    assert t.winner == other
    assert t.assassin_hit is True
    r = t.result()
    assert r["winner_team"] == other
    assert r["assassin_hit"] is True


def test_guesses_capped_at_number_plus_one():
    t = make_table()
    seat_four(t)
    t.start_game()
    team = t.turn_team
    other = "blue" if team == "red" else "red"
    sm = spymaster_of(t, team)
    g = guesser_of(t, team)
    t.give_clue(sm, "clue", 1)  # 2 guesses
    # two own words, but only if at least 2 own remain (always 9)
    own1 = card_index(t, team)
    r1 = t.guess(g, own1)
    assert r1["turn_ended"] is False
    own2 = card_index(t, team)
    r2 = t.guess(g, own2)
    # second guess exhausts number+1 -> turn ends even though correct
    assert r2["result"] == "correct" and r2["turn_ended"] is True
    assert t.turn_team == other


def test_pass_turn():
    t = make_table()
    seat_four(t)
    t.start_game()
    team = t.turn_team
    other = "blue" if team == "red" else "red"
    sm = spymaster_of(t, team)
    g = guesser_of(t, team)
    t.give_clue(sm, "clue", 2)
    assert t.pass_turn(g)["ok"] is True
    assert t.turn_team == other
    assert t.phase == "clue"
    # spymaster can't pass
    sm2 = spymaster_of(t, other)
    assert t.pass_turn(sm2)["ok"] is False  # not guessing phase anyway


def test_wrong_team_cannot_guess():
    t = make_table()
    seat_four(t)
    t.start_game()
    team = t.turn_team
    other = "blue" if team == "red" else "red"
    sm = spymaster_of(t, team)
    t.give_clue(sm, "clue", 2)
    enemy_g = guesser_of(t, other)
    assert t.guess(enemy_g, card_index(t, team))["ok"] is False
    # spymaster of own team can't guess either
    assert t.guess(sm, card_index(t, team))["ok"] is False


def test_cannot_reveal_revealed_card():
    t = make_table()
    seat_four(t)
    t.start_game()
    team = t.turn_team
    sm = spymaster_of(t, team)
    g = guesser_of(t, team)
    t.give_clue(sm, "clue", 5)
    idx = card_index(t, team)
    t.guess(g, idx)
    assert t.guess(g, idx)["ok"] is False


# ── win conditions ──────────────────────────────────────────────────────────
def test_win_by_revealing_all_own_words():
    t = make_table()
    seat_four(t)
    t.start_game()
    team = t.turn_team
    sm = spymaster_of(t, team)
    g = guesser_of(t, team)
    # Reveal all own cards. Give a high number so guesses never cap out.
    own_indices = [i for i, c in enumerate(t.board) if c["color"] == team]
    t.give_clue(sm, "clue", 9)
    for idx in own_indices:
        if t.phase != "guessing":
            t.give_clue(spymaster_of(t, t.turn_team), "clue", 9)
        t.guess(g, idx)
    assert t.phase == "gameover"
    assert t.winner == team
    assert t.assassin_hit is False
    r = t.result()
    assert r["winner_team"] == team
    assert set(r["winner_uids"]) == {1, 2} if team == "red" else {3, 4}


def test_win_via_enemy_mistake_revealing_last_of_our_words():
    """Enemy reveals our final word for us -> we win."""
    t = make_table()
    seat_four(t)
    t.start_game()
    start = t.turn_team
    other = "blue" if start == "red" else "red"
    sm_start = spymaster_of(t, start)
    g_start = guesser_of(t, start)
    g_other = guesser_of(t, other)

    other_indices = [i for i, c in enumerate(t.board) if c["color"] == other]
    # Reveal all but one of `other`'s words via deliberate mis-reveals by start team,
    # but mis-revealing enemy word ends start's turn each time. Instead drive turns.
    # Strategy: leave exactly one `other` word; then on other's own turn... but the
    # cleanest deterministic check: have the start team mis-reveal other's words.
    # Each mis-reveal ends start's turn, so we need other to pass back.
    last = other_indices[-1]
    to_reveal = other_indices[:-1]

    # Manually reveal all but one of other's words to set up; then start team reveals
    # the last one as a mistake, which should win the game for `other`.
    for idx in to_reveal:
        t.board[idx]["revealed"] = True
    assert t._remaining(other) == 1

    # start team's turn: give clue, mis-reveal other's last word
    if t.phase != "guessing":
        t.give_clue(sm_start, "clue", 1)
    res = t.guess(g_start, last)
    assert res["result"] == "gameover"
    assert t.phase == "gameover"
    assert t.winner == other


# ── key visibility ──────────────────────────────────────────────────────────
def test_spymaster_only_key_visibility():
    t = make_table()
    seat_four(t)
    t.start_game()
    sm = spymaster_of(t, "red")
    g = guesser_of(t, "red")
    sm_state = t.state_for(sm)
    g_state = t.state_for(g)
    assert "key" in sm_state
    assert len(sm_state["key"]) == BOARD_SIZE
    assert "key" not in g_state
    # guesser only sees colors of revealed cards (none yet)
    assert all("color" not in cell for cell in g_state["board"])


def test_gameover_reveals_full_key_to_everyone():
    t = make_table()
    seat_four(t)
    t.start_game()
    team = t.turn_team
    other = "blue" if team == "red" else "red"
    sm = spymaster_of(t, team)
    g = guesser_of(t, team)
    t.give_clue(sm, "clue", 1)
    t.guess(g, card_index(t, ASSASSIN))
    g_state = t.state_for(g)
    assert "key" in g_state
    assert "full_key" in g_state
    assert all("color" in cell for cell in g_state["board"])


# ── leaving ──────────────────────────────────────────────────────────────────
def test_remove_in_setup_unseats():
    t = make_table()
    seat_four(t)
    assert t.remove("r2")["ok"] is True
    assert t.get("r2") is None
    assert t.phase == "setup"


def test_spymaster_leave_mid_game_aborts():
    t = make_table()
    seat_four(t)
    t.start_game()
    res = t.remove(spymaster_of(t, "red"))
    assert res.get("aborted") is True
    assert t.phase == "gameover"
    assert t.winner is None
    assert t.result() is None


def test_guesser_leave_keeps_playing_if_one_remains():
    t = make_table()
    # 6 players: red has 2 guessers
    t.seat("r1", "rsm", 1)
    t.seat("r2", "rg1", 2)
    t.seat("r3", "rg2", 3)
    t.seat("b1", "bsm", 4)
    t.seat("b2", "bg1", 5)
    t.seat("b3", "bg2", 6)
    for p in ("r1", "r2", "r3"):
        t.set_team(p, "red")
    for p in ("b1", "b2", "b3"):
        t.set_team(p, "blue")
    t.set_spymaster("r1")
    t.set_spymaster("b1")
    t.start_game()
    res = t.remove("r2")
    assert res.get("aborted") is None
    assert t.phase in ("clue", "guessing")


def test_last_guesser_leave_aborts():
    t = make_table()
    seat_four(t)
    t.start_game()
    res = t.remove(guesser_of(t, "red"))
    assert res.get("aborted") is True
    assert t.phase == "gameover"
    assert t.result() is None


# ── full seeded random game terminates ──────────────────────────────────────
def test_full_random_game_terminates():
    for seed in range(40):
        rng = random.Random(seed)
        t = CodenamesTable(rng=rng)
        for i in range(4):
            t.seat(f"p{i}", str(i), i)
        assert t.auto_teams()["ok"] is True
        assert t.start_game()["ok"] is True

        steps = 0
        while t.phase != "gameover" and steps < 500:
            steps += 1
            if t.phase == "clue":
                sm = spymaster_of(t, t.turn_team)
                # pick a clue word not on the board
                clue_word = next(w for w in ("ZEBRA", "QUARK", "NEXUS", "VORTEX")
                                 if all(c["word"] != w for c in t.board))
                num = rng.randint(0, 3)
                assert t.give_clue(sm, clue_word, num)["ok"] is True
            elif t.phase == "guessing":
                g = guesser_of(t, t.turn_team)
                unrevealed = [i for i, c in enumerate(t.board) if not c["revealed"]]
                # occasionally pass to vary play
                if rng.random() < 0.15:
                    t.pass_turn(g)
                else:
                    t.guess(g, rng.choice(unrevealed))
        assert t.phase == "gameover", f"seed {seed} did not terminate"
        # a finished (non-aborted) game yields a consistent result
        r = t.result()
        assert r is not None
        assert r["winner_team"] in ("red", "blue")
        if r["assassin_hit"]:
            assert r is not None  # assassin always produces a winner


# ── spymaster clue timer (transport drives this via skip_clue) ───────────────
def test_skip_clue_hands_turn_to_other_team():
    t = make_table()
    seat_four(t)
    t.start_game()
    first = t.turn_team
    assert t.phase == "clue"
    started = t.turns_started
    assert t.skip_clue() is True
    # turn flips, still waiting on a clue, and the turn counter advances so a
    # stale timer keyed on the old turn is ignored.
    assert t.turn_team != first
    assert t.phase == "clue"
    assert t.clue is None
    assert t.turns_started == started + 1
    assert any("ran out of time" in line for line in t.log)


def test_skip_clue_noop_outside_clue_phase():
    t = make_table()
    seat_four(t)
    # before start
    assert t.skip_clue() is False
    t.start_game()
    sm = spymaster_of(t, t.turn_team)
    t.give_clue(sm, "ZEBRA", 1)
    assert t.phase == "guessing"
    # not waiting on a clue → no-op
    assert t.skip_clue() is False
