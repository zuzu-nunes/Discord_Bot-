"""Tests for Game Show Gauntlet (utils/gauntlet_game.py)."""

import random

import pytest

from utils.gauntlet_game import (
    GauntletTable, _build_round_plan, _score_closest,
    ROUND_TYPES, TRIVIA_POINTS, CLOSEST_POINTS, SECOND_POINTS,
    NUMBER_MIN, NUMBER_MAX, REACTION_FALSE_START_MS,
)


def make_table(n=3, seed=1, rounds=5):
    t = GauntletTable(random.Random(seed), rounds=rounds)
    for i in range(n):
        t.seat(f"p{i}", f"Player{i}", 100 + i)
    return t


def force_round_type(t, rtype):
    """Advance the table until the next round it enters is ``rtype`` by patching
    the plan slot. Assumes game already started and we're in intermission."""
    t.plan[t.round_no] = rtype
    return t.start_round()


def _bot_value(rng, t):
    """A valid bot answer for whatever round type is currently live."""
    rtype = t.round_type
    if rtype in ("trivia", "oddone"):
        return rng.randint(0, 3)
    if rtype == "precision":
        return rng.randint(0, 100)
    if rtype == "count":
        return rng.randint(5, 60)
    if rtype == "number":
        return rng.randint(NUMBER_MIN, t._num_max)
    if rtype == "math":
        return rng.randint(0, 5000)
    if rtype == "sequence":
        return rng.randint(0, 10_000)
    if rtype == "tap":
        return rng.randint(0, 150)
    if rtype == "scramble":
        return rng.choice(("apple", "wrong", "guess", t._scramble["answer"]))
    return rng.randint(100, 600)  # reaction


# ── round plan ────────────────────────────────────────────────────────────
def test_round_plan_length_and_no_immediate_repeats():
    for seed in range(20):
        for rounds in (1, 3, 4, 5, 8, 13):
            plan = _build_round_plan(random.Random(seed), rounds)
            assert len(plan) == rounds
            assert all(x in ROUND_TYPES for x in plan)
            for a, b in zip(plan, plan[1:]):
                assert a != b, f"immediate repeat in {plan}"


def test_round_plan_uses_all_types_over_full_cycle():
    plan = _build_round_plan(random.Random(0), len(ROUND_TYPES))
    assert set(plan) == set(ROUND_TYPES)


# ── seating / start ─────────────────────────────────────────────────────────
def test_seat_limits_and_start_gate():
    t = make_table(1)
    assert not t.can_start()
    t.seat("p1", "P1", 1)
    assert t.can_start()
    # 8 max
    big = GauntletTable(random.Random(1))
    for i in range(8):
        assert big.seat(f"q{i}", f"Q{i}", i)["ok"]
    assert big.seat("q8", "Q8", 8)["ok"] is False


def test_cannot_seat_after_start():
    t = make_table(2)
    t.start_game()
    assert t.seat("late", "Late", 9)["ok"] is False


# ── trivia ──────────────────────────────────────────────────────────────────
def test_trivia_injection_and_scoring():
    t = make_table(3)
    t.start_game()
    force_round_type(t, "trivia")
    # No question yet -> answers rejected, state hides nothing secret.
    assert t.answer("p0", 0)["ok"] is False
    assert t.state_for("p0")["trivia"] is None
    assert t.set_trivia("Q?", ["a", "b", "c", "d"], 2)["ok"]
    # state shows options but NOT the correct index.
    s = t.state_for("p0")
    assert s["trivia"]["options"] == ["a", "b", "c", "d"]
    assert "correct" not in s["trivia"]

    assert t.answer("p0", 2)["ok"]   # correct
    assert t.answer("p1", 2)["ok"]   # correct
    assert t.answer("p2", 0)["ok"]   # wrong -> triggers all-answered resolve
    assert t.phase == "intermission"
    assert t.get("p0")["points"] == TRIVIA_POINTS
    assert t.get("p1")["points"] == TRIVIA_POINTS
    assert t.get("p2")["points"] == 0
    assert t.last_results["reveal"]["correct"] == 2


def test_set_trivia_validates():
    t = make_table(2)
    t.start_game()
    force_round_type(t, "trivia")
    assert t.set_trivia("Q", ["a", "b", "c"], 0)["ok"] is False        # 3 opts
    assert t.set_trivia("Q", ["a", "b", "c", "d"], 4)["ok"] is False   # bad idx
    assert t.set_trivia("Q", ["a", "b", "c", "d"], 1)["ok"]
    assert t.set_trivia("Q", ["a", "b", "c", "d"], 1)["ok"] is False   # twice


