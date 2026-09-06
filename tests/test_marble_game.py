"""Tests for the Marble Race engine (utils/marble_game.py) — 3D physics version."""

import math

import pytest

from utils.marble_game import (MarbleRace, marble_payouts, generate_course, COURSE_TYPES,
                               STANDARD_COURSES, MEGA_COURSES, course_tier)
import utils.marble_game as mg


def _race(n=6, seed=1, course_type=None):
    r = MarbleRace([f"m{i}" for i in range(n)], seed=seed, course_type=course_type)
    r.simulate()
    return r


def _track(n=2, seed=1, course_type=None):
    """A built course WITHOUT running the physics — for the tests that are about
    the shape of the track rather than what the marbles do on it. A race is
    around a minute of simulated time now, so simulating one to look at
    ``pieces`` costs seconds per assertion for nothing."""
    return MarbleRace([f"m{i}" for i in range(n)], seed=seed, course_type=course_type)


# ── course generation ────────────────────────────────────────────────────────
@pytest.mark.parametrize("ctype", COURSE_TYPES)
def test_every_course_generates_descending_pieces(ctype):
    import random
    course = generate_course(random.Random(3), ctype)
    assert course["type"] == ctype
    pieces = course["pieces"]
    assert pieces and pieces[0]["kind"] == "tube"
    assert pieces[-1]["kind"] == "pool"          # every course ends in the water
    first = pieces[0]["path"][0]
    assert pieces[-1]["y_water"] < first[1]      # net descent (ends lower than it starts)


def test_funnel_courses_have_a_funnel():
    assert any(p["kind"] == "funnel" for p in _track(course_type="bowl").pieces)
    assert any(p["kind"] == "funnel" for p in _track(course_type="gauntlet").pieces)


@pytest.mark.parametrize("ctype", COURSE_TYPES)
def test_every_course_forks_into_rejoining_routes(ctype):
    """Each course splits at least once, and both halves of every split lead
    back to the same piece — a branch that dead-ends would strand marbles."""
    pieces = _track(seed=3, course_type=ctype).pieces
    forks = [p for p in pieces if p.get("branch")]
    assert forks, "course has no fork"
    by_merge = {}
    for p in forks:
        by_merge.setdefault(tuple(p["next"]), set()).add(p["branch"])
    for merge, tags in by_merge.items():
        assert tags == {"a", "b"}                # both routes exist
        assert len(merge) == 1                   # and they rejoin at one piece


def _bores(piece):
    """(point, bore radius) samples along a piece."""
    if piece["kind"] == "tube":
        r0, r1 = piece["r"], piece.get("r2", piece["r"])
        n = len(piece["path"])
        return [(q, r0 + (r1 - r0) * (i / max(1, n - 1))) for i, q in enumerate(piece["path"])]
    if piece["kind"] == "funnel":
        return [([piece["cx"], piece["y_top"], piece["cz"]], piece["r_top"])]
    return [([piece["cx"], piece["y_water"], piece["cz"]], piece["r"])]


# Widest bore any two samples can have between them (the pool's r plus a wide
# chamber's), so two overlapping samples always land in neighbouring grid cells.
_CELL = 24.0


