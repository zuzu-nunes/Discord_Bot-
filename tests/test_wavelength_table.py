"""Tests for the multiplayer Wavelength table (utils/wavelength_table.py)."""

import random

from utils.wavelength_table import (
    WavelengthTable, score_guess, score_zone, counter_correct,
    GUESS_BANDS, PSYCHIC_PER_SCORER, ZONE_BUCKS, COUNTER_BUCKS,
    MATCH_TARGET, WIN_BONUS, TEAM_ZONE_BUCKS, TEAM_WIN_BONUS,
)


def make_table(n=3, seed=1, mode="ffa"):
    t = WavelengthTable(random.Random(seed))
    for i in range(n):
        t.seat(f"p{i}", f"Player{i}", 100 + i)
    if mode != "ffa":
        t.set_mode(mode)
    return t


def all_counter(t, side="left"):
    """Submit a counter call for every open voter (helper)."""
    for p in list(t._counter_voters()):
        t.submit_counter(p["pid"], side)


def test_needs_two_players_to_start():
    t = make_table(1)
    assert not t.can_start()
    t.seat("p1", "Player1", 101)
    assert t.can_start()


def test_round_flow_psychic_rotation_and_counter_phase():
    t = make_table(3)
    assert t.start_round()
    assert t.state == "clue"
    assert t.psychic()["pid"] == "p0"

    # Only the psychic can clue; guessers can't yet.
    assert t.submit_clue("p1", "nope")["ok"] is False
    assert t.submit_guess("p1", 50)["ok"] is False
    assert t.submit_clue("p0", "lukewarm bath water")["ok"] is True
    assert t.state == "guessing"

    # Psychic can't guess; all guessers in -> COUNTER phase (not reveal yet).
    assert t.submit_guess("p0", 50)["ok"] is False
    assert t.submit_guess("p1", 10)["ok"] is True
    assert t.state == "guessing"
    assert t.submit_guess("p2", 90)["ok"] is True
    assert t.state == "counter"
    assert t.last is None

    # Both guessers call a side -> reveal.
    assert t.submit_counter("p0", "left")["ok"] is False  # psychic doesn't vote
    assert t.submit_counter("p1", "left")["ok"] is True
    assert t.submit_counter("p2", "right")["ok"] is True
    assert t.state == "reveal"
    assert {r["pid"] for r in t.last["results"]} == {"p1", "p2"}

    # Next round rotates the psychic.
    assert t.start_round()
    assert t.psychic()["pid"] == "p1"


def test_reroll_card_psychic_only_and_capped():
    from utils.wavelength_table import MAX_CARD_REROLLS
    t = make_table(3)
    t.start_round()
    assert t.state == "clue"
    assert t.psychic()["pid"] == "p0"
    first_card = t.card
    target = t.target

    # Only the psychic may reroll; a guesser can't.
    assert t.reroll_card("p1")["ok"] is False
    # Psychic reroll swaps the card but keeps the hidden target.
    assert t.reroll_card("p0")["ok"] is True
    assert t.card != first_card
    assert t.target == target
    assert t.rerolls_left == MAX_CARD_REROLLS - 1

    # Capped: exhaust the rest, then refuse.
    for _ in range(MAX_CARD_REROLLS - 1):
        assert t.reroll_card("p0")["ok"] is True
    assert t.rerolls_left == 0
    assert t.reroll_card("p0")["ok"] is False

    # The psychic-only state view exposes the remaining count during the clue.
    assert t.state_for("p0").get("rerolls_left") == 0
    assert "rerolls_left" not in t.state_for("p1")  # guessers don't see it


def test_reroll_card_only_during_clue_phase():
    t = make_table(3)
    t.start_round()
    t.submit_clue("p0", "tepid")
    assert t.state == "guessing"
    # Past the clue phase, rerolling is rejected.
    assert t.reroll_card("p0")["ok"] is False


