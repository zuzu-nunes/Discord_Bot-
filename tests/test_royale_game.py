"""Tests for the Bucks Royale arena engine (utils/royale_game.py)."""

import math
import random

import pytest

from utils.royale_game import (
    RoyaleGame, ARENA_W, ARENA_H, MOVE_SPEED, START_HP, STORM_MIN_R,
    STORM_START_DELAY, WEAPONS,
)


def make(n=4, bots=0, seed=1):
    players = []
    for i in range(n):
        is_ai = i >= (n - bots)
        players.append({"pid": f"p{i}", "name": f"P{i}",
                        "uid": None if is_ai else 1000 + i, "is_ai": is_ai})
    return RoyaleGame(players, rng=random.Random(seed))


def test_requires_two_fighters():
    with pytest.raises(ValueError):
        RoyaleGame([{"pid": "solo"}], rng=random.Random(0))


def test_caps_at_twenty():
    with pytest.raises(ValueError):
        RoyaleGame([{"pid": f"p{i}"} for i in range(21)], rng=random.Random(0))


def test_move_intent_integrates_position():
    g = make(n=2)
    f = g.fighters[0]
    f["x"], f["y"] = 800.0, 800.0
    g.set_intent("p0", move=(1.0, 0.0), aim=0.0)
    g.tick(0.1)
    # Moved right by ~ MOVE_SPEED * dt (no dash).
    assert f["x"] == pytest.approx(800.0 + MOVE_SPEED * 0.1, abs=1.0)
    assert f["y"] == pytest.approx(800.0, abs=0.5)


def test_diagonal_intent_is_normalised():
    g = make(n=2)
    f = g.fighters[0]
    f["x"], f["y"] = 800.0, 800.0
    g.set_intent("p0", move=(3.0, 4.0))  # over-unit vector
    g.tick(0.1)
    moved = math.hypot(f["x"] - 800.0, f["y"] - 800.0)
    assert moved == pytest.approx(MOVE_SPEED * 0.1, abs=1.0)


def test_position_clamped_to_arena():
    g = make(n=2)
    f = g.fighters[0]
    f["x"], f["y"] = 30.0, 30.0
    g.set_intent("p0", move=(-1.0, -1.0))
    for _ in range(40):
        g.tick(0.1)
    assert 0 <= f["x"] <= ARENA_W and 0 <= f["y"] <= ARENA_H


def test_intent_ignored_for_unknown_or_dead():
    g = make(n=2)
    assert g.set_intent("ghost", move=(1, 0))["ok"] is False
    g.fighters[0]["alive"] = False
    assert g.set_intent("p0", move=(1, 0))["ok"] is False


def test_bullet_hits_and_damages_a_lined_up_target():
    g = make(n=2)
    g.elapsed = 6.0  # past the landing grace — weapons are live
    a, b = g.fighters
    a["x"], a["y"] = 400.0, 800.0
    b["x"], b["y"] = 700.0, 800.0
    a["weapon"] = "rifle"  # tight spread, high speed
    g.set_intent("p0", aim=0.0, firing=True)  # fire straight right toward b
    before = b["hp"]
    for _ in range(20):
        g.tick(0.05)
        if b["hp"] < before:
            break
    assert b["hp"] < before


def test_fast_bullet_does_not_tunnel_through_target():
    # A round fast enough to overshoot the target within one tick must still
    # register via swept collision (regression for "can't hit anything").
    g = make(n=2)
    g.elapsed = 6.0
    a, b = g.fighters
    b["x"], b["y"] = 700.0, 800.0
    g.bullets = [{"x": 660.0, "y": 800.0, "vx": 1200.0, "vy": 0.0,
                  "owner": a["pid"], "dmg": 20, "ttl": 1.0}]  # 660 -> 780 in one 0.1 step
    hp0 = b["hp"]
    g.tick(0.1)
    assert b["hp"] < hp0  # segment 660->780 passes through 700 (the target)


def test_human_aim_assist_snaps_a_roughly_aimed_shot_onto_an_enemy():
    # A human pointed ~10° off a (stationary) enemy still connects thanks to aim
    # assist; a bot firing the same rough angle gets NO assist and misses clean.
    g = make(n=2)
    g.elapsed = 6.0
    shooter, target = g.fighters[0], g.fighters[1]   # both human (uid set)
    shooter["x"], shooter["y"] = 800.0, 800.0
    target["x"], target["y"] = 1100.0, 800.0          # dead right (true angle 0)
    shooter["weapon"] = "rifle"
    # ~10° off a target 300u away is ~53u wide of a 31u hitbox — a clean miss
    # without assist. Re-issue the (still sloppy) aim each tick like a player.
    hp0 = target["hp"]
    hit = False
    for _ in range(40):
        g.set_intent(shooter["pid"], aim=math.radians(10), firing=True)
        g.tick(0.05)
        if target["hp"] < hp0:
            hit = True
            break
    assert hit  # aim assist pulls the roughly-aimed shot onto the enemy


