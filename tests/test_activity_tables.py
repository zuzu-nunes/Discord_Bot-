"""Tests for the shared multiplayer blackjack tables (cogs/activity_api.py).

The tables ride the casino-floor WS room: state lives in room["tables"], is
advanced by _floor_tables_step (called from _floor_loop) and the per-table view
rides the floor snapshot. These tests drive the handlers/state machine directly
against the fake Leaderboard cog — same pattern as the floor/strip tests in
tests/test_activity_api.py.
"""

import time

from tests.test_activity_api import RecordWS, make_cog

TID = "blackjack2"


def _seed_floor(cog, conns=None):
    cog.floor_room = {"conns": conns or {}, "loop": None,
                      "strippers": cog._seed_strippers(), "tables": {}}
    return cog.floor_room


def _floor_with_players(cog, *uids):
    """Seed a floor room with one connection per uid (pid = p<uid>)."""
    conns = {}
    wss = {}
    for uid in uids:
        ws = RecordWS()
        pid = f"p{uid}"
        conns[pid] = {"ws": ws, "uid": uid, "name": f"user{uid}",
                      "look": {}, "pose": {}}
        wss[pid] = ws
    room = _seed_floor(cog, conns)
    return room, wss


def _expire(t):
    """Force the current phase timer to be past due."""
    t["ends_at"] = time.time() - 0.1


async def _sit_and_bet(cog, room, wss, bets):
    """Sit + bet each (pid, amount); returns the table dict."""
    for pid, amount in bets:
        await cog._floor_table_sit(pid, wss[pid], TID)
        if amount:
            await cog._floor_table_bet(pid, wss[pid], amount)
    return room["tables"][TID]


def _card(spec):
    """"K♠" → {"rank": "K", "suit": "♠"} (rank may be two chars, e.g. "10♦")."""
    return {"rank": spec[:-1], "suit": spec[-1]}


def _stack_shoe(t, dealer, *hands):
    """Force the next deal's cards instead of leaving them to the shuffle.

    _table_deal draws dealer[0], dealer[1], then two cards for each betting seat
    in join order, and _table_draw pops off the END of the shoe — so the stack
    goes in reversed. Padded past TABLE_SHOE_RESHUFFLE (52) because a short shoe
    makes _table_deal throw the whole thing away and reshuffle.

    Without this the deal is random, and a hand that happens to come out a
    natural auto-stands: two naturals leave nobody to act, so the table skips
    'acting' entirely and the dealer draws. That is a real code path, but it
    turned up roughly once in 400 runs as a failure in a test about something
    else. Now each path is pinned by its own deterministic deal.
    """
    order = [*dealer, *(c for hand in hands for c in hand)]
    filler = [{"rank": "2", "suit": "♠"} for _ in range(60)]
    t["shoe"] = filler + [_card(c) for c in reversed(order)]


# ── Sitting ──────────────────────────────────────────────────────────────────

async def test_sit_creates_table_and_seat():
    cog, _ = make_cog(balances={1: 5000})
    room, wss = _floor_with_players(cog, 1)
    await cog._floor_table_sit("p1", wss["p1"], TID)
    t = room["tables"][TID]
    assert list(t["seats"]) == ["p1"]
    assert t["state"] == "betting" and t["ends_at"] is None
    assert wss["p1"].sent[-1] == {"type": "table_ok", "action": "sit", "table": TID}


async def test_sit_unknown_table_rejected():
    cog, _ = make_cog(balances={1: 5000})
    room, wss = _floor_with_players(cog, 1)
    await cog._floor_table_sit("p1", wss["p1"], "poker")
    assert wss["p1"].sent[-1]["type"] == "table_no"
    assert wss["p1"].sent[-1]["reason"] == "unknown_table"
    assert not room["tables"]


