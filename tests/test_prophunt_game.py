"""Tests for the Hide & Hunt (prop hunt) engine (utils/prophunt_game.py)."""

import random

import pytest

from utils.prophunt_game import (
    PropHuntGame, ROOM_DECOYS, KINDS, HUNTER_HP, WRONG_SHOT_DMG, SHOOT_RANGE,
    HIDE_SECONDS, TOTAL_ROUNDS, FOUND_POINTS,
)


def make(n=4, bots=0, seed=1):
    players = []
    for i in range(n):
        is_ai = i >= (n - bots)
        players.append({"pid": f"p{i}", "name": f"P{i}",
                        "uid": None if is_ai else 2000 + i, "is_ai": is_ai})
    return PropHuntGame(players, rng=random.Random(seed))


def props(g):
    return [p for p in g.players if p["role"] == "prop"]


def hunters(g):
    return [p for p in g.players if p["role"] == "hunter"]


def test_requires_two_players():
    with pytest.raises(ValueError):
        PropHuntGame([{"pid": "x"}], rng=random.Random(0))


def test_caps_at_twelve():
    with pytest.raises(ValueError):
        PropHuntGame([{"pid": f"p{i}"} for i in range(13)], rng=random.Random(0))


def test_starts_in_hiding_with_split_teams():
    g = make(4)
    assert g.phase == "hiding"
    assert len(props(g)) >= 1 and len(hunters(g)) >= 1
    assert len(props(g)) + len(hunters(g)) == 4


def test_hunters_frozen_during_hiding():
    g = make(2)
    h = hunters(g)[0]
    x0, y0 = h["x"], h["y"]
    g.set_intent(h["pid"], move=(1, 0))
    g.tick(0.1)
    assert (h["x"], h["y"]) == (x0, y0)  # can't move until the hunt starts


def test_props_can_creep_during_hiding():
    g = make(2)
    p = props(g)[0]
    p["x"], p["y"] = 500.0, 450.0  # open floor, clear of walls
    assert g._free(p["x"], p["y"])
    g.set_intent(p["pid"], move=(1, 0))
    g.tick(0.1)
    assert (p["x"], p["y"]) != (500.0, 450.0)


def test_disguise_only_props_only_hiding():
    g = make(2)
    p, h = props(g)[0], hunters(g)[0]
    assert g.disguise(p["pid"], "barrel")["ok"] is True
    assert p["disguise"] == "barrel"
    assert g.disguise(p["pid"], "nope")["ok"] is False
    assert g.disguise(h["pid"], "crate")["ok"] is False  # hunters can't disguise


def test_hunters_blind_during_hiding():
    g = make(4)
    h, p = hunters(g)[0], props(g)[0]
    # During hiding the hunter's view is stripped server-side so prop positions
    # can't be sniffed off the wire; the prop still sees the full room.
    assert g.phase == "hiding"
    assert g.state_for(h["pid"])["objects"] == []
    assert g.state_for(h["pid"])["pings"] == []
    assert len(g.state_for(p["pid"])["objects"]) >= len(ROOM_DECOYS)


def test_hunters_regain_view_once_hunting():
    g = make(4)
    h = hunters(g)[0]
    g.elapsed = HIDE_SECONDS
    g.tick(0.05)  # -> hunting
    assert g.phase == "hunting"
    assert len(g.state_for(h["pid"])["objects"]) >= len(ROOM_DECOYS)


def test_phase_advances_to_hunting_after_hide_window():
    g = make(2)
    g.elapsed = HIDE_SECONDS
    g.tick(0.05)
    assert g.phase == "hunting"


def test_shoot_decoy_damages_hunter_shoot_prop_scores():
    g = make(2)
    g.elapsed = HIDE_SECONDS
    g.tick(0.05)  # -> hunting
    assert g.phase == "hunting"
    h, p = hunters(g)[0], props(g)[0]
    # Put a decoy right next to the hunter; shooting it costs HP.
    d = ROOM_DECOYS[0]
    h["x"], h["y"] = d["x"], d["y"]
    res = g.shoot_object(h["pid"], d["id"])
    assert res["ok"] and res["hit"] is False
    assert h["hp"] == HUNTER_HP - WRONG_SHOT_DMG
    # Now stand next to the prop and tag it.
    h["shoot_cd"] = 0.0
    p["x"], p["y"] = h["x"], h["y"]
    res = g.shoot_object(h["pid"], p["pid"])
    assert res["ok"] and res["hit"] is True
    assert p["alive"] is False
    assert h["score"] >= FOUND_POINTS