# ── dial ────────────────────────────────────────────────────────────────────
def test_precision_closest_and_second_scoring():
    t = make_table(3)
    t.start_game()
    force_round_type(t, "precision")
    t._target = 50
    assert t.answer("p0", 50)["ok"]   # dist 0 -> closest
    assert t.answer("p1", 45)["ok"]   # dist 5 -> second
    assert t.answer("p2", 90)["ok"]   # dist 40 -> nothing
    assert t.get("p0")["points"] == CLOSEST_POINTS
    assert t.get("p1")["points"] == SECOND_POINTS
    assert t.get("p2")["points"] == 0
    assert t.last_results["reveal"]["target"] == 50


def test_precision_target_is_visible_and_has_sweep():
    t = make_table(2)
    t.start_game()
    force_round_type(t, "precision")
    s = t.state_for("p0")
    # The target is shown (you aim at it) and a sweep speed is provided.
    assert s["precision"]["target"] == t._target
    assert s["precision"]["sweep_ms"] > 0


def test_precision_tie_shares_closest():
    t = make_table(3)
    t.start_game()
    force_round_type(t, "precision")
    t._target = 50
    t.answer("p0", 48)   # dist 2
    t.answer("p1", 52)   # dist 2 (tie for closest)
    t.answer("p2", 60)   # dist 10 -> second
    assert t.get("p0")["points"] == CLOSEST_POINTS
    assert t.get("p1")["points"] == CLOSEST_POINTS
    assert t.get("p2")["points"] == SECOND_POINTS


def test_precision_clamps_value():
    t = make_table(2)
    t.start_game()
    force_round_type(t, "precision")
    t.answer("p0", 999)
    assert t.state_for("p0")["your_answer"] == 100


# ── count ─────────────────────────────────────────────────────────────────────
def test_count_round_flash_and_closest_scoring():
    t = make_table(3)
    t.start_game()
    force_round_type(t, "count")
    s = t.state_for("p0")
    # The emoji pile is sent to flash; the count itself is not in the payload.
    items = s["count"]["items"]
    assert isinstance(items, list) and s["count"]["flash_ms"] > 0
    assert "count" not in s["count"]
    n = len(items)
    t.answer("p0", n)        # exact -> closest
    t.answer("p1", n + 3)    # near -> second
    t.answer("p2", n + 30)   # far
    assert t.get("p0")["points"] == CLOSEST_POINTS
    assert t.get("p1")["points"] == SECOND_POINTS
    assert t.get("p2")["points"] == 0
    assert t.last_results["reveal"]["count"] == n


# ── number ──────────────────────────────────────────────────────────────────
def test_number_closest_without_going_over():
    t = make_table(3)
    t.start_game()
    force_round_type(t, "number")
    t._number = 500
    s = t.state_for("p0")
    assert s["number"] == {"range": [NUMBER_MIN, NUMBER_MAX]}
    assert "number_value" not in s
    t.answer("p0", 510)   # OVER -> 0 (Price-Is-Right rule)
    t.answer("p1", 480)   # under by 20 -> closest
    t.answer("p2", 300)   # under by 200 -> second
    assert t.get("p0")["points"] == 0
    assert t.get("p1")["points"] == CLOSEST_POINTS
    assert t.get("p2")["points"] == SECOND_POINTS
    assert t.last_results["reveal"]["number"] == 500


def test_number_everyone_over_falls_back_to_closest():
    t = make_table(2)
    t.start_game()
    force_round_type(t, "number")
    t._number = 100
    t.answer("p0", 150)   # over by 50 -> closest overall
    t.answer("p1", 300)   # over by 200 -> second closest
    assert t.get("p0")["points"] == CLOSEST_POINTS
    assert t.get("p1")["points"] == SECOND_POINTS


# ── reaction ────────────────────────────────────────────────────────────────
def test_reaction_false_start_disqualified_and_fastest_wins():
    t = make_table(3)
    t.start_game()
    force_round_type(t, "reaction")
    assert t.answer("p0", REACTION_FALSE_START_MS - 1)["ok"]  # false start
    assert t.answer("p1", 200)["ok"]   # fastest valid
    assert t.answer("p2", 300)["ok"]   # second valid
    assert t.phase == "intermission"
    assert t.get("p0")["points"] == 0          # disqualified
    assert t.get("p1")["points"] == CLOSEST_POINTS
    assert t.get("p2")["points"] == SECOND_POINTS
    assert "p0" in t.last_results["reveal"]["false_starts"]


