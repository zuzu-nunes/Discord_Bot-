"""Room/money tests for the Apologies table in cogs/activity_api.py.

The rules engine is covered by tests/test_apologies_game.py; this file is only
about the things the cog owns — antes, the pot, settling, forfeits, the turn
clock and the lobby reset.
"""

from utils.apologies_game import ApologiesGame

from tests.test_activity_api import make_cog


def setup_room(cog, *, players=3, stake=100, paid=True, pawns=4):
    """Build an Apologies room sitting in the lobby with `players` seated."""
    game = ApologiesGame(pawns=pawns)
    seats, conns = {}, {}
    for i in range(1, players + 1):
        pid = f"ap{i}"
        game.seat(pid, f"P{i}", i)
        seats[pid] = {"uid": i, "name": f"P{i}", "paid": paid}
        conns[pid] = {"ws": None, "uid": i, "name": f"P{i}"}
    cog.ap_room = {
        "game": game, "pawn_count": pawns, "stake": stake,
        "pot": stake * players if paid else 0,
        "conns": conns, "seats": seats,
        "settled": False, "settle_info": {}, "forfeited": set(),
        "turn_deadline": None, "turn_task": None, "turn_key": None,
    }
    return cog.ap_room


def finish_with_winner(room, pid):
    """Force the seated player `pid` to have won."""
    game = room["game"]
    seat = game.get(pid)
    seat["pawns"] = [{"zone": "home", "idx": 0} for _ in range(game.pawns)]
    game._finish(seat)


# ── buy-ins ─────────────────────────────────────────────────────────────
async def test_collect_buyins_charges_unpaid_and_builds_the_pot():
    cog, lb = make_cog({1: 1000, 2: 1000, 3: 1000})
    setup_room(cog, players=3, paid=False)

    res = await cog._ap_collect_buyins()

    assert res["ok"]
    assert cog.ap_room["pot"] == 300
    assert all(s["paid"] for s in cog.ap_room["seats"].values())
    assert lb.server_leaderboard.balances[1] == 900


async def test_collect_buyins_rolls_back_when_one_player_cannot_cover():
    cog, lb = make_cog({1: 1000, 2: 1000, 3: 20})
    setup_room(cog, players=3, paid=False)

    res = await cog._ap_collect_buyins()

    assert not res["ok"]
    assert lb.server_leaderboard.balances[1] == 1000  # nobody left part-charged
    assert lb.server_leaderboard.balances[3] == 20
    assert cog.ap_room["pot"] == 0
    assert all(not s["paid"] for s in cog.ap_room["seats"].values())


async def test_collect_buyins_refuses_a_one_player_table_before_charging():
    cog, lb = make_cog({1: 1000})
    setup_room(cog, players=1, paid=False)

    res = await cog._ap_collect_buyins()

    assert not res["ok"]
    assert "2 players" in res["error"]
    assert lb.server_leaderboard.balances[1] == 1000


async def test_collect_buyins_does_not_recharge_a_paid_table():
    cog, lb = make_cog({1: 1000, 2: 1000})
    setup_room(cog, players=2, paid=True)
    pot = cog.ap_room["pot"]

    res = await cog._ap_collect_buyins()

    assert res["ok"]
    assert cog.ap_room["pot"] == pot
    assert lb.server_leaderboard.balances[1] == 1000


# ── settling ────────────────────────────────────────────────────────────
async def test_the_winner_takes_the_whole_pot():
    cog, lb = make_cog({1: 900, 2: 900, 3: 900})
    room = setup_room(cog, players=3)
    room["game"].start()
    finish_with_winner(room, "ap2")

    await cog._ap_settle()

    assert room["settled"] is True
    assert lb.server_leaderboard.balances[2] == 900 + 300  # pot credited
    assert lb.server_leaderboard.balances[1] == 900        # ante already taken
    nets = {c["user_id"]: c["amount_delta"] for c in lb.audit_calls}
    assert nets == {1: -100, 2: 200, 3: -100}
    outcomes = {c["user_id"]: c["outcome"] for c in lb.audit_calls}
    assert outcomes == {1: "loss", 2: "win", 3: "loss"}
    assert all(c["game_key"] == "apologies" for c in lb.audit_calls)


async def test_settling_is_idempotent():
    cog, lb = make_cog({1: 900, 2: 900})
    room = setup_room(cog, players=2)
    room["game"].start()
    finish_with_winner(room, "ap1")

    await cog._ap_settle()
    await cog._ap_settle()

    assert lb.server_leaderboard.balances[1] == 900 + 200
    assert len(lb.audit_calls) == 2  # one per seat, not two rounds of payouts