def test_shoot_out_of_range_rejected():
    g = make(2)
    g.elapsed = HIDE_SECONDS
    g.tick(0.05)
    h = hunters(g)[0]
    d = ROOM_DECOYS[0]
    h["x"], h["y"] = d["x"] + SHOOT_RANGE + 200, d["y"]
    assert g.shoot_object(h["pid"], d["id"])["ok"] is False


def test_shoot_cooldown_blocks_rapid_fire():
    g = make(2)
    g.elapsed = HIDE_SECONDS
    g.tick(0.05)
    h = hunters(g)[0]
    d = ROOM_DECOYS[0]
    h["x"], h["y"] = d["x"], d["y"]
    assert g.shoot_object(h["pid"], d["id"])["ok"] is True
    assert g.shoot_object(h["pid"], ROOM_DECOYS[1]["id"])["ok"] is False  # still reloading


def test_all_props_found_ends_round():
    g = make(2)
    g.elapsed = HIDE_SECONDS
    g.tick(0.05)  # hunting
    h, p = hunters(g)[0], props(g)[0]
    h["x"], h["y"] = p["x"], p["y"]
    g.shoot_object(h["pid"], p["pid"])
    g.tick(0.05)
    # Round 1 of 2 → intermission, not over.
    assert g.phase == "intermission"
    assert g.round_no == 1


def test_teams_swap_between_rounds():
    g = make(2)
    r1_props = {p["pid"] for p in props(g)}
    g.elapsed = HIDE_SECONDS
    g.tick(0.05)  # hunting
    # End round 1 by tagging the prop.
    h, p = hunters(g)[0], props(g)[0]
    h["x"], h["y"] = p["x"], p["y"]
    g.shoot_object(h["pid"], p["pid"])
    g.tick(0.05)  # -> intermission
    g.elapsed = g.phase_until
    g.tick(0.05)  # -> round 2, hiding
    assert g.round_no == 2 and g.phase == "hiding"
    r2_props = {p["pid"] for p in props(g)}
    assert r2_props != r1_props  # roles swapped


def test_survivors_score_and_match_finishes():
    g = make(2, seed=3)
    for _ in range(4000):
        g.tick(0.1)
        if g.over:
            break
    assert g.over is True
    res = g.result()
    assert res is not None
    assert {r["pid"] for r in res["rankings"]} == {p["pid"] for p in g.players}
    assert res["winner_uid"] in {2000, 2001}


def test_shares_pickable_winner_is_top_human():
    g = make(3, bots=1, seed=5)  # p0,p1 human; p2 bot
    for _ in range(5000):
        g.tick(0.1)
        if g.over:
            break
    res = g.result()
    # Winner is a human, never the bot.
    assert res["winner_uid"] in {2000, 2001}
    assert all(uid in {2000, 2001} for uid in res["scores"])


def test_snapshot_hides_props_among_decoys():
    g = make(2)
    snap = g.snapshot()
    # Objects = all decoys + alive props, with NO role/owner labels exposed.
    assert len(snap["objects"]) == len(ROOM_DECOYS) + len(props(g))
    assert all(len(o) == 4 for o in snap["objects"])  # [id, x, y, kind] only
    assert snap["room"]["w"] > 0 and len(snap["room"]["walls"]) > 0


def test_private_for_reveals_own_role_only():
    g = make(2)
    p, h = props(g)[0], hunters(g)[0]
    pp = g.private_for(p["pid"])
    assert pp["your_team"] == "prop" and pp["your_object_id"] == p["pid"]
    hp = g.private_for(h["pid"])
    assert hp["your_team"] == "hunter" and hp["your_object_id"] is None
    assert hp["your_hp"] == HUNTER_HP


def test_collision_keeps_players_in_room_and_out_of_walls():
    g = make(2)
    p = props(g)[0]
    p["x"], p["y"] = 50.0, 50.0
    g.set_intent(p["pid"], move=(-1, -1))
    for _ in range(30):
        g.tick(0.1)
    assert g._free(p["x"], p["y"])


def test_bots_play_full_match_without_error():
    g = make(4, bots=4, seed=9)
    for _ in range(6000):
        g.tick(0.1)
        if g.over:
            break
    assert g.over is True
    assert g.result() is not None


def test_kinds_available_for_disguise():
    assert len(KINDS) >= 4 and len(set(KINDS)) == len(KINDS)
    assert TOTAL_ROUNDS == 2