def test_reaction_go_delay_in_range_and_exposed():
    t = make_table(2)
    t.start_game()
    force_round_type(t, "reaction")
    delay = t.state_for("p0")["reaction"]["go_delay"]
    assert 1500 <= delay <= 5000


# ── sequence / oddone / tap / scramble (new rounds) ──────────────────────────
def test_sequence_round_closest_and_hides_answer():
    t = make_table(3)
    t.start_game()
    force_round_type(t, "sequence")
    s = t.state_for("p0")
    assert isinstance(s["sequence"]["shown"], list) and len(s["sequence"]["shown"]) == 4
    assert "answer" not in s["sequence"]       # next term hidden mid-round
    ans = t._sequence["answer"]
    t.answer("p0", ans)         # exact -> closest
    t.answer("p1", ans + 2)     # near -> second
    t.answer("p2", ans + 1000)  # far
    assert t.get("p0")["points"] == CLOSEST_POINTS
    assert t.get("p1")["points"] == SECOND_POINTS
    assert t.get("p2")["points"] == 0
    assert t.last_results["reveal"]["answer"] == ans


def test_oddone_all_correct_score_and_hides_secret():
    t = make_table(3)
    t.start_game()
    force_round_type(t, "oddone")
    s = t.state_for("p0")
    assert len(s["oddone"]["options"]) == 4
    assert "correct" not in s["oddone"] and "rule" not in s["oddone"]
    correct = t._oddone["correct"]
    t.answer("p0", correct)
    t.answer("p1", correct)
    t.answer("p2", (correct + 1) % 4)   # wrong
    assert t.get("p0")["points"] == TRIVIA_POINTS
    assert t.get("p1")["points"] == TRIVIA_POINTS
    assert t.get("p2")["points"] == 0
    assert t.last_results["reveal"]["correct"] == correct
    assert "rule" in t.last_results["reveal"]


def test_oddone_rejects_out_of_range():
    t = make_table(2)
    t.start_game()
    force_round_type(t, "oddone")
    assert t.answer("p0", 9)["ok"] is False


def test_tap_most_taps_wins_and_clamps():
    from utils.gauntlet_game import TAP_CAP
    t = make_table(3)
    t.start_game()
    force_round_type(t, "tap")
    assert t.state_for("p0")["tap"]["window_ms"] > 0
    t.answer("p0", 999)   # clamps to TAP_CAP, the most -> closest
    t.answer("p1", 40)    # second
    t.answer("p2", 10)    # third -> nothing
    assert t._answers["p0"] == TAP_CAP
    assert t.get("p0")["points"] == CLOSEST_POINTS
    assert t.get("p1")["points"] == SECOND_POINTS
    assert t.get("p2")["points"] == 0


def test_scramble_text_answer_exact_match_scores():
    from utils.gauntlet_game import SCRAMBLE_POINTS
    t = make_table(3)
    t.start_game()
    force_round_type(t, "scramble")
    s = t.state_for("p0")
    assert s["scramble"]["scramble"].isalpha() and "answer" not in s["scramble"]
    word = t._scramble["answer"]
    assert t.answer("p0", word.upper())["ok"]          # case-insensitive
    assert t.answer("p1", "  " + word + "  ")["ok"]    # trimmed
    assert t.answer("p2", "zzzzzz")["ok"]              # valid but wrong
    assert t.get("p0")["points"] == SCRAMBLE_POINTS
    assert t.get("p1")["points"] == SCRAMBLE_POINTS
    assert t.get("p2")["points"] == 0
    assert t.last_results["reveal"]["answer"] == word


def test_scramble_rejects_non_letters():
    t = make_table(2)
    t.start_game()
    force_round_type(t, "scramble")
    assert t.answer("p0", "12")["ok"] is False
    assert t.answer("p0", "")["ok"] is False


# ── resolution control ──────────────────────────────────────────────────────
def test_force_resolve_with_partial_answers():
    t = make_table(3)
    t.start_game()
    force_round_type(t, "number")
    t._number = 100
    t.answer("p0", 105)
    # p1, p2 haven't answered; cog forces it.
    assert t.phase == "round"
    assert t.force_resolve()["ok"]
    assert t.phase == "intermission"
    assert t.get("p0")["points"] == CLOSEST_POINTS  # only answerer


