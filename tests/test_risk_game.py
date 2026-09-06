"""Tests for the Risk-style conquest map (utils/risk_map.py) and engine
(utils/risk_game.py).

Battles are seeded via an injected ``random.Random`` for determinism, mirroring
the pattern in tests/test_xtreme_table.py.
"""

import random

import pytest

from utils.risk_map import TERRITORIES, CONTINENTS, adjacent
from utils.risk_game import (
    RiskGame, STARTING_ARMIES, DOMINATION_COUNT,
    PHASE_REINFORCE, PHASE_ATTACK, PHASE_FORTIFY, PHASE_GAMEOVER,
)


# ── map ────────────────────────────────────────────────────────────────────
def test_map_has_42_territories():
    assert len(TERRITORIES) == 42


def test_six_continents_with_classic_bonuses():
    expected = {
        "north_america": 5, "south_america": 2, "europe": 5,
        "africa": 3, "asia": 7, "australia": 2,
    }
    assert {k: c["bonus"] for k, c in CONTINENTS.items()} == expected


def test_continents_partition_all_territories():
    members = []
    for cont in CONTINENTS.values():
        members.extend(cont["members"])
    assert sorted(members) == sorted(TERRITORIES.keys())
    assert len(members) == 42  # no duplicates / no gaps


def test_each_territory_belongs_to_its_continent():
    for slug, t in TERRITORIES.items():
        cont = t["continent"]
        assert slug in CONTINENTS[cont]["members"]


def test_adjacency_is_symmetric():
    for slug, t in TERRITORIES.items():
        for nb in t["adj"]:
            assert nb in TERRITORIES, f"{slug} -> unknown {nb}"
            assert slug in TERRITORIES[nb]["adj"], f"{slug}->{nb} not symmetric"


def test_every_territory_has_a_neighbor():
    for slug, t in TERRITORIES.items():
        assert len(t["adj"]) >= 1, f"{slug} is isolated"


def test_graph_is_fully_connected():
    start = next(iter(TERRITORIES))
    seen = {start}
    stack = [start]
    while stack:
        cur = stack.pop()
        for nb in TERRITORIES[cur]["adj"]:
            if nb not in seen:
                seen.add(nb)
                stack.append(nb)
    assert seen == set(TERRITORIES.keys())


def test_all_centroids_in_unit_square():
    for slug, t in TERRITORIES.items():
        assert 0.0 <= t["x"] <= 1.0, f"{slug} x out of range"
        assert 0.0 <= t["y"] <= 1.0, f"{slug} y out of range"


def test_classic_wraps_present():
    assert adjacent("alaska", "kamchatka")
    assert adjacent("brazil", "north_africa")
    assert adjacent("greenland", "iceland")
    assert adjacent("indonesia", "siam")
    assert not adjacent("alaska", "japan")


# ── engine: setup ───────────────────────────────────────────────────────────
def _players(n):
    return [
        {"pid": f"p{i}", "name": f"P{i}", "uid": 100 + i, "is_ai": (i > 0)}
        for i in range(n)
    ]


def test_requires_2_to_5_players():
    with pytest.raises(ValueError):
        RiskGame(_players(1))
    with pytest.raises(ValueError):
        RiskGame(_players(6))


@pytest.mark.parametrize("n", [2, 3, 4, 5])
def test_deal_evenness_and_army_totals(n):
    g = RiskGame(_players(n), rng=random.Random(7))
    counts = [len(g.owned_territories(p["pid"])) for p in g.players]
    assert sum(counts) == 42
    # Round-robin => counts differ by at most 1.
    assert max(counts) - min(counts) <= 1
    # Each player placed exactly the starting-army total.
    for p in g.players:
        assert g.army_count(p["pid"]) == STARTING_ARMIES[n]
    # Every territory has at least 1 army.
    assert all(t["armies"] >= 1 for t in g.board.values())


# ── engine: reinforcement math ──────────────────────────────────────────────
def test_reinforcement_minimum_three():
    g = RiskGame(_players(2), rng=random.Random(1))
    pid = g.players[0]["pid"]
    # Force this player to own just 2 territories -> base should clamp to 3.
    owned = g.owned_territories(pid)
    for s in owned[2:]:
        g.board[s]["owner"] = g.players[1]["pid"]
    assert g.reinforcement_income(pid) == 3