async def test_sit_one_table_per_player():
    cog, _ = make_cog(balances={1: 5000})
    room, wss = _floor_with_players(cog, 1)
    await cog._floor_table_sit("p1", wss["p1"], TID)
    await cog._floor_table_sit("p1", wss["p1"], "nug_t0_0")
    assert wss["p1"].sent[-1] == {"type": "table_no", "reason": "already_seated"}
    assert "nug_t0_0" not in room["tables"]
    # Re-sitting the SAME table is idempotent.
    await cog._floor_table_sit("p1", wss["p1"], TID)
    assert wss["p1"].sent[-1]["type"] == "table_ok"
    assert list(room["tables"][TID]["seats"]) == ["p1"]


async def test_sit_table_full_at_five():
    uids = [1, 2, 3, 4, 5, 6]
    cog, _ = make_cog(balances={u: 5000 for u in uids})
    room, wss = _floor_with_players(cog, *uids)
    for u in uids[:5]:
        await cog._floor_table_sit(f"p{u}", wss[f"p{u}"], TID)
    await cog._floor_table_sit("p6", wss["p6"], TID)
    assert wss["p6"].sent[-1] == {"type": "table_no", "reason": "table_full"}
    assert len(room["tables"][TID]["seats"]) == 5


# ── Betting + deal ───────────────────────────────────────────────────────────

async def test_bet_debits_and_arms_window():
    cog, lb = make_cog(balances={1: 5000})
    room, wss = _floor_with_players(cog, 1)
    t = await _sit_and_bet(cog, room, wss, [("p1", 500)])
    assert lb.server_leaderboard.balances[1] == 4500  # debited at bet time
    assert t["seats"]["p1"]["bet"] == 500
    assert t["ends_at"] is not None  # first bet armed the 12s window
    ok = wss["p1"].sent[-1]
    assert ok["type"] == "table_ok" and ok["action"] == "bet" and ok["new_balance"] == 4500
    # One bet per round.
    await cog._floor_table_bet("p1", wss["p1"], 100)
    assert wss["p1"].sent[-1] == {"type": "table_no", "reason": "already_bet"}
    assert lb.server_leaderboard.balances[1] == 4500


async def test_bet_insufficient_funds_rejected():
    cog, lb = make_cog(balances={1: 100})
    room, wss = _floor_with_players(cog, 1)
    t = await _sit_and_bet(cog, room, wss, [("p1", 500)])
    assert wss["p1"].sent[-1] == {"type": "table_no", "reason": "funds"}
    assert lb.server_leaderboard.balances[1] == 100
    assert t["seats"]["p1"]["bet"] == 0 and t["ends_at"] is None


async def test_bet_clamped_to_range():
    cog, lb = make_cog(balances={1: 5_000_000})
    room, wss = _floor_with_players(cog, 1)
    await cog._floor_table_sit("p1", wss["p1"], TID)
    for bad in (0, -5, 1_000_001, "nope", None):
        await cog._floor_table_bet("p1", wss["p1"], bad)
        assert wss["p1"].sent[-1] == {"type": "table_no", "reason": "bad_amount"}
    assert lb.server_leaderboard.balances[1] == 5_000_000


async def test_deal_reaches_acting_with_hidden_hole_card():
    cog, _ = make_cog(balances={1: 5000, 2: 5000})
    room, wss = _floor_with_players(cog, 1, 2)
    t = await _sit_and_bet(cog, room, wss, [("p1", 100), ("p2", 200)])
    # Two live hands, no naturals, so the table must reach 'acting' every run.
    _stack_shoe(t, ["9♠", "7♥"], ["10♣", "6♦"], ["9♦", "5♣"])
    _expire(t)
    cog._floor_tables_step(room)
    assert t["state"] == "acting"
    assert len(t["dealer"]) == 2
    assert all(len(s["cards"]) == 2 for s in t["seats"].values())
    assert not any(s["done"] for s in t["seats"].values())
    # Turn order == seat join order.
    assert t["turn"] == "p1"
    # The snapshot view hides the hole card + dealer score while players act.
    view = cog._floor_snapshot("p1")["tables"][TID]
    assert view["state"] == "acting"
    assert view["dealer"][0] == {"rank": "9", "suit": "♠"}  # up card is public…
    assert view["dealer"][1] == {"rank": "?", "suit": "?"}  # …the hole card is not
    assert view["dealer_score"] is None
    seat_view = view["seats"][0]
    assert {"pid", "name", "bet", "cards", "score", "done", "result", "net"} <= set(seat_view)
    assert seat_view["score"] == 16