def test_all_answered_auto_resolves():
    t = make_table(2)
    t.start_game()
    force_round_type(t, "number")
    t._number = 50
    t.answer("p0", 50)
    assert t.phase == "round"
    t.answer("p1", 60)
    assert t.phase == "intermission"


def test_cannot_answer_twice():
    t = make_table(3)
    t.start_game()
    force_round_type(t, "number")
    t.answer("p0", 10)
    assert t.answer("p0", 20)["ok"] is False


# ── standings / ranks ───────────────────────────────────────────────────────
def test_standings_ties_share_rank():
    t = make_table(4)
    t.seats[0]["points"] = 6
    t.seats[1]["points"] = 6
    t.seats[2]["points"] = 3
    t.seats[3]["points"] = 0
    standings = t._standings()
    ranks = {s["pid"]: s["rank"] for s in standings}
    assert ranks["p0"] == 1 and ranks["p1"] == 1
    assert ranks["p2"] == 3   # tie skips rank 2
    assert ranks["p3"] == 4
    tied = {s["pid"]: s["tied"] for s in standings}
    assert tied["p0"] and tied["p1"]
    assert not tied["p2"] and not tied["p3"]
    res = t.result()
    assert res["podium"] == [s["uid"] for s in standings[:3]]


# ── early gameover ──────────────────────────────────────────────────────────
def test_early_gameover_on_removal_mid_round():
    t = make_table(3)
    t.start_game()
    force_round_type(t, "number")
    t.remove("p1")
    assert t.phase == "round"   # still 2 players
    t.remove("p2")              # drops to 1
    assert t.phase == "gameover"
    assert t.winner is not None


def test_removal_mid_round_drops_answer_and_resolves():
    t = make_table(3)
    t.start_game()
    force_round_type(t, "number")
    t._number = 50
    t.answer("p0", 50)
    t.answer("p1", 60)
    # p2 hasn't answered; removing them makes all remaining answered -> resolve
    t.remove("p2")
    assert t.phase == "intermission"
    pids = {a["pid"] for a in t.last_results["answers"]}
    assert pids == {"p0", "p1"}


# ── state hides secrets ─────────────────────────────────────────────────────
def test_state_hides_secrets_until_intermission():
    # The count round's answer (the pile size) must not leak mid-round.
    t = make_table(2)
    t.start_game()
    force_round_type(t, "count")
    s = t.state_for("p0")
    assert "count" not in s["count"]           # only the items, not the total
    assert s.get("your_answer") is None
    t.answer("p0", 12)
    s = t.state_for("p0")
    assert s["your_answer"] == 12
    assert "count" not in s["count"]
    n = len(t._count_items)
    t.answer("p1", 9)  # resolves
    s = t.state_for("p0")
    assert s["last_results"]["reveal"]["count"] == n


def test_other_players_answers_hidden_mid_round():
    t = make_table(3)
    t.start_game()
    force_round_type(t, "number")
    t._number = 500
    t.answer("p0", 500)
    s = t.state_for("p1")
    assert "p0" in s["answered"]      # we know WHO answered
    assert s["your_answer"] is None   # but not p1's own (none yet)
    # The raw answers of others are never in the mid-round state.
    assert "answers" not in s


# ── full seeded games ───────────────────────────────────────────────────────
@pytest.mark.parametrize("seed", [1, 7, 42])
def test_full_seeded_game_with_bots(seed):
    rng = random.Random(seed)
    t = GauntletTable(random.Random(seed), rounds=6)
    for i in range(4):
        t.seat(f"p{i}", f"Bot{i}", 1000 + i)
    assert t.start_game()["ok"]

    seen_types = []
    while t.phase != "gameover":
        r = t.start_round()
        if not r["ok"]:
            break
        seen_types.append(t.round_type)
        if t.round_type == "trivia":
            t.set_trivia("2+2?", ["3", "4", "5", "6"], 1)
        for s in list(t.seats):
            t.answer(s["pid"], _bot_value(rng, t))
        assert t.phase in ("intermission", "gameover")

    assert t.phase == "gameover"
    assert len(seen_types) == 6
    # no immediate repeats in the realized plan
    for a, b in zip(seen_types, seen_types[1:]):
        assert a != b
    res = t.result()
    assert len(res["standings"]) == 4
    assert res["standings"][0]["rank"] == 1
    assert len(res["podium"]) == 3
    assert t.winner == res["standings"][0]