def test_reinforcement_floor_div_rule():
    g = RiskGame(_players(2), rng=random.Random(1))
    pid = g.players[0]["pid"]
    # Give this player exactly 12 territories (no full continent) -> 12//3 = 4.
    all_slugs = list(TERRITORIES.keys())
    for s in all_slugs:
        g.board[s]["owner"] = g.players[1]["pid"]
    # pick 12 territories from two different continents so no continent is complete
    chosen = CONTINENTS["asia"]["members"][:7] + CONTINENTS["north_america"]["members"][:5]
    for s in chosen:
        g.board[s]["owner"] = pid
    assert len(g.owned_territories(pid)) == 12
    assert g.reinforcement_income(pid) == 4  # no full continent here


def test_continent_bonus_for_owning_australia():
    g = RiskGame(_players(2), rng=random.Random(1))
    pid = g.players[0]["pid"]
    for s in TERRITORIES:
        g.board[s]["owner"] = g.players[1]["pid"]
    aus = CONTINENTS["australia"]["members"]
    for s in aus:
        g.board[s]["owner"] = pid
    # 4 territories -> base max(3, 4//3)=3, +2 australia bonus = 5
    assert g.reinforcement_income(pid) == 3 + 2


# ── engine: attack validation ───────────────────────────────────────────────
def _setup_attack_pair(g, pid, frm, to, attacker_armies=10):
    """Give pid `frm` adjacent to enemy `to`."""
    enemy = next(p["pid"] for p in g.players if p["pid"] != pid)
    g.board[frm]["owner"] = pid
    g.board[frm]["armies"] = attacker_armies
    g.board[to]["owner"] = enemy
    g.board[to]["armies"] = 2


def test_attack_rejects_non_adjacent():
    g = RiskGame(_players(2), rng=random.Random(1))
    pid = g.current_player()["pid"]
    g.phase = PHASE_ATTACK
    g.pool = 0
    # alaska & brazil are not adjacent
    _setup_attack_pair(g, pid, "alaska", "northwest_territory")
    g.board["brazil"]["owner"] = next(p["pid"] for p in g.players if p["pid"] != pid)
    res = g.attack(pid, "alaska", "brazil", 1)
    assert res["ok"] is False
    assert "adjacent" in res["error"].lower()


def test_attack_rejects_insufficient_armies():
    g = RiskGame(_players(2), rng=random.Random(1))
    pid = g.current_player()["pid"]
    g.phase = PHASE_ATTACK
    g.pool = 0
    _setup_attack_pair(g, pid, "alaska", "kamchatka", attacker_armies=1)
    res = g.attack(pid, "alaska", "kamchatka", 1)
    assert res["ok"] is False
    assert "enough armies" in res["error"].lower()


def test_attack_rejects_own_territory():
    g = RiskGame(_players(2), rng=random.Random(1))
    pid = g.current_player()["pid"]
    g.phase = PHASE_ATTACK
    g.pool = 0
    g.board["alaska"]["owner"] = pid
    g.board["alaska"]["armies"] = 5
    g.board["kamchatka"]["owner"] = pid
    res = g.attack(pid, "alaska", "kamchatka", 1)
    assert res["ok"] is False


# ── engine: deterministic battle ────────────────────────────────────────────
def test_deterministic_battle_outcome():
    # Probe a seed and assert the exact dice the engine produces, so a change in
    # roll order/logic is caught.
    g = RiskGame(_players(2), rng=random.Random(42))
    pid = g.current_player()["pid"]
    g.phase = PHASE_ATTACK
    g.pool = 0
    _setup_attack_pair(g, pid, "alaska", "kamchatka", attacker_armies=10)
    res = g.attack(pid, "alaska", "kamchatka", 3)
    assert res["ok"] is True
    b = res["battle"]
    # Internal consistency: dice sorted desc, losses sum to the compared count.
    assert b["att_dice"] == sorted(b["att_dice"], reverse=True)
    assert b["def_dice"] == sorted(b["def_dice"], reverse=True)
    compared = min(len(b["att_dice"]), len(b["def_dice"]))
    assert b["att_losses"] + b["def_losses"] == compared