async def test_an_unfinished_game_does_not_settle():
    cog, lb = make_cog({1: 900, 2: 900})
    room = setup_room(cog, players=2)
    room["game"].start()

    await cog._ap_settle()

    assert room["settled"] is False
    assert lb.audit_calls == []


async def test_an_aborted_game_hands_every_ante_back():
    cog, lb = make_cog({1: 900, 2: 900, 3: 900})
    room = setup_room(cog, players=3)
    room["game"].start()

    await cog._ap_settle(aborted=True)

    assert room["settled"] is True
    for uid in (1, 2, 3):
        assert lb.server_leaderboard.balances[uid] == 1000
    assert {c["amount_delta"] for c in lb.audit_calls} == {0}
    assert {c["outcome"] for c in lb.audit_calls} == {"push"}


async def test_a_forfeited_player_is_not_paid_again_at_settle():
    cog, lb = make_cog({1: 900, 2: 900, 3: 900})
    room = setup_room(cog, players=3)
    room["game"].start()

    await cog._party_forfeit(room, "apologies", room["seats"]["ap3"])
    finish_with_winner(room, "ap1")
    await cog._ap_settle()

    assert lb.server_leaderboard.balances[3] == 900          # stake stays lost
    assert lb.server_leaderboard.balances[1] == 900 + 300    # winner still gets it all
    forfeits = [c for c in lb.audit_calls if c["outcome"] == "forfeit"]
    assert len(forfeits) == 1 and forfeits[0]["user_id"] == 3
    # ...and exactly one audit line per player overall.
    assert sorted(c["user_id"] for c in lb.audit_calls) == [1, 2, 3]


async def test_a_walkover_after_everyone_else_leaves_pays_the_survivor():
    cog, lb = make_cog({1: 900, 2: 900})
    room = setup_room(cog, players=2)
    room["game"].start()

    room["game"].remove("ap2")            # the engine hands ap1 the win
    await cog._ap_settle()

    assert room["game"].winner == "ap1"
    assert lb.server_leaderboard.balances[1] == 900 + 200


# ── lobby ───────────────────────────────────────────────────────────────
async def test_back_to_lobby_resets_the_game_and_unpays_everyone():
    cog, _ = make_cog({1: 900, 2: 900, 3: 900})
    room = setup_room(cog, players=3)
    room["game"].start()
    finish_with_winner(room, "ap1")
    await cog._ap_settle()

    res = await cog._ap_back_to_lobby()

    assert res["ok"]
    assert room["pot"] == 0
    assert room["settled"] is False
    assert room["game"].phase == "waiting"
    assert room["game"].winner is None
    assert len(room["seats"]) == 3
    assert all(not s["paid"] for s in room["seats"].values())


async def test_back_to_lobby_refuses_mid_game():
    cog, _ = make_cog({1: 900, 2: 900})
    room = setup_room(cog, players=2)
    room["game"].start()

    res = await cog._ap_back_to_lobby()

    assert not res["ok"]


async def test_back_to_lobby_keeps_the_chosen_pawn_count():
    cog, _ = make_cog({1: 900, 2: 900})
    room = setup_room(cog, players=2, pawns=2)
    room["game"].start()
    finish_with_winner(room, "ap1")
    await cog._ap_settle()

    await cog._ap_back_to_lobby()

    assert room["game"].pawns == 2
    assert all(len(p["pawns"]) == 2 for p in room["game"].players)


# ── host controls ───────────────────────────────────────────────────────
def test_only_the_host_can_change_the_pawn_count():
    cog, _ = make_cog({1: 900, 2: 900})
    setup_room(cog, players=2)

    assert cog._ap_set_pawns("ap2", 3)["ok"] is False
    assert cog._ap_set_pawns("ap1", 3)["ok"] is True
    assert cog.ap_room["game"].pawns == 3


def test_changing_the_pawn_count_keeps_everyone_seated():
    cog, _ = make_cog({1: 900, 2: 900, 3: 900})
    setup_room(cog, players=3)

    cog._ap_set_pawns("ap1", 2)

    game = cog.ap_room["game"]
    assert [p["pid"] for p in game.players] == ["ap1", "ap2", "ap3"]
    assert [p["name"] for p in game.players] == ["P1", "P2", "P3"]
    assert all(len(p["pawns"]) == 2 for p in game.players)


def test_the_pawn_count_is_locked_once_the_game_starts():
    cog, _ = make_cog({1: 900, 2: 900})
    room = setup_room(cog, players=2)
    room["game"].start()

    assert cog._ap_set_pawns("ap1", 2)["ok"] is False


def test_a_junk_pawn_count_is_rejected():
    cog, _ = make_cog({1: 900, 2: 900})
    setup_room(cog, players=2)

    for bad in (0, 1, 5, "lots", None):
        assert cog._ap_set_pawns("ap1", bad)["ok"] is False
    assert cog.ap_room["game"].pawns == 4