def test_score_closest_helper():
    assert _score_closest([]) == {}
    assert _score_closest([("a", 5)]) == {"a": CLOSEST_POINTS}
    out = _score_closest([("a", 5), ("b", 5), ("c", 9)])
    assert out["a"] == CLOSEST_POINTS and out["b"] == CLOSEST_POINTS
    assert out["c"] == SECOND_POINTS


# ── hard mode ───────────────────────────────────────────────────────────────
def make_hard_table(n=3, seed=1, rounds=8):
    t = GauntletTable(random.Random(seed), rounds=rounds, difficulty="hard")
    for i in range(n):
        t.seat(f"p{i}", f"Player{i}", 100 + i)
    return t


def test_hard_mode_knobs_and_state_flag():
    from utils.gauntlet_game import (
        ROUND_TYPES_HARD, NUMBER_MAX_HARD, REACTION_DELAY_MAX_HARD, HARD_ROUNDS,
    )
    t = make_hard_table(rounds=HARD_ROUNDS)
    assert t.difficulty == "hard"
    assert t.round_types == ROUND_TYPES_HARD
    assert "math" in ROUND_TYPES_HARD
    assert t._num_max == NUMBER_MAX_HARD
    assert t._react_delay_max == REACTION_DELAY_MAX_HARD
    assert t.state_for("p0")["difficulty"] == "hard"
    # Easy table is untouched by the new knobs.
    e = make_table()
    assert e.difficulty == "easy"
    assert e._num_max == NUMBER_MAX
    assert e.state_for("p0")["difficulty"] == "easy"


def test_hard_plan_uses_hard_types_easy_never_math():
    from utils.gauntlet_game import ROUND_TYPES_HARD
    for seed in range(10):
        hard_plan = _build_round_plan(random.Random(seed), 20, ROUND_TYPES_HARD)
        assert "math" in hard_plan
        easy_plan = _build_round_plan(random.Random(seed), 20)
        assert "math" not in easy_plan


def test_math_round_flow_and_scoring():
    t = make_hard_table(3)
    t.start_game()
    force_round_type(t, "math")
    assert t._math is not None
    s = t.state_for("p0")
    assert s["round_type"] == "math"
    assert s["math"]["expr"] == t._math["expr"]
    assert "answer" not in s["math"]          # answer hidden mid-round

    ans = t._math["answer"]
    t.answer("p0", ans)        # exact
    t.answer("p1", ans + 3)    # near miss
    t.answer("p2", ans + 50)   # far
    assert t.phase == "intermission"
    lr = t.last_results
    assert lr["type"] == "math"
    assert lr["reveal"]["answer"] == ans
    assert lr["awarded"]["p0"] == CLOSEST_POINTS
    assert lr["awarded"]["p1"] == SECOND_POINTS
    assert "p2" not in lr["awarded"]


def test_math_answer_clamped():
    from utils.gauntlet_game import MATH_ANSWER_CAP
    t = make_hard_table(2)
    t.start_game()
    force_round_type(t, "math")
    assert t.answer("p0", 10**12)["ok"]
    assert t._answers["p0"] == MATH_ANSWER_CAP


def test_hard_number_round_uses_wide_range():
    from utils.gauntlet_game import NUMBER_MAX_HARD
    t = make_hard_table(2, seed=3)
    t.start_game()
    force_round_type(t, "number")
    assert t.state_for("p0")["number"]["range"] == [NUMBER_MIN, NUMBER_MAX_HARD]
    # Guesses clamp to the hard bound, not the easy one.
    assert t.answer("p0", 999_999)["ok"]
    assert t._answers["p0"] == NUMBER_MAX_HARD


@pytest.mark.parametrize("seed", [2, 9, 33])
def test_full_seeded_hard_game(seed):
    rng = random.Random(seed)
    t = GauntletTable(random.Random(seed), rounds=8, difficulty="hard")
    for i in range(3):
        t.seat(f"p{i}", f"Bot{i}", 1000 + i)
    assert t.start_game()["ok"]
    seen_types = []
    while t.phase != "gameover":
        r = t.start_round()
        if not r["ok"]:
            break
        seen_types.append(t.round_type)
        if t.round_type == "trivia":
            t.set_trivia("2+2?", ["3", "4", "5", "6"], 1)
        for s in list(t.seats):
            t.answer(s["pid"], _bot_value(rng, t))
    assert t.phase == "gameover"
    assert len(seen_types) == 8
    for a, b in zip(seen_types, seen_types[1:]):
        assert a != b