def test_storm_holds_then_shrinks_and_burns_outsiders():
    g = make(n=2)
    r0 = g.storm["r"]
    g.tick(0.05)  # before the grace delay → no shrink yet
    assert g.storm["r"] == pytest.approx(r0)
    # Push past the grace period.
    g.elapsed = STORM_START_DELAY + 1
    g.tick(0.5)
    assert g.storm["r"] < r0
    # With the ring closed in tight, a fighter parked in the far corner is
    # outside it and bleeds.
    g.storm["r"] = 300.0
    f = g.fighters[0]
    f["x"], f["y"] = ARENA_W - 5, ARENA_H - 5
    hp0 = f["hp"]
    g.tick(0.1)
    assert f["hp"] < hp0


def test_storm_never_shrinks_below_min():
    g = make(n=2)
    g.elapsed = STORM_START_DELAY
    for _ in range(2000):
        g.tick(0.1)
        if g.over:
            break
    assert g.storm["r"] >= STORM_MIN_R - 0.01


def test_pickup_heal_restores_hp():
    g = make(n=2)
    f = g.fighters[0]
    f["hp"] = 30
    g.pickups = [{"id": 1, "x": f["x"], "y": f["y"], "kind": "heal"}]
    g.tick(0.05)
    assert f["hp"] > 30
    assert g.pickups == [] or all(p["id"] != 1 for p in g.pickups)


def test_pickup_weapon_swaps_held_weapon():
    g = make(n=2)
    f = g.fighters[0]
    f["weapon"] = "pistol"
    g.pickups = [{"id": 1, "x": f["x"], "y": f["y"], "kind": "shotgun"}]
    g.tick(0.05)
    assert f["weapon"] == "shotgun"


def test_eliminate_assigns_placement_and_can_end_match():
    g = make(n=2)
    g.eliminate("p0")
    assert g.over is True
    assert g.fighters[0]["placement"] == 2  # died first → last place
    assert g.fighters[1]["placement"] == 1  # survivor wins
    assert g.winner_pid == "p1"


def test_result_none_until_over_then_ranks_and_picks_best_human():
    g = make(n=3, bots=1)  # p0,p1 human; p2 bot
    assert g.result() is None
    g.eliminate("p1")      # a human dies first
    g.eliminate("p2")      # the bot dies → p0 (human) survives
    assert g.over is True
    res = g.result()
    assert res is not None
    assert res["winner_uid"] == g.fighters[0]["uid"]
    assert res["human_winner_pid"] == "p0"
    assert res["rankings"][0]["placement"] == 1
    # rankings cover every fighter exactly once
    assert {r["pid"] for r in res["rankings"]} == {"p0", "p1", "p2"}


def test_all_humans_out_ends_match_with_best_human_payout():
    g = make(n=3, bots=2)  # only p0 is human
    g.eliminate("p0")      # last human leaves
    assert g.over is True
    res = g.result()
    # Pot still goes to the (only) human, even though a bot is left standing.
    assert res["winner_uid"] == g.fighters[0]["uid"]
    assert res["human_winner_pid"] == "p0"


def test_snapshot_shape_is_index_aligned():
    g = make(n=4, bots=2)
    snap = g.snapshot()
    assert len(snap["players"]) == 4
    assert len(snap["names"]) == 4 and len(snap["bots"]) == 4
    assert len(snap["players"][0]) == 6  # [x,y,angle,hp,weapon,alive]
    assert snap["arena"] == [ARENA_W, ARENA_H]
    assert snap["human_alive_count"] == 2 and snap["alive_count"] == 4


def test_private_for_reports_you_index_and_death():
    g = make(n=2)
    assert g.private_for("p1")["you"] == 1
    g.eliminate("p0")
    priv = g.private_for("p0")
    assert priv["you_dead"] is True and priv["placement"] == 2


def test_match_with_bots_runs_to_completion_with_real_combat():
    # 2 idle humans + 4 hunting bots: bots actually fire, deal damage, and the
    # match terminates (≤1 alive, or no humans left) without error.
    g = make(n=6, bots=4, seed=7)
    for _ in range(6000):
        g.tick(1 / 15)
        if g.over:
            break
    assert g.over is True
    assert g.result() is not None
    assert sum(f["kills"] for f in g.fighters) >= 1  # combat happened, not a stalemate
    alive = [f for f in g.fighters if f["alive"]]
    assert len(alive) <= 1 or all(f["is_ai"] for f in alive)


def test_weapon_codes_are_distinct():
    codes = {w["code"] for w in WEAPONS.values()}
    assert len(codes) == len(WEAPONS)