async def test_deal_where_everyone_has_a_natural_skips_to_the_dealer():
    """Naturals auto-stand, so a table where every betting hand has one has
    nobody left to act — _table_advance_turn must fall straight through to the
    dealer phase rather than parking on a seat that can't move."""
    cog, _ = make_cog(balances={1: 5000, 2: 5000})
    room, wss = _floor_with_players(cog, 1, 2)
    t = await _sit_and_bet(cog, room, wss, [("p1", 100), ("p2", 200)])
    _stack_shoe(t, ["9♠", "7♥"], ["A♠", "K♠"], ["A♥", "Q♥"])
    _expire(t)
    cog._floor_tables_step(room)
    assert t["state"] == "dealer"
    assert t["turn"] is None
    assert all(s["done"] for s in t["seats"].values())
    # The dealer still plays out its 16 to at least 17.
    assert len(t["dealer"]) >= 3
    # Past the acting phase, the hole card and the dealer's score are public.
    view = cog._floor_snapshot("p1")["tables"][TID]
    assert view["state"] == "dealer"
    assert view["dealer"][1] == {"rank": "7", "suit": "♥"}
    assert view["dealer_score"] >= 17
    # Both naturals get paid 3:2 when the round settles.
    jobs = cog._table_results(t)
    assert [s["result"] for s in t["seats"].values()] == ["blackjack", "blackjack"]
    assert sorted(j["net"] for j in jobs) == [150, 300]


async def test_betting_window_without_bets_rearms():
    cog, _ = make_cog(balances={1: 5000})
    room, wss = _floor_with_players(cog, 1)
    t = await _sit_and_bet(cog, room, wss, [("p1", 0)])  # seated, no bet
    t["ends_at"] = time.time() - 0.1  # shouldn't happen, but must not ghost-deal
    cog._floor_tables_step(room)
    assert t["state"] == "betting" and t["ends_at"] is None and t["dealer"] == []


# ── Acting ───────────────────────────────────────────────────────────────────

def _force_acting(t, hands, dealer=None):
    """Pin a deterministic acting state: hands = {pid: [cards]}."""
    t["state"] = "acting"
    t["dealer"] = dealer or [{"rank": "10", "suit": "♠"}, {"rank": "6", "suit": "♥"}]
    for pid, cards in hands.items():
        s = t["seats"][pid]
        s["cards"] = list(cards)
        s["done"] = False
    t["turn"] = next(iter(hands))
    t["ends_at"] = time.time() + 20.0


async def test_stand_advances_turn_then_dealer():
    cog, _ = make_cog(balances={1: 5000, 2: 5000})
    room, wss = _floor_with_players(cog, 1, 2)
    t = await _sit_and_bet(cog, room, wss, [("p1", 100), ("p2", 100)])
    _force_acting(t, {
        "p1": [{"rank": "10", "suit": "♠"}, {"rank": "9", "suit": "♥"}],
        "p2": [{"rank": "10", "suit": "♦"}, {"rank": "8", "suit": "♣"}],
    })
    await cog._floor_table_act("p1", wss["p1"], "stand")
    assert t["turn"] == "p2" and t["state"] == "acting"
    # Acting out of turn is rejected.
    await cog._floor_table_act("p1", wss["p1"], "hit")
    assert wss["p1"].sent[-1] == {"type": "table_no", "reason": "not_your_turn"}
    await cog._floor_table_act("p2", wss["p2"], "stand")
    assert t["state"] == "dealer" and t["turn"] is None
    from utils.casino_logic.cards import calculate_bj_score
    assert calculate_bj_score(t["dealer"]) >= 17  # dealer drew to 17+


