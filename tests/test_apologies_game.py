"""Tests for the Apologies (Sorry!-style) engine in utils/apologies_game.py."""

import random

import pytest

from utils.apologies_game import (
    ApologiesGame,
    CARD_COUNTS,
    DECK_SIZE,
    HOME_ENTRY,
    PAWNS,
    SAFETY,
    SLIDES,
    START_EXIT,
    TRACK,
    _forward,
)


def two_player_game(seed: int = 7) -> ApologiesGame:
    game = ApologiesGame(rng=random.Random(seed))
    game.seat("a", "Alice", 1)
    game.seat("b", "Bob", 2)
    game.start()
    return game


def track(idx: int) -> dict:
    return {"zone": "track", "idx": idx}


def safety(idx: int) -> dict:
    return {"zone": "safety", "idx": idx}


def start() -> dict:
    return {"zone": "start", "idx": 0}


def stage(game: ApologiesGame, pid: str, card: str, **pawns) -> dict:
    """Force a specific board + card, bypassing the deck. Returns the seat."""
    seat = game.get(pid)
    game.turn = pid
    game.card = card
    game._extra_turn = card == "2"  # mirror what draw() would have set
    for who, positions in pawns.items():
        target = game.get(who)
        for i, pos in enumerate(positions):
            target["pawns"][i] = dict(pos)
    return seat


def move_ids(game: ApologiesGame, pid: str) -> list[str]:
    seat = game.get(pid)
    return [m["id"] for m in game._enumerate(seat, game.card)]


# ── board + deck ────────────────────────────────────────────────────────
def test_the_deck_is_the_classic_45_card_sorry_deck():
    assert DECK_SIZE == 45
    assert CARD_COUNTS["1"] == 5
    assert all(count == 4 for card, count in CARD_COUNTS.items() if card != "1")


def test_each_colour_gets_its_own_quadrant_and_two_slides():
    assert len(START_EXIT) == 4 and len(set(START_EXIT)) == 4
    assert len(SLIDES) == 8
    per_colour = {}
    for slide in SLIDES.values():
        per_colour.setdefault(slide["colour"], []).append(slide)
    assert sorted(per_colour) == [0, 1, 2, 3]
    assert all(len(v) == 2 for v in per_colour.values())
    # A slide never wraps onto another colour's chute start.
    starts = set(SLIDES)
    for slide in SLIDES.values():
        assert not (set(slide["path"][1:]) & starts)


def test_a_pawn_travels_exactly_64_steps_from_start_to_home():
    for colour in range(4):
        origin = track(START_EXIT[colour])
        assert _forward(colour, origin, 58) == track(HOME_ENTRY[colour])
        assert _forward(colour, origin, 59) == safety(0)
        assert _forward(colour, origin, 63) == safety(SAFETY - 1)
        assert _forward(colour, origin, 64) == {"zone": "home", "idx": 0}


def test_home_needs_an_exact_count():
    # One step past Home is an illegal move, not a capped one.
    assert _forward(0, safety(4), 1) == {"zone": "home", "idx": 0}
    assert _forward(0, safety(4), 2) is None
    assert _forward(0, safety(0), 5) == {"zone": "home", "idx": 0}
    assert _forward(0, safety(0), 6) is None


def test_two_players_sit_in_opposite_quadrants():
    game = two_player_game()
    assert sorted(p["colour"] for p in game.players) == [0, 2]


def test_a_four_player_table_uses_every_colour():
    game = ApologiesGame(rng=random.Random(1))
    for i in range(4):
        game.seat(f"p{i}", f"P{i}", i)
    assert game.start()["ok"]
    assert sorted(p["colour"] for p in game.players) == [0, 1, 2, 3]


def test_a_fifth_player_cannot_sit_down():
    game = ApologiesGame(rng=random.Random(1))
    for i in range(4):
        assert game.seat(f"p{i}", f"P{i}", i)["ok"]
    assert game.seat("p4", "P4", 4)["ok"] is False


def test_a_lone_player_cannot_start():
    game = ApologiesGame(rng=random.Random(1))
    game.seat("a", "Alice", 1)
    assert game.start()["ok"] is False


# ── movement + bumping ──────────────────────────────────────────────────
def test_leaving_start_bumps_an_opponent_camped_on_the_exit():
    game = two_player_game()
    a, b = game.get("a"), game.get("b")
    stage(game, "a", "1",
          a=[start(), start(), start(), start()],
          b=[track(START_EXIT[a["colour"]]), start(), start(), start()])
    assert game.play("a", "start:0")["ok"]
    assert a["pawns"][0] == track(START_EXIT[a["colour"]])
    assert b["pawns"][0] == start()
    assert a["bumps"] == 1


