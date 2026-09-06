"""Tests for the Imposter (Spyfall-style) engine and its location cards."""

import random

import pytest

from utils.imposter_cards import ALL_LOCATIONS, LOCATION_CARDS
from utils.imposter_game import ImposterTable


def make_table(n, seed=0):
    t = ImposterTable(rng=random.Random(seed))
    for i in range(n):
        t.seat(f"p{i}", f"Name{i}", 1000 + i)
    return t


def imposter_of(t):
    return t.imposter_pid


def crew_of(t):
    return [p["pid"] for p in t.players if p["pid"] != t.imposter_pid]


# ── cards module sanity ──────────────────────────────────────────────────
def test_cards_sanity():
    assert len(LOCATION_CARDS) >= 50
    names = [c["location"] for c in LOCATION_CARDS]
    assert len(names) == len(set(names)), "location names must be unique"
    for c in LOCATION_CARDS:
        assert isinstance(c["location"], str) and c["location"]
        assert len(c["roles"]) >= 6, f"{c['location']} needs >=6 roles"
        assert len(c["roles"]) == len(set(c["roles"])), f"{c['location']} has dup roles"


def test_all_locations_sorted_and_complete():
    assert ALL_LOCATIONS == sorted(c["location"] for c in LOCATION_CARDS)
    assert len(ALL_LOCATIONS) == len(LOCATION_CARDS)


# ── seating ──────────────────────────────────────────────────────────────
def test_seat_limits():
    t = ImposterTable(rng=random.Random(1))
    for i in range(8):
        assert t.seat(f"p{i}", f"N{i}", i)["ok"]
    assert not t.seat("p8", "N8", 8)["ok"]  # over 8


def test_cannot_start_under_3():
    t = make_table(2)
    assert not t.start_round()["ok"]
    assert t.state == "waiting"


# ── role assignment ──────────────────────────────────────────────────────
def test_role_assignment():
    t = make_table(6, seed=3)
    assert t.start_round()["ok"]
    assert t.state == "discussion"
    imps = [p for p in t.players if p["is_imposter"]]
    assert len(imps) == 1
    crew = [p for p in t.players if not p["is_imposter"]]
    roles = [p["role"] for p in crew]
    assert len(roles) == len(set(roles)), "crew roles must be distinct"
    assert all(r is not None for r in roles)
    # Imposter knows no location.
    imp_state = t.state_for(imps[0]["pid"])
    assert imp_state["your_role"] == "imposter"
    # Crew know the location + a role.
    crew_state = t.state_for(crew[0]["pid"])
    assert crew_state["your_role"]["location"] == t.location
    assert crew_state["your_role"]["role"] in t.card["roles"]
    # Everyone sees the full location list.
    assert imp_state["all_locations"] == ALL_LOCATIONS
    assert crew_state["all_locations"] == ALL_LOCATIONS


def test_eight_player_round():
    t = make_table(8, seed=7)
    assert t.start_round()["ok"]
    crew = [p for p in t.players if not p["is_imposter"]]
    assert len(crew) == 7
    roles = [p["role"] for p in crew]
    assert len(roles) == len(set(roles))


# ── vote flow ────────────────────────────────────────────────────────────
def test_all_must_vote_before_tally():
    t = make_table(4, seed=2)
    t.start_round()
    assert t.call_vote("p0")["ok"]
    assert t.state == "voting"
    # Only 3 of 4 vote → still voting.
    t.vote("p0", "p1")
    t.vote("p1", "p2")
    t.vote("p2", "p1")
    assert t.state == "voting"


def test_no_self_vote():
    t = make_table(3, seed=2)
    t.start_round()
    t.call_vote("p0")
    assert not t.vote("p0", "p0")["ok"]


def test_vote_outside_voting_phase():
    t = make_table(3, seed=2)
    t.start_round()
    assert not t.vote("p0", "p1")["ok"]  # still discussion


def test_tie_imposter_survives_and_wins():
    t = make_table(4, seed=5)
    t.start_round()
    t.call_vote("p0")
    # Force a 2-2 tie between p1 and p2.
    t.vote("p0", "p1")
    t.vote("p1", "p2")
    t.vote("p2", "p1")
    t.vote("p3", "p2")
    assert t.state == "reveal"
    assert t.last["outcome"] == "imposter_win"
    assert t.last["reason"] == "survived_vote"


# ── accuse the imposter → last_guess branches ────────────────────────────
def vote_out(t, target):
    """All players vote for `target`."""
    t.call_vote(t.players[0]["pid"])
    caller = t.players[0]["pid"]
    for p in t.players:
        # caller can't vote for themselves; pick a safe alt if needed handled below
        tgt = target if p["pid"] != target else None
        if p["pid"] == target:
            # accused can't vote self; vote anyone else
            alt = next(q["pid"] for q in t.players if q["pid"] != target)
            t.vote(p["pid"], alt)
        else:
            t.vote(p["pid"], target)
    return caller


def test_accuse_imposter_then_correct_guess_steals_win():
    t = make_table(5, seed=4)
    t.start_round()
    imp = imposter_of(t)
    vote_out(t, imp)
    assert t.state == "last_guess"
    assert t.guess_location(imp, t.location)["ok"]
    assert t.state == "reveal"
    assert t.last["outcome"] == "imposter_win"
    assert t.last["reason"] == "guessed_location"


def test_accuse_imposter_then_wrong_guess_crew_wins():
    t = make_table(5, seed=4)
    t.start_round()
    imp = imposter_of(t)
    vote_out(t, imp)
    assert t.state == "last_guess"
    wrong = next(loc for loc in ALL_LOCATIONS if loc != t.location)
    assert t.guess_location(imp, wrong)["ok"]
    assert t.state == "reveal"
    assert t.last["outcome"] == "crew_win"
    assert t.last["reason"] == "caught"