@pytest.mark.parametrize("ctype", COURSE_TYPES)
def test_track_never_passes_through_itself(ctype):
    """A turn rate is degrees per METRE, so an over-cranked one wraps the chute
    around an axis thinner than its own bore and the course renders as a solid
    lump. Anything far apart along the course must be far apart in space too.

    Bucketed into a uniform grid rather than compared pairwise: the courses are
    long enough now that the all-pairs version took minutes per course, and a
    slow guard is one that ends up skipped."""
    pieces = _track(seed=7, course_type=ctype).pieces
    sibs = {}
    for i, p in enumerate(pieces):
        if p.get("branch"):
            sibs.setdefault(tuple(p["next"]), []).append(i)
    paired = {tuple(sorted(g)) for g in sibs.values() if len(g) == 2}

    flat = []
    for pi, p in enumerate(pieces):
        s = _bores(p)
        for si, (q, rad) in enumerate(s):
            flat.append((pi, si, q, rad, si / max(1, len(s) - 1)))

    grid: dict[tuple[int, int, int], list[int]] = {}
    for fi, (_, _, q, _, _) in enumerate(flat):
        grid.setdefault((int(q[0] // _CELL), int(q[1] // _CELL), int(q[2] // _CELL)), []).append(fi)

    for fi, (pi, si, a, ra, fa) in enumerate(flat):
        cx, cy, cz = int(a[0] // _CELL), int(a[1] // _CELL), int(a[2] // _CELL)
        for gx in (cx - 1, cx, cx + 1):
            for gy in (cy - 1, cy, cy + 1):
                for gz in (cz - 1, cz, cz + 1):
                    for fj in grid.get((gx, gy, gz), ()):
                        if fj - fi < 14:          # same ordering rule as before
                            continue
                        pj, sj, b, rb, fb = flat[fj]
                        if pi == pj and abs(si - sj) < 14:
                            continue
                        if pj in pieces[pi]["next"] or pi in pieces[pj]["next"]:
                            continue                      # joined on purpose
                        if tuple(sorted((pi, pj))) in paired and not (0.25 < fa < 0.75):
                            continue                      # forks share both ends
                        gap = math.dist(a, b) - (ra + rb)
                        assert gap > 0, f"{ctype}: pieces {pi}/{pj} interpenetrate by {-gap:.1f}m"


@pytest.mark.parametrize("ctype", COURSE_TYPES)
def test_finish_complex_is_built_in_clear_ground(ctype):
    """The line has to be somewhere you can see it decided — not buried in the
    middle of the track it just came down."""
    r = _track(seed=7, course_type=ctype)
    fi = r.finish_pi
    fin = [s for i, p in enumerate(r.pieces) if i >= fi for s in _bores(p)]
    rest = [s for i, p in enumerate(r.pieces) if i < fi - 1 for s in _bores(p)]
    clear = min(math.dist(a, b) - (ra + rb) for a, ra in fin for b, rb in rest)
    assert clear > 10.0, f"{ctype}: finish is only {clear:.1f}m clear of the course"


def test_turn_rates_are_clamped_to_a_buildable_radius():
    b = mg._Builder(__import__("random").Random(0))
    assert b._yaw_rate(60.0) == mg.MAX_YAW_RATE
    assert b._yaw_rate(-60.0) == -mg.MAX_YAW_RATE
    assert b._yaw_rate(3.0) == 3.0
    # the clamp has to keep the turn radius wider than the bore it's turning
    radius = 180.0 / (math.pi * mg.MAX_YAW_RATE)
    assert radius > mg.TUBE_R * 2.0


def test_pieces_form_a_connected_graph_with_no_dead_ends():
    for ct in COURSE_TYPES:
        pieces = _track(seed=6, course_type=ct).pieces
        reached = {0}
        stack = [0]
        while stack:
            for nxt in pieces[stack.pop()]["next"]:
                if nxt not in reached:
                    reached.add(nxt)
                    stack.append(nxt)
        assert reached == set(range(len(pieces))), f"{ct}: unreachable pieces"
        ends = [i for i, p in enumerate(pieces) if not p["next"]]
        assert ends == [len(pieces) - 1]          # only the pool is a dead end


# ── simulation ───────────────────────────────────────────────────────────────
@pytest.mark.parametrize("ctype", COURSE_TYPES)
def test_every_marble_gets_down_the_course(ctype):
    """One simulation per course, asserting everything the physics owes us.

    Deliberately ONE race rather than a test each for finishing, ranking,
    bounding and the pool: a mega course is ~2 minutes of simulated racing, so
    re-running it per assertion cost more than the whole rest of the suite."""
    r = _race(n=10, seed=5, course_type=ctype)

    assert all(m.finished for m in r.marbles)          # nobody stuck / lost to the void
    assert set(r.finish_order) == {f"m{i}" for i in range(10)}
    assert len(set(r.finish_order)) == 10              # no ties
    assert 4.0 < r.duration < mg.MAX_RACE_SECONDS      # finishes in a sane time

    for flat in r.paths().values():
        assert all(abs(c) < 1400 for c in flat)        # nothing flew off to infinity

    pool_i = len(r.pieces) - 1
    assert r.pieces[pool_i]["kind"] == "pool"
    pool = r.pieces[pool_i]
    for m in r.marbles:                                # settled in the water, not the rim
        assert m.pi == pool_i, f"{ctype}: not everyone made the pool"
        assert math.hypot(m.pos[0] - pool["cx"], m.pos[2] - pool["cz"]) <= pool["r"]
        assert m.pos[1] < pool["y_water"] + 1.0


def test_a_mega_race_lasts_about_twice_a_standard_one():
    """The tiers exist to be different lengths; if they converge the split is a
    lie in the course picker. Measured to the LAST marble over the line — the
    settling time in the pool afterwards isn't racing."""
    def last_cross(ct):
        r = _race(n=6, seed=3, course_type=ct)
        return max(t for t in r.finish_times().values() if t > 0)

    std = last_cross("drops")
    mega = last_cross("spiral")
    assert 30.0 < std < 75.0, f"standard drifted to {std:.0f}s"
    assert 90.0 < mega < 150.0, f"mega drifted to {mega:.0f}s"
    assert mega > std * 1.6


def test_courses_do_not_sprawl_off_the_map():
    """The courses got ~2.5x longer, and the whole point of buying that length
    with helixes and shafts rather than straights is that the world stays a
    tower instead of a snake. This is the guard on that: a course that starts
    growing sideways again trips here long before it trips the camera."""
    for ct in COURSE_TYPES:
        for seed in range(6):
            r = _track(seed=seed, course_type=ct)
            far = 0.0
            for p in r.pieces:
                pts = (p["path"] if p["kind"] == "tube"
                       else [[p["cx"], p.get("y_water", p.get("y_hole", 0.0)), p["cz"]]])
                for q in pts:
                    far = max(far, max(abs(c) for c in q))
            cap = 1100 if course_tier(ct) == "mega" else 700
            assert far < cap, f"{ct} seed {seed}: course reaches {far:.0f}m from the start"


def test_paths_cover_every_marble_and_frame():
    r = _race(n=5, seed=2, course_type="drops")
    paths = r.paths()
    assert set(paths) == {f"m{i}" for i in range(5)}
    fc = r.frame_count()
    for flat in paths.values():
        assert len(flat) == fc * 3


def test_finishers_settle_spread_not_clipping():
    # the catch run-out should leave marbles resting ~a diameter apart, not piled
    r = _race(n=8, seed=4, course_type="drops")
    last = r.frames[-1]
    pos = [last[i:i + 3] for i in range(0, len(last), 3)]
    worst = min(math.dist(a, b) for i, a in enumerate(pos) for b in pos[i + 1:])
    assert worst > 2 * mg.BALL_R - 0.15


def test_same_seed_deterministic_different_seed_varies():
    a = _race(n=6, seed=11, course_type="twist")
    b = _race(n=6, seed=11, course_type="twist")
    assert a.finish_order == b.finish_order
    assert a.paths() == b.paths()
    winners = {_race(n=6, seed=s, course_type="twist").finish_order[0] for s in range(6)}
    assert len(winners) > 1


def test_course_geometry_shape():
    r = _track(seed=1, course_type="bowl")
    geo = r.course_geometry()
    assert geo["type"] in COURSE_TYPES
    assert geo["radius"] > 0 and geo["tube_r"] > 0 and geo["fps"] > 0
    kinds = {p["kind"] for p in geo["pieces"]}
    assert kinds <= {"tube", "funnel", "pool"}
    for p in geo["pieces"]:
        if p["kind"] == "tube":
            assert all(len(pt) == 3 for pt in p["path"])
            assert isinstance(p["next"], list)
        elif p["kind"] == "funnel":
            assert {"cx", "cz", "y_top", "y_hole", "r_top", "r_hole"} <= set(p)
        else:
            assert {"cx", "cz", "r", "y_water", "y_rim", "y_floor"} <= set(p)
    # the client needs these to build the finish gate and call the race live
    assert geo["finish_point"] and geo["finish_normal"]
    assert 0 <= geo["finish_pi"] < len(geo["pieces"])


def test_finish_times_line_up_with_the_finish_order():
    r = _race(n=6, seed=8, course_type="drops")
    ft = r.finish_times()
    assert set(ft) == set(r.finish_order)
    assert all(t > 0 for t in ft.values())
    ordered = [ft[pid] for pid in r.finish_order]
    assert ordered == sorted(ordered)          # 1st crossed first, and so on
    assert max(ordered) <= r.duration


def test_marbles_get_real_air_time_off_the_jumps():
    """A jump is only a jump if the marbles actually leave the track."""
    r = MarbleRace([f"m{i}" for i in range(4)], seed=2, course_type="cascade")
    airborne = 0
    for _ in range(int(12.0 / mg.SIM_DT)):
        r._step(mg.SIM_DT, 0.0)
        airborne += sum(1 for m in r.marbles if m.airborne)
    assert airborne * mg.SIM_DT / 4 > 1.5      # >1.5s of flight per marble


# ── payouts ──────────────────────────────────────────────────────────────────
def test_payouts_two_or_three_players_only_first_doubles():
    res = marble_payouts(["a", "b", "c"], {"a": 100, "b": 100, "c": 100})
    assert res["a"] == {"place": 1, "multiplier": 2, "payout": 200, "net": 100}
    assert res["b"]["payout"] == 0 and res["b"]["net"] == -100
    assert res["c"]["payout"] == 0


def test_payouts_four_plus_first_triples_second_doubles():
    res = marble_payouts(["a", "b", "c", "d", "e"], {p: 50 for p in "abcde"})
    assert res["a"] == {"place": 1, "multiplier": 3, "payout": 150, "net": 100}
    assert res["b"] == {"place": 2, "multiplier": 2, "payout": 100, "net": 50}
    assert res["c"]["payout"] == 0 and res["e"]["payout"] == 0


def test_payouts_respect_each_players_own_wager():
    res = marble_payouts(["rich", "poor"], {"rich": 1000, "poor": 1})
    assert res["rich"]["payout"] == 2000
    assert res["poor"]["payout"] == 0


def test_zero_wager_is_free_to_play():
    res = marble_payouts(["a", "b", "c", "d"], {p: 0 for p in "abcd"})
    assert all(v["payout"] == 0 and v["net"] == 0 for v in res.values())


def test_course_tiers_partition_every_course():
    """Both tiers are in the random pool, so a course missing from one of these
    lists would still be raced — just never labelled."""
    assert set(STANDARD_COURSES) | set(MEGA_COURSES) == set(COURSE_TYPES)
    assert not set(STANDARD_COURSES) & set(MEGA_COURSES)
    assert all(course_tier(c) == "standard" for c in STANDARD_COURSES)
    assert all(course_tier(c) == "mega" for c in MEGA_COURSES)


def test_mega_races_record_at_a_lower_rate():
    """A mega race is twice as long; recording it at the standard rate would
    double the one-shot payload the client has to swallow before playback."""
    std = MarbleRace(["a", "b"], seed=1, course_type="drops")
    mega = MarbleRace(["a", "b"], seed=1, course_type="spiral")
    assert std.course_geometry()["fps"] == mg.RENDER_FPS
    assert mega.course_geometry()["fps"] == mg.MEGA_RENDER_FPS < mg.RENDER_FPS
    assert std.course_geometry()["tier"] == "standard"
    assert mega.course_geometry()["tier"] == "mega"
