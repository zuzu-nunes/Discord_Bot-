"""Tests for the pure-Python 1v1 Battleship engine."""

from __future__ import annotations

import random

import pytest

from utils.battleship_game import BattleshipGame, FLEET, GRID, _ship_cells


# ── helpers ─────────────────────────────────────────────────────────────
def _legal_shots(g: BattleshipGame, pid: str):
    seat = g.get(pid)
    return [
        (r, c)
        for r in range(GRID)
        for c in range(GRID)
        if (r, c) not in seat["shots"]
    ]


def _two_seat(rng=None) -> BattleshipGame:
    g = BattleshipGame(rng=rng)
    g.seat("a", "Alice", 111)
    g.seat("b", "Bob", 222)
    return g


# A fixed, non-overlapping full-fleet layout (all horizontal, separate rows).
KNOWN_LAYOUT = [
    {"ship": "carrier", "row": 0, "col": 0, "dir": "h"},      # (0,0)-(0,4)
    {"ship": "battleship", "row": 2, "col": 0, "dir": "h"},   # (2,0)-(2,3)
    {"ship": "cruiser", "row": 4, "col": 0, "dir": "h"},      # (4,0)-(4,2)
    {"ship": "submarine", "row": 6, "col": 0, "dir": "h"},    # (6,0)-(6,2)
    {"ship": "destroyer", "row": 8, "col": 0, "dir": "h"},    # (8,0)-(8,1)
]


def _start_battle(starter_pid="a"):
    """Both players placed with KNOWN_LAYOUT; force a deterministic starter."""
    class _RNG(random.Random):
        def choice(self, seq):
            # turn-start picker: return the player whose pid == starter_pid
            for item in seq:
                if isinstance(item, dict) and item.get("pid") == starter_pid:
                    return item
            return super().choice(seq)

    g = _two_seat(rng=_RNG(0))
    assert g.place_ships("a", KNOWN_LAYOUT)["ok"]
    assert g.place_ships("b", KNOWN_LAYOUT)["ok"]
    assert g.phase == "battle"
    assert g.turn == starter_pid
    return g


# ── seating / phase ─────────────────────────────────────────────────────
def test_seat_flips_to_placement():
    g = BattleshipGame()
    assert g.phase == "waiting"
    g.seat("a", "Alice", 1)
    assert g.phase == "waiting"
    g.seat("b", "Bob", 2)
    assert g.phase == "placement"


def test_seat_full_and_duplicate():
    g = _two_seat()
    assert g.seat("c", "Carol", 3)["ok"] is False
    assert g.seat("a", "Alice", 1)["ok"] is False


# ── placement validation ────────────────────────────────────────────────
def test_place_out_of_bounds():
    g = _two_seat()
    bad = [dict(s) for s in KNOWN_LAYOUT]
    bad[0] = {"ship": "carrier", "row": 0, "col": 7, "dir": "h"}  # 7..11 -> oob
    res = g.place_ships("a", bad)
    assert res["ok"] is False and "bounds" in res["error"].lower()


def test_place_overlap():
    g = _two_seat()
    bad = [dict(s) for s in KNOWN_LAYOUT]
    bad[1] = {"ship": "battleship", "row": 0, "col": 0, "dir": "h"}  # overlaps carrier
    res = g.place_ships("a", bad)
    assert res["ok"] is False and "overlap" in res["error"].lower()


def test_place_wrong_fleet_missing_ship():
    g = _two_seat()
    res = g.place_ships("a", KNOWN_LAYOUT[:4])  # only 4 ships
    assert res["ok"] is False


def test_place_wrong_fleet_duplicate_ship():
    g = _two_seat()
    bad = [dict(s) for s in KNOWN_LAYOUT[:4]]
    bad.append({"ship": "carrier", "row": 9, "col": 0, "dir": "h"})  # 2 carriers, no destroyer
    res = g.place_ships("a", bad)
    assert res["ok"] is False