def test_only_imposter_guesses_in_last_guess():
    t = make_table(5, seed=4)
    t.start_round()
    imp = imposter_of(t)
    vote_out(t, imp)
    crew_pid = crew_of(t)[0]
    assert not t.guess_location(crew_pid, t.location)["ok"]


# ── accuse innocent → imposter wins ──────────────────────────────────────
def test_accuse_wrong_player_imposter_wins():
    t = make_table(5, seed=4)
    t.start_round()
    innocent = crew_of(t)[0]
    vote_out(t, innocent)
    assert t.state == "reveal"
    assert t.last["outcome"] == "imposter_win"
    assert t.last["reason"] == "wrong_accusation"


# ── mid-discussion guess branches ────────────────────────────────────────
def test_mid_discussion_correct_guess_imposter_wins():
    t = make_table(4, seed=6)
    t.start_round()
    imp = imposter_of(t)
    assert t.guess_location(imp, t.location)["ok"]
    assert t.state == "reveal"
    assert t.last["outcome"] == "imposter_win"
    assert t.last["reason"] == "guessed_location"


def test_mid_discussion_wrong_guess_crew_wins():
    t = make_table(4, seed=6)
    t.start_round()
    imp = imposter_of(t)
    wrong = next(loc for loc in ALL_LOCATIONS if loc != t.location)
    assert t.guess_location(imp, wrong)["ok"]
    assert t.state == "reveal"
    assert t.last["outcome"] == "crew_win"
    assert t.last["reason"] == "failed_guess"


def test_crew_cannot_guess_mid_discussion():
    t = make_table(4, seed=6)
    t.start_round()
    crew_pid = crew_of(t)[0]
    assert not t.guess_location(crew_pid, t.location)["ok"]


def test_invalid_location_rejected():
    t = make_table(4, seed=6)
    t.start_round()
    imp = imposter_of(t)
    assert not t.guess_location(imp, "Not A Real Place")["ok"]
    assert t.state == "discussion"


# ── imposter flees ───────────────────────────────────────────────────────
def test_imposter_flees_crew_wins():
    t = make_table(5, seed=4)
    t.start_round()
    imp = imposter_of(t)
    t.remove(imp)
    assert t.state == "reveal"
    assert t.last["outcome"] == "crew_win"
    assert t.last["reason"] == "imposter_fled"


def test_crew_leaves_just_unseats():
    t = make_table(5, seed=4)
    t.start_round()
    crew_pid = crew_of(t)[0]
    t.remove(crew_pid)
    assert t.state == "discussion"
    assert t.get(crew_pid) is None
    assert len(t.players) == 4


# ── abort under 3 ────────────────────────────────────────────────────────
def test_abort_under_three_players():
    t = make_table(3, seed=4)
    t.start_round()
    # Remove a crew member → drops to 2 → abort.
    crew_pid = crew_of(t)[0]
    t.remove(crew_pid)
    assert t.state == "waiting"
    assert t.last is None
    assert t.result() is None


# ── result payload ───────────────────────────────────────────────────────
def test_result_payload_crew_win():
    t = make_table(4, seed=4)
    t.start_round()
    imp = imposter_of(t)
    caller = vote_out(t, imp)
    # last_guess → wrong guess → crew win
    wrong = next(loc for loc in ALL_LOCATIONS if loc != t.location)
    t.guess_location(imp, wrong)
    res = t.result()
    assert res["outcome"] == "crew_win"
    assert res["imposter_uid"] not in res["crew_uids"]
    assert len(res["crew_uids"]) == 3
    assert res["vote_caller"] == caller


def test_result_payload_imposter_win():
    t = make_table(4, seed=6)
    t.start_round()
    imp = imposter_of(t)
    t.guess_location(imp, t.location)
    res = t.result()
    assert res["outcome"] == "imposter_win"
    imp_seat = t.get(imp)
    assert res["imposter_uid"] == imp_seat["uid"]


def test_result_none_before_round_resolves():
    t = make_table(4, seed=6)
    t.start_round()
    assert t.result() is None


# ── state_for hides secrets ──────────────────────────────────────────────
def test_state_for_hides_location_from_imposter():
    t = make_table(4, seed=3)
    t.start_round()
    imp = imposter_of(t)
    st = t.state_for(imp)
    assert st["your_role"] == "imposter"
    # No location leaked anywhere in the imposter's role payload.
    assert "location" not in str(st["your_role"])


def test_has_voted_flag():
    t = make_table(3, seed=2)
    t.start_round()
    t.call_vote("p0")
    t.vote("p0", "p1")
    st = t.state_for("p2")
    voted = {p["pid"]: p["has_voted"] for p in st["players"]}
    assert voted["p0"] is True
    assert voted["p1"] is False


def test_reveal_payload_in_state():
    t = make_table(4, seed=6)
    t.start_round()
    imp = imposter_of(t)
    t.guess_location(imp, t.location)
    st = t.state_for("p0")
    assert st["state"] == "reveal"
    assert st["reveal"]["outcome"] == "imposter_win"
    assert st["reveal"]["location"] == t.location


def test_new_round_after_reveal():
    t = make_table(4, seed=6)
    t.start_round()
    imp = imposter_of(t)
    t.guess_location(imp, t.location)
    assert t.state == "reveal"
    assert t.can_start()
    assert t.start_round()["ok"]
    assert t.round_no == 2
    assert t.state == "discussion"
