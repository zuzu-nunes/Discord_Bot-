"""Tests for the Overwatch endpoints on the Discord Activity API.

The read-only endpoints proxy the shared OverwatchAPI (stubbed here) and need no
auth; the ability quiz credits Bucks through the same Leaderboard path Trivia
uses. We reuse the fakes from ``test_activity_api`` for the Leaderboard side.
"""

import pytest

import cogs.activity_api as activity_api
from cogs.activity_api import ActivityAPI
from utils.overwatch_api import PlayerNotFoundError
from tests.test_activity_api import (
    FakeLeaderboardCog, FakeBot, make_client, SECRET, AUTH,
)


class FakeOWAPI:
    def __init__(self):
        self.heroes = [
            {"key": "ana", "name": "Ana", "role": "support", "portrait": "p",
             "hitpoints": {"health": 200, "total": 200},
             "abilities": [{"name": "Sleep Dart", "description": "zzz"}]},
            {"key": "genji", "name": "Genji", "role": "damage"},
            {"key": "dva", "name": "D.Va", "role": "tank"},
            {"key": "mercy", "name": "Mercy", "role": "support"},
        ]

    async def get_heroes(self, *, role=None):
        return [h for h in self.heroes if h["role"] == role] if role else list(self.heroes)

    async def get_hero(self, key):
        for h in self.heroes:
            if h["key"] == key:
                return h
        raise PlayerNotFoundError(key)

    async def get_hero_stats(self, platform, gamemode, region, *, role=None, competitive_division=None):
        rows = [
            {"hero": "ana", "role": "support", "pickrate": 8.5, "winrate": 52.0},
            {"hero": "genji", "role": "damage", "pickrate": 6.0, "winrate": 49.0},
        ]
        return [r for r in rows if r["role"] == role] if role else rows

    async def get_roles(self):
        return [{"key": "tank", "name": "Tank", "description": "frontline"}]

    async def get_gamemodes(self):
        return [{"key": "control", "name": "Control"}]

    async def get_maps(self, *, gamemode=None):
        return [{"key": "ilios", "name": "Ilios", "country_code": "GR", "gamemodes": ["control"]}]

    async def search_players(self, name, *, limit=20):
        return {"results": [{"player_id": "Ana-1234", "username": "Ana", "is_public": True}]}

    async def get_player_summary(self, pid):
        return {"username": "Ana", "competitive": {"pc": {"tank": {"division": "gold", "tier": 2}}}}

    async def get_player_stats_summary(self, pid, *, gamemode=None, platform=None):
        return {"general": {"games_played": 10, "winrate": 50.0}}

    async def get_player_career(self, pid, gamemode, *, platform=None, hero=None):
        return {"ana": {"game": {"games_played": 5}}}


class FakeOWCog:
    def __init__(self, api):
        self.api = api
        self._counters = {
            "_meta": {"last_updated": "2026-06-01", "patch": "S1"},
            "ana": {"role": "support", "countered_by": {"hard": [{"hero": "genji", "reason": "dive"}]}},
        }

    def _load_counters(self):
        return dict(self._counters)


class OWFakeBot(FakeBot):
    def __init__(self, lb, ow):
        super().__init__(lb)
        self._ow = ow

    def get_cog(self, name):
        if name == "Overwatch":
            return self._ow
        return super().get_cog(name)


def make_ow_cog(ow="default", balances=None):
    lb = FakeLeaderboardCog(balances)
    if ow == "default":
        ow = FakeOWCog(FakeOWAPI())
    cog = ActivityAPI(OWFakeBot(lb, ow))
    cog._secret = SECRET
    cog._client_id = "app-1"
    cog._fake_tokens = {}

    async def fake_fetch(token):
        return cog._fake_tokens.get(token)

    cog._fetch_discord_identity = fake_fetch  # type: ignore[assignment]
    return cog, lb


# ── read-only endpoints (no auth needed) ────────────────────────────────────
async def test_ow_roles_no_auth():
    cog, _ = make_ow_cog()
    client = await make_client(cog)
    try:
        resp = await client.get("/api/overwatch/roles")
        assert resp.status == 200
        assert (await resp.json())[0]["key"] == "tank"
    finally:
        await client.close()