async def test_turn_timeout_auto_stands():
    cog, _ = make_cog(balances={1: 5000, 2: 5000})
    room, wss = _floor_with_players(cog, 1, 2)
    t = await _sit_and_bet(cog, room, wss, [("p1", 100), ("p2", 100)])
    _force_acting(t, {
        "p1": [{"rank": "10", "suit": "♠"}, {"rank": "9", "suit": "♥"}],
        "p2": [{"rank": "10", "suit": "♦"}, {"rank": "8", "suit": "♣"}],
    })
    _expire(t)
    cog._floor_tables_step(room)  # p1 timed out → auto-stand
    assert t["seats"]["p1"]["done"] is True
    assert t["turn"] == "p2" and t["state"] == "acting"


async def test_hit_draws_and_busts_end_turn():
    cog, _ = make_cog(balances={1: 5000})
    room, wss = _floor_with_players(cog, 1)
    t = await _sit_and_bet(cog, room, wss, [("p1", 100)])
    _force_acting(t, {"p1": [{"rank": "10", "suit": "♠"}, {"rank": "5", "suit": "♥"}]})
    t["shoe"] = [{"rank": "K", "suit": "♦"}]  # rigged: hit busts (25)
    await cog._floor_table_act("p1", wss["p1"], "hit")
    assert len(t["seats"]["p1"]["cards"]) == 3
    assert t["seats"]["p1"]["done"] is True
    assert t["state"] == "dealer"  # nobody left to act


async def test_double_debits_extra_and_ends_turn():
    cog, lb = make_cog(balances={1: 5000})
    room, wss = _floor_with_players(cog, 1)
    t = await _sit_and_bet(cog, room, wss, [("p1", 300)])
    assert lb.server_leaderboard.balances[1] == 4700
    _force_acting(t, {"p1": [{"rank": "5", "suit": "♠"}, {"rank": "6", "suit": "♥"}]})
    await cog._floor_table_act("p1", wss["p1"], "double")
    seat = t["seats"]["p1"]
    assert lb.server_leaderboard.balances[1] == 4400  # extra 300 debited
    assert seat["bet"] == 600 and seat["doubled"] is True
    assert len(seat["cards"]) == 3 and seat["done"] is True
    assert t["state"] == "dealer"


async def test_double_rejected_after_hit_or_broke():
    cog, lb = make_cog(balances={1: 350})
    room, wss = _floor_with_players(cog, 1)
    t = await _sit_and_bet(cog, room, wss, [("p1", 300)])
    _force_acting(t, {"p1": [{"rank": "2", "suit": "♠"}, {"rank": "3", "suit": "♥"},
                             {"rank": "4", "suit": "♦"}]})  # 3 cards — no double
    await cog._floor_table_act("p1", wss["p1"], "double")
    assert wss["p1"].sent[-1] == {"type": "table_no", "reason": "cannot_double"}
    _force_acting(t, {"p1": [{"rank": "5", "suit": "♠"}, {"rank": "6", "suit": "♥"}]})
    await cog._floor_table_act("p1", wss["p1"], "double")  # only 50 left — can't cover
    assert wss["p1"].sent[-1] == {"type": "table_no", "reason": "funds"}
    assert lb.server_leaderboard.balances[1] == 50


# ── Payout + settlement ──────────────────────────────────────────────────────