def test_reroll_count_resets_each_round():
    from utils.wavelength_table import MAX_CARD_REROLLS
    t = make_table(3)
    t.start_round()
    t.reroll_card("p0")
    assert t.rerolls_left == MAX_CARD_REROLLS - 1
    # Finish the round and start a new one — the allowance refills.
    t.submit_clue("p0", "tepid")
    t.submit_guess("p1", 50)
    t.submit_guess("p2", 50)
    for p in list(t._counter_voters()):
        t.submit_counter(p["pid"], "left")
    assert t.state in ("reveal", "gameover")
    if t.state == "reveal":
        assert t.start_round()
        assert t.rerolls_left == MAX_CARD_REROLLS


def test_guesses_editable_until_all_locked():
    t = make_table(3)
    t.start_round()
    t.submit_clue("p0", "tepid")
    assert t.submit_guess("p1", 10)["ok"] is True
    # p1 can edit while p2 hasn't locked.
    assert t.submit_guess("p1", 30)["ok"] is True
    assert t.guesses["p1"] == 30
    assert t.state == "guessing"
    t.submit_guess("p2", 60)
    # Everyone locked -> counter opens, no more guess edits.
    assert t.state == "counter"
    assert t.submit_guess("p1", 99)["ok"] is False
    # Counter calls are editable until all are in.
    assert t.submit_counter("p1", "left")["ok"] is True
    assert t.submit_counter("p1", "right")["ok"] is True
    assert t.counters["p1"] == "right"
    t.submit_counter("p2", "left")
    assert t.state == "reveal"


def test_clue_rejects_numbers_and_positions():
    t = make_table(2)
    t.start_round()
    assert t.submit_clue("p0", "about 75")["ok"] is False
    assert t.submit_clue("p0", "Seventy something")["ok"] is False
    assert t.submit_clue("p0", "far LEFT side")["ok"] is False
    assert t.submit_clue("p0", "")["ok"] is False
    assert t.submit_clue("p0", "a lukewarm coffee")["ok"] is True


def test_scoring_bands_and_zones():
    assert score_guess(50, 50) == ("bullseye", GUESS_BANDS[0][2])
    assert score_guess(50, 54) == ("bullseye", GUESS_BANDS[0][2])
    assert score_guess(50, 60) == ("hot", GUESS_BANDS[1][2])
    assert score_guess(50, 68) == ("warm", GUESS_BANDS[2][2])
    assert score_guess(0, 100) == ("cold", 0)
    # The authentic 2|3|4|3|2 wedge points.
    assert score_zone(0) == 4 and score_zone(4) == 4
    assert score_zone(5) == 3 and score_zone(12) == 3
    assert score_zone(13) == 2 and score_zone(20) == 2
    assert score_zone(21) == 0


def test_counter_correct_helper():
    assert counter_correct("left", 60, 40) is True    # target left of guess
    assert counter_correct("right", 60, 40) is False
    assert counter_correct("right", 40, 60) is True
    assert counter_correct("left", 50, 50) is True    # dead-on: either way
    assert counter_correct("right", 50, 50) is True


def test_rewards_points_and_psychic_bonus():
    t = make_table(3)
    t.start_round()
    t.target = 50  # deterministic
    t.submit_clue("p0", "room temperature take")
    t.submit_guess("p1", 52)   # bullseye (zone 4)
    t.submit_guess("p2", 95)   # cold
    t.submit_counter("p1", "left")    # target 50 < 52 -> correct
    t.submit_counter("p2", "right")   # target 50 < 95 -> wrong
    res = {r["pid"]: r for r in t.last["results"]}
    assert res["p1"]["band"] == "bullseye"
    assert res["p1"]["zone"] == 4 and res["p1"]["counter_ok"] is True
    assert res["p1"]["points"] == 5  # 4 zone + 1 counter
    assert res["p1"]["bucks"] == ZONE_BUCKS[4] + COUNTER_BUCKS
    assert res["p2"]["band"] == "cold" and res["p2"]["bucks"] == 0
    assert res["p2"]["counter_ok"] is False and res["p2"]["points"] == 0
    assert t.last["psychic"]["bucks"] == PSYCHIC_PER_SCORER * 1
    assert t.get("p1")["session_bucks"] == res["p1"]["bucks"]
    assert t.get("p1")["points"] == 5


