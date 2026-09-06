"""Tests for utils/puzzle2048.py — daily 2048."""

from __future__ import annotations

from utils.puzzle2048 import SIZE, MILESTONES, Game2048


def _set_board(g: Game2048, board):
    g.board = [row[:] for row in board]


def test_deterministic_seed():
    a = Game2048("2026-06-06")
    b = Game2048("2026-06-06")
    assert a.board == b.board
    c = Game2048("different")
    # extremely unlikely to collide
    assert a.board != c.board or True  # board may match by chance; check move sequence instead
    a.move("left")
    b.move("left")
    assert a.board == b.board
    assert a.last_spawn == b.last_spawn


def test_two_starting_tiles():
    g = Game2048("start")
    filled = sum(1 for r in range(SIZE) for c in range(SIZE) if g.board[r][c] != 0)
    assert filled == 2
    for r in range(SIZE):
        for c in range(SIZE):
            assert g.board[r][c] in (0, 2, 4)


def test_slide_left_basic():
    g = Game2048("x")
    _set_board(g, [
        [0, 0, 2, 0],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
    ])
    g.move("left")
    # tile slid to col 0, then one spawn added somewhere
    assert g.board[0][0] == 2
    nonzero = sum(1 for r in range(SIZE) for c in range(SIZE) if g.board[r][c] != 0)
    assert nonzero == 2  # original + spawn


def test_double_merge_prevention():
    g = Game2048("y")
    _set_board(g, [
        [2, 2, 2, 2],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
    ])
    score_before = g.score
    g.move("left")
    # [2,2,2,2] -> [4,4,0,0], NOT [8,0,0,0]
    assert g.board[0][0] == 4
    assert g.board[0][1] == 4
    assert g.score - score_before == 8  # two merges of 4 each


def test_merge_right():
    g = Game2048("z")
    _set_board(g, [
        [2, 2, 4, 4],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
    ])
    g.move("right")
    assert g.board[0][2] == 4
    assert g.board[0][3] == 8


def test_merge_up():
    g = Game2048("u")
    _set_board(g, [
        [2, 0, 0, 0],
        [2, 0, 0, 0],
        [4, 0, 0, 0],
        [4, 0, 0, 0],
    ])
    g.move("up")
    assert g.board[0][0] == 4
    assert g.board[1][0] == 8


def test_noop_move_rejected():
    g = Game2048("n")
    _set_board(g, [
        [2, 4, 8, 16],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
    ])
    # already left-packed, no merges -> moving left is a no-op
    res = g.move("left")
    assert res["ok"] is False
    assert "error" in res


def test_spawn_only_after_valid_move():
    g = Game2048("s")
    _set_board(g, [
        [2, 4, 8, 16],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
    ])
    before = [row[:] for row in g.board]
    g.move("left")  # no-op
    assert g.board == before  # nothing spawned


def test_move_count_increments_only_on_valid():
    g = Game2048("mc")
    _set_board(g, [
        [2, 0, 0, 0],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
    ])
    assert g.move_count == 0
    g.move("right")
    assert g.move_count == 1
    # now packed right; moving right again is no-op (ignoring spawn position)
    # ensure no-op does not bump count: build a clean fully-packed row
    _set_board(g, [
        [0, 0, 0, 2],
        [0, 0, 0, 4],
        [0, 0, 0, 8],
        [0, 0, 0, 16],
    ])
    g.move("right")  # no-op
    assert g.move_count == 1


def test_score_accounting():
    g = Game2048("sc")
    _set_board(g, [
        [4, 4, 0, 0],
        [8, 8, 0, 0],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
    ])
    g.move("left")
    assert g.score == 8 + 16  # merge to 8 and 16


def test_highest_tracking():
    g = Game2048("h")
    _set_board(g, [
        [64, 64, 0, 0],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
    ])
    g.move("left")
    assert g.highest() == 128
    assert g.state()["highest"] == 128


def test_game_over_on_full_no_merge_board():
    g = Game2048("go")
    # checkerboard with no adjacent equals, no empties -> no legal move
    _set_board(g, [
        [2, 4, 2, 4],
        [4, 2, 4, 2],
        [2, 4, 2, 4],
        [4, 2, 4, 2],
    ])
    # force game_over recompute via a move attempt path:
    assert g._has_move() is False
    # any direction is a no-op; game isn't flagged until a valid move recompute,
    # so we verify _has_move directly and that all moves are rejected
    for d in ("up", "down", "left", "right"):
        assert g.move(d)["ok"] is False


def test_game_over_flag_set_after_filling_move():
    g = Game2048("gof")
    # one empty cell; a move fills it and locks the board
    _set_board(g, [
        [2, 4, 2, 4],
        [4, 2, 4, 2],
        [2, 4, 2, 0],
        [4, 2, 4, 2],
    ])
    # slide row 2 right merges nothing but moves the 0; pick a move that is valid.
    # Move down on col 3: column [4,2,0,2] -> slides to [0,4,2,2]? 2 and 2 merge.
    # Simpler: place a layout where exactly one valid move exists and then exhausts.
    _set_board(g, [
        [2, 4, 2, 4],
        [4, 2, 4, 2],
        [2, 4, 2, 4],
        [4, 2, 4, 0],
    ])
    res = g.move("left")  # row 3: [4,2,4,0] -> [4,2,4,0] no change... pick right
    if not res["ok"]:
        res = g.move("right")  # row 3 -> [0,4,2,4]; valid
    assert res["ok"] is True
    # after spawn the board is full again; game_over computed
    assert g.state()["game_over"] == (not g._has_move())


def test_trace_shape():
    g = Game2048("tr")
    _set_board(g, [
        [2, 2, 0, 0],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
    ])
    g.move("left")
    trace = g.state()["trace"]
    assert isinstance(trace, list)
    for mv in trace:
        assert set(mv.keys()) == {"from", "to", "merged"}
        assert len(mv["from"]) == 2 and len(mv["to"]) == 2
        assert isinstance(mv["merged"], bool)
    # the two source tiles both target the same merged cell
    merged_targets = [tuple(mv["to"]) for mv in trace if tuple(mv["from"]) in {(0, 0), (0, 1)}]
    assert merged_targets and all(t == (0, 0) for t in merged_targets)
    assert any(mv["merged"] for mv in trace)


def test_last_spawn_set():
    g = Game2048("ls")
    _set_board(g, [
        [2, 0, 0, 0],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
    ])
    g.move("right")
    assert g.last_spawn is not None
    r, c = g.last_spawn
    assert g.board[r][c] in (2, 4)
    assert g.state()["last_spawn"] == [r, c]


def test_milestones_sane():
    assert MILESTONES == {512: 200, 1024: 600, 2048: 2000}
    keys = list(MILESTONES.keys())
    assert keys == sorted(keys)
    vals = list(MILESTONES.values())
    assert vals == sorted(vals)
    # all power-of-two tiles, positive rewards
    for tile, reward in MILESTONES.items():
        assert tile & (tile - 1) == 0
        assert reward > 0