# ── turn clock ──────────────────────────────────────────────────────────
def test_the_turn_key_covers_draw_and_play_as_one_turn():
    from cogs.activity_api import ActivityAPI

    game = ApologiesGame(pawns=2)
    game.seat("ap1", "P1", 1)
    game.seat("ap2", "P2", 2)
    game.start()
    # Force a playable card, so the draw can't forfeit and pass the turn on.
    game._deck = ["1"]
    game.get(game.turn)["pawns"][0] = {"zone": "track", "idx": 10}

    before = ActivityAPI._ap_turn_key(game)
    drawn = game.draw(game.turn)
    assert drawn["ok"] and drawn["forfeit"] is False
    # Drawing must NOT restart the clock — it's the same player's turn.
    assert ActivityAPI._ap_turn_key(game) == before


def test_the_turn_key_changes_once_the_turn_is_over():
    from cogs.activity_api import ActivityAPI

    game = ApologiesGame(pawns=2)
    game.seat("ap1", "P1", 1)
    game.seat("ap2", "P2", 2)
    game.start()
    before = ActivityAPI._ap_turn_key(game)
    for _ in range(40):
        game.auto_play()
        if ActivityAPI._ap_turn_key(game) != before:
            break
    assert ActivityAPI._ap_turn_key(game) != before


def test_arming_the_clock_is_a_no_op_when_nobody_is_playing():
    cog, _ = make_cog({1: 900, 2: 900})
    room = setup_room(cog, players=2)          # still in the lobby

    cog._ap_arm_turn_timer()

    assert room["turn_deadline"] is None
    assert room["turn_task"] is None


# ── end-to-end over a real WebSocket ────────────────────────────────────
# The rest of this file drives the room helpers directly (the house style), but
# the join path moves money before any helper runs — capacity, the ante, and
# the refund on a full table all live inside the socket handler — so it gets
# covered for real.
from tests.test_activity_api import SECRET, make_client  # noqa: E402

AUTH = {"Authorization": f"Bearer {SECRET}"}


async def connect_player(client, uid, name, stake=100):
    ws = await client.ws_connect("/ws/apologies", headers=AUTH)
    await ws.send_json({"type": "join", "user_id": uid, "name": name, "stake": stake})
    return ws


async def test_joining_charges_the_ante_and_seats_you():
    cog, lb = make_cog({1: 1000})
    client = await make_client(cog)
    try:
        ws = await connect_player(client, 1, "Alice")
        st = await ws.receive_json()

        assert st["type"] == "state"
        assert st["phase"] == "waiting"
        assert [p["name"] for p in st["players"]] == ["Alice"]
        assert st["pot"] == 100
        assert st["can_start"] is False          # needs a second player
        assert st["host_pid"] == st["you"]
        assert lb.server_leaderboard.balances[1] == 900
        await ws.close()
    finally:
        await client.close()


async def test_a_broke_player_is_turned_away_without_a_seat():
    cog, lb = make_cog({1: 10})
    client = await make_client(cog)
    try:
        ws = await connect_player(client, 1, "Skint")
        msg = await ws.receive_json()

        assert msg["type"] == "error"
        assert "Insufficient" in msg["error"]
        assert lb.server_leaderboard.balances[1] == 10
        assert cog.ap_room is None
        await ws.close()
    finally:
        await client.close()


async def test_a_second_player_matches_the_hosts_stake():
    cog, lb = make_cog({1: 1000, 2: 1000})
    client = await make_client(cog)
    try:
        host = await connect_player(client, 1, "Alice", stake=250)
        await host.receive_json()
        # Bob asks for a different stake; the table's stake wins.
        guest = await connect_player(client, 2, "Bob", stake=999)
        st = await guest.receive_json()

        assert st["stake"] == 250
        assert st["pot"] == 500
        assert st["can_start"] is True
        assert lb.server_leaderboard.balances[2] == 750
        await host.close()
        await guest.close()
    finally:
        await client.close()


async def test_leaving_the_lobby_refunds_the_ante():
    cog, lb = make_cog({1: 1000, 2: 1000})
    client = await make_client(cog)
    try:
        host = await connect_player(client, 1, "Alice")
        await host.receive_json()
        guest = await connect_player(client, 2, "Bob")
        await guest.receive_json()
        await host.receive_json()          # host sees Bob arrive

        await guest.send_json({"type": "leave"})
        await guest.close()
        st = await host.receive_json()     # host sees Bob go

        assert lb.server_leaderboard.balances[2] == 1000   # ante handed back
        assert st["pot"] == 100
        assert [p["name"] for p in st["players"]] == ["Alice"]
        await host.close()
    finally:
        await client.close()