def test_landing_on_your_own_pawn_is_illegal():
    game = two_player_game()
    a = game.get("a")
    stage(game, "a", "3", a=[track(10), track(13), start(), start()])
    assert "fwd:0:3" not in move_ids(game, "a")  # 10 + 3 = 13, own pawn
    assert "fwd:1:3" in move_ids(game, "a")


def test_pawns_never_block_a_move_they_are_only_passed_over():
    game = two_player_game()
    stage(game, "a", "3", a=[track(10), track(11), start(), start()])
    # Pawn 0 passes straight over pawn 1 at 11 and lands on 13.
    assert game.play("a", "fwd:0:3")["ok"]
    assert game.get("a")["pawns"][0] == track(13)


def test_a_slide_carries_you_and_sweeps_everyone_standing_on_it():
    game = two_player_game()
    a, b = game.get("a"), game.get("b")
    chute = SLIDES[31]  # colour 2's chute: 31 -> 34
    assert chute["colour"] == 2 and a["colour"] == 0
    stage(game, "a", "1",
          a=[track(30), track(32), start(), start()],
          b=[track(33), start(), start(), start()])
    assert game.play("a", "fwd:0:1")["ok"]
    assert a["pawns"][0] == track(chute["end"])
    assert a["pawns"][1] == start()   # your own pawn is swept too — the real rule
    assert b["pawns"][0] == start()
    assert a["bumps"] == 1            # only the opponent's pawn counts as a bump


def test_you_never_slide_on_your_own_colour():
    game = two_player_game()
    b = game.get("b")
    assert SLIDES[31]["colour"] == b["colour"] == 2
    stage(game, "b", "1", b=[track(30), start(), start(), start()])
    assert game.play("b", "fwd:0:1")["ok"]
    assert b["pawns"][0] == track(31)


def test_only_the_first_square_of_a_chute_triggers_it():
    game = two_player_game()
    a = game.get("a")
    stage(game, "a", "1", a=[track(31), start(), start(), start()])
    assert game.play("a", "fwd:0:1")["ok"]
    assert a["pawns"][0] == track(32)  # landed mid-chute, no slide


# ── backward cards ──────────────────────────────────────────────────────
def test_four_moves_backward_and_wraps_around_zero():
    game = two_player_game()
    a = game.get("a")
    stage(game, "a", "4", a=[track(2), start(), start(), start()])
    assert game.play("a", "back:0:4")["ok"]
    assert a["pawns"][0] == track(58)


def test_backing_up_past_your_own_start_is_the_classic_shortcut():
    game = two_player_game()
    a = game.get("a")
    colour = a["colour"]
    stage(game, "a", "4", a=[track(START_EXIT[colour]), start(), start(), start()])
    assert game.play("a", "back:0:4")["ok"]
    landed = a["pawns"][0]
    # From there Home is only a handful of steps away, not another lap.
    assert _forward(colour, landed, 8) == {"zone": "home", "idx": 0}


def test_ten_offers_both_forward_ten_and_back_one():
    game = two_player_game()
    stage(game, "a", "10", a=[track(10), start(), start(), start()])
    ids = move_ids(game, "a")
    assert "fwd:0:10" in ids
    assert "back:0:1" in ids


def test_a_pawn_in_safety_never_moves_backward():
    game = two_player_game()
    stage(game, "a", "4", a=[safety(2), start(), start(), start()])
    assert move_ids(game, "a") == []


def test_a_pawn_in_start_cannot_be_moved_by_an_ordinary_card():
    game = two_player_game()
    stage(game, "a", "5", a=[start(), start(), start(), start()])
    assert move_ids(game, "a") == []


# ── Sorry! and the 11-swap ──────────────────────────────────────────────
def test_sorry_needs_a_pawn_in_start_and_an_opponent_on_the_track():
    game = two_player_game()
    a, b = game.get("a"), game.get("b")
    stage(game, "a", "sorry",
          a=[start(), track(10), start(), start()],
          b=[track(20), start(), start(), start()])
    assert game.play("a", "sorry:0:b:0")["ok"]
    assert a["pawns"][0] == track(20)
    assert b["pawns"][0] == start()
    assert a["bumps"] == 1