def test_target_hidden_from_guessers():
    t = make_table(2)
    t.start_round()
    assert "target" in t.state_for("p0")  # psychic sees it
    assert "target" not in t.state_for("p1")  # guesser doesn't
    t.submit_clue("p0", "tepid")
    assert "target" not in t.state_for("p1")
    t.submit_guess("p1", 50)
    # Counter phase still hides the target.
    assert t.state == "counter"
    assert "target" not in t.state_for("p1")
    t.submit_counter("p1", "left")
    assert t.state == "reveal"
    assert t.state_for("p1")["last"]["target"] == t.target


def test_psychic_leaving_abandons_round():
    t = make_table(3)
    t.start_round()
    t.submit_clue("p0", "tepid")
    t.remove("p0")
    assert t.state == "waiting"
    assert t.last is None


def test_guesser_leaving_mid_round_advances_phase():
    t = make_table(3)
    t.start_round()
    t.submit_clue("p0", "tepid")
    t.submit_guess("p1", 40)
    t.remove("p2")  # remaining guesser p1 already locked -> counter opens
    assert t.state == "counter"
    t.submit_counter("p1", "left")
    assert t.state == "reveal"
    assert [r["pid"] for r in t.last["results"]] == ["p1"]


def test_ffa_match_end_and_sudden_death():
    t = make_table(3)
    # Hand p1 a near-winning score, then play a deterministic winning round.
    t.get("p1")["points"] = MATCH_TARGET - 1
    t.start_round()
    t.target = 50
    t.submit_clue("p0", "even keel")
    t.submit_guess("p1", 50)   # zone 4
    t.submit_guess("p2", 50)   # zone 4 too, but p2 started at 0
    t.submit_counter("p1", "left")
    t.submit_counter("p2", "left")
    assert t.state == "gameover"
    assert t.winner["pid"] == "p1"
    assert any(b["pid"] == "p1" and b["bucks"] == WIN_BONUS for b in t.last["bonuses"])
    # Start from gameover begins a FRESH match.
    assert t.start_round()
    assert all(p["points"] == 0 for p in t.players)
    assert t.round_no == 1


def test_ffa_sudden_death_tie_plays_on():
    t = make_table(3)
    t.get("p1")["points"] = MATCH_TARGET - 4
    t.get("p2")["points"] = MATCH_TARGET - 4
    t.start_round()
    t.target = 50
    t.submit_clue("p0", "even keel")
    t.submit_guess("p1", 50)
    t.submit_guess("p2", 50)
    t.submit_counter("p1", "left")
    t.submit_counter("p2", "left")
    # Both crossed the target with equal points -> sudden death, keep playing.
    assert t.state == "reveal"
    assert t.last.get("sudden_death") is True
    assert t.can_start()


# ── teams mode ───────────────────────────────────────────────────────────────

def make_teams(n=4, seed=1):
    t = make_table(n, seed=seed, mode="teams")
    return t


def test_teams_mode_setup_balance_and_switch():
    t = make_teams(4)
    assert t.mode == "teams"
    assert t._team_size(0) == 2 and t._team_size(1) == 2
    assert t.can_start()
    # Switching teams is lobby-only and rebalances by choice.
    assert t.switch_team("p0")["ok"] is True
    assert t._team_size(0) == 1 and t._team_size(1) == 3
    t.switch_team("p0")
    t.start_round()
    assert t.switch_team("p0")["ok"] is False  # locked mid-round
    # 3 players can't start a team game.
    t2 = make_table(3, mode="teams")
    assert not t2.can_start()