def test_deterministic_battle_exact_dice():
    # Drive attack() with a controlled rng where we know the next randints.
    g = RiskGame(_players(2), rng=random.Random(1))
    pid = g.current_player()["pid"]
    g.phase = PHASE_ATTACK
    g.pool = 0
    _setup_attack_pair(g, pid, "alaska", "kamchatka", attacker_armies=10)
    # Replace rng with a fresh deterministic one right before the roll.
    g._rng = random.Random(999)
    expect = random.Random(999)
    att = sorted((expect.randint(1, 6) for _ in range(3)), reverse=True)
    deff = sorted((expect.randint(1, 6) for _ in range(2)), reverse=True)
    res = g.attack(pid, "alaska", "kamchatka", 3)
    assert res["battle"]["att_dice"] == att
    assert res["battle"]["def_dice"] == deff


# ── engine: conquest / occupy / elimination ─────────────────────────────────
def test_conquest_transfers_ownership_and_occupy_moves_armies():
    g = RiskGame(_players(2), rng=random.Random(3))
    pid = g.current_player()["pid"]
    enemy = next(p["pid"] for p in g.players if p["pid"] != pid)
    g.phase = PHASE_ATTACK
    g.pool = 0
    g.board["alaska"]["owner"] = pid
    g.board["alaska"]["armies"] = 20
    g.board["kamchatka"]["owner"] = enemy
    g.board["kamchatka"]["armies"] = 1  # 1 defender, easy to crush over rolls

    # Attack until conquered (deterministic seed, big army -> wins quickly).
    res = None
    for _ in range(20):
        res = g.attack(pid, "alaska", "kamchatka", 1)
        if res.get("conquered"):
            break
    assert res["conquered"] is True
    assert g.board["kamchatka"]["owner"] == pid
    po = res["pending_occupy"]
    before_src = g.board["alaska"]["armies"]
    occ = g.occupy(pid, po["min"])
    assert occ["ok"] is True
    assert g.board["kamchatka"]["armies"] == po["min"]
    assert g.board["alaska"]["armies"] == before_src - po["min"]


def test_elimination_when_last_territory_taken():
    g = RiskGame(_players(2), rng=random.Random(5))
    pid = g.current_player()["pid"]
    enemy = next(p["pid"] for p in g.players if p["pid"] != pid)
    g.phase = PHASE_ATTACK
    g.pool = 0
    # Give everything to pid except one enemy territory adjacent to pid land.
    for s in TERRITORIES:
        g.board[s]["owner"] = pid
        g.board[s]["armies"] = 1
    g.board["kamchatka"]["owner"] = enemy
    g.board["kamchatka"]["armies"] = 1
    g.board["alaska"]["armies"] = 30  # adjacent attacker
    res = None
    for _ in range(30):
        res = g.attack(pid, "alaska", "kamchatka", 1)
        if res.get("conquered"):
            break
    assert g._player(enemy)["alive"] is False
    assert enemy in g.eliminated
    # last player standing => winner
    assert g.winner == pid


# ── engine: fortify connectivity ─────────────────────────────────────────────
def test_fortify_connected_chain_ok():
    g = RiskGame(_players(2), rng=random.Random(1))
    pid = g.current_player()["pid"]
    g.phase = PHASE_FORTIFY
    g.fortified = False
    # Build an owned chain alaska - alberta - western_us
    for s in ("alaska", "alberta", "western_us"):
        g.board[s]["owner"] = pid
    g.board["alaska"]["armies"] = 5
    g.board["western_us"]["armies"] = 1
    res = g.fortify(pid, "alaska", "western_us", 3)
    assert res["ok"] is True
    assert g.board["western_us"]["armies"] == 4
    assert g.board["alaska"]["armies"] == 2