def test_sorry_is_dead_with_no_pawn_in_start():
    game = two_player_game()
    stage(game, "a", "sorry",
          a=[track(1), track(10), track(20), track(30)],
          b=[track(40), start(), start(), start()])
    assert move_ids(game, "a") == []


def test_sorry_cannot_reach_a_pawn_sheltering_in_safety_or_start():
    game = two_player_game()
    stage(game, "a", "sorry",
          a=[start(), start(), start(), start()],
          b=[safety(1), start(), start(), start()])
    assert move_ids(game, "a") == []


def test_eleven_swaps_two_track_pawns():
    game = two_player_game()
    a, b = game.get("a"), game.get("b")
    stage(game, "a", "11",
          a=[track(10), start(), start(), start()],
          b=[track(20), start(), start(), start()])
    assert game.play("a", "swap:0:b:0")["ok"]
    assert a["pawns"][0] == track(20)
    assert b["pawns"][0] == track(10)


def test_eleven_cannot_swap_with_a_pawn_in_safety():
    game = two_player_game()
    stage(game, "a", "11",
          a=[track(10), start(), start(), start()],
          b=[safety(0), start(), start(), start()])
    ids = move_ids(game, "a")
    assert not any(i.startswith("swap:") for i in ids)
    assert "fwd:0:11" in ids  # the plain move is still there


def test_eleven_never_offers_a_swap_with_yourself():
    game = two_player_game()
    stage(game, "a", "11",
          a=[track(10), track(12), start(), start()],
          b=[start(), start(), start(), start()])
    assert not any(i.startswith("swap:") for i in move_ids(game, "a"))


# ── the 7-split ─────────────────────────────────────────────────────────
def test_seven_can_be_split_between_two_pawns():
    game = two_player_game()
    a = game.get("a")
    stage(game, "a", "7", a=[track(10), track(40), start(), start()])
    splits = [i for i in move_ids(game, "a") if i.startswith("split:")]
    assert splits
    assert game.play("a", "split:0:3:1:4")["ok"]
    assert a["pawns"][0] == track(13)
    assert a["pawns"][1] == track(44)


def test_half_of_a_split_can_land_you_on_a_chute():
    game = two_player_game()
    a = game.get("a")
    assert SLIDES[24]["colour"] == 1 and a["colour"] == 0
    stage(game, "a", "7", a=[track(10), track(20), start(), start()])
    assert game.play("a", "split:0:3:1:4")["ok"]
    assert a["pawns"][1] == track(SLIDES[24]["end"])


def test_every_split_adds_up_to_seven():
    game = two_player_game()
    stage(game, "a", "7", a=[track(10), track(20), track(30), track(40)])
    seat = game.get("a")
    for move in game._enumerate(seat, "7"):
        if move["kind"] == "split":
            assert move["steps"] + move["steps_b"] == 7
            assert move["steps"] >= 1 and move["steps_b"] >= 1
            assert move["pawn"] != move["pawn_b"]


def test_a_split_needs_two_movable_pawns():
    game = two_player_game()
    stage(game, "a", "7", a=[track(10), start(), start(), start()])
    ids = move_ids(game, "a")
    assert "fwd:0:7" in ids
    assert not any(i.startswith("split:") for i in ids)


def test_a_split_that_would_overshoot_home_is_not_offered():
    game = two_player_game()
    # safety(4) is one step from Home, so only a 1 is playable for that pawn.
    stage(game, "a", "7", a=[safety(4), track(20), start(), start()])
    for move_id in move_ids(game, "a"):
        if move_id.startswith("split:"):
            _, pawn, steps, pawn_b, steps_b = move_id.split(":")
            if pawn == "0":
                assert steps == "1"
            if pawn_b == "0":
                assert steps_b == "1"


# ── turn flow ───────────────────────────────────────────────────────────
def test_an_unplayable_card_forfeits_the_turn():
    game = two_player_game()
    game._deck = ["5"]
    turn = game.turn
    for seat in game.players:
        seat["pawns"] = [start() for _ in range(PAWNS)]
    result = game.draw(turn)
    assert result["ok"] and result["forfeit"] is True
    assert game.card is None
    assert game.turn != turn


def test_a_two_grants_another_draw():
    game = two_player_game()
    a = game.get("a")
    stage(game, "a", "2", a=[start(), start(), start(), start()])
    assert game.play("a", "start:0")["ok"]
    assert game.turn == "a"
    assert game.card is None  # they draw again