def test_teams_shared_dial_flow_and_counter_majority():
    t = make_teams(4, seed=3)
    t.start_round()
    psychic = t.psychic()
    assert psychic["team"] == 0
    t.target = 50
    assert t.submit_clue(psychic["pid"], "mild salsa")["ok"]
    # Individual guesses are rejected in teams mode.
    active_guesser = next(p for p in t._team_members(0) if p["pid"] != psychic["pid"])
    opposing = t._team_members(1)
    assert t.submit_guess(active_guesser["pid"], 40)["ok"] is False
    # Only active-team guessers can move/lock the shared dial.
    assert t.move_dial(opposing[0]["pid"], 40)["ok"] is False
    assert t.move_dial(psychic["pid"], 40)["ok"] is False
    assert t.move_dial(active_guesser["pid"], 40)["ok"] is True
    assert t.shared_dial == 40
    assert t.lock_dial(active_guesser["pid"])["ok"] is True
    # zone for dist 10 = 3 -> counter phase opens for the OPPOSING team.
    assert t.state == "counter"
    assert {p["pid"] for p in t._counter_voters()} == {p["pid"] for p in opposing}
    # Majority correct call steals a point: target 50 is RIGHT of dial 40.
    t.submit_counter(opposing[0]["pid"], "right")
    t.submit_counter(opposing[1]["pid"], "right")
    assert t.state == "reveal"
    tr = t.last["team_round"]
    assert tr["zone"] == 3 and tr["team_call"] == "right" and tr["call_ok"] is True
    assert t.team_points == [3, 1]
    # Bucks: active members got zone bucks, opposing correct voters got counter bucks.
    res = {r["pid"]: r for r in t.last["results"]}
    assert res[active_guesser["pid"]]["bucks"] == TEAM_ZONE_BUCKS[3]
    assert res[opposing[0]["pid"]]["bucks"] == COUNTER_BUCKS
    # Active team alternates next round.
    t.start_round()
    assert t.psychic()["team"] == 1


def test_teams_counter_tie_no_steal():
    t = make_teams(4, seed=3)
    t.start_round()
    psychic = t.psychic()
    t.target = 50
    t.submit_clue(psychic["pid"], "mild salsa")
    guesser = next(p for p in t._team_members(0) if p["pid"] != psychic["pid"])
    t.move_dial(guesser["pid"], 40)
    t.lock_dial(guesser["pid"])
    opposing = t._team_members(1)
    t.submit_counter(opposing[0]["pid"], "left")
    t.submit_counter(opposing[1]["pid"], "right")
    assert t.state == "reveal"
    assert t.last["team_round"]["team_call"] is None
    assert t.team_points == [3, 0]


def test_teams_bullseye_skips_counter_and_catch_up():
    t = make_teams(4, seed=3)
    t.team_points = [0, 5]  # team 0 trailing
    t.start_round()
    psychic = t.psychic()
    t.target = 50
    t.submit_clue(psychic["pid"], "mild salsa")
    guesser = next(p for p in t._team_members(0) if p["pid"] != psychic["pid"])
    t.move_dial(guesser["pid"], 52)  # dist 2 -> bullseye
    t.lock_dial(guesser["pid"])
    # Bullseye: straight to reveal, no counter for the opposing team.
    assert t.state == "reveal"
    tr = t.last["team_round"]
    assert tr["zone"] == 4 and tr["catch_up"] is True
    assert t.team_points == [4, 5]
    # Catch-up: the trailing team keeps the turn.
    t.start_round()
    assert t.psychic()["team"] == 0


def test_teams_match_end_pays_team_bonus():
    t = make_teams(4, seed=3)
    t.team_points = [MATCH_TARGET - 2, 0]
    t.start_round()
    psychic = t.psychic()
    t.target = 50
    t.submit_clue(psychic["pid"], "mild salsa")
    guesser = next(p for p in t._team_members(0) if p["pid"] != psychic["pid"])
    t.move_dial(guesser["pid"], 45)  # dist 5 -> zone 3 -> 11 points, game over
    t.lock_dial(guesser["pid"])
    opposing = t._team_members(1)
    t.submit_counter(opposing[0]["pid"], "left")
    t.submit_counter(opposing[1]["pid"], "left")
    assert t.state == "gameover"
    assert t.winner["kind"] == "team" and t.winner["team"] == 0
    bonus_pids = {b["pid"] for b in t.last["bonuses"]}
    assert bonus_pids == {p["pid"] for p in t._team_members(0)}
    assert all(b["bucks"] == TEAM_WIN_BONUS for b in t.last["bonuses"])