async def test_ow_heroes_role_filter():
    cog, _ = make_ow_cog()
    client = await make_client(cog)
    try:
        resp = await client.get("/api/overwatch/heroes?role=support")
        body = await resp.json()
        assert {h["key"] for h in body} == {"ana", "mercy"}
    finally:
        await client.close()


async def test_ow_hero_bundles_counters_and_stats():
    cog, _ = make_ow_cog()
    client = await make_client(cog)
    try:
        resp = await client.get("/api/overwatch/hero/ana")
        body = await resp.json()
        assert body["hero"]["name"] == "Ana"
        assert body["counters"]["countered_by"]["hard"][0]["hero"] == "genji"
        assert body["stats"]["winrate"] == 52.0
    finally:
        await client.close()


async def test_ow_maps_and_stats():
    cog, _ = make_ow_cog()
    client = await make_client(cog)
    try:
        maps = await (await client.get("/api/overwatch/maps")).json()
        assert maps[0]["key"] == "ilios"
        stats = await (await client.get("/api/overwatch/stats?role=support")).json()
        assert stats["role"] == "support"
        assert stats["stats"][0]["hero"] == "ana"
    finally:
        await client.close()


async def test_ow_counters_404_for_unknown_hero():
    cog, _ = make_ow_cog()
    client = await make_client(cog)
    try:
        assert (await client.get("/api/overwatch/counters/ana")).status == 200
        assert (await client.get("/api/overwatch/counters/genji")).status == 404
    finally:
        await client.close()


async def test_ow_unavailable_when_cog_missing():
    cog, _ = make_ow_cog(ow=None)
    client = await make_client(cog)
    try:
        assert (await client.get("/api/overwatch/roles")).status == 503
    finally:
        await client.close()


# ── quiz (Bucks payout) ─────────────────────────────────────────────────────
def _patch_random_deterministic(monkeypatch):
    monkeypatch.setattr(activity_api.random, "sample", lambda seq, k: list(seq)[:k])
    monkeypatch.setattr(activity_api.random, "choice", lambda seq: seq[0])
    monkeypatch.setattr(activity_api.random, "shuffle", lambda seq: None)
    monkeypatch.setattr(activity_api.random, "randint", lambda a, b: 10)


async def test_ow_quiz_correct_credits_bucks(monkeypatch):
    _patch_random_deterministic(monkeypatch)
    cog, lb = make_ow_cog(balances={123: 1000})
    client = await make_client(cog)
    try:
        start = await client.post("/api/overwatch/quiz/start", json={"user_id": "123"}, headers=AUTH)
        q = await start.json()
        assert q["success"] and q["options"][0] == "Ana"
        ans = await client.post("/api/overwatch/quiz/answer", json={"user_id": "123", "answer": "Ana"}, headers=AUTH)
        body = await ans.json()
        assert body["correct"] is True
        assert body["reward"] == 10
        assert body["new_balance"] == 1010
        assert body["audit_id"]
        # Audit recorded under the existing owquiz game key.
        assert lb.audit_calls[-1]["game_key"] == "owquiz"
        assert (123, "owquiz", True) in lb.server_leaderboard.game_results
    finally:
        await client.close()


async def test_ow_quiz_wrong_pays_zero(monkeypatch):
    _patch_random_deterministic(monkeypatch)
    cog, lb = make_ow_cog(balances={123: 1000})
    client = await make_client(cog)
    try:
        await client.post("/api/overwatch/quiz/start", json={"user_id": "123"}, headers=AUTH)
        ans = await client.post("/api/overwatch/quiz/answer", json={"user_id": "123", "answer": "Genji"}, headers=AUTH)
        body = await ans.json()
        assert body["correct"] is False
        assert body["reward"] == 0
        assert body["new_balance"] == 1000
        assert (123, "owquiz", False) in lb.server_leaderboard.game_results
    finally:
        await client.close()


async def test_ow_quiz_answer_without_start_is_rejected():
    cog, _ = make_ow_cog(balances={123: 1000})
    client = await make_client(cog)
    try:
        ans = await client.post("/api/overwatch/quiz/answer", json={"user_id": "123", "answer": "Ana"}, headers=AUTH)
        assert ans.status == 400
        assert (await ans.json())["success"] is False
    finally:
        await client.close()