async def test_a_fifth_player_cannot_squeeze_in_and_is_not_charged():
    cog, lb = make_cog({i: 1000 for i in range(1, 6)})
    client = await make_client(cog)
    try:
        seated = []
        for uid in range(1, 5):
            ws = await connect_player(client, uid, f"P{uid}")
            await ws.receive_json()
            seated.append(ws)

        latecomer = await connect_player(client, 5, "P5")
        msg = await latecomer.receive_json()

        assert msg["type"] == "error"
        assert lb.server_leaderboard.balances[5] == 1000
        assert len(cog.ap_room["seats"]) == 4
        await latecomer.close()
        for ws in seated:
            await ws.close()
    finally:
        await client.close()


async def test_a_full_turn_plays_over_the_socket():
    cog, _ = make_cog({1: 1000, 2: 1000})
    client = await make_client(cog)
    try:
        host = await connect_player(client, 1, "Alice")
        await host.receive_json()
        guest = await connect_player(client, 2, "Bob")
        await guest.receive_json()
        await host.receive_json()

        await host.send_json({"type": "start"})
        st = await host.receive_json()
        assert st["phase"] == "playing"
        assert st["turn"] is not None
        assert st["turn_deadline"] is not None

        # Drive whoever is on move through one draw + one play.
        socket = host if st["turn"] == st["you"] else guest
        if socket is guest:
            st = await guest.receive_json()
        assert st["your_turn"] is True and st["needs_draw"] is True

        # Force a playable card so the draw can't forfeit.
        cog.ap_room["game"]._deck = ["1"]
        cog.ap_room["game"].get(st["turn"])["pawns"][0] = {"zone": "track", "idx": 10}
        await socket.send_json({"type": "draw"})
        st = await socket.receive_json()
        assert st["card"] == "1"
        assert st["your_moves"], "a playable card must offer moves"

        move_id = st["your_moves"][0]["id"]
        await socket.send_json({"type": "play", "move": move_id})
        st = await socket.receive_json()
        assert st["turns_taken"] == 1

        await host.close()
        await guest.close()
    finally:
        await client.close()


async def test_the_server_refuses_a_move_the_client_made_up():
    cog, _ = make_cog({1: 1000, 2: 1000})
    client = await make_client(cog)
    try:
        host = await connect_player(client, 1, "Alice")
        await host.receive_json()
        guest = await connect_player(client, 2, "Bob")
        await guest.receive_json()
        await host.receive_json()
        await host.send_json({"type": "start"})
        st = await host.receive_json()
        socket = host if st["turn"] == st["you"] else guest
        if socket is guest:
            await guest.receive_json()

        await socket.send_json({"type": "play", "move": "fwd:0:59"})
        msg = await socket.receive_json()

        assert msg["type"] == "error"
        await host.close()
        await guest.close()
    finally:
        await client.close()


async def expect_error(ws, limit=4):
    """Read frames until the error arrives.

    A rejected action sends the error AND still re-broadcasts state, so the
    acting client gets two frames; reading only one leaves the next assertion
    looking at a stale frame.
    """
    for _ in range(limit):
        msg = await ws.receive_json()
        if msg.get("type") == "error":
            return msg
    raise AssertionError("no error frame arrived")


async def expect_state(ws, check, limit=6):
    """Read frames until a state frame satisfies `check`.

    Every action broadcasts to every seat, so a socket can have several stale
    frames queued ahead of the one you care about.
    """
    for _ in range(limit):
        msg = await ws.receive_json()
        if msg.get("type") == "state" and check(msg):
            return msg
    raise AssertionError("expected state never arrived")


async def test_only_the_host_can_start_or_resize_the_table():
    cog, _ = make_cog({1: 1000, 2: 1000})
    client = await make_client(cog)
    try:
        host = await connect_player(client, 1, "Alice")
        await host.receive_json()
        guest = await connect_player(client, 2, "Bob")
        await guest.receive_json()
        await host.receive_json()

        await guest.send_json({"type": "pawns", "count": 2})
        assert "host" in (await expect_error(guest))["error"]
        assert cog.ap_room["game"].pawns == 4

        await guest.send_json({"type": "start"})
        assert "host" in (await expect_error(guest))["error"]
        assert cog.ap_room["game"].phase == "waiting"

        # The host can do both. Every rejected guest action also broadcast a
        # state frame to the host, so wait for the frame that shows the change
        # rather than assuming the next one is it.
        await host.send_json({"type": "pawns", "count": 2})
        await expect_state(host, lambda st: st["pawn_count"] == 2)
        assert cog.ap_room["game"].pawns == 2

        await host.send_json({"type": "start"})
        await expect_state(host, lambda st: st["phase"] == "playing")

        await host.close()
        await guest.close()
    finally:
        await client.close()