def test_place_unknown_ship_and_bad_dir():
    g = _two_seat()
    bad = [dict(s) for s in KNOWN_LAYOUT]
    bad[0] = {"ship": "dreadnought", "row": 0, "col": 0, "dir": "h"}
    assert g.place_ships("a", bad)["ok"] is False
    bad2 = [dict(s) for s in KNOWN_LAYOUT]
    bad2[0] = {"ship": "carrier", "row": 0, "col": 0, "dir": "x"}
    assert g.place_ships("a", bad2)["ok"] is False


def test_double_placement_rejected():
    g = _two_seat()
    assert g.place_ships("a", KNOWN_LAYOUT)["ok"]
    assert g.place_ships("a", KNOWN_LAYOUT)["ok"] is False


def test_place_only_in_placement_phase():
    g = BattleshipGame()
    g.seat("a", "Alice", 1)
    assert g.place_ships("a", KNOWN_LAYOUT)["ok"] is False  # still waiting


# ── auto_place ──────────────────────────────────────────────────────────
def test_auto_place_valid_across_seeds():
    for seed in range(20):
        g = _two_seat(rng=random.Random(seed))
        assert g.auto_place("a")["ok"]
        seat = g.get("a")
        # full fleet present
        keys = sorted(s["key"] for s in seat["ships"])
        assert keys == sorted(FLEET)
        # all cells in bounds and non-overlapping
        occupied = set()
        total = 0
        for ship in seat["ships"]:
            assert len(ship["cells"]) == FLEET[ship["key"]][1]
            for (r, c) in ship["cells"]:
                assert 0 <= r < GRID and 0 <= c < GRID
                assert (r, c) not in occupied
                occupied.add((r, c))
                total += 1
        assert total == sum(length for _n, length in FLEET.values())  # 17 cells


def test_both_auto_place_starts_battle():
    g = _two_seat(rng=random.Random(5))
    g.auto_place("a")
    assert g.phase == "placement"
    g.auto_place("b")
    assert g.phase == "battle"
    assert g.turn in ("a", "b")


# ── fire validation ─────────────────────────────────────────────────────
def test_fire_not_your_turn():
    g = _start_battle("a")
    assert g.fire("b", 0, 0)["ok"] is False  # it's a's turn


def test_fire_out_of_bounds():
    g = _start_battle("a")
    assert g.fire("a", 10, 0)["ok"] is False
    assert g.fire("a", -1, 0)["ok"] is False


def test_fire_repeat_shot_rejected():
    g = _start_battle("a")
    g.fire("a", 9, 9)  # miss (no ship at row 9), turn -> b
    g.fire("b", 5, 5)  # b's turn, miss, turn -> a
    res = g.fire("a", 9, 9)
    assert res["ok"] is False and res.get("already") is True


def test_fire_only_in_battle():
    g = _two_seat()
    g.place_ships("a", KNOWN_LAYOUT)
    assert g.fire("a", 0, 0)["ok"] is False  # still placement


# ── hit / miss / sunk ───────────────────────────────────────────────────
def test_miss_then_turn_alternates():
    g = _start_battle("a")
    res = g.fire("a", 9, 9)  # no ship there
    assert res["hit"] is False and res["sunk"] is None
    assert g.turn == "b"  # alternates after every shot


def test_hit_does_not_grant_extra_shot():
    g = _start_battle("a")
    res = g.fire("a", 0, 0)  # carrier cell -> hit
    assert res["hit"] is True and res["sunk"] is None
    assert g.turn == "b"  # classic rule: still alternates on a hit


def test_sink_destroyer_two_shots():
    g = _start_battle("a")
    # destroyer at (8,0)-(8,1). a fires, b fires a miss between.
    r1 = g.fire("a", 8, 0)
    assert r1["hit"] is True and r1["sunk"] is None
    g.fire("b", 0, 0)  # b's turn (a hit on carrier of b)
    r2 = g.fire("a", 8, 1)
    assert r2["hit"] is True and r2["sunk"] == "Destroyer"
    # fleet status reflects sunk
    state = g.state_for("a")
    sunk_names = [s["name"] for s in state["enemy_fleet_sunk"]]
    assert "Destroyer" in sunk_names


