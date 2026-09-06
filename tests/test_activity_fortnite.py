"""Tests for the Fortnite endpoints on the Discord Activity API.

Read-only endpoints proxy a stubbed FortniteAPI (no auth); the cosmetics quiz
credits Bucks through the same Leaderboard path as Trivia/OW quiz. Reuses the
Leaderboard fakes from ``test_activity_api``.
"""

import pytest

import cogs.activity_api as activity_api
from cogs.activity_api import ActivityAPI
from utils.fortnite_api import FortniteAPIError
from tests.test_activity_api import (
    FakeLeaderboardCog, FakeBot, make_client, SECRET, AUTH,
)


class FakeFortniteAPI:
    def __init__(self, fail=False):
        self.fail = fail
        self.outfits = [
            {"name": "Renegade Raider", "icon": "r.png", "rarity": "rare"},
            {"name": "Skull Trooper", "icon": "s.png", "rarity": "epic"},
            {"name": "Peely", "icon": "p.png", "rarity": "icon"},
            {"name": "Drift", "icon": "d.png", "rarity": "legendary"},
        ]

    async def get_shop(self):
        if self.fail:
            raise FortniteAPIError("upstream down")
        return {"date": "2026-06-08T00:00:00Z", "vbuckIcon": "v.png",
                "entries": [{"finalPrice": 1500, "regularPrice": 1500,
                             "brItems": [{"name": "Renegade Raider", "rarity": {"value": "rare"},
                                          "images": {"icon": "r.png"}}]}]}

    async def get_news(self):
        if self.fail:
            raise FortniteAPIError("upstream down")
        return {"br": {"motds": [{"id": "1", "title": "Update", "body": "Patch notes"}]}}

    async def get_map(self):
        if self.fail:
            raise FortniteAPIError("upstream down")
        return {"images": {"pois": "map.png"}, "pois": [{"id": "p1", "name": "Tilted Towers"}]}

    async def get_quiz_outfits(self):
        if self.fail:
            raise FortniteAPIError("upstream down")
        return list(self.outfits)


class FNFakeBot(FakeBot):
    pass  # Fortnite has no cog; the client lives on the ActivityAPI instance.


def make_fn_cog(fail=False, balances=None):
    lb = FakeLeaderboardCog(balances)
    cog = ActivityAPI(FNFakeBot(lb))
    cog._secret = SECRET
    cog._client_id = "app-1"
    cog._fake_tokens = {}
    cog.fortnite = FakeFortniteAPI(fail=fail)  # swap the real client for a stub

    async def fake_fetch(token):
        return cog._fake_tokens.get(token)

    cog._fetch_discord_identity = fake_fetch  # type: ignore[assignment]
    return cog, lb


# ── read-only endpoints (no auth) ────────────────────────────────────────────
async def test_fn_shop():
    cog, _ = make_fn_cog()
    client = await make_client(cog)
    try:
        body = await (await client.get("/api/fortnite/shop")).json()
        assert body["entries"][0]["finalPrice"] == 1500
    finally:
        await client.close()


async def test_fn_news_and_map():
    cog, _ = make_fn_cog()
    client = await make_client(cog)
    try:
        news = await (await client.get("/api/fortnite/news")).json()
        assert news["br"]["motds"][0]["title"] == "Update"
        m = await (await client.get("/api/fortnite/map")).json()
        assert m["images"]["pois"] == "map.png"
        assert m["pois"][0]["name"] == "Tilted Towers"
    finally:
        await client.close()


async def test_fn_upstream_error_is_502():
    cog, _ = make_fn_cog(fail=True)
    client = await make_client(cog)
    try:
        assert (await client.get("/api/fortnite/shop")).status == 502
    finally:
        await client.close()


# ── quiz (Bucks payout) ──────────────────────────────────────────────────────
def _patch_random_deterministic(monkeypatch):
    monkeypatch.setattr(activity_api.random, "sample", lambda seq, k: list(seq)[:k])
    monkeypatch.setattr(activity_api.random, "choice", lambda seq: seq[0])
    monkeypatch.setattr(activity_api.random, "shuffle", lambda seq: None)
    monkeypatch.setattr(activity_api.random, "randint", lambda a, b: 10)


async def test_fn_quiz_correct_credits_bucks(monkeypatch):
    _patch_random_deterministic(monkeypatch)
    cog, lb = make_fn_cog(balances={123: 1000})
    client = await make_client(cog)
    try:
        start = await client.post("/api/fortnite/quiz/start", json={"user_id": "123"}, headers=AUTH)
        q = await start.json()
        assert q["success"] and q["options"][0] == "Renegade Raider"
        ans = await client.post("/api/fortnite/quiz/answer",
                                json={"user_id": "123", "answer": "Renegade Raider"}, headers=AUTH)
        body = await ans.json()
        assert body["correct"] is True
        assert body["reward"] == 10
        assert body["new_balance"] == 1010
        assert lb.audit_calls[-1]["game_key"] == "fortnitequiz"
        assert (123, "fortnitequiz", True) in lb.server_leaderboard.game_results
    finally:
        await client.close()


async def test_fn_quiz_wrong_pays_zero(monkeypatch):
    _patch_random_deterministic(monkeypatch)
    cog, lb = make_fn_cog(balances={123: 1000})
    client = await make_client(cog)
    try:
        await client.post("/api/fortnite/quiz/start", json={"user_id": "123"}, headers=AUTH)
        ans = await client.post("/api/fortnite/quiz/answer",
                                json={"user_id": "123", "answer": "Drift"}, headers=AUTH)
        body = await ans.json()
        assert body["correct"] is False
        assert body["reward"] == 0
        assert body["new_balance"] == 1000
        assert (123, "fortnitequiz", False) in lb.server_leaderboard.game_results
    finally:
        await client.close()


async def test_fn_quiz_answer_without_start_is_rejected():
    cog, _ = make_fn_cog(balances={123: 1000})
    client = await make_client(cog)
    try:
        ans = await client.post("/api/fortnite/quiz/answer",
                                json={"user_id": "123", "answer": "Peely"}, headers=AUTH)
        assert ans.status == 400
        assert (await ans.json())["success"] is False
    finally:
        await client.close()