def test_mode_change_resets_match_and_is_lobby_only():
    t = make_table(4)
    t.get("p1")["points"] = 7
    assert t.set_mode("teams")["ok"] is True
    assert t.get("p1")["points"] == 0
    t.start_round()
    assert t.set_mode("ffa")["ok"] is False  # mid-round
    psychic = t.psychic()
    t.submit_clue(psychic["pid"], "mild salsa")
    guesser = next(p for p in t._team_members(t.active_team) if p["pid"] != psychic["pid"])
    t.move_dial(guesser["pid"], t.target)  # bullseye -> reveal immediately
    t.lock_dial(guesser["pid"])
    assert t.state == "reveal"
    assert t.set_mode("ffa")["ok"] is True  # between rounds is fine
    assert t.mode == "ffa" and t.state == "waiting"


def test_skip_clue_abandons_round_unscored():
    t = make_table(3)
    t.start_round()
    assert t.state == "clue"
    assert t.skip_clue() is True
    assert t.state == "waiting"
    assert t.last is None
    assert t.card is None and t.target is None and t.clue is None
    # Only valid during the clue phase.
    assert t.skip_clue() is False
    t.start_round()
    t.submit_clue(t.psychic()["pid"], "mild salsa")
    assert t.skip_clue() is False  # guessing already
    # The skipped psychic seat still rotates on the next start.
    t2 = make_table(3)
    t2.start_round()
    assert t2.psychic()["pid"] == "p0"
    t2.skip_clue()
    t2.start_round()
    assert t2.psychic()["pid"] == "p1"


# ── team randomization (shuffle button + random join tie-break) ───────────────
def test_shuffle_teams_balances_and_only_in_teams_mode():
    t = make_table(6, mode="teams")
    assert t.shuffle_teams()["ok"] is True
    s0 = sum(1 for p in t.players if p["team"] == 0)
    s1 = sum(1 for p in t.players if p["team"] == 1)
    assert abs(s0 - s1) <= 1 and s0 + s1 == 6
    # FFA has no teams to shuffle.
    ffa = make_table(4)
    assert ffa.shuffle_teams()["ok"] is False


def test_shuffle_teams_blocked_mid_round():
    t = make_table(4, mode="teams")
    t.start_round()
    t.submit_clue(t.psychic()["pid"], "clue")
    assert t.state == "guessing"
    assert t.shuffle_teams()["ok"] is False


def test_seat_tie_break_can_use_either_side():
    # With a tie on every even join, the random tie-break should produce more than
    # one distinct team layout across seeds (i.e. it's not always team 0).
    layouts = set()
    for seed in range(12):
        t = WavelengthTable(random.Random(seed))
        for i in range(4):
            t.seat(f"p{i}", f"P{i}", 100 + i)
        layouts.add(tuple(p["team"] for p in t.players))
    assert len(layouts) > 1


# ── guess timer (force-resolve; non-guessers score 0) ────────────────────────
def test_time_out_guessing_ffa_zeros_non_guessers():
    t = make_table(3)
    t.start_round()
    t.submit_clue("p0", "a clue")
    assert t.state == "guessing"
    t.submit_guess("p1", t.target)  # p1 nails it; p2 never guesses
    assert t.time_out_guessing() is True
    assert t.state == "reveal"
    by_pid = {r["pid"]: r for r in t.last["results"]}
    assert by_pid["p1"]["points"] > 0      # guesser scored
    assert "p2" not in by_pid              # non-guesser got nothing for the round
    assert t.get("p2")["points"] == 0


def test_time_out_guessing_noop_outside_guessing():
    t = make_table(3)
    t.start_round()
    assert t.state == "clue"
    assert t.time_out_guessing() is False


def test_time_out_guessing_teams_locks_current_dial():
    t = make_table(4, mode="teams")
    t.start_round()
    t.submit_clue(t.psychic()["pid"], "clue")
    assert t.state == "guessing"
    assert t.locked_dial is None
    assert t.time_out_guessing() is True
    assert t.state == "reveal"