# ── full game to win ────────────────────────────────────────────────────
def _all_ship_cells():
    cells = []
    for spec in KNOWN_LAYOUT:
        _name, length = FLEET[spec["ship"]]
        cells.extend(_ship_cells(spec["row"], spec["col"], length, spec["dir"]))
    return cells


def _b_pass_turn(g):
    """b fires a guaranteed legal shot to hand the turn back to a."""
    for r, c in _legal_shots(g, "b"):
        g.fire("b", r, c)
        return


def test_full_game_to_win():
    g = _start_battle("a")
    targets = _all_ship_cells()
    assert len(targets) == 17
    last = None
    for (r, c) in targets:
        last = g.fire("a", r, c)
        assert last["ok"] is True
        if last.get("gameover"):
            break
        # b takes a harmless legal shot to pass the turn back to a
        if g.turn == "b":
            _b_pass_turn(g)
    assert g.phase == "gameover"
    assert g.winner == "a"
    res = g.result()
    assert res["winner_uid"] == 111
    assert res["loser_uid"] == 222
    assert res["shots_taken"]["a"] == 17


# ── state hiding ────────────────────────────────────────────────────────
def test_state_hides_opponent_unhit_ships():
    g = _start_battle("a")
    state = g.state_for("a")
    # enemy_board shows nothing but None before any shots
    assert all(cell is None for row in state["enemy_board"] for cell in row)
    # your_board shows YOUR ships
    yb = state["your_board"]
    assert yb[0][0] == "ship"  # carrier cell
    # fire a hit and a miss, re-check enemy board only reveals shot cells
    g.fire("a", 0, 0)  # hit on enemy carrier
    g.fire("b", 9, 9)  # pass turn (miss on a)
    g.fire("a", 9, 0)  # miss (no enemy ship at row 9)
    state = g.state_for("a")
    eb = state["enemy_board"]
    assert eb[0][0] == "hit"
    assert eb[9][0] == "miss"
    # an un-hit enemy ship cell (carrier at (0,1)) stays hidden
    assert eb[0][1] is None


def test_state_reveals_at_gameover():
    g = _start_battle("a")
    for (r, c) in _all_ship_cells():
        if g.fire("a", r, c).get("gameover"):
            break
        if g.turn == "b":
            _b_pass_turn(g)
    assert g.phase == "gameover"
    state = g.state_for("b")  # loser sees revealed enemy (a's) board
    eb = state["enemy_board"]
    # a's carrier cells should now be visible as "ship" or "sunk" (b never shot a)
    revealed = [eb[0][c] for c in range(5)]
    assert all(v in ("ship", "sunk", "hit") for v in revealed)


# ── forfeit ─────────────────────────────────────────────────────────────
def test_forfeit_via_remove():
    g = _start_battle("a")
    res = g.remove("a")
    assert res["ok"] is True
    assert g.phase == "gameover"
    assert g.winner == "b"
    result = g.result()
    assert result["winner_uid"] == 222


def test_remove_unknown_player():
    g = _start_battle("a")
    assert g.remove("zzz")["ok"] is False


# ── seeded random full game with legal bots terminates ──────────────────
@pytest.mark.parametrize("seed", range(10))
def test_seeded_random_full_game_terminates(seed):
    rng = random.Random(seed)
    g = BattleshipGame(rng=rng)
    g.seat("a", "Alice", 111)
    g.seat("b", "Bob", 222)
    assert g.auto_place("a")["ok"]
    assert g.auto_place("b")["ok"]
    assert g.phase == "battle"

    safety = 0
    while g.phase == "battle":
        safety += 1
        assert safety < 1000, "game failed to terminate"
        pid = g.turn
        moves = _legal_shots(g, pid)
        assert moves, "no legal moves but game not over"
        r, c = rng.choice(moves)
        res = g.fire(pid, r, c)
        assert res["ok"] is True

    assert g.phase == "gameover"
    assert g.winner in ("a", "b")
    out = g.result()
    assert out["winner_uid"] in (111, 222)
    assert out["shots_taken"]["a"] >= 1 and out["shots_taken"]["b"] >= 0