def test_an_unplayable_two_still_grants_another_draw():
    game = two_player_game()
    game.turn = "a"
    game._deck = ["2"]
    for seat in game.players:
        seat["pawns"] = [track(50 + i) for i in range(PAWNS)]
    game.get("a")["pawns"] = [safety(4)] * PAWNS  # a 2 overshoots Home for all
    result = game.draw("a")
    assert result["forfeit"] is True
    assert game.turn == "a"


def test_you_cannot_draw_twice_or_play_out_of_turn():
    game = two_player_game()
    game.turn = "a"
    game._deck = ["1"]
    game.get("a")["pawns"] = [track(10), start(), start(), start()]
    drawn = game.draw("a")
    assert drawn["ok"] and drawn["forfeit"] is False
    assert game.draw("a")["ok"] is False   # already holding a card
    assert game.draw("b")["ok"] is False   # not your turn
    assert game.play("b", "fwd:0:1")["ok"] is False


def test_a_client_cannot_invent_a_move():
    game = two_player_game()
    stage(game, "a", "1", a=[start(), start(), start(), start()])
    assert game.play("a", "fwd:0:40")["ok"] is False
    assert game.play("a", "sorry:0:b:0")["ok"] is False
    assert game.get("a")["pawns"][0] == start()


def test_only_the_player_to_act_is_offered_moves():
    game = two_player_game()
    stage(game, "a", "1", a=[track(10), start(), start(), start()])
    assert game.state_for("a")["your_moves"]
    assert game.state_for("b")["your_moves"] == []
    assert game.state_for("b")["your_turn"] is False


# ── winning + leaving ───────────────────────────────────────────────────
def test_getting_all_four_pawns_home_wins():
    game = two_player_game()
    home = {"zone": "home", "idx": 0}
    stage(game, "a", "1", a=[home, home, home, safety(4)])
    result = game.play("a", "fwd:3:1")
    assert result["gameover"] is True
    assert game.phase == "gameover"
    assert game.winner == "a"
    assert game.result()["winner_uid"] == 1


def test_a_short_table_needs_fewer_pawns_home_to_win():
    game = ApologiesGame(rng=random.Random(5), pawns=2)
    game.seat("a", "Alice", 1)
    game.seat("b", "Bob", 2)
    game.start()
    assert all(len(p["pawns"]) == 2 for p in game.players)
    assert game.board_geometry()["pawns"] == 2
    home = {"zone": "home", "idx": 0}
    stage(game, "a", "1", a=[home, safety(4)])
    assert game.play("a", "fwd:1:1")["gameover"] is True
    assert game.winner == "a"


def test_the_pawn_count_is_clamped_to_a_sane_range():
    assert ApologiesGame(pawns=99).pawns == PAWNS
    assert ApologiesGame(pawns=0).pawns == 2
    assert ApologiesGame().pawns == PAWNS  # classic default