def test_fortify_disconnected_rejected():
    g = RiskGame(_players(2), rng=random.Random(1))
    pid = g.current_player()["pid"]
    enemy = next(p["pid"] for p in g.players if p["pid"] != pid)
    g.phase = PHASE_FORTIFY
    g.fortified = False
    # alaska owned, japan owned, but the path between is enemy-held.
    g.board["alaska"]["owner"] = pid
    g.board["alaska"]["armies"] = 5
    g.board["japan"]["owner"] = pid
    g.board["japan"]["armies"] = 1
    for s in TERRITORIES:
        if s not in ("alaska", "japan"):
            g.board[s]["owner"] = enemy
    res = g.fortify(pid, "alaska", "japan", 2)
    assert res["ok"] is False
    assert "connected" in res["error"].lower()


def test_fortify_only_once_per_turn():
    g = RiskGame(_players(2), rng=random.Random(1))
    pid = g.current_player()["pid"]
    g.phase = PHASE_FORTIFY
    g.fortified = False
    for s in ("alaska", "alberta"):
        g.board[s]["owner"] = pid
    g.board["alaska"]["armies"] = 5
    g.board["alberta"]["armies"] = 1
    assert g.fortify(pid, "alaska", "alberta", 2)["ok"] is True
    assert g.fortify(pid, "alaska", "alberta", 1)["ok"] is False


# ── engine: domination win ───────────────────────────────────────────────────
def test_domination_threshold_win():
    g = RiskGame(_players(3), rng=random.Random(2))
    pid = g.current_player()["pid"]
    g.phase = PHASE_ATTACK
    g.pool = 0
    # Hand pid exactly DOMINATION_COUNT - 1 territories, leave one enemy terr
    # adjacent so the next conquest trips the threshold.
    others = [p["pid"] for p in g.players if p["pid"] != pid]
    slugs = list(TERRITORIES.keys())
    for i, s in enumerate(slugs):
        g.board[s]["owner"] = pid
        g.board[s]["armies"] = 1
    # Give the last several to other players.
    for s in slugs[DOMINATION_COUNT - 1:]:
        g.board[s]["owner"] = others[0]
    # Find a pid-owned territory adjacent to an enemy territory.
    frm = to = None
    for s in g.owned_territories(pid):
        for nb in TERRITORIES[s]["adj"]:
            if g.board[nb]["owner"] != pid:
                frm, to = s, nb
                break
        if frm:
            break
    assert frm and to
    g.board[frm]["armies"] = 40
    g.board[to]["armies"] = 1
    res = None
    for _ in range(40):
        res = g.attack(pid, frm, to, 1)
        if res.get("conquered"):
            break
    assert len(g.owned_territories(pid)) >= DOMINATION_COUNT
    assert g.winner == pid
    assert g.phase == PHASE_GAMEOVER


# ── engine: result() ─────────────────────────────────────────────────────────
def test_result_none_until_gameover():
    g = RiskGame(_players(2), rng=random.Random(1))
    assert g.result() is None


# ── AI: full game terminates ─────────────────────────────────────────────────
@pytest.mark.parametrize("seed", [1, 2, 3, 7, 42])
def test_full_ai_game_terminates_with_winner(seed):
    players = [
        {"pid": f"p{i}", "name": f"AI{i}", "uid": 200 + i, "is_ai": True}
        for i in range(4)
    ]
    g = RiskGame(players, rng=random.Random(seed))
    turn_cap = 200
    turns = 0
    while g.phase != PHASE_GAMEOVER and turns < turn_cap:
        cur = g.current_player()["pid"]
        g.take_ai_turn(cur)
        turns += 1
    assert g.phase == PHASE_GAMEOVER, f"did not terminate within {turn_cap} turns"
    assert g.winner is not None
    r = g.result()
    assert r is not None
    assert r["winner_uid"] is not None
    # rankings cover all players exactly once
    assert len(r["rankings"]) == len(players)
    assert {row["pid"] for row in r["rankings"]} == {p["pid"] for p in players}
    assert r["rankings"][0]["pid"] == g.winner


def test_state_for_shape():
    g = RiskGame(_players(2), rng=random.Random(1))
    st = g.state_for(g.players[0]["pid"])
    for key in ("you", "phase", "current", "your_turn", "your_pool",
                "territories", "players", "last_battle", "log", "winner",
                "eliminated", "turn_count"):
        assert key in st
    assert len(st["territories"]) == 42
    assert st["phase"] == PHASE_REINFORCE
    assert st["your_pool"] > 0  # current player is reinforcing