async def test_payout_settles_and_returns_to_betting():
    cog, lb = make_cog(balances={1: 5000, 2: 5000, 3: 5000})
    room, wss = _floor_with_players(cog, 1, 2, 3)
    t = await _sit_and_bet(cog, room, wss, [("p1", 100), ("p2", 100), ("p3", 100)])
    # Deterministic showdown vs dealer 19: p1 wins (20), p2 loses (18), p3 pushes (19).
    t["state"] = "dealer"
    t["dealer"] = [{"rank": "10", "suit": "♠"}, {"rank": "9", "suit": "♥"}]
    t["seats"]["p1"]["cards"] = [{"rank": "10", "suit": "♦"}, {"rank": "10", "suit": "♣"}]
    t["seats"]["p2"]["cards"] = [{"rank": "10", "suit": "♥"}, {"rank": "8", "suit": "♠"}]
    t["seats"]["p3"]["cards"] = [{"rank": "10", "suit": "♣"}, {"rank": "9", "suit": "♦"}]
    for s in t["seats"].values():
        s["done"] = True
    _expire(t)
    jobs = cog._floor_tables_step(room)
    assert t["state"] == "payout"
    assert {j["pid"]: j["net"] for j in jobs} == {"p1": 100, "p2": -100, "p3": 0}
    assert t["seats"]["p1"]["result"] == "win" and t["seats"]["p2"]["result"] == "loss"
    assert t["seats"]["p3"]["result"] == "push"
    # The payout view reveals the dealer's hand + score.
    view = cog._floor_table_view(t)
    assert view["dealer_score"] == 19 and view["dealer"][1]["rank"] == "9"

    await cog._floor_tables_settle(jobs)
    # committed(100) + net credited back: win 5100, loss 4900, push 5000.
    assert lb.server_leaderboard.balances[1] == 5100
    assert lb.server_leaderboard.balances[2] == 4900
    assert lb.server_leaderboard.balances[3] == 5000
    audits = [c for c in lb.audit_calls if c["game_key"] == "visualblackjack"]
    assert len(audits) == 3
    assert {c["outcome"] for c in audits} == {"win", "loss", "push"}
    assert sorted(c["amount_delta"] for c in audits) == [-100, 0, 100]
    assert [g for (_, g, _) in lb.server_leaderboard.game_results] == ["visualblackjack"] * 3

    # Payout window expires → fresh betting round, seats persist, hands cleared.
    _expire(t)
    cog._floor_tables_step(room)
    assert t["state"] == "betting" and t["ends_at"] is None
    assert set(t["seats"]) == {"p1", "p2", "p3"}
    assert all(s["bet"] == 0 and s["cards"] == [] and s["result"] is None
               for s in t["seats"].values())


async def test_natural_blackjack_pays_three_to_two():
    cog, lb = make_cog(balances={1: 5000})
    room, wss = _floor_with_players(cog, 1)
    t = await _sit_and_bet(cog, room, wss, [("p1", 200)])
    t["state"] = "dealer"
    t["dealer"] = [{"rank": "10", "suit": "♠"}, {"rank": "9", "suit": "♥"}]
    t["seats"]["p1"]["cards"] = [{"rank": "A", "suit": "♦"}, {"rank": "K", "suit": "♣"}]
    t["seats"]["p1"]["done"] = True
    _expire(t)
    jobs = cog._floor_tables_step(room)
    assert jobs[0]["net"] == 300  # 3:2 on 200
    assert t["seats"]["p1"]["result"] == "blackjack"
    await cog._floor_tables_settle(jobs)
    assert lb.server_leaderboard.balances[1] == 5300


# ── Leave / disconnect cleanup ───────────────────────────────────────────────

async def test_leave_during_betting_refunds():
    cog, lb = make_cog(balances={1: 5000, 2: 5000})
    room, wss = _floor_with_players(cog, 1, 2)
    await _sit_and_bet(cog, room, wss, [("p1", 400), ("p2", 100)])
    assert lb.server_leaderboard.balances[1] == 4600
    await cog._floor_table_leave("p1", wss["p1"])
    assert lb.server_leaderboard.balances[1] == 5000  # undealt bet refunded
    assert "p1" not in room["tables"][TID]["seats"]
    assert wss["p1"].sent[-1] == {"type": "table_ok", "action": "leave"}