@pytest.mark.parametrize("pawn_count", [2, 3])
def test_short_tables_finish_sooner_than_the_classic_game(pawn_count):
    def median_moves(pawns: int) -> float:
        lengths = []
        for seed in range(15):
            game = ApologiesGame(rng=random.Random(seed), pawns=pawns)
            for i in range(3):
                game.seat(f"p{i}", f"P{i}", i + 1)
            game.start()
            for _ in range(4000):
                if game.phase != "playing":
                    break
                game.auto_play()
            assert game.phase == "gameover"
            lengths.append(game.turns_taken)
        lengths.sort()
        return lengths[len(lengths) // 2]

    assert median_moves(pawn_count) < median_moves(PAWNS)


def test_result_is_none_until_someone_wins():
    game = two_player_game()
    assert game.result() is None


def test_leaving_mid_game_hands_the_win_to_the_last_player_standing():
    game = two_player_game()
    game.remove("a")
    assert game.phase == "gameover"
    assert game.winner == "b"


def test_a_four_player_game_carries_on_after_one_player_leaves():
    game = ApologiesGame(rng=random.Random(3))
    for i in range(4):
        game.seat(f"p{i}", f"P{i}", i)
    game.start()
    leaver = game.turn
    game.remove(leaver)
    assert game.phase == "playing"
    assert game.turn != leaver
    assert len(game.active) == 3
    # A departed player is never handed the turn again.
    for _ in range(30):
        game.auto_play()
        if game.phase != "playing":
            break
        assert game.turn != leaver


def test_leaving_before_the_start_just_frees_the_seat():
    game = ApologiesGame(rng=random.Random(1))
    game.seat("a", "Alice", 1)
    game.seat("b", "Bob", 2)
    assert game.remove("a")["ok"]
    assert len(game.players) == 1
    assert game.phase == "waiting"


# ── auto-play (the turn-timer backstop) ─────────────────────────────────
def test_auto_play_takes_the_pawn_home_over_a_longer_move():
    game = two_player_game()
    a = game.get("a")
    stage(game, "a", "1", a=[safety(4), track(10), start(), start()])
    game.auto_play()
    assert a["pawns"][0] == {"zone": "home", "idx": 0}


def test_auto_play_draws_for_a_player_who_has_not_drawn():
    game = two_player_game()
    turn = game.turn
    for seat in game.players:
        seat["pawns"] = [track(seat["colour"] * 15 + 5), start(), start(), start()]
    assert game.card is None
    result = game.auto_play()
    assert result["ok"] and result["auto"] is True
    assert game.turn != turn or game.card is None


# ── invariants under fuzzing ────────────────────────────────────────────
def _assert_board_is_sane(game: ApologiesGame) -> None:
    occupied = set()
    for seat in game.players:
        assert len(seat["pawns"]) == PAWNS
        for pawn in seat["pawns"]:
            assert pawn["zone"] in ("start", "track", "safety", "home")
            if pawn["zone"] == "track":
                assert 0 <= pawn["idx"] < TRACK
                key = ("track", pawn["idx"])
            elif pawn["zone"] == "safety":
                assert 0 <= pawn["idx"] < SAFETY
                key = ("safety", seat["colour"], pawn["idx"])
            else:
                continue  # Start and Home hold any number of pawns
            assert key not in occupied, f"two pawns share {key}"
            occupied.add(key)


@pytest.mark.parametrize("seed", range(12))
@pytest.mark.parametrize("count", [2, 3, 4])
def test_random_games_always_finish_with_a_sane_board(seed, count):
    game = ApologiesGame(rng=random.Random(seed * 100 + count))
    for i in range(count):
        game.seat(f"p{i}", f"P{i}", i + 1)
    game.start()
    for _ in range(4000):
        if game.phase != "playing":
            break
        result = game.auto_play()
        assert result["ok"], result
        _assert_board_is_sane(game)
    assert game.phase == "gameover", "auto-played game never terminated"
    winner = game.get(game.winner)
    assert game.home_count(winner) == PAWNS or len(game.active) == 1


@pytest.mark.parametrize("seed", range(6))
def test_the_deck_reshuffles_forever(seed):
    game = ApologiesGame(rng=random.Random(seed))
    drawn = [game._draw_card() for _ in range(DECK_SIZE * 3)]
    assert len(drawn) == DECK_SIZE * 3
    assert set(drawn) == set(CARD_COUNTS)


def test_every_offered_move_previews_where_the_pawn_ends_up():
    game = two_player_game()
    stage(game, "a", "7", a=[track(10), track(40), start(), start()])
    for move in game._enumerate(game.get("a"), "7"):
        effects = move["effects"]
        assert effects["dest"], move["id"]
        for entry in effects["dest"]:
            assert entry["pos"]["zone"] in ("track", "safety", "home")


def test_a_preview_shows_the_landing_square_after_the_slide_not_before():
    game = two_player_game()
    a = game.get("a")
    stage(game, "a", "1",
          a=[track(30), start(), start(), start()],
          b=[track(33), start(), start(), start()])
    move = next(m for m in game._enumerate(a, "1") if m["id"] == "fwd:0:1")
    assert move["effects"]["slide"] is True
    assert move["effects"]["dest"][0]["pos"] == track(SLIDES[31]["end"])
    assert any(bump["pid"] == "b" for bump in move["effects"]["bumps"])


def test_a_preview_warns_that_a_slide_sweeps_your_own_pawn_too():
    game = two_player_game()
    a = game.get("a")
    stage(game, "a", "1", a=[track(30), track(32), start(), start()])
    move = next(m for m in game._enumerate(a, "1") if m["id"] == "fwd:0:1")
    assert any(bump["mine"] for bump in move["effects"]["bumps"])


def test_previewing_a_move_never_changes_the_board():
    game = two_player_game()
    stage(game, "a", "7",
          a=[track(10), track(20), track(30), start()],
          b=[track(33), track(24), start(), start()])
    before = game._snapshot()
    game._enumerate(game.get("a"), "7")
    after = game._snapshot()
    assert before == after


def test_state_for_is_json_shaped():
    import json

    game = two_player_game()
    game.draw(game.turn)
    payload = json.dumps(game.state_for(game.turn))
    assert '"players"' in payload
    assert json.dumps(game.board_geometry())