async def test_disconnect_mid_hand_parks_seat_and_settles():
    cog, lb = make_cog(balances={1: 5000, 2: 5000})
    room, wss = _floor_with_players(cog, 1, 2)
    t = await _sit_and_bet(cog, room, wss, [("p1", 100), ("p2", 100)])
    _force_acting(t, {
        "p1": [{"rank": "10", "suit": "♠"}, {"rank": "10", "suit": "♥"}],  # 20 vs dealer 19 → win
        "p2": [{"rank": "10", "suit": "♦"}, {"rank": "8", "suit": "♣"}],
    })
    # p1 drops mid-hand (their turn): seat parks (auto-stand), turn advances.
    refunds = cog._floor_table_drop(room, "p1")
    assert refunds == []  # dealt hand — no refund; it settles at payout
    seat = t["seats"]["p1"]
    assert seat["left"] is True and seat["done"] is True
    assert t["turn"] == "p2"
    await cog._floor_table_act("p2", wss["p2"], "stand")
    assert t["state"] == "dealer"
    t["dealer"] = [{"rank": "10", "suit": "♠"}, {"rank": "9", "suit": "♥"}]  # pin 19
    _expire(t)
    jobs = cog._floor_tables_step(room)
    await cog._floor_tables_settle(jobs)
    assert lb.server_leaderboard.balances[1] == 5100  # the leaver's win still paid
    # Round reset removes the parked seat; the stayer keeps theirs.
    _expire(t)
    cog._floor_tables_step(room)
    assert set(t["seats"]) == {"p2"}


async def test_disconnect_last_seat_removes_table():
    cog, _ = make_cog(balances={1: 5000})
    room, wss = _floor_with_players(cog, 1)
    await cog._floor_table_sit("p1", wss["p1"], TID)
    cog._floor_table_drop(room, "p1")
    assert TID not in room["tables"]
    assert "tables" not in cog._floor_snapshot("p1")  # empty tables omitted


async def test_room_teardown_refunds_unsettled_stakes():
    cog, lb = make_cog(balances={1: 5000})
    room, wss = _floor_with_players(cog, 1)
    t = await _sit_and_bet(cog, room, wss, [("p1", 250)])
    _force_acting(t, {"p1": [{"rank": "5", "suit": "♠"}, {"rank": "6", "suit": "♥"}]})
    refunds = cog._floor_tables_abandon(room)
    assert refunds == [{"uid": 1, "amount": 250, "name": "user1"}]
    for job in refunds:
        await cog._floor_table_refund(job)
    assert lb.server_leaderboard.balances[1] == 5000


# ── Snapshot view ────────────────────────────────────────────────────────────

async def test_snapshot_carries_table_views():
    cog, _ = make_cog(balances={1: 5000, 2: 5000})
    room, wss = _floor_with_players(cog, 1, 2)
    await _sit_and_bet(cog, room, wss, [("p1", 100), ("p2", 0)])
    snap = cog._floor_snapshot("p2")
    view = snap["tables"][TID]
    assert view["state"] == "betting" and view["ends_in"] is not None
    assert [s["pid"] for s in view["seats"]] == ["p1", "p2"]
    assert view["seats"][0]["bet"] == 100 and view["seats"][1]["bet"] == 0
    assert view["dealer"] == [] and view["dealer_score"] is None


async def test_shoe_is_four_decks_and_reshuffles():
    cog, _ = make_cog(balances={1: 5000})
    room, wss = _floor_with_players(cog, 1)
    t = await _sit_and_bet(cog, room, wss, [("p1", 100)])
    assert len(t["shoe"]) == 4 * 52
    t["shoe"] = t["shoe"][:20]  # under the 52-card reshuffle floor
    _expire(t)
    cog._floor_tables_step(room)  # deal reshuffles a fresh shoe first
    assert t["state"] in ("acting", "dealer")
    dealt = 2 + sum(len(s["cards"]) for s in t["seats"].values())
    assert len(t["shoe"]) >= 4 * 52 - dealt - 10  # fresh shoe minus this deal
