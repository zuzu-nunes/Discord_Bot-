"""Tests for the Discord Activity economy API (cogs/activity_api.py).

These exercise the aiohttp handlers against a fake Leaderboard cog so no real
JSON data files are touched. Covers auth, balance/buffs reads, wager deduction,
settle payout + house-net accounting, idempotent retries, and the game_key
allowlist.
"""

import os
import random
import re
import types

import pytest
from aiohttp.test_utils import TestClient, TestServer

import cogs.activity_api as activity_api
from cogs.activity_api import ActivityAPI
from utils.activity_scores import ActivityScores
from utils.wheel_presets import WheelPresets

SECRET = "test-secret-123"
AUTH = {"Authorization": f"Bearer {SECRET}"}


class FakeServerLeaderboard:
    def __init__(self, balances=None):
        self.balances = dict(balances or {})
        self.buffs = {}
        self.winnings_multiplier = (1.0, [])  # tests override for buff cases
        self.game_results = []
        self.inventories = {}  # user_id -> {item_id: count}

    async def get_user_stats(self, user_id):
        return {
            "currency": self.balances.get(user_id, 0),
            "social_score": 42,
            "total_gambling_transactions": 7,
            "inventory": dict(self.inventories.get(user_id, {})),
        }

    async def get_buffs(self, user_id):
        return self.buffs.get(user_id, {"luck_charm_expires_at": 0.0})

    async def get_winnings_multiplier(self, user_id):
        return self.winnings_multiplier

    async def get_rpg_stats(self, user_id):
        # High combat stats so quest choices aren't stat-locked in tests.
        return {"level": 3, "xp": 120, "strength": 50, "agility": 50, "intelligence": 50, "luck": 7, "degenerate": 50, "perks": []}

    async def check_and_set_quest_cooldown(self, user_id, cooldown_reduction=0.0):
        return {"on_cooldown": False}

    async def record_game_result(self, user_id, game_key, won):
        self.game_results.append((user_id, game_key, won))
        return None

    async def award_rpg_xp(self, user_id, xp):
        return {"leveled_up": False, "new_level": 3, "xp": 120 + xp, "xp_to_next": 300}

    async def modify_rpg_stat(self, user_id, stat, delta):
        return None

    async def modify_inventory(self, user_id, item, amount):
        bag = self.inventories.setdefault(user_id, {})
        new_count = bag.get(item, 0) + amount
        if new_count < 0:
            return {"success": False, "reason": "You don't own that item."}
        bag[item] = new_count
        return {"success": True, "item_id": item, "amount": amount}

    async def set_buff(self, user_id, **fields):
        self.buffs.setdefault(user_id, {}).update(fields)
        return dict(self.buffs[user_id])

    async def get_social_score_leaderboard(self, limit=10, sort_by="social_score"):
        rows = [{"user_id": 123, "social_score": 50, "currency": self.balances.get(123, 0), "heard_messages": 10, "voice_seconds": 0, "strikes": 0}]
        return rows[:limit]

    async def claim_daily(self, user_id, luck_multiplier=1.0):
        return {"success": True, "reward": 150, "new_balance": self.balances.get(user_id, 0) + 150, "tier_name": "Neutral"}

    async def get_daily_status(self, user_id):
        return {"claimable": True, "remaining_seconds": 0.0, "next_reset": 1_900_000_000.0}

    async def reset_cooldown(self, user_id, cooldown_key):
        return {"success": True, "kind": cooldown_key}

    async def reset_all_cooldowns_for_key(self, cooldown_key):
        return 3

    async def modify_currency(self, user_id, amount, allow_negative=False):
        previous = self.balances.get(user_id, 0)
        if amount < 0 and not allow_negative and previous < abs(amount):
            return {"success": False, "reason": "Insufficient funds."}
        new = previous + amount
        self.balances[user_id] = new
        return {
            "success": True,
            "amount_changed": amount,
            "previous_balance": previous,
            "new_balance": new,
        }


class FakeAchMgr:
    async def get_unlocked(self, user_id):
        return ["first_win"]

    async def get_selected_title(self, user_id):
        return "Centurion"


class FakeGamblingAudit:
    async def get_recent_entries(self, limit=25, user_id=None, game_filter=None, outcome_filter=None, status_filter=None):
        return [{"audit_id": "AAAA1111", "user_id": 123, "game": "visualcoinflip", "outcome": "win", "amount_delta": 100}][:limit]

    async def get_house_profit(self):
        return {"house_profit": 0, "by_game": {}, "by_user": {}, "total_transactions": 0}

    async def claim_refund_target(self, audit_id, admin_uid):
        return {"success": True, "entry": {"audit_id": audit_id, "user_id": 123, "amount_delta": 100, "username": "u"}}

    async def release_refund_claim(self, audit_id, admin_uid):
        return {"success": True}

    async def finalize_refund_invalidation(self, audit_id, admin_user_id, refund_audit_id, reason=None):
        return {"success": True}

    async def get_entries_since(self, since_unix, user_id=None):
        return [
            {"game": "visualcoinflip", "outcome": "win", "amount_delta": 100, "user_id": 123},
            {"game": "visualcoinflip", "outcome": "loss", "amount_delta": -100, "user_id": 123},
        ]


class FakeGameMgmt:
    def __init__(self):
        self.states = {"visualblackjack": True, "visualmines": True, "gamble": False}

    def get_all_states(self):
        return dict(self.states)

    async def set_enabled(self, game_key, enabled):
        from utils.GameMgmt import KNOWN_GAMES
        if game_key not in KNOWN_GAMES:
            return {"success": False, "reason": "unknown_game"}
        self.states[game_key] = enabled
        return {"success": True, "game": game_key, "enabled": enabled}


class FakeLeaderboardCog:
    def __init__(self, balances=None):
        self.server_leaderboard = FakeServerLeaderboard(balances)
        self.achievement_mgr = FakeAchMgr()
        self.gambling_audit = FakeGamblingAudit()
        self.admins = {123}
        self.audit_calls = []
        self._audit_counter = 0
        self.game_mgmt = FakeGameMgmt()

    def _is_admin_user(self, uid):
        return uid in self.admins

    @staticmethod
    def _is_docker():
        return False

    @staticmethod
    def _get_host_ram():
        return "16 GB"

    @staticmethod
    def _normalize_audit_id(s):
        s = str(s).strip().upper()
        return s if len(s) == 8 and all(c in "0123456789ABCDEF" for c in s) else None

    @staticmethod
    def _refund_block_reason(entry, refund_delta):
        return None

    @staticmethod
    def _get_audit_identity_from_entry(entry):
        return {"username": entry.get("username", "x")}

    @staticmethod
    def _summarize_audit_entries(entries):
        win = sum(1 for e in entries if str(e.get("outcome", "")).startswith("win") or e.get("outcome") == "win")
        loss = sum(1 for e in entries if str(e.get("outcome", "")).startswith("loss") or e.get("outcome") == "loss")
        games = {}
        for e in entries:
            g = games.setdefault(e["game"], {"total": 0, "win": 0, "loss": 0, "other": 0})
            g["total"] += 1
            g["win" if "win" in e.get("outcome", "") else "loss" if "loss" in e.get("outcome", "") else "other"] += 1
        return {"total": len(entries), "win": win, "loss": loss, "other": 0,
                "win_rate": (win / (win + loss) * 100) if (win + loss) else 0.0, "games": games}

    async def _record_audited_transaction(self, **kwargs):
        self._audit_counter += 1
        self.audit_calls.append(kwargs)
        return {"audit_id": f"AUDIT{self._audit_counter:04d}"}

    async def _get_winnings_multiplier(self, user_id):
        return await self.server_leaderboard.get_winnings_multiplier(user_id)

    def _apply_multiplier(self, base_amount, multiplier):
        if multiplier == 1.0:
            return base_amount
        return max(0, int(base_amount * multiplier))


class FakeLedger:
    def __init__(self):
        self.bank = {123: 25000}
        self.bonds = {123: [{"amount": 5000, "matures_at": 0}]}
        self.stocks = {123: [{"ticker": "AAPL", "shares": 10, "buy_price": 100}]}

    def get_bank_balance(self, uid):
        return self.bank.get(uid, 0)

    def get_active_bonds(self, uid):
        return self.bonds.get(uid, [])

    def get_stock_positions(self, uid):
        return self.stocks.get(uid, [])

    def get_crypto_positions(self, uid):
        return []

    def get_commodity_positions(self, uid):
        return []

    def get_index_fund_positions(self, uid):
        return []


class FakeEconomyCog:
    def __init__(self):
        self.ledger = FakeLedger()
        self.deposit_calls = []
        self.withdraw_calls = []
        self.fail_withdraw_cooldown = False

    async def compute_user_net_worth(self, user_id):
        return 1_234_567

    async def deposit_funds(self, user_id, amount, identity):
        self.deposit_calls.append((user_id, amount, identity))
        return {
            "success": True,
            "user_id": user_id,
            "amount": amount,
            "wallet_balance": 4000,
            "bank_balance": 25000 + amount,
            "tx_id": "TX1",
            "audit_id": "A1",
        }

    async def withdraw_funds(self, user_id, amount, identity):
        self.withdraw_calls.append((user_id, amount, identity))
        if self.fail_withdraw_cooldown:
            return {"success": False, "on_cooldown": True, "remaining": 42, "reason": "cooldown"}
        if amount > 25000:
            return {"success": False, "reason": "Insufficient bank balance.", "bank_balance": 25000}
        return {
            "success": True,
            "user_id": user_id,
            "amount": amount,
            "wallet_balance": 5000 + amount,
            "bank_balance": 25000 - amount,
            "tx_id": "TX2",
            "audit_id": "A2",
        }

    async def buy_stock_shares(self, user_id, ticker, shares):
        shares = int(shares)
        if shares > 1000:
            return {"success": False, "reason": "Insufficient bank balance"}
        return {
            "success": True, "ticker": str(ticker).upper(), "shares": shares,
            "price": 100.0, "total_cost": shares * 100, "position_id": "S1", "bank_balance": 9000,
        }

    async def sell_stock_position(self, user_id, position_id):
        if position_id != "S1":
            return {"success": False, "reason": f"No position found with ID {position_id}."}
        return {
            "success": True, "ticker": "AAPL", "shares": 10, "price": 110.0,
            "proceeds": 1100, "cost_basis": 1000, "pnl": 100, "bank_balance": 10100,
        }

    async def buy_bond(self, user_id, bond_type, amount):
        if bond_type not in ("short", "medium", "long"):
            return {"success": False, "reason": "Invalid bond type."}
        return {
            "success": True, "bond_type": bond_type, "amount": int(amount),
            "expected_return": int(int(amount) * 1.05), "duration_days": 1,
            "bond_id": "B1", "bank_balance": 8000,
        }

    async def buy_commodity_asset(self, user_id, asset, amount):
        if asset not in ("gold", "silver", "oil"):
            return {"success": False, "reason": "Unknown commodity asset."}
        return {
            "success": True, "asset": asset, "ticker": "GC=F", "name": "Gold",
            "units": 0.5, "price": 2000.0, "total_cost": int(amount),
            "position_id": "C1", "bank_balance": 8000,
        }

    async def sell_commodity_position(self, user_id, position_id):
        if position_id != "C1":
            return {"success": False, "reason": "No commodity position."}
        return {
            "success": True, "ticker": "GC=F", "name": "Gold", "units": 0.5,
            "price": 2100.0, "proceeds": 1050, "cost_basis": 1000, "pnl": 50,
            "bank_balance": 9050,
        }


class FakePetsCog:
    def __init__(self):
        from utils.pet_models import create_pet_instance
        pet = create_pet_instance(123, "flamepup")
        pet["pet_id"] = "p1"
        pet["is_active"] = True
        self.users = {123: {"pets": [pet], "active_pet_id": "p1", "daily_pve_count": 0, "daily_pve_date": ""}}
        self.saved = False

    def _get_user_data(self, uid):
        return self.users.setdefault(uid, {"pets": [], "active_pet_id": None, "daily_pve_count": 0, "daily_pve_date": ""})

    def _get_active_pet(self, ud):
        aid = ud.get("active_pet_id")
        return next((p for p in ud["pets"] if p["pet_id"] == aid), None)

    def _check_daily_reset(self, ud):
        pass

    def _save_data(self):
        self.saved = True


class FakeLotteryCog:
    def __init__(self, *, discount=False, free_ticket_draw=False):
        self.data = {"pot": 5000, "ticket_price": 100, "tickets": []}
        self.saved = False
        self._discount = discount
        self._free_ticket_draw = free_ticket_draw

    def save_data(self):
        self.saved = True

    def tickets_held(self, user_id):
        return sum(1 for t in self.data["tickets"] if int(t["user_id"]) == int(user_id))

    def _ticket_allowance(self, user_id):
        from utils.constants import LOTTERY_MAX_TICKETS_PER_DRAW
        return max(0, LOTTERY_MAX_TICKETS_PER_DRAW - self.tickets_held(user_id))

    def _quick_picks(self, count):
        from utils.constants import LOTTERY_DIGITS, LOTTERY_NUMBER_SPACE
        return [f"{n:0{LOTTERY_DIGITS}d}"
                for n in random.sample(range(LOTTERY_NUMBER_SPACE), max(0, count))]

    def base_ticket_price(self):
        return int(self.data["ticket_price"])

    def current_ticket_price(self, now=None):
        base = self.base_ticket_price()
        return max(1, base // 2) if self._discount else base

    def promo_state(self, now=None):
        base = self.base_ticket_price()
        return {
            "base_ticket_price": base,
            "ticket_price": self.current_ticket_price(),
            "discount_active": self._discount,
            "discount_pct": 50 if self._discount else 0,
            "free_ticket_draw": self._free_ticket_draw,
            "free_ticket_granted": False,
            "next_free_ticket_date": "2026-08-02",
        }


class FakeMusicCog:
    def __init__(self):
        self.current_song = {"title": "Test Song", "requested_by": "alice", "duration": 200}
        self.queue = [{"title": "Next Up", "requested_by": "bob"}]
        self.last_enqueue = None

    async def enqueue_external(self, member, query, *, front=False):
        self.last_enqueue = (member, query, front)
        self.queue.append({"title": query, "requested_by": getattr(member, "display_name", "?")})
        return {"success": True, "title": query, "started": True, "position": "next" if front else "end"}


class FakeVoiceMember:
    """Member stand-in; ``in_voice`` controls whether they're in a channel."""
    def __init__(self, uid, in_voice=True):
        self.id = uid
        self.display_name = f"user{uid}"
        self.voice = types.SimpleNamespace(channel=object()) if in_voice else None


class FakeGuild:
    def __init__(self, members):
        self._members = {m.id: m for m in members}

    def get_member(self, uid):
        return self._members.get(uid)


class FakeRadioCog:
    """Radio stand-in: records tune/off calls and reports a fixed lineup."""

    STATIONS = [
        {"key": "nonstoppop", "name": "Non-Stop-Pop FM", "game": "GTA V",
         "genre": "Pop", "custom": False, "track_count": None},
        {"key": "vladivostok", "name": "Vladivostok FM", "game": "GTA IV",
         "genre": "Eastern European", "custom": False, "track_count": None},
        {"key": "bangers", "name": "Bangers", "game": "Custom",
         "genre": "Playlist • 3 tracks", "custom": True, "track_count": 3},
    ]

    def __init__(self):
        self.on_air = False
        self.tuned = None
        self.off_calls = 0

    def stations_payload(self):
        return [dict(s) for s in self.STATIONS]

    def state_for(self, guild):
        if not self.on_air:
            return {"on_air": False}
        return {"on_air": True, "station": "Non-Stop-Pop FM", "station_key": "nonstoppop"}

    def is_broadcasting(self, guild_id):
        return self.on_air

    async def tune_external(self, member, station):
        # Mirrors the real cog: the API layer only finds the member, the cog
        # owns the "are they actually in voice?" check.
        if getattr(member, "voice", None) is None:
            return {"success": False, "reason": "Join a voice channel first so the bot knows where to play."}
        self.tuned = (member, station)
        if station == "nope":
            return {"success": False, "reason": "No station matching “nope”."}
        self.on_air = True
        return {"success": True, "station": "Non-Stop-Pop FM", "station_key": station, "already": False}

    async def off_external(self, guild):
        self.off_calls += 1
        if not self.on_air:
            return {"success": False, "reason": "The radio isn't on."}
        self.on_air = False
        return {"success": True, "station": "Non-Stop-Pop FM"}


class FakeBot:
    def __init__(self, lb, economy=None, pets=None, music=None, lottery=None, radio=None):
        self._lb = lb
        self._economy = economy
        self._pets = pets
        self._music = music
        self._lottery = lottery
        self._radio = radio
        self.guilds = []
        self.voice_clients = []

    def get_cog(self, name):
        if name == "Leaderboard":
            return self._lb
        if name == "Economy":
            return self._economy
        if name == "Pets":
            return self._pets
        if name == "Music":
            return self._music
        if name == "Lottery":
            return self._lottery
        if name == "Radio":
            return self._radio
        return None


def make_cog(balances=None, with_economy=False, with_pets=False, with_music=False,
             with_lottery=False, with_radio=False):
    lb = FakeLeaderboardCog(balances)
    economy = FakeEconomyCog() if with_economy else None
    pets = FakePetsCog() if with_pets else None
    music = FakeMusicCog() if with_music else None
    lottery = FakeLotteryCog() if with_lottery else None
    radio = FakeRadioCog() if with_radio else None
    cog = ActivityAPI(FakeBot(lb, economy, pets, music, lottery, radio))
    cog._secret = SECRET  # force-enable auth without env
    cog._client_id = "app-1"
    # Stub Discord token validation so tests never hit the network. Tokens
    # registered here resolve to the given identity; anything else is invalid.
    cog._fake_tokens = {}

    async def fake_fetch(token):
        return cog._fake_tokens.get(token)

    cog._fetch_discord_identity = fake_fetch  # type: ignore[assignment]
    return cog, lb


def with_token(cog, token, user_id, username="alice"):
    """Register a fake Discord token -> identity and return its auth header."""
    cog._fake_tokens[token] = {"user_id": user_id, "username": username, "global_name": username}
    return {"Authorization": f"Bearer {token}"}


async def make_client(cog) -> TestClient:
    client = TestClient(TestServer(cog.build_app()))
    await client.start_server()
    return client


# ── auth ────────────────────────────────────────────────────────────────
async def test_health_needs_no_auth():
    cog, _ = make_cog()
    client = await make_client(cog)
    try:
        resp = await client.get("/api/health")
        assert resp.status == 200
        body = await resp.json()
        assert body["ok"] is True
    finally:
        await client.close()


async def test_balance_rejects_missing_token():
    cog, _ = make_cog({123: 5000})
    client = await make_client(cog)
    try:
        resp = await client.get("/api/economy/balance/123")
        assert resp.status == 401
    finally:
        await client.close()


async def test_balance_rejects_wrong_token():
    cog, _ = make_cog({123: 5000})
    client = await make_client(cog)
    try:
        resp = await client.get(
            "/api/economy/balance/123", headers={"Authorization": "Bearer nope"}
        )
        assert resp.status == 401
    finally:
        await client.close()


# ── reads ─────────────────────────────────────────────────────────────────
async def test_balance_returns_currency():
    cog, _ = make_cog({123: 5000})
    client = await make_client(cog)
    try:
        resp = await client.get("/api/economy/balance/123", headers=AUTH)
        assert resp.status == 200
        body = await resp.json()
        assert body["currency"] == 5000
        assert body["user_id"] == 123
    finally:
        await client.close()


async def test_buffs_returns_multiplier():
    cog, _ = make_cog({123: 5000})
    client = await make_client(cog)
    try:
        resp = await client.get("/api/economy/buffs/123", headers=AUTH)
        assert resp.status == 200
        body = await resp.json()
        assert body["winnings_multiplier"] == 1.0
        assert "buffs" in body
    finally:
        await client.close()


async def test_balance_rejects_non_integer_user_id():
    cog, _ = make_cog()
    client = await make_client(cog)
    try:
        resp = await client.get("/api/economy/balance/abc", headers=AUTH)
        assert resp.status == 400
    finally:
        await client.close()


# ── auth token exchange ──────────────────────────────────────────────────────
async def test_auth_token_503_when_unconfigured():
    cog, _ = make_cog()  # no DISCORD_CLIENT_ID / SECRET
    client = await make_client(cog)
    try:
        resp = await client.post("/api/auth/token", json={"code": "abc"})
        assert resp.status == 503
    finally:
        await client.close()


async def test_auth_token_400_without_code():
    cog, _ = make_cog()
    cog._client_id = "id"
    cog._client_secret = "secret"
    client = await make_client(cog)
    try:
        resp = await client.post("/api/auth/token", json={})
        assert resp.status == 400
    finally:
        await client.close()


# ── bank / net worth ───────────────────────────────────────────────────────
async def test_profile_assembles_stats():
    cog, _ = make_cog({123: 5000}, with_economy=True)
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.get("/api/economy/profile/123", headers=headers)
        assert resp.status == 200
        body = await resp.json()
        assert body["currency"] == 5000
        assert body["rpg"]["level"] == 3
        assert body["rpg"]["xp_to_next"] == 300
        assert body["net_worth"] == 1_234_567
        assert body["title"] == "Centurion"
        assert body["achievements_unlocked"] == 1
    finally:
        await client.close()


async def test_achievements_list():
    cog, _ = make_cog({123: 5000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.get("/api/economy/achievements/123", headers=headers)
        assert resp.status == 200
        body = await resp.json()
        assert body["total"] > 0
        first = next(a for a in body["achievements"] if a["id"] == "first_win")
        assert first["unlocked"] is True
        assert first["name"]
    finally:
        await client.close()


async def test_leaderboard_resolves_names():
    cog, _ = make_cog({123: 5000})
    client = await make_client(cog)
    try:
        resp = await client.get("/api/economy/leaderboard?sort_by=currency", headers=AUTH)
        assert resp.status == 200
        rows = (await resp.json())["leaderboard"]
        assert rows[0]["user_id"] == 123
        assert rows[0]["name"].startswith("Player ")  # no bot.get_user in tests -> fallback
    finally:
        await client.close()


async def test_daily_claim():
    cog, _ = make_cog({123: 5000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/economy/daily", headers=headers, json={})
        assert resp.status == 200
        body = await resp.json()
        assert body["success"] is True
        assert body["reward"] == 150
    finally:
        await client.close()


async def test_admin_health(monkeypatch):
    import utils.llm as llm
    async def _ok(*a, **k):
        return True
    monkeypatch.setattr(llm, "check_ollama_health", _ok)
    monkeypatch.setattr(llm, "check_model_loaded", _ok)
    cog, _ = make_cog({123: 5000})
    headers = with_token(cog, "utok", 123)  # 123 is admin in the fake
    client = await make_client(cog)
    try:
        resp = await client.get("/api/admin/health", headers=headers)
        assert resp.status == 200
        body = await resp.json()
        assert body["api_ok"] is True
        assert body["ollama"]["healthy"] is True
        assert "active_games" in body and "host_ram" in body
    finally:
        await client.close()


async def test_admin_health_non_admin_forbidden():
    cog, _ = make_cog({999: 5000})  # 999 is not an admin
    headers = with_token(cog, "utok", 999)
    client = await make_client(cog)
    try:
        resp = await client.get("/api/admin/health", headers=headers)
        assert resp.status == 403
    finally:
        await client.close()


async def test_admin_reset_cooldown_user_and_all():
    cog, _ = make_cog({123: 5000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        u = await client.post("/api/admin/reset-cooldown", headers=headers,
                              json={"kind": "daily", "scope": "user", "target_id": "123"})
        assert u.status == 200 and (await u.json())["success"] is True
        a = await client.post("/api/admin/reset-cooldown", headers=headers,
                              json={"kind": "quest", "scope": "all"})
        assert a.status == 200 and (await a.json())["affected"] == 3
    finally:
        await client.close()


async def test_admin_close_games_refunds():
    cog, _ = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        deal = await client.post("/api/games/blackjack/deal", headers=headers, json={"bet": 100})
        if (await deal.json()).get("resolved"):
            return  # natural blackjack already settled
        assert 123 in cog.bj_games
        res = await client.post("/api/admin/close-games", headers=headers, json={"target_id": "123"})
        assert res.status == 200
        closed = (await res.json())["closed"]
        assert any(c["game"] == "blackjack" and c["refunded"] == 100 for c in closed)
        assert 123 not in cog.bj_games  # cleared
    finally:
        await client.close()


async def test_admin_close_multiplayer_resets_orphan_tables():
    cog, _ = make_cog({123: 5000})
    headers = with_token(cog, "utok", 123)
    # Orphaned room-attribute games: state lingering with no live connection.
    cog.gt_room = {"conns": {}, "stake": 100, "pot": 100}
    cog.risk_room = {"conns": {}, "seats": []}
    # Orphaned global table: trivia stuck out of "waiting" with no seats.
    cog.trivia_table = {"seats": {}, "state": "active", "q": None, "answers": {}, "round": 2, "last": None}
    client = await make_client(cog)
    try:
        res = await client.post("/api/admin/close-multiplayer", headers=headers, json={})
        assert res.status == 200
        body = await res.json()
        assert body["success"] is True
        games_reset = {r["game"] for r in body["report"] if r["action"] == "reset_orphan"}
        assert {"gauntlet", "risk", "trivia"} <= games_reset
        assert cog.gt_room is None and cog.risk_room is None
        assert cog.trivia_table["state"] == "waiting"
    finally:
        await client.close()


async def test_admin_close_multiplayer_non_admin_forbidden():
    cog, _ = make_cog({999: 5000})  # 999 is not an admin
    headers = with_token(cog, "utok", 999)
    client = await make_client(cog)
    try:
        res = await client.post("/api/admin/close-multiplayer", headers=headers, json={})
        assert res.status == 403
    finally:
        await client.close()


async def test_admin_games_list_and_toggle():
    cog, _ = make_cog({123: 5000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.get("/api/admin/games", headers=headers)
        assert resp.status == 200
        games = (await resp.json())["games"]
        assert any(g["key"] == "visualblackjack" for g in games)
        # Toggle one off.
        s = await client.post("/api/admin/games/set", headers=headers, json={"game": "visualblackjack", "enabled": False})
        assert s.status == 200
        assert (await s.json())["enabled"] is False
        # Unknown game -> 400.
        bad = await client.post("/api/admin/games/set", headers=headers, json={"game": "nope", "enabled": True})
        assert bad.status == 400
    finally:
        await client.close()


async def test_admin_games_non_admin_forbidden():
    cog, _ = make_cog({999: 5000})
    headers = with_token(cog, "utok", 999)
    client = await make_client(cog)
    try:
        resp = await client.get("/api/admin/games", headers=headers)
        assert resp.status == 403
    finally:
        await client.close()


async def test_bug_report_submit_and_admin_view(tmp_path):
    from utils.bug_reports import BugReports
    cog, _ = make_cog({123: 5000})
    cog.bug_reports = BugReports(str(tmp_path / "bugs.json"))  # isolate from real data
    headers = with_token(cog, "utok", 123)  # 123 is admin in the fake
    client = await make_client(cog)
    try:
        sub = await client.post("/api/bugreport", headers=headers, json={"text": "Mines tile froze", "context": "Mines"})
        assert sub.status == 200
        body = await sub.json()
        assert body["success"] and body["id"].startswith("BUG-")
        lst = await client.get("/api/admin/bugreports", headers=headers)
        assert lst.status == 200
        reports = (await lst.json())["reports"]
        assert reports and reports[0]["text"] == "Mines tile froze"
        rid = reports[0]["id"]
        res = await client.post("/api/admin/bugreports/resolve", headers=headers, json={"id": rid, "resolved": True})
        assert res.status == 200 and (await res.json())["resolved"] is True
    finally:
        await client.close()


async def test_bug_report_empty_rejected(tmp_path):
    from utils.bug_reports import BugReports
    cog, _ = make_cog({123: 5000})
    cog.bug_reports = BugReports(str(tmp_path / "bugs.json"))
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/bugreport", headers=headers, json={"text": "   "})
        assert resp.status == 400
    finally:
        await client.close()


async def test_bug_reports_admin_only(tmp_path):
    from utils.bug_reports import BugReports
    cog, _ = make_cog({999: 5000})  # 999 is not an admin
    cog.bug_reports = BugReports(str(tmp_path / "bugs.json"))
    headers = with_token(cog, "utok", 999)
    client = await make_client(cog)
    try:
        resp = await client.get("/api/admin/bugreports", headers=headers)
        assert resp.status == 403
    finally:
        await client.close()


async def test_admin_aiload(monkeypatch):
    import utils.llm as llm
    async def _load(*a, **k):
        return True
    monkeypatch.setattr(llm, "load_model", _load)
    cog, _ = make_cog({123: 5000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/admin/aiload", headers=headers, json={})
        assert resp.status == 200
        assert (await resp.json())["success"] is True
    finally:
        await client.close()


async def test_daily_status():
    cog, _ = make_cog({123: 5000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.get("/api/economy/daily/123", headers=headers)
        assert resp.status == 200
        body = await resp.json()
        assert body["claimable"] is True
        assert "remaining_seconds" in body
    finally:
        await client.close()


async def test_buff_shop_list_and_buy():
    cog, _ = make_cog({123: 500_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        lst = await client.get("/api/shop/buffs", headers=headers)
        assert lst.status == 200
        assert any(i["id"] == "luck_charm" for i in (await lst.json())["items"])
        buy = await client.post("/api/shop/buy", headers=headers, json={"item": "luck_charm"})
        assert buy.status == 200
        b = await buy.json()
        assert b["success"] is True and b["new_balance"] == 475_000
    finally:
        await client.close()


async def test_buff_buy_insufficient():
    cog, _ = make_cog({123: 100})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/shop/buy", headers=headers, json={"item": "immunity"})
        assert resp.status == 402
    finally:
        await client.close()


async def test_full_shop_list_purchase_and_use():
    cog, _ = make_cog({123: 500_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        items = await client.get("/api/shop/items", headers=headers)
        assert items.status == 200 and len((await items.json())["items"]) > 0
        buy = await client.post("/api/shop/purchase", headers=headers, json={"item": "luck_charm", "qty": 2})
        assert buy.status == 200
        assert (await buy.json())["qty"] == 2
        use = await client.post("/api/inventory/use", headers=headers, json={"item": "luck_charm"})
        assert use.status == 200 and (await use.json())["success"] is True
        # An item that needs Discord context returns success:false (not an error).
        u2 = await client.post("/api/inventory/use", headers=headers, json={"item": "rename"})
        assert u2.status == 200 and (await u2.json())["success"] is False
    finally:
        await client.close()


async def test_lottery_state_and_buy():
    cog, _ = make_cog({123: 5000}, with_lottery=True)
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        st = await client.get("/api/lottery?as_user=123", headers=headers)
        assert st.status == 200
        sbody = await st.json()
        assert sbody["ticket_price"] == 100
        # Enriched state for the buy UI (cost preview / odds / countdown).
        assert sbody["total_tickets"] == 0
        # `number_space` replaced `win_roll_range` — the client derives the
        # real 1-(1-1/N)^n odds from it instead of a dead legacy constant.
        from utils.constants import (LOTTERY_NUMBER_SPACE, LOTTERY_DIGITS,
                                     LOTTERY_MAX_TICKETS_PER_DRAW, LOTTERY_CONSOLATION_PRIZES)
        assert sbody["number_space"] == LOTTERY_NUMBER_SPACE
        assert "win_roll_range" not in sbody
        assert "next_draw" in sbody
        # Width, the nightly cap and the prize table all ship from the server so
        # the client can't tell players a different game to the one being run.
        assert sbody["digits"] == LOTTERY_DIGITS
        assert sbody["max_tickets"] == LOTTERY_MAX_TICKETS_PER_DRAW
        assert sbody["my_allowance"] == LOTTERY_MAX_TICKETS_PER_DRAW
        assert sbody["consolation_prizes"] == {
            str(d): m for d, m in sorted(LOTTERY_CONSOLATION_PRIZES.items())
        }
        buy = await client.post("/api/lottery/buy", headers=headers, json={"amount": 3})
        assert buy.status == 200
        b = await buy.json()
        assert len(b["tickets"]) == 3 and b["new_balance"] == 4700
        # The bought tickets now show up in the state's total, and eat into
        # this player's nightly allowance.
        st2 = await client.get("/api/lottery?as_user=123", headers=headers)
        body2 = await st2.json()
        assert body2["total_tickets"] == 3
        assert body2["my_allowance"] == LOTTERY_MAX_TICKETS_PER_DRAW - 3
    finally:
        await client.close()


async def test_lottery_buy_refuses_to_exceed_the_nightly_cap():
    """The exploit this closes: Quick Picks in one order are drawn without
    replacement, so a big enough order IS the whole number space — a bought,
    guaranteed jackpot. The cap is checked before any money moves."""
    from utils.constants import LOTTERY_MAX_TICKETS_PER_DRAW as CAP

    cog, lb = make_cog({123: 10 ** 15}, with_lottery=True)
    lottery = cog.bot.get_cog("Lottery")
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        before = lb.server_leaderboard.balances[123]
        over = await client.post("/api/lottery/buy", headers=headers,
                                 json={"amount": CAP + 1})
        assert over.status == 409
        body = await over.json()
        assert body["success"] is False and body["max_tickets"] == CAP
        # Refused BEFORE charging — no tickets, no money moved.
        assert len(lottery.data["tickets"]) == 0
        assert lb.server_leaderboard.balances[123] == before

        # Right up to the cap is fine; one more after that is not.
        ok = await client.post("/api/lottery/buy", headers=headers, json={"amount": CAP})
        assert ok.status == 200
        assert len(lottery.data["tickets"]) == CAP
        again = await client.post("/api/lottery/buy", headers=headers, json={"amount": 1})
        assert again.status == 409
    finally:
        await client.close()


async def test_alarm_pull_fines_and_allows_negative():
    cog, lb = make_cog({123: 300})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/casino/alarm/pull", headers=headers, json={})
        assert resp.status == 200
        body = await resp.json()
        assert body["success"] is True
        assert body["fine"] == 500
        # 300 - 500 goes negative — the fine is a penalty, not a wager.
        assert body["new_balance"] == -200
        # Audited under the non-gambling fire_alarm key (excluded from house net).
        assert any(
            c["game_key"] == "fire_alarm" and c["amount_delta"] == -500 and c["outcome"] == "pull"
            for c in lb.audit_calls
        )
    finally:
        await client.close()


async def test_trivia_answer_without_question_400():
    cog, _ = make_cog({123: 5000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/trivia/answer", headers=headers, json={"answer": "x"})
        assert resp.status == 400
    finally:
        await client.close()


async def test_music_queue_user_not_in_voice():
    # No guild membership / not in a voice channel -> can't tell where to play.
    cog, _ = make_cog({123: 5000}, with_music=True)
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/music/queue", headers=headers, json={"query": "test", "position": "end"})
        assert resp.status == 400
    finally:
        await client.close()


async def test_music_queue_joins_and_enqueues():
    # Requester is in a voice channel -> route through Music.enqueue_external.
    cog, _ = make_cog({123: 5000}, with_music=True)
    cog.bot.guilds = [FakeGuild([FakeVoiceMember(123, in_voice=True)])]
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/music/queue", headers=headers, json={"query": "never gonna give you up", "position": "next"})
        assert resp.status == 200
        body = await resp.json()
        assert body["success"] is True
        assert body["queued"] == "never gonna give you up"
        assert body["position"] == "next"
        member, query, front = cog.bot._music.last_enqueue
        assert query == "never gonna give you up"
        assert front is True
    finally:
        await client.close()


async def test_music_state():
    cog, _ = make_cog({123: 5000}, with_music=True)
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.get("/api/music/state", headers=headers)
        assert resp.status == 200
        body = await resp.json()
        assert body["current"]["title"] == "Test Song"
        assert body["queue_len"] == 1
        assert body["connected"] is False  # no voice client in tests
    finally:
        await client.close()


async def test_music_state_carries_radio_payload():
    # The radio bypasses the queue entirely, so without this the Music screen
    # would read "nothing playing" during a broadcast.
    cog, _ = make_cog({123: 5000}, with_music=True, with_radio=True)
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        body = await (await client.get("/api/music/state", headers=headers)).json()
        # No voice client in tests -> no guild to read a session from.
        assert body["radio"] == {"on_air": False}
    finally:
        await client.close()


async def test_music_state_without_radio_cog_still_reports_off_air():
    cog, _ = make_cog({123: 5000}, with_music=True)
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        body = await (await client.get("/api/music/state", headers=headers)).json()
        assert body["radio"] == {"on_air": False}
    finally:
        await client.close()


async def test_radio_stations_lineup():
    cog, _ = make_cog({123: 5000}, with_radio=True)
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        body = await (await client.get("/api/radio/stations", headers=headers)).json()
        assert [s["key"] for s in body["stations"]] == ["nonstoppop", "vladivostok", "bangers"]
        # Games are derived from payload order, which the cog sorts by GAME_ORDER.
        assert body["games"] == ["GTA V", "GTA IV", "Custom"]
    finally:
        await client.close()


async def test_radio_stations_without_the_cog():
    cog, _ = make_cog({123: 5000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        body = await (await client.get("/api/radio/stations", headers=headers)).json()
        assert body == {"stations": [], "games": []}
    finally:
        await client.close()


async def test_radio_tune_requires_the_caller_in_voice():
    cog, _ = make_cog({123: 5000}, with_radio=True)
    cog.bot.guilds = [FakeGuild([FakeVoiceMember(123, in_voice=False)])]
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/radio/tune", headers=headers, json={"station": "nonstoppop"})
        assert resp.status == 400
        assert (await resp.json())["success"] is False
        assert cog.bot._radio.tuned is None
    finally:
        await client.close()


async def test_radio_tune_routes_to_the_cog():
    cog, _ = make_cog({123: 5000}, with_music=True, with_radio=True)
    cog.bot.guilds = [FakeGuild([FakeVoiceMember(123, in_voice=True)])]
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/radio/tune", headers=headers, json={"station": "nonstoppop"})
        assert resp.status == 200
        body = await resp.json()
        assert body["success"] is True
        assert body["station"] == "Non-Stop-Pop FM"
        # The music state rides along so the client doesn't need a second poll.
        assert "queue_len" in body
        _member, station = cog.bot._radio.tuned
        assert station == "nonstoppop"
    finally:
        await client.close()


async def test_radio_tune_reports_an_unknown_station():
    cog, _ = make_cog({123: 5000}, with_radio=True)
    cog.bot.guilds = [FakeGuild([FakeVoiceMember(123, in_voice=True)])]
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/radio/tune", headers=headers, json={"station": "nope"})
        assert resp.status == 400
        assert "No station matching" in (await resp.json())["reason"]
    finally:
        await client.close()


async def test_radio_tune_needs_a_station():
    cog, _ = make_cog({123: 5000}, with_radio=True)
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/radio/tune", headers=headers, json={"station": "  "})
        assert resp.status == 400
    finally:
        await client.close()


async def test_radio_off_without_a_voice_client():
    cog, _ = make_cog({123: 5000}, with_radio=True)
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/radio/off", headers=headers, json={})
        assert resp.status == 400
        assert (await resp.json())["success"] is False
        assert cog.bot._radio.off_calls == 0
    finally:
        await client.close()


async def test_music_control_not_connected():
    cog, _ = make_cog({123: 5000}, with_music=True)
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/music/control", headers=headers, json={"action": "skip"})
        assert resp.status == 400  # not in a voice channel
    finally:
        await client.close()


async def test_gamestats_self_and_server():
    cog, _ = make_cog({123: 5000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        r = await client.get("/api/economy/gamestats?range=week&scope=self", headers=headers)
        assert r.status == 200
        body = await r.json()
        assert body["summary"]["total"] == 2
        assert body["summary"]["win"] == 1 and body["summary"]["loss"] == 1
        srv = await client.get("/api/economy/gamestats?range=all&scope=server", headers=headers)
        assert srv.status == 200
        assert "visualcoinflip" in (await srv.json())["summary"]["games"]
    finally:
        await client.close()


async def test_admin_whoami():
    cog, lb = make_cog({123: 5000})  # 123 is admin in the fake
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.get("/api/admin/whoami", headers=headers)
        assert resp.status == 200
        assert (await resp.json())["is_admin"] is True
        # A non-admin token resolves is_admin False.
        h9 = with_token(cog, "tok9", 999)
        r2 = await client.get("/api/admin/whoami", headers=h9)
        assert (await r2.json())["is_admin"] is False
    finally:
        await client.close()


async def test_admin_audit_gated():
    cog, _ = make_cog({123: 5000})
    client = await make_client(cog)
    try:
        # Non-admin -> 403.
        h9 = with_token(cog, "tok9", 999)
        r = await client.get("/api/admin/audit", headers=h9)
        assert r.status == 403
        # Admin -> entries.
        h1 = with_token(cog, "utok", 123)
        ok = await client.get("/api/admin/audit?limit=10", headers=h1)
        assert ok.status == 200
        assert (await ok.json())["entries"][0]["audit_id"] == "AAAA1111"
    finally:
        await client.close()


async def test_admin_refund():
    cog, lb = make_cog({123: 5000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/admin/refund", headers=headers, json={"audit_id": "AAAA1111", "reason": "test"})
        assert resp.status == 200
        body = await resp.json()
        assert body["success"] is True
        assert body["refunded_delta"] == -100  # reverse a +100 win
        assert body["target_user_id"] == 123
    finally:
        await client.close()


async def test_admin_refund_forbidden_for_non_admin():
    cog, _ = make_cog({123: 5000})
    h9 = with_token(cog, "tok9", 999)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/admin/refund", headers=h9, json={"audit_id": "AAAA1111"})
        assert resp.status == 403
    finally:
        await client.close()


async def test_pets_mine_and_bestiary():
    cog, _ = make_cog({123: 5000}, with_pets=True)
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        mine = await client.get("/api/pets/mine/123", headers=headers)
        assert mine.status == 200
        mb = await mine.json()
        assert mb["active_pet_id"] == "p1"
        assert mb["pets"][0]["name"] == "Flamepup"
        best = await client.get("/api/pets/bestiary", headers=headers)
        assert best.status == 200
        assert len((await best.json())["species"]) > 0
    finally:
        await client.close()


async def test_pets_battle():
    cog, _ = make_cog({123: 5000}, with_pets=True)
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/pets/battle", headers=headers, json={})
        assert resp.status == 200
        body = await resp.json()
        assert body["success"] is True
        assert isinstance(body["won"], bool)
        assert body["log"] and body["npc"]["name"]
        assert "new_balance" in body
    finally:
        await client.close()


async def test_pets_battle_no_active_400():
    cog, _ = make_cog({123: 5000}, with_pets=True)
    cog.bot._pets.users[123]["active_pet_id"] = None
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/pets/battle", headers=headers, json={})
        assert resp.status == 400
    finally:
        await client.close()


async def test_quest_start_and_complete():
    cog, _ = make_cog({123: 5000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        start = await client.post("/api/quests/start", headers=headers, json={})
        assert start.status == 200
        node = await start.json()
        assert node["success"] is True and node["title"] and node["choices"]
        for _ in range(12):
            if not node["choices"]:
                break
            nxt = node["choices"][0]["next_node"]
            r = await client.post("/api/quests/choose", headers=headers, json={"next_node": nxt})
            assert r.status == 200
            node = await r.json()
            if node.get("result"):
                break
        assert "result" in node
        assert node["result"]["outcome"] in ("win", "loss")
        assert "new_balance" in node["result"]
    finally:
        await client.close()


async def test_quest_choose_without_active_400():
    cog, _ = make_cog({123: 5000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        r = await client.post("/api/quests/choose", headers=headers, json={"next_node": "x"})
        assert r.status == 400
    finally:
        await client.close()


async def test_effects_lists_active_buffs():
    import time as _t
    cog, lb = make_cog({123: 5000})
    lb.server_leaderboard.buffs[123] = {"luck_charm_expires_at": _t.time() + 3600, "curse_expires_at": 0.0}
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.get("/api/economy/effects/123", headers=headers)
        assert resp.status == 200
        labels = [e["label"] for e in (await resp.json())["effects"]]
        assert "Luck Charm" in labels
    finally:
        await client.close()


async def test_effects_empty_when_none():
    cog, _ = make_cog({123: 5000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.get("/api/economy/effects/123", headers=headers)
        assert resp.status == 200
        assert (await resp.json())["effects"] == []
    finally:
        await client.close()


async def test_networth_returns_total():
    cog, _ = make_cog({123: 5000}, with_economy=True)
    client = await make_client(cog)
    try:
        resp = await client.get("/api/economy/networth/123", headers=AUTH)
        assert resp.status == 200
        body = await resp.json()
        assert body["net_worth"] == 1_234_567
        assert body["user_id"] == 123
    finally:
        await client.close()


async def test_portfolio_returns_positions():
    cog, _ = make_cog({123: 5000}, with_economy=True)
    client = await make_client(cog)
    try:
        resp = await client.get("/api/economy/portfolio/123", headers=AUTH)
        assert resp.status == 200
        body = await resp.json()
        assert body["bank_balance"] == 25000
        assert body["bonds"][0]["amount"] == 5000
        assert body["stocks"][0]["ticker"] == "AAPL"
        assert body["crypto"] == []
    finally:
        await client.close()


async def test_networth_503_when_economy_cog_absent():
    cog, _ = make_cog({123: 5000}, with_economy=False)
    client = await make_client(cog)
    try:
        resp = await client.get("/api/economy/networth/123", headers=AUTH)
        assert resp.status == 503
    finally:
        await client.close()


async def test_networth_requires_auth():
    cog, _ = make_cog({123: 5000}, with_economy=True)
    client = await make_client(cog)
    try:
        resp = await client.get("/api/economy/networth/123")
        assert resp.status == 401
    finally:
        await client.close()


# ── Discord-token auth (browser-facing path) ─────────────────────────────────
async def test_token_auth_reads_own_balance():
    cog, _ = make_cog({123: 5000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.get("/api/economy/balance/123", headers=headers)
        assert resp.status == 200
        body = await resp.json()
        assert body["currency"] == 5000
    finally:
        await client.close()


async def test_token_auth_cannot_read_other_user():
    cog, _ = make_cog({123: 5000})
    headers = with_token(cog, "utok", 123)  # token is user 123
    client = await make_client(cog)
    try:
        resp = await client.get("/api/economy/balance/999", headers=headers)
        assert resp.status == 403
    finally:
        await client.close()


async def test_invalid_token_rejected():
    cog, _ = make_cog({123: 5000})
    client = await make_client(cog)
    try:
        resp = await client.get(
            "/api/economy/balance/123", headers={"Authorization": "Bearer not-registered"}
        )
        assert resp.status == 401
    finally:
        await client.close()


async def test_token_auth_derives_user_id_from_token():
    cog, lb = make_cog({123: 5000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        # No user_id in the body — the server must derive it from the token for
        # a money-moving POST (here a coinflip). Outcome is RNG, but the audit
        # attribution is deterministic.
        resp = await client.post(
            "/api/games/coinflip",
            headers=headers,
            json={"choice": "heads", "bet": 1000},
        )
        assert resp.status == 200
        # The audited transaction is attributed to the token's user + identity,
        # never a client-supplied id.
        assert lb.audit_calls[0]["user_id"] == 123
        assert lb.audit_calls[0]["user_identity"]["username"] == "alice"
    finally:
        await client.close()


async def test_token_auth_rejects_spoofed_user_id():
    cog, lb = make_cog({123: 5000, 999: 5000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        # Token is 123 but body claims 999 — must be rejected before any money
        # moves (the rejection happens in _resolve_user, ahead of the game).
        resp = await client.post(
            "/api/games/coinflip",
            headers=headers,
            json={"user_id": 999, "choice": "heads", "bet": 1000},
        )
        assert resp.status == 403
        assert lb.server_leaderboard.balances[999] == 5000
        assert lb.server_leaderboard.balances[123] == 5000
        assert lb.audit_calls == []
    finally:
        await client.close()


# ── bank deposit / withdraw (writes) ─────────────────────────────────────────
async def test_bank_deposit_via_token():
    cog, _ = make_cog({123: 5000}, with_economy=True)
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post(
            "/api/economy/bank/deposit", headers=headers, json={"amount": 1000}
        )
        assert resp.status == 200
        body = await resp.json()
        assert body["success"] is True
        assert body["bank_balance"] == 26000
        # deposit_funds was called with the token's user_id.
        assert cog.economy.deposit_calls[0][0] == 123
    finally:
        await client.close()


async def test_bank_withdraw_insufficient_returns_402():
    cog, _ = make_cog({123: 5000}, with_economy=True)
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post(
            "/api/economy/bank/withdraw", headers=headers, json={"amount": 99999}
        )
        assert resp.status == 402
        body = await resp.json()
        assert body["success"] is False
    finally:
        await client.close()


async def test_bank_withdraw_cooldown_returns_429():
    cog, _ = make_cog({123: 5000}, with_economy=True)
    cog.economy.fail_withdraw_cooldown = True
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post(
            "/api/economy/bank/withdraw", headers=headers, json={"amount": 100}
        )
        assert resp.status == 429
    finally:
        await client.close()


async def test_bank_deposit_idempotent():
    cog, _ = make_cog({123: 5000}, with_economy=True)
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        payload = {"amount": 1000, "idempotency_key": "dep-1"}
        first = await (await client.post("/api/economy/bank/deposit", headers=headers, json=payload)).json()
        second = await (await client.post("/api/economy/bank/deposit", headers=headers, json=payload)).json()
        assert first == second
        assert len(cog.economy.deposit_calls) == 1  # only executed once
    finally:
        await client.close()


async def test_bank_deposit_via_shared_secret_uses_body_user_id():
    cog, _ = make_cog({123: 5000}, with_economy=True)
    client = await make_client(cog)
    try:
        resp = await client.post(
            "/api/economy/bank/deposit", headers=AUTH, json={"user_id": 123, "amount": 1000}
        )
        assert resp.status == 200
        assert cog.economy.deposit_calls[0][0] == 123
    finally:
        await client.close()


# ── investments (stock / bond writes) ────────────────────────────────────────
async def test_stock_buy_success():
    cog, _ = make_cog({123: 5000}, with_economy=True)
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post(
            "/api/economy/invest/stock/buy", headers=headers, json={"ticker": "aapl", "shares": 5}
        )
        assert resp.status == 200
        body = await resp.json()
        assert body["success"] is True
        assert body["ticker"] == "AAPL"
        assert body["position_id"] == "S1"
    finally:
        await client.close()


async def test_stock_buy_insufficient_402():
    cog, _ = make_cog({123: 5000}, with_economy=True)
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post(
            "/api/economy/invest/stock/buy", headers=headers, json={"ticker": "aapl", "shares": 5000}
        )
        assert resp.status == 402
    finally:
        await client.close()


async def test_stock_sell_success():
    cog, _ = make_cog({123: 5000}, with_economy=True)
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post(
            "/api/economy/invest/stock/sell", headers=headers, json={"position_id": "S1"}
        )
        assert resp.status == 200
        body = await resp.json()
        assert body["pnl"] == 100
    finally:
        await client.close()


async def test_bond_buy_success():
    cog, _ = make_cog({123: 5000}, with_economy=True)
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post(
            "/api/economy/invest/bond", headers=headers, json={"bond_type": "short", "amount": 1000}
        )
        assert resp.status == 200
        body = await resp.json()
        assert body["bond_id"] == "B1"
    finally:
        await client.close()


async def test_bond_buy_invalid_type_400():
    cog, _ = make_cog({123: 5000}, with_economy=True)
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post(
            "/api/economy/invest/bond", headers=headers, json={"bond_type": "forever", "amount": 1000}
        )
        assert resp.status == 400
    finally:
        await client.close()


async def test_commodity_buy_and_sell():
    cog, _ = make_cog({123: 5000}, with_economy=True)
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        buy = await client.post(
            "/api/economy/invest/commodity/buy", headers=headers, json={"asset": "gold", "amount": 1000}
        )
        assert buy.status == 200
        assert (await buy.json())["position_id"] == "C1"

        bad = await client.post(
            "/api/economy/invest/commodity/buy", headers=headers, json={"asset": "unobtainium", "amount": 1000}
        )
        assert bad.status == 400

        sell = await client.post(
            "/api/economy/invest/commodity/sell", headers=headers, json={"position_id": "C1"}
        )
        assert sell.status == 200
        assert (await sell.json())["pnl"] == 50
    finally:
        await client.close()


async def test_tickers_stock_and_filter():
    cog, _ = make_cog({123: 5000})  # no economy cog needed
    client = await make_client(cog)
    try:
        resp = await client.get("/api/economy/tickers?kind=stock", headers=AUTH)
        assert resp.status == 200
        values = [t["value"] for t in (await resp.json())["tickers"]]
        assert "AAPL" in values

        filtered = await client.get("/api/economy/tickers?kind=stock&q=nvd", headers=AUTH)
        fvals = [t["value"] for t in (await filtered.json())["tickers"]]
        assert fvals == ["NVDA"]
    finally:
        await client.close()


async def test_tickers_commodity():
    cog, _ = make_cog({123: 5000})
    client = await make_client(cog)
    try:
        resp = await client.get("/api/economy/tickers?kind=commodity", headers=AUTH)
        assert resp.status == 200
        body = await resp.json()
        assert body["kind"] == "commodity"
        assert isinstance(body["tickers"], list)
    finally:
        await client.close()


async def test_tickers_requires_auth():
    cog, _ = make_cog({123: 5000})
    client = await make_client(cog)
    try:
        resp = await client.get("/api/economy/tickers?kind=stock")
        assert resp.status == 401
    finally:
        await client.close()


# ── Xtreme Hold'em endpoints ─────────────────────────────────────────────────
async def test_xth_deal_deducts_and_hides_dealer():
    cog, lb = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/games/xtreme/deal", headers=headers, json={"ante": 100, "trips": 0})
        assert resp.status == 200
        body = await resp.json()
        assert body["phase"] == "preflop"
        assert len(body["player"]) == 2
        assert body["dealer"][0]["rank"] == "?"  # hidden
        assert body["community"] == []
        assert lb.server_leaderboard.balances[123] == 999_800  # ante + blind deducted
    finally:
        await client.close()


async def test_xth_deal_conflict_when_active():
    cog, _ = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        await client.post("/api/games/xtreme/deal", headers=headers, json={"ante": 100})
        resp = await client.post("/api/games/xtreme/deal", headers=headers, json={"ante": 100})
        assert resp.status == 409
    finally:
        await client.close()


async def test_xth_play_resolves_and_clears():
    cog, _ = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        await client.post("/api/games/xtreme/deal", headers=headers, json={"ante": 100})
        resp = await client.post("/api/games/xtreme/action", headers=headers, json={"decision": "play4"})
        assert resp.status == 200
        body = await resp.json()
        assert body["resolved"] is True
        assert body["result"]["outcome"] in ("win", "loss", "push")
        assert "new_balance" in body
        # Game cleared -> a fresh deal works.
        again = await client.post("/api/games/xtreme/deal", headers=headers, json={"ante": 100})
        assert again.status == 200
    finally:
        await client.close()


async def test_xth_wrong_decision_for_phase():
    cog, _ = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        await client.post("/api/games/xtreme/deal", headers=headers, json={"ante": 100})
        # play2 is only valid on the flop, not preflop.
        resp = await client.post("/api/games/xtreme/action", headers=headers, json={"decision": "play2"})
        assert resp.status == 400
    finally:
        await client.close()


# ── Video Poker endpoints ────────────────────────────────────────────────────
async def test_vp_deal_and_draw():
    cog, _ = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        deal = await client.post("/api/games/videopoker/deal", headers=headers, json={"bet": 100})
        assert deal.status == 200
        dbody = await deal.json()
        assert len(dbody["hand"]) == 5
        assert dbody["drawn"] is False

        draw = await client.post(
            "/api/games/videopoker/draw", headers=headers, json={"holds": [True, False, True, False, True]}
        )
        assert draw.status == 200
        body = await draw.json()
        assert body["drawn"] is True
        assert "result" in body and "rank" in body["result"]
        assert "new_balance" in body
        # A winning draw now offers Double-or-Nothing and keeps the hand alive;
        # collect to clear it so the fresh deal isn't a conflict.
        if body.get("phase") == "double_offer":
            await client.post("/api/games/videopoker/double", headers=headers, json={"action": "collect"})
        again = await client.post("/api/games/videopoker/deal", headers=headers, json={"bet": 100})
        assert again.status == 200
    finally:
        await client.close()


async def test_vp_variant_and_double_or_nothing():
    cog, lb = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        # Deal a Bonus Poker hand, then rig quad aces for a guaranteed win.
        deal = await client.post("/api/games/videopoker/deal", headers=headers, json={"bet": 100, "variant": "bonus"})
        assert deal.status == 200 and (await deal.json())["variant"] == "bonus"
        game = cog.vp_games[123]["game"]
        game.hand = [{"rank": "A", "suit": s} for s in ("♠", "♥", "♦", "♣")] + [{"rank": "5", "suit": "♠"}]
        draw = await client.post("/api/games/videopoker/draw", headers=headers, json={"holds": [True] * 5})
        dbody = await draw.json()
        assert dbody["result"]["rank"] == "four_aces" and dbody["result"]["multiplier"] == 80
        assert dbody["phase"] == "double_offer"

        # Start the double, then rig a winning pick (player K beats dealer 5).
        start = await client.post("/api/games/videopoker/double", headers=headers, json={"action": "start"})
        assert start.status == 200 and (await start.json())["phase"] == "double_pick"
        game.double_cards = [{"rank": "5", "suit": "♠"}, {"rank": "K", "suit": "♥"},
                             {"rank": "2", "suit": "♦"}, {"rank": "3", "suit": "♣"}, {"rank": "4", "suit": "♠"}]
        pick = await client.post("/api/games/videopoker/double", headers=headers, json={"action": "pick", "index": 1})
        pbody = await pick.json()
        assert pbody["double_result"]["outcome"] == "win"
        assert pbody["payout"] == 16000  # 8000 winnings doubled
        assert pbody["phase"] == "done"
        assert 123 not in cog.vp_games  # cleared after the final double
        # A double with no active hand is a 400.
        none = await client.post("/api/games/videopoker/double", headers=headers, json={"action": "start"})
        assert none.status == 400
    finally:
        await client.close()


async def test_vp_deal_conflict():
    cog, _ = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        await client.post("/api/games/videopoker/deal", headers=headers, json={"bet": 100})
        resp = await client.post("/api/games/videopoker/deal", headers=headers, json={"bet": 100})
        assert resp.status == 409
    finally:
        await client.close()


async def test_vp_draw_without_hand_400():
    cog, _ = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/games/videopoker/draw", headers=headers, json={"holds": [False] * 5})
        assert resp.status == 400
    finally:
        await client.close()


# ── simple games endpoints (blackjack / slots / high-low) ────────────────────
async def test_slots_spin():
    cog, _ = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/games/slots/spin", headers=headers, json={"bet": 100})
        assert resp.status == 200
        body = await resp.json()
        assert len(body["reels"]) == 3
        assert "net" in body and "new_balance" in body and "audit_id" in body
    finally:
        await client.close()


async def test_blackjack_deal_and_stand():
    cog, _ = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        deal = await client.post("/api/games/blackjack/deal", headers=headers, json={"bet": 100})
        assert deal.status == 200
        dbody = await deal.json()
        assert len(dbody["player"]) == 2
        if not dbody.get("resolved"):
            assert dbody["dealer"][1]["rank"] == "?"  # hole hidden
            resp = await client.post("/api/games/blackjack/action", headers=headers, json={"action": "stand"})
            assert resp.status == 200
            body = await resp.json()
            assert body["resolved"] is True
            assert body["result"]["outcome"] in ("win", "loss", "push", "blackjack")
            assert "audit_id" in body
    finally:
        await client.close()


async def test_forfeit_in_progress_blackjack():
    cog, _ = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        deal = await client.post("/api/games/blackjack/deal", headers=headers, json={"bet": 100})
        if (await deal.json()).get("resolved"):
            return  # natural blackjack already settled; nothing to forfeit
        assert 123 in cog.bj_games
        resp = await client.post("/api/games/forfeit", headers=headers, json={"game": "blackjack"})
        assert resp.status == 200
        body = await resp.json()
        assert body["success"] is True and body["forfeited"] is True
        assert body["committed"] == 100
        assert 123 not in cog.bj_games  # cleared out of limbo
    finally:
        await client.close()


async def test_forfeit_idempotent_when_no_game():
    cog, _ = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/games/forfeit", headers=headers, json={"game": "mines"})
        assert resp.status == 200
        body = await resp.json()
        assert body["success"] is True and body["forfeited"] is False
    finally:
        await client.close()


async def test_forfeit_unknown_game():
    cog, _ = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/games/forfeit", headers=headers, json={"game": "nope"})
        assert resp.status == 400
    finally:
        await client.close()


async def test_highlow_deal_and_guess():
    cog, _ = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        deal = await client.post("/api/games/highlow/deal", headers=headers, json={"bet": 100})
        assert deal.status == 200
        assert "base" in (await deal.json())
        resp = await client.post("/api/games/highlow/guess", headers=headers, json={"direction": "higher"})
        assert resp.status == 200
        body = await resp.json()
        assert body["result"]["outcome"] in ("win", "loss", "push")
        assert "audit_id" in body
    finally:
        await client.close()


async def test_horserace_run_and_roster():
    cog, _ = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        horses = await client.get("/api/games/horserace/horses", headers=headers)
        assert horses.status == 200
        assert len((await horses.json())["horses"]) == 5

        resp = await client.post("/api/games/horserace/run", headers=headers, json={"bet": 100, "pick": 1})
        assert resp.status == 200
        body = await resp.json()
        assert "won" in body and "net" in body and "new_balance" in body and "audit_id" in body
    finally:
        await client.close()


async def test_war_play():
    cog, _ = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/games/war/play", headers=headers, json={"bet": 100})
        assert resp.status == 200
        body = await resp.json()
        assert body["outcome"] in ("win", "loss", "push")
        assert "audit_id" in body
    finally:
        await client.close()


async def test_baccarat_and_bad_side():
    cog, _ = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        ok = await client.post("/api/games/baccarat/play", headers=headers, json={"bet": 100, "side": "banker"})
        assert ok.status == 200
        bad = await client.post("/api/games/baccarat/play", headers=headers, json={"bet": 100, "side": "nope"})
        assert bad.status == 400
    finally:
        await client.close()


async def test_roulette_and_keno_and_plinko():
    cog, _ = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        r = await client.post("/api/games/roulette/play", headers=headers, json={"bet": 100, "bet_type": "red"})
        assert r.status == 200 and "number" in (await r.json())
        rbad = await client.post("/api/games/roulette/play", headers=headers, json={"bet": 100, "bet_type": "purple"})
        assert rbad.status == 400
        k = await client.post("/api/games/keno/play", headers=headers, json={"bet": 100, "picks": [1, 2, 3]})
        assert k.status == 200 and "matches" in (await k.json())
        kbad = await client.post("/api/games/keno/play", headers=headers, json={"bet": 100, "picks": list(range(1, 12))})
        assert kbad.status == 400
        p = await client.post("/api/games/plinko/play", headers=headers, json={"bet": 100})
        assert p.status == 200 and "slot" in (await p.json())
    finally:
        await client.close()


async def test_craps_multibet_roll_and_validation():
    cog, _ = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        # Multiple simultaneous bets resolve in one roll; wager is their sum.
        c = await client.post("/api/games/craps/roll", headers=headers,
                              json={"bets": {"under": 100, "over": 50, "seven": 25}})
        assert c.status == 200
        body = await c.json()
        assert body["success"] is True
        assert len(body["dice"]) == 2 and 2 <= body["total"] <= 12
        assert body["wagered"] == 175
        assert {r["type"] for r in body["results"]} == {"under", "over", "seven"}
        # Empty / unknown bets are rejected.
        bad = await client.post("/api/games/craps/roll", headers=headers, json={"bets": {}})
        assert bad.status == 400
        unk = await client.post("/api/games/craps/roll", headers=headers, json={"bets": {"nope": 100}})
        assert unk.status == 400
    finally:
        await client.close()


async def test_scratch_tiers_and_play():
    cog, _ = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        tiers = await client.get("/api/games/scratch/tiers", headers=headers)
        assert tiers.status == 200
        keys = {t["key"] for t in (await tiers.json())["tiers"]}
        assert {"bronze", "ruby", "emerald", "platinum"} <= keys

        play = await client.post("/api/games/scratch/play", headers=headers, json={"tier": "bronze", "bet": 100})
        assert play.status == 200
        body = await play.json()
        assert body["success"] is True
        assert body["game_type"] == "matching" and len(body["grid"]) == 9
        assert "new_balance" in body and "win_lines" in body
        # Bet outside the tier bounds is a 400.
        bad = await client.post("/api/games/scratch/play", headers=headers, json={"tier": "platinum", "bet": 5})
        assert bad.status == 400
    finally:
        await client.close()


async def test_mines_flow():
    cog, _ = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        deal = await client.post("/api/games/mines/deal", headers=headers, json={"bet": 100, "mines": 3})
        assert deal.status == 200
        dbody = await deal.json()
        assert dbody["grid"] == 24 and dbody["multiplier"] == 1.0
        # Reveal a tile (may be safe or a mine — either is a valid 200).
        rv = await client.post("/api/games/mines/reveal", headers=headers, json={"idx": 10})
        assert rv.status == 200
        rbody = await rv.json()
        if not rbody.get("resolved"):
            co = await client.post("/api/games/mines/cashout", headers=headers, json={})
            assert co.status == 200
            assert (await co.json())["resolved"] is True
    finally:
        await client.close()


async def test_horserace_bad_pick_400():
    cog, _ = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/games/horserace/run", headers=headers, json={"bet": 100, "pick": 99})
        assert resp.status == 400
    finally:
        await client.close()


async def test_highlow_guess_without_round_400():
    cog, _ = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/games/highlow/guess", headers=headers, json={"direction": "higher"})
        assert resp.status == 400
    finally:
        await client.close()


# ── driving sim leaderboard endpoints ────────────────────────────────────────
class FakeScores:
    def __init__(self):
        self.submissions = []
        self.board = []

    async def submit_lap(self, user_id, username, track, time_ms):
        self.submissions.append((user_id, username, track, time_ms))
        return {"accepted": True, "improved": True, "best_ms": time_ms}

    def get_leaderboard(self, track, limit=10):
        return self.board


async def test_drive_score_via_token():
    cog, _ = make_cog({123: 5000})
    cog.scores = FakeScores()
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post(
            "/api/drive/score", headers=headers, json={"track": "oval", "time_ms": 45000}
        )
        assert resp.status == 200
        body = await resp.json()
        assert body["accepted"] is True
        # submitted with the token's user id + username
        assert cog.scores.submissions[0][0] == 123
        assert cog.scores.submissions[0][1] == "alice"
    finally:
        await client.close()


async def test_drive_score_bad_time():
    cog, _ = make_cog({123: 5000})
    cog.scores = FakeScores()
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post(
            "/api/drive/score", headers=headers, json={"track": "oval", "time_ms": "x"}
        )
        assert resp.status == 400
    finally:
        await client.close()


async def test_drive_leaderboard_via_shared_secret():
    cog, _ = make_cog({123: 5000})
    cog.scores = FakeScores()
    cog.scores.board = [{"user_id": 1, "username": "a", "best_ms": 30000}]
    client = await make_client(cog)
    try:
        # Trusted secret, no specific user — require_user=False path.
        resp = await client.get("/api/drive/leaderboard?track=oval", headers=AUTH)
        assert resp.status == 200
        body = await resp.json()
        assert body["leaderboard"][0]["best_ms"] == 30000
    finally:
        await client.close()


async def test_drive_leaderboard_requires_auth():
    cog, _ = make_cog({123: 5000})
    cog.scores = FakeScores()
    client = await make_client(cog)
    try:
        resp = await client.get("/api/drive/leaderboard?track=oval")
        assert resp.status == 401
    finally:
        await client.close()


# ── ActivityScores store (direct) ────────────────────────────────────────────
async def test_scores_keeps_only_best(tmp_path):
    store = ActivityScores(data_file=str(tmp_path / "scores.json"))
    r1 = await store.submit_lap(7, "bob", "oval", 60000)
    assert r1["improved"] is True and r1["best_ms"] == 60000
    r2 = await store.submit_lap(7, "bob", "oval", 70000)  # slower
    assert r2["improved"] is False and r2["best_ms"] == 60000
    r3 = await store.submit_lap(7, "bob", "oval", 55000)  # faster
    assert r3["improved"] is True and r3["best_ms"] == 55000


async def test_scores_leaderboard_sorted(tmp_path):
    store = ActivityScores(data_file=str(tmp_path / "scores.json"))
    await store.submit_lap(1, "a", "oval", 50000)
    await store.submit_lap(2, "b", "oval", 40000)
    await store.submit_lap(3, "c", "oval", 60000)
    board = store.get_leaderboard("oval")
    assert [r["user_id"] for r in board] == [2, 1, 3]


async def test_scores_rejects_unknown_track_and_range(tmp_path):
    store = ActivityScores(data_file=str(tmp_path / "scores.json"))
    assert (await store.submit_lap(1, "a", "nope", 50000))["accepted"] is False
    assert (await store.submit_lap(1, "a", "oval", 10))["accepted"] is False  # too fast


async def test_scores_persist_across_reload(tmp_path):
    path = str(tmp_path / "scores.json")
    store = ActivityScores(data_file=path)
    await store.submit_lap(9, "z", "oval", 42000)
    reloaded = ActivityScores(data_file=path)
    assert reloaded.get_leaderboard("oval")[0]["best_ms"] == 42000


# ── coinflip (server-authoritative wagering) ─────────────────────────────────
async def test_coinflip_win(monkeypatch):
    monkeypatch.setattr(activity_api.secrets, "randbelow", lambda n: 0)  # -> heads
    cog, lb = make_cog({123: 5000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post(
            "/api/games/coinflip", headers=headers, json={"choice": "heads", "bet": 1000}
        )
        assert resp.status == 200
        body = await resp.json()
        assert body["won"] is True
        assert body["result"] == "heads"
        assert body["payout"] == 2000
        assert body["net"] == 1000
        assert body["new_balance"] == 6000  # 5000 - 1000 + 2000
        assert lb.audit_calls[0]["game_key"] == "visualcoinflip"
        assert lb.audit_calls[0]["amount_delta"] == 1000
    finally:
        await client.close()


async def test_coinflip_loss(monkeypatch):
    monkeypatch.setattr(activity_api.secrets, "randbelow", lambda n: 1)  # -> tails
    cog, lb = make_cog({123: 5000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post(
            "/api/games/coinflip", headers=headers, json={"choice": "heads", "bet": 1000}
        )
        assert resp.status == 200
        body = await resp.json()
        assert body["won"] is False
        assert body["new_balance"] == 4000  # 5000 - 1000, no payout
        assert lb.audit_calls[0]["amount_delta"] == -1000
    finally:
        await client.close()


async def test_coinflip_win_daily_challenge_bonus(monkeypatch):
    """When coinflip is today's daily-challenge game, a win pays the +25%
    bonus and surfaces it as ``challenge_bonus``. Regression: coinflip settles
    inline (not via _settle_simple), so the bonus must be applied explicitly —
    previously it was silently skipped."""
    monkeypatch.setattr(activity_api.secrets, "randbelow", lambda n: 0)  # -> heads
    cog, lb = make_cog({123: 5000})
    monkeypatch.setattr(cog, "_todays_challenge_game", lambda: "coinflip")
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post(
            "/api/games/coinflip", headers=headers, json={"choice": "heads", "bet": 1000}
        )
        body = await resp.json()
        assert body["won"] is True
        assert body["net"] == 1000
        assert body["challenge_bonus"] == 250  # 25% of the 1000 net
        assert body["new_balance"] == 6250  # 6000 post-win + 250 bonus
        assert lb.audit_calls[-1]["game_key"] == "daily_challenge_bonus"
        assert lb.audit_calls[-1]["amount_delta"] == 250
    finally:
        await client.close()


async def test_coinflip_loss_no_daily_challenge_bonus(monkeypatch):
    """No bonus on a loss even when coinflip is the featured game."""
    monkeypatch.setattr(activity_api.secrets, "randbelow", lambda n: 1)  # -> tails
    cog, lb = make_cog({123: 5000})
    monkeypatch.setattr(cog, "_todays_challenge_game", lambda: "coinflip")
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post(
            "/api/games/coinflip", headers=headers, json={"choice": "heads", "bet": 1000}
        )
        body = await resp.json()
        assert body["won"] is False
        assert "challenge_bonus" not in body
        assert body["new_balance"] == 4000
        assert all(c["game_key"] != "daily_challenge_bonus" for c in lb.audit_calls)
    finally:
        await client.close()


async def test_coinflip_win_luck_charm_scales_gross_payout(monkeypatch):
    """Buff parity: a luck charm scales the gross 2x return like the command coinflip."""
    monkeypatch.setattr(activity_api.secrets, "randbelow", lambda n: 0)  # -> heads
    cog, lb = make_cog({123: 5000})
    lb.server_leaderboard.winnings_multiplier = (1.1, [{"type": "luck_charm", "multiplier": 1.1}])
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post(
            "/api/games/coinflip", headers=headers, json={"choice": "heads", "bet": 1000}
        )
        body = await resp.json()
        assert body["payout"] == 2200  # 2000 * 1.1
        assert body["net"] == 1200
        assert body["buff"]["multiplier"] == 1.1
        assert body["new_balance"] == 6200
        assert lb.audit_calls[0]["amount_delta"] == 1200
        assert (123, "visualcoinflip", True) in lb.server_leaderboard.game_results
    finally:
        await client.close()


async def test_coinflip_win_curse_voids_payout(monkeypatch):
    """Buff parity: a pending curse voids the whole winning payout (stake included)."""
    monkeypatch.setattr(activity_api.secrets, "randbelow", lambda n: 0)  # -> heads
    cog, lb = make_cog({123: 5000})
    lb.server_leaderboard.winnings_multiplier = (0.0, [{"type": "curse_applied", "multiplier": 0.0}])
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post(
            "/api/games/coinflip", headers=headers, json={"choice": "heads", "bet": 1000}
        )
        body = await resp.json()
        assert body["won"] is True
        assert body["payout"] == 0
        assert body["net"] == -1000
        assert body["buff"]["amount_after"] == 0
        assert body["new_balance"] == 4000
    finally:
        await client.close()


async def test_coinflip_loss_does_not_consume_buffs(monkeypatch):
    """No winnings -> the multiplier is never fetched, so a curse isn't burned on a loss."""
    monkeypatch.setattr(activity_api.secrets, "randbelow", lambda n: 1)  # -> tails
    cog, lb = make_cog({123: 5000})
    calls = []
    orig = lb.server_leaderboard.get_winnings_multiplier

    async def tracking(uid):
        calls.append(uid)
        return await orig(uid)

    lb.server_leaderboard.get_winnings_multiplier = tracking
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post(
            "/api/games/coinflip", headers=headers, json={"choice": "heads", "bet": 1000}
        )
        body = await resp.json()
        assert body["won"] is False
        assert body["buff"] is None
        assert calls == []
    finally:
        await client.close()


async def test_xth_buffs_scale_base_and_wheel_but_not_spin():
    """XH parity: multiplier hits the base net and Bonus Wheel, never the Bonus Spin."""
    cog, lb = make_cog({123: 0})
    lb.server_leaderboard.winnings_multiplier = (1.1, [{"type": "luck_charm", "multiplier": 1.1}])
    result = {
        "net": 1000 + 500 + 200,  # base 1000 + spin 500 + wheel 200
        "side": {
            "spin": {"bet": 100, "triggered": True, "label": "5x", "mult": 5, "result": 500},
            "wheel": {"triggered": True, "label": "2x", "mult": 2, "bonus": 200},
        },
    }
    net, buff = await cog._apply_xth_buffs(123, result)
    assert net == 1100 + 500 + 220
    assert result["net"] == net
    assert result["side"]["wheel"]["bonus"] == 220
    assert result["side"]["spin"]["result"] == 500  # untouched
    assert buff["multiplier"] == 1.1


async def test_xth_buffs_curse_voids_base_and_wheel_keeps_spin():
    cog, lb = make_cog({123: 0})
    lb.server_leaderboard.winnings_multiplier = (0.0, [{"type": "curse_applied", "multiplier": 0.0}])
    result = {
        "net": 1000 + 500 + 200,
        "side": {
            "spin": {"bet": 100, "triggered": True, "label": "5x", "mult": 5, "result": 500},
            "wheel": {"triggered": True, "label": "2x", "mult": 2, "bonus": 200},
        },
    }
    net, _ = await cog._apply_xth_buffs(123, result)
    assert net == 0 + 500 + 0
    assert result["side"]["wheel"]["bonus"] == 0


async def test_settle_simple_blackjack_push_not_scaled():
    """profit_only mode: a push refunds the stake unscaled even with a luck charm."""
    cog, lb = make_cog({123: 0})
    lb.server_leaderboard.winnings_multiplier = (1.1, [{"type": "luck_charm", "multiplier": 1.1}])
    nb, _aid, buff = await cog._settle_simple(
        123, {"username": "x"}, "visualblackjack", 0, 1000, profit_only=True
    )
    assert buff is None
    assert nb == 1000  # exactly the stake back


async def test_coinflip_insufficient_funds():
    cog, lb = make_cog({123: 500})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post(
            "/api/games/coinflip", headers=headers, json={"choice": "heads", "bet": 1000}
        )
        assert resp.status == 402
        assert lb.server_leaderboard.balances[123] == 500
        assert lb.audit_calls == []
    finally:
        await client.close()


async def test_coinflip_bad_choice():
    cog, _ = make_cog({123: 5000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post(
            "/api/games/coinflip", headers=headers, json={"choice": "edge", "bet": 1000}
        )
        assert resp.status == 400
    finally:
        await client.close()


# ── Music queue management: remove + reorder (appended) ────────────────────
def _seed_music_queue(cog, titles):
    cog.bot._music.queue = [{"title": t, "requested_by": "u"} for t in titles]


async def test_music_queue_remove_ok():
    cog, _ = make_cog({123: 5000}, with_music=True)
    _seed_music_queue(cog, ["a", "b", "c"])
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/music/queue/remove", headers=headers, json={"index": 1})
        assert resp.status == 200
        body = await resp.json()
        assert body["success"] is True
        assert body["removed"] == "b"
        assert [q["title"] for q in body["queue"]] == ["a", "c"]
        assert [q["title"] for q in cog.bot._music.queue] == ["a", "c"]
    finally:
        await client.close()


async def test_music_queue_remove_out_of_bounds():
    cog, _ = make_cog({123: 5000}, with_music=True)
    _seed_music_queue(cog, ["a", "b"])
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        for bad in (5, -1):
            resp = await client.post("/api/music/queue/remove", headers=headers, json={"index": bad})
            assert resp.status == 400
            body = await resp.json()
            assert body["success"] is False
        # queue untouched
        assert [q["title"] for q in cog.bot._music.queue] == ["a", "b"]
    finally:
        await client.close()


async def test_music_queue_remove_bad_type():
    cog, _ = make_cog({123: 5000}, with_music=True)
    _seed_music_queue(cog, ["a"])
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/music/queue/remove", headers=headers, json={"index": "nope"})
        assert resp.status == 400
    finally:
        await client.close()


async def test_music_queue_move_forward():
    cog, _ = make_cog({123: 5000}, with_music=True)
    _seed_music_queue(cog, ["a", "b", "c", "d"])
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        # move index 0 -> 2
        resp = await client.post("/api/music/queue/move", headers=headers, json={"from": 0, "to": 2})
        assert resp.status == 200
        body = await resp.json()
        assert body["success"] is True
        assert [q["title"] for q in body["queue"]] == ["b", "c", "a", "d"]
        assert [q["title"] for q in cog.bot._music.queue] == ["b", "c", "a", "d"]
    finally:
        await client.close()


async def test_music_queue_move_backward():
    cog, _ = make_cog({123: 5000}, with_music=True)
    _seed_music_queue(cog, ["a", "b", "c"])
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        # move index 2 -> 0
        resp = await client.post("/api/music/queue/move", headers=headers, json={"from": 2, "to": 0})
        assert resp.status == 200
        body = await resp.json()
        assert [q["title"] for q in body["queue"]] == ["c", "a", "b"]
    finally:
        await client.close()


async def test_music_queue_move_noop_same_index():
    cog, _ = make_cog({123: 5000}, with_music=True)
    _seed_music_queue(cog, ["a", "b"])
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/music/queue/move", headers=headers, json={"from": 1, "to": 1})
        assert resp.status == 200
        body = await resp.json()
        assert body["success"] is True
        assert [q["title"] for q in cog.bot._music.queue] == ["a", "b"]
    finally:
        await client.close()


async def test_music_queue_move_out_of_bounds():
    cog, _ = make_cog({123: 5000}, with_music=True)
    _seed_music_queue(cog, ["a", "b"])
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        for payload in ({"from": 0, "to": 9}, {"from": -1, "to": 0}, {"from": 5, "to": 0}):
            resp = await client.post("/api/music/queue/move", headers=headers, json=payload)
            assert resp.status == 400
        assert [q["title"] for q in cog.bot._music.queue] == ["a", "b"]
    finally:
        await client.close()


async def test_xth_tips_opt_in_returns_tip_and_strategy():
    """With tips on, deal returns a preflop tip and the resolve returns strategy."""
    cog, _ = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/games/xtreme/deal", headers=headers, json={"ante": 100, "tips": True})
        body = await resp.json()
        assert isinstance(body.get("tip"), str) and body["tip"]
        resp = await client.post("/api/games/xtreme/action", headers=headers, json={"decision": "play4"})
        body = await resp.json()
        assert body["resolved"] is True
        assert "recap" in body  # always-on What Happened (may be None)
        assert "strategy" in body  # opt-in strategy text
    finally:
        await client.close()


async def test_xth_no_tips_by_default():
    cog, _ = make_cog({123: 1_000_000})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/games/xtreme/deal", headers=headers, json={"ante": 100})
        body = await resp.json()
        assert "tip" not in body
        resp = await client.post("/api/games/xtreme/action", headers=headers, json={"decision": "play4"})
        body = await resp.json()
        assert body["resolved"] is True
        assert "recap" in body  # recap is always-on
        assert "strategy" not in body  # strategy stays opt-in
    finally:
        await client.close()


async def test_wavelength_settle_credits_rewards_once():
    """Reveal settles each scorer + psychic exactly once, with stats recorded."""
    import random as _random
    from utils.wavelength_table import WavelengthTable

    cog, lb = make_cog({100: 0, 101: 0, 102: 0})
    cog.wl_table = WavelengthTable(_random.Random(1))
    t = cog.wl_table
    t.seat("a", "Psychic", 100)
    t.seat("b", "Close", 101)
    t.seat("c", "Far", 102)
    t.start_round()
    t.target = 50  # deterministic
    assert t.submit_clue("a", "tepid bath water")["ok"]
    assert t.submit_guess("b", 51)["ok"]   # bullseye -> 200
    assert t.submit_guess("c", 99)["ok"]   # cold -> 0
    # All guessers locked -> counter phase; wrong L/R calls keep payouts flat.
    assert t.state == "counter"
    assert t.submit_counter("b", "right")["ok"]  # target 50 is LEFT of 51 -> wrong
    assert t.submit_counter("c", "right")["ok"]  # target 50 is LEFT of 99 -> wrong
    assert t.state == "reveal"

    await cog._wl_settle_if_revealed()
    assert lb.server_leaderboard.balances[101] == 200
    assert lb.server_leaderboard.balances[102] == 0
    assert lb.server_leaderboard.balances[100] == 50  # psychic: 1 scorer x 50
    assert (101, "wavelength", True) in lb.server_leaderboard.game_results
    assert (102, "wavelength", False) in lb.server_leaderboard.game_results
    assert any(c["game_key"] == "wavelength" for c in lb.audit_calls)

    # Second call is a no-op (idempotent per round).
    await cog._wl_settle_if_revealed()
    assert lb.server_leaderboard.balances[101] == 200


# ── Wordle endpoints ─────────────────────────────────────────────────────────
async def test_wordle_win_flow(monkeypatch):
    import cogs.casino_views.wordle_view as wv
    monkeypatch.setattr(wv, "get_daily_word", lambda: "APPLE")
    cog, lb = make_cog({123: 0})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        resp = await client.post("/api/games/wordle/state", headers=headers, json={})
        body = await resp.json()
        assert body["rows"] == [] and body["done"] is False

        resp = await client.post("/api/games/wordle/guess", headers=headers, json={"guess": "PLATE"})
        body = await resp.json()
        assert body["done"] is False and len(body["rows"]) == 1
        assert body["rows"][0]["states"][4] == "correct"   # E in place
        assert body["rows"][0]["states"][2] == "present"   # A elsewhere

        resp = await client.post("/api/games/wordle/guess", headers=headers, json={"guess": "apple"})
        body = await resp.json()
        assert body["done"] is True and body["won"] is True
        assert body["answer"] == "APPLE"
        assert body["reward"] == 500 + 800  # base + 2nd-guess bonus
        assert lb.server_leaderboard.balances[123] == 1300
        assert (123, "wordle", True) in lb.server_leaderboard.game_results
        assert any(c["game_key"] == "wordle" and c["outcome"] == "win_guess_2" for c in lb.audit_calls)

        # Once per day — both surfaces share the result store.
        resp = await client.post("/api/games/wordle/guess", headers=headers, json={"guess": "PLATE"})
        assert resp.status == 409
        resp = await client.post("/api/games/wordle/state", headers=headers, json={})
        body = await resp.json()
        assert body["done"] is True and body["answer"] == "APPLE"
    finally:
        await client.close()


async def test_wordle_loss_after_six_guesses(monkeypatch):
    import cogs.casino_views.wordle_view as wv
    monkeypatch.setattr(wv, "get_daily_word", lambda: "APPLE")
    cog, lb = make_cog({123: 0})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        for i in range(6):
            resp = await client.post("/api/games/wordle/guess", headers=headers, json={"guess": "WRONG"})
            body = await resp.json()
        assert body["done"] is True and body["won"] is False
        assert body["answer"] == "APPLE" and body["reward"] == 0
        assert lb.server_leaderboard.balances[123] == 0
        assert (123, "wordle", False) in lb.server_leaderboard.game_results
    finally:
        await client.close()


async def test_wordle_rejects_bad_guess():
    cog, _ = make_cog({123: 0})
    headers = with_token(cog, "utok", 123)
    client = await make_client(cog)
    try:
        for bad in ("ABS", "ABCDEF", "AB1DE", ""):
            resp = await client.post("/api/games/wordle/guess", headers=headers, json={"guess": bad})
            assert resp.status == 400
    finally:
        await client.close()


# ── Premium animated themes (one-time unlocks) ───────────────────────────────
async def test_theme_list_returns_catalog():
    cog, _ = make_cog()
    client = await make_client(cog)
    try:
        resp = await client.get("/api/shop/themes", headers=AUTH)
        assert resp.status == 200
        body = await resp.json()
        ids = {it["id"] for it in body["items"]}
        assert ids == {"theme_bubbles", "theme_chips", "theme_starfield", "theme_aurora",
                       "theme_neon", "theme_prism", "theme_inferno", "theme_frost", "theme_fireworks"}
        assert all(it["kind"] == "theme" for it in body["items"])
        assert all(it["cost"] >= 75_000 for it in body["items"])
    finally:
        await client.close()


async def test_theme_buy_success_audited_and_added_to_inventory():
    cog, lb = make_cog({123: 100_000})
    client = await make_client(cog)
    try:
        resp = await client.post("/api/shop/themes/buy", headers=AUTH, json={"user_id": "123", "item": "theme_bubbles"})
        assert resp.status == 200
        body = await resp.json()
        assert body["success"] is True
        assert body["id"] == "theme_bubbles"
        assert body["new_balance"] == 25_000
        assert body["audit_id"]
        # Balance deducted
        assert lb.server_leaderboard.balances[123] == 25_000
        # Ownership stored as an inventory item (qty 1)
        assert lb.server_leaderboard.inventories[123]["theme_bubbles"] == 1
        # Audited as a shop purchase
        assert any(c["game_key"] == "shop" and c["amount_delta"] == -75_000 for c in lb.audit_calls)
        # Readable via the inventory endpoint
        inv = await (await client.get("/api/inventory/123", headers=AUTH)).json()
        assert any(it["id"] == "theme_bubbles" and it["count"] == 1 for it in inv["inventory"])
    finally:
        await client.close()


async def test_theme_buy_double_purchase_rejected():
    cog, lb = make_cog({123: 1_000_000})
    client = await make_client(cog)
    try:
        first = await client.post("/api/shop/themes/buy", headers=AUTH, json={"user_id": "123", "item": "theme_chips"})
        assert first.status == 200
        balance_after_first = lb.server_leaderboard.balances[123]
        second = await client.post("/api/shop/themes/buy", headers=AUTH, json={"user_id": "123", "item": "theme_chips"})
        assert second.status == 409
        body = await second.json()
        assert body["success"] is False
        assert body["reason"] == "already owned"
        # No double charge, still owns exactly one.
        assert lb.server_leaderboard.balances[123] == balance_after_first
        assert lb.server_leaderboard.inventories[123]["theme_chips"] == 1
    finally:
        await client.close()


async def test_theme_buy_insufficient_funds_402():
    cog, lb = make_cog({123: 10_000})
    client = await make_client(cog)
    try:
        resp = await client.post("/api/shop/themes/buy", headers=AUTH, json={"user_id": "123", "item": "theme_aurora"})
        assert resp.status == 402
        body = await resp.json()
        assert body["success"] is False
        # No charge, no ownership granted.
        assert lb.server_leaderboard.balances[123] == 10_000
        assert lb.server_leaderboard.inventories.get(123, {}).get("theme_aurora", 0) == 0
    finally:
        await client.close()


async def test_theme_buy_unknown_item_400():
    cog, _ = make_cog({123: 1_000_000})
    client = await make_client(cog)
    try:
        resp = await client.post("/api/shop/themes/buy", headers=AUTH, json={"user_id": "123", "item": "theme_nope"})
        assert resp.status == 400
    finally:
        await client.close()


# ── Gin Rummy / Cribbage / Risk settle helpers ───────────────────────────────
async def test_gin_rummy_vs_ai_win_settles_with_buffs():
    from utils.gin_rummy import GinRummyGame

    cog, lb = make_cog({123: 0})
    lb.server_leaderboard.winnings_multiplier = (1.1, [{"type": "luck_charm", "multiplier": 1.1}])
    game = GinRummyGame()
    game.seat("ai", "House", 0)
    game.seat("p1", "Alice", 123)
    room = {"game": game, "stake": 1000, "vs_ai": True, "pot": 2000,
            "conns": {}, "seats": {"ai": {"uid": 0, "name": "House"},
                                   "p1": {"uid": 123, "name": "Alice"}},
            "settled": False, "settle_info": {}, "last_result": None}
    game.phase = "gameover"
    game._result = {"winner_uid": 123, "points": 30, "gin": False, "undercut": False}
    if game.result() is None:  # engine stores result differently — set directly
        game.result = lambda: {"winner_uid": 123, "points": 30, "gin": False, "undercut": False}
    await cog._gr_settle(room)
    # gross 2000 scaled by 1.1 = 2200 -> net 1200
    assert lb.server_leaderboard.balances[123] == 2200
    assert room["settle_info"]["p1"]["net"] == 1200
    assert (123, "ginrummy", True) in lb.server_leaderboard.game_results
    # idempotent
    await cog._gr_settle(room)
    assert lb.server_leaderboard.balances[123] == 2200


async def test_gin_rummy_pvp_forfeit_pays_opponent_raw():
    from utils.gin_rummy import GinRummyGame

    cog, lb = make_cog({1: 0, 2: 0})
    lb.server_leaderboard.winnings_multiplier = (1.1, [{"type": "luck_charm", "multiplier": 1.1}])
    game = GinRummyGame()
    game.seat("a", "Alice", 1)
    game.seat("b", "Bob", 2)
    game.start_hand()
    room = {"game": game, "stake": 500, "vs_ai": False, "pot": 1000,
            "conns": {}, "seats": {"a": {"uid": 1, "name": "Alice"},
                                   "b": {"uid": 2, "name": "Bob"}},
            "settled": False, "settle_info": {}, "last_result": None}
    await cog._gr_settle(room, forfeit_pid="b")
    # PvP: winner takes pot raw (no buff on other players' money).
    assert lb.server_leaderboard.balances[1] == 1000
    assert room["settle_info"]["a"]["net"] == 500
    assert room["settle_info"]["b"]["net"] == -500
    assert (1, "ginrummy", True) in lb.server_leaderboard.game_results
    assert (2, "ginrummy", False) in lb.server_leaderboard.game_results


async def test_cribbage_settle_skunk_bonus():
    cog, lb = make_cog({1: 0, 2: 0})

    class DoneGame:
        def result(self):
            return {"winner_uid": 1, "loser_uid": 2, "winner_pid": "a", "loser_pid": "b",
                    "skunk": True, "scores": {"a": 121, "b": 80}, "stake": 1000}

    cog.cb_room = {"game": DoneGame(), "stake": 1000, "pot": 2000, "conns": {},
                   "seats": {"a": {"uid": 1, "name": "Alice"}, "b": {"uid": 2, "name": "Bob"}},
                   "settled": False, "settle_info": {}, "last_result": None}
    await cog._cb_settle()
    # pot 2000 + house skunk bonus 500
    assert lb.server_leaderboard.balances[1] == 2500
    assert cog.cb_room["settle_info"]["a"]["net"] == 1500
    assert cog.cb_room["settle_info"]["b"]["net"] == -1000
    assert (1, "cribbage", True) in lb.server_leaderboard.game_results


async def test_risk_settle_winner_takes_pot_and_forfeits_skip():
    import random as _random
    from utils.risk_game import RiskGame

    cog, lb = make_cog({1: 0, 2: 0, 3: 0})
    game = RiskGame([
        {"pid": "h1", "name": "Alice", "uid": 1, "is_ai": False},
        {"pid": "h2", "name": "Bob", "uid": 2, "is_ai": False},
        {"pid": "h3", "name": "Carol", "uid": 3, "is_ai": False},
    ], rng=_random.Random(1))
    game.winner = "h1"
    cog.risk_room = {"game": game, "stake": 1000, "pot": 3000, "conns": {},
                     "seats": [{"pid": "h1", "name": "Alice", "uid": 1, "is_ai": False},
                               {"pid": "h2", "name": "Bob", "uid": 2, "is_ai": False},
                               {"pid": "h3", "name": "Carol", "uid": 3, "is_ai": False}],
                     "settled": False, "settle_info": {}, "forfeited": {3},
                     "last_result": None}
    await cog._risk_settle()
    assert lb.server_leaderboard.balances[1] == 3000  # whole pot
    assert cog.risk_room["settle_info"]["h1"]["net"] == 2000
    assert cog.risk_room["settle_info"]["h2"]["net"] == -1000
    # Carol forfeited earlier — audited then, skipped here.
    assert "h3" not in cog.risk_room["settle_info"]
    assert (1, "risk", True) in lb.server_leaderboard.game_results
    assert (2, "risk", False) in lb.server_leaderboard.game_results


# ── display-name resolution (no raw ids on audits/leaderboards) ──────────────
async def test_identity_resolves_known_name_instead_of_placeholder():
    cog, _ = make_cog({123: 0})

    class FakeUser:
        global_name = "Bot Al"
        display_name = "Bot Al"
        name = "botal"

    cog.bot.get_user = lambda uid: FakeUser() if uid == 123 else None
    ident = cog._identity_from({}, 123)
    assert ident["username"] == "Bot Al"
    # Unknown users get a short generic fallback, never "activity:<id>".
    ident2 = cog._identity_from({}, 456)
    assert ident2["username"] == "user456"
    assert not ident2["username"].startswith("activity:")


async def test_leaderboard_names_cleaned_on_read():
    cog, _ = make_cog({123: 0})

    class FakeUser:
        global_name = "Hopper Hero"
        display_name = "Hopper Hero"
        name = "hopper"

    cog.bot.get_user = lambda uid: FakeUser() if uid == 385 else None
    rows = [
        {"user_id": 385, "username": "activity:385", "best": 120},
        {"user_id": 999, "username": "activity:999", "best": 80},
    ]
    cleaned = await cog._clean_leaderboard_names(rows)
    assert cleaned[0]["username"] == "Hopper Hero"      # resolved from the bot
    assert cleaned[1]["username"] == "user999"           # placeholder neutralized


# ── reconnect rebind helpers ──────────────────────────────────────────────
class FakeWS:
    """Minimal stand-in for an aiohttp WebSocketResponse."""

    def __init__(self):
        self.closed = False

    async def close(self):
        self.closed = True


async def test_mp_reconnect_rebinds_existing_uid():
    """A reconnecting uid reuses its pid; the stale socket is closed."""
    old_ws, new_ws = FakeWS(), FakeWS()
    conns = {"p1": {"ws": old_ws, "uid": 42, "name": "Alex"}}

    pid = await ActivityAPI._mp_reconnect(conns, 42, new_ws)

    assert pid == "p1"                      # same seat, no duplicate
    assert conns["p1"]["ws"] is new_ws      # rebound to the live socket
    assert old_ws.closed                    # stale socket closed
    assert len(conns) == 1                  # no second seat created


async def test_mp_reconnect_returns_none_for_new_uid():
    new_ws = FakeWS()
    conns = {"p1": {"ws": FakeWS(), "uid": 42, "name": "Alex"}}

    pid = await ActivityAPI._mp_reconnect(conns, 99, new_ws)

    assert pid is None                      # caller seats a fresh player
    assert len(conns) == 1                  # untouched


async def test_mp_reconnect_same_socket_no_close():
    """Idempotent: rebinding the same ws must not close it."""
    ws = FakeWS()
    conns = {"p1": {"ws": ws, "uid": 42, "name": "Alex"}}

    pid = await ActivityAPI._mp_reconnect(conns, 42, ws)

    assert pid == "p1"
    assert not ws.closed


def test_mp_conn_owned():
    ws, other = FakeWS(), FakeWS()
    conns = {"p1": {"ws": ws, "uid": 42}}

    assert ActivityAPI._mp_conn_owned(conns, "p1", ws) is True
    assert ActivityAPI._mp_conn_owned(conns, "p1", other) is False   # superseded
    assert ActivityAPI._mp_conn_owned(conns, "gone", ws) is False    # popped
    assert ActivityAPI._mp_conn_owned(conns, None, ws) is False      # never seated


# ── codenames return-to-lobby (rematch) ───────────────────────────────────
def _cn_setup_room(cog, balances_paid=True):
    """Build a 4-seat codenames room in setup with valid 2v2 teams."""
    from utils.codenames_game import CodenamesTable
    game = CodenamesTable()
    for i in (1, 2, 3, 4):
        game.seat(f"cn{i}", f"P{i}", i)
    game.set_team("cn1", "red"); game.set_team("cn2", "red")
    game.set_team("cn3", "blue"); game.set_team("cn4", "blue")
    game.set_spymaster("cn1"); game.set_spymaster("cn3")
    cog.cn_room = {
        "game": game, "stake": 100, "pot": 0,
        "conns": {f"cn{i}": {"ws": None, "uid": i, "name": f"P{i}"} for i in (1, 2, 3, 4)},
        "seats": {f"cn{i}": {"uid": i, "name": f"P{i}", "paid": balances_paid}
                  for i in (1, 2, 3, 4)},
        "settled": False, "settle_info": {}, "forfeited": set(),
    }
    return game


async def test_cn_back_to_lobby_resets_and_unpays():
    cog, _ = make_cog({1: 1000, 2: 1000, 3: 1000, 4: 1000})
    game = _cn_setup_room(cog)
    game.start_game()
    game._finish("red")          # force a finished game
    cog.cn_room["pot"] = 400
    cog.cn_room["settled"] = True

    res = await cog._cn_back_to_lobby()

    assert res["ok"]
    room = cog.cn_room
    assert room["pot"] == 0
    assert room["settled"] is False
    assert room["game"].state_for("")["phase"] == "setup"   # fresh lobby
    assert all(not s["paid"] for s in room["seats"].values())
    assert len(room["seats"]) == 4                            # everyone kept


async def test_cn_back_to_lobby_requires_gameover():
    cog, _ = make_cog({1: 1000, 2: 1000, 3: 1000, 4: 1000})
    _cn_setup_room(cog)                                       # still in setup
    res = await cog._cn_back_to_lobby()
    assert not res["ok"]


async def test_cn_collect_buyins_charges_unpaid_and_builds_pot():
    cog, lb = make_cog({1: 1000, 2: 1000, 3: 1000, 4: 1000})
    _cn_setup_room(cog, balances_paid=False)                  # all returned unpaid

    res = await cog._cn_collect_buyins()

    assert res["ok"]
    assert cog.cn_room["pot"] == 400                          # 4 × 100
    assert all(s["paid"] for s in cog.cn_room["seats"].values())
    assert lb.server_leaderboard.balances[1] == 900


async def test_cn_collect_buyins_rolls_back_when_one_cant_pay():
    cog, lb = make_cog({1: 1000, 2: 1000, 3: 1000, 4: 50})    # P4 can't cover 100
    _cn_setup_room(cog, balances_paid=False)

    res = await cog._cn_collect_buyins()

    assert not res["ok"]
    # Nobody is left partially charged.
    assert lb.server_leaderboard.balances[1] == 1000
    assert lb.server_leaderboard.balances[4] == 50
    assert cog.cn_room["pot"] == 0
    assert all(not s["paid"] for s in cog.cn_room["seats"].values())


async def test_cn_collect_buyins_noop_when_all_paid():
    cog, lb = make_cog({1: 1000, 2: 1000, 3: 1000, 4: 1000})
    _cn_setup_room(cog, balances_paid=True)                   # first game: paid at join
    res = await cog._cn_collect_buyins()
    assert res["ok"]
    assert cog.cn_room["pot"] == 0                            # nothing re-charged
    assert lb.server_leaderboard.balances[1] == 1000


# ── Casino Experience floor (beta): pose / look sanitization ──────────────────
def test_floor_num_clamps_and_guards():
    cog, _ = make_cog()
    # Clamps into range.
    assert cog._floor_num(999, -30, 30) == 30
    assert cog._floor_num(-999, -30, 30) == -30
    assert cog._floor_num(5, -30, 30) == 5
    # NaN / inf / junk fall back to the default, never propagate.
    assert cog._floor_num(float("nan"), -30, 30, 0.0) == 0.0
    assert cog._floor_num(float("inf"), -30, 30, 0.0) == 0.0
    assert cog._floor_num("nope", -30, 30, 1.5) == 1.5


def test_floor_clean_look_coerces_to_small_ints():
    cog, _ = make_cog()
    # The 5 cosmetic int slots are coerced/clamped; body fields (gender + anatomy
    # sliders) ride along so others render the real body.
    base = {"gender": "male", "penisLen": 0.5, "penisGirth": 0.5, "ballsSize": 0.5, "breastSize": 0.5, "tightness": 0.5}
    zero = {"skin": 0, "hair": 0, "shirt": 0, "pants": 0, "hat": 0, **base}
    assert cog._floor_clean_look({"skin": 2, "hair": 1, "shirt": 3, "pants": 4, "hat": 1}) == \
        {"skin": 2, "hair": 1, "shirt": 3, "pants": 4, "hat": 1, **base}
    # Missing / bad fields default to 0; values are clamped to [0, 31].
    assert cog._floor_clean_look({}) == zero
    assert cog._floor_clean_look({"skin": 999, "shirt": -4, "hat": "x"}) == \
        {"skin": 31, "hair": 0, "shirt": 0, "pants": 0, "hat": 0, **base}
    assert cog._floor_clean_look("garbage") == zero


def test_floor_clean_look_body_fields():
    cog, _ = make_cog()
    out = cog._floor_clean_look({"gender": "female", "penisLen": 9, "breastSize": -1, "tightness": 0.8})
    assert out["gender"] == "female"
    assert out["penisLen"] == 1.0 and out["breastSize"] == 0.0 and out["tightness"] == 0.8
    assert cog._floor_clean_look({"gender": "alien"})["gender"] == "male"  # default


def test_signal_ped_walking_phases():
    cog, _ = make_cog()
    # Cycle (t, ped): [0,6)None [6,9)None [9,23)cross [23,26)None [26,27.5)None
    #                 [27.5,39.5)blvd [39.5,42.5)None [42.5,44)None
    active, remain = cog._ped_walking("cross", 10.0)
    assert active and abs(remain - 13.0) < 1e-6           # walk for the cross-street crossing
    assert cog._ped_walking("blvd", 10.0)[0] is False     # blvd is red then
    active, remain = cog._ped_walking("blvd", 30.0)
    assert active and abs(remain - 9.5) < 1e-6            # blvd walks during the side-street phase
    assert cog._ped_walking("cross", 1.0)[0] is False     # protected-left phase: nobody walks
    assert cog._ped_walking("cross", 24.0)[0] is False    # boulevard clearance: don't walk
    # _signal_t stays within the 44s cycle.
    assert 0.0 <= cog._signal_t() < sum(p[0] for p in cog._SIGNAL_PHASES)


def test_floor_snapshot_has_traffic_t():
    cog, _ = make_cog()
    room = _seed_floor(cog)
    room["conns"]["a"] = {"ws": RecordWS(), "uid": 1, "name": "A", "look": {}, "pose": {}}
    snap = cog._floor_snapshot("a")
    assert "traffic_t" in snap and isinstance(snap["traffic_t"], float)


def test_floor_apply_pose_body_state():
    cog, _ = make_cog()
    conn = {}
    cog._floor_apply_pose(conn, {"x": 0, "z": 0, "nude": 1, "arousal": 0.7})
    assert conn["pose"]["nude"] is True and conn["pose"]["arousal"] == 0.7
    cog._floor_apply_pose(conn, {"x": 0, "z": 0, "arousal": 5})  # clamped, nude defaults false
    assert conn["pose"]["nude"] is False and conn["pose"]["arousal"] == 1.0


def test_floor_apply_pose_sanitizes_and_stores():
    cog, _ = make_cog()
    conn = {}
    cog._floor_apply_pose(conn, {"x": 1000, "z": -1000, "ry": 2.5, "anim": "walk", "station": "slots"})
    pose = conn["pose"]
    assert pose["x"] == cog.FLOOR_HALF and pose["z"] == -cog.FLOOR_HALF   # clamped to the hall
    assert pose["ry"] == 2.5
    assert pose["anim"] == "walk"
    assert pose["station"] == "slots"
    # Unknown anim collapses to "idle"; falsy station becomes None.
    cog._floor_apply_pose(conn, {"x": 0, "z": 0, "anim": "fly", "station": ""})
    assert conn["pose"]["anim"] == "idle"
    assert conn["pose"]["station"] is None


def test_floor_snapshot_lists_all_present_players():
    cog, _ = make_cog()
    cog.floor_room = {"conns": {}, "loop": None}
    cog.floor_room["conns"]["fl1"] = {
        "ws": FakeWS(), "uid": 7, "name": "Alex", "look": {"skin": 1, "shirt": 2, "hat": 0},
        "pose": {"x": 3.0, "z": -4.0, "ry": 1.0, "anim": "walk", "station": None},
    }
    cog.floor_room["conns"]["fl2"] = {
        "ws": FakeWS(), "uid": 8, "name": "Sam", "look": {},
        "pose": {"x": 0.0, "z": 0.0, "ry": 0.0, "anim": "idle", "station": "blackjack"},
    }
    snap = cog._floor_snapshot("fl1")
    assert snap["type"] == "snapshot"
    assert snap["you"] == "fl1"
    assert {p["pid"] for p in snap["players"]} == {"fl1", "fl2"}
    me = next(p for p in snap["players"] if p["pid"] == "fl1")
    assert me["name"] == "Alex" and me["x"] == 3.0 and me["anim"] == "walk"
    sam = next(p for p in snap["players"] if p["pid"] == "fl2")
    assert sam["station"] == "blackjack"


# ── Custom Wheel ───────────────────────────────────────────────────────────
def _wheel_room(master="wh1"):
    return {"master": master, "conns": {}, "items": [], "proposals": [],
            "spin": None, "theme": "classic"}


def test_wheel_clean_label_trims_caps_and_rejects_junk():
    cog, _ = make_cog()
    assert cog._wheel_clean_label("  Pizza   Night ") == "Pizza Night"  # collapse whitespace
    assert cog._wheel_clean_label("") is None
    assert cog._wheel_clean_label("    ") is None
    assert cog._wheel_clean_label(123) is None                          # non-string
    assert len(cog._wheel_clean_label("x" * 200)) == cog.WHEEL_MAX_LABEL  # capped


def test_wheel_add_item_respects_cap_and_unique_ids():
    cog, _ = make_cog()
    room = _wheel_room()
    for i in range(cog.WHEEL_MAX_ITEMS):
        assert cog._wheel_add_item(room, f"item {i}") is True
    assert cog._wheel_add_item(room, "overflow") is False               # cap enforced
    assert len(room["items"]) == cog.WHEEL_MAX_ITEMS
    assert len({it["id"] for it in room["items"]}) == cog.WHEEL_MAX_ITEMS  # unique ids


def test_wheel_state_for_master_vs_guest_and_proposal_ownership():
    cog, _ = make_cog()
    room = _wheel_room(master="wh1")
    room["conns"] = {
        "wh1": {"ws": FakeWS(), "uid": 1, "name": "Host"},
        "wh2": {"ws": FakeWS(), "uid": 2, "name": "Guest"},
    }
    cog._wheel_add_item(room, "Tacos")
    room["proposals"] = [{"id": "wp1", "label": "Sushi", "by_pid": "wh2", "by_name": "Guest"}]

    master = cog._wheel_state_for(room, "wh1")
    assert master["is_master"] is True and master["master"] == "wh1"
    assert [it["label"] for it in master["items"]] == ["Tacos"]
    assert master["proposals"][0]["mine"] is False          # not the host's proposal
    assert {p["pid"] for p in master["players"]} == {"wh1", "wh2"}
    # Steam (v2) fields are present + degrade safely when the cog has no Steam.
    assert master["steam_configured"] is False
    assert master["you_linked"] is False
    assert all(p["linked"] is False for p in master["players"])

    guest = cog._wheel_state_for(room, "wh2")
    assert guest["is_master"] is False
    assert guest["proposals"][0]["mine"] is True            # the guest owns it


def test_wheel_state_reports_linked_players():
    cog, _ = make_cog()
    room = _wheel_room(master="wh1")
    room["conns"] = {
        "wh1": {"ws": FakeWS(), "uid": 1, "name": "Host", "steam": "76561197960287930"},
        "wh2": {"ws": FakeWS(), "uid": 2, "name": "Guest"},  # no steam key
    }
    st = cog._wheel_state_for(room, "wh1")
    by_pid = {p["pid"]: p["linked"] for p in st["players"]}
    assert by_pid == {"wh1": True, "wh2": False}
    assert st["you_linked"] is True   # wh1 is linked


# ── Custom Wheel: saved wheels (per-user slots, JSON-backed) ────────────────
def _wheel_cog_with_presets(tmp_path):
    """A cog whose preset store is isolated from the real data/ directory."""
    cog, lb = make_cog()
    cog.wheel_presets = WheelPresets(data_file=str(tmp_path / "wheel_presets.json"))
    return cog, lb


async def test_wheel_state_saved_slots_are_private_to_each_recipient(tmp_path):
    cog, _ = _wheel_cog_with_presets(tmp_path)
    await cog.wheel_presets.save(1, name="Friday", items=["Risk", "Trivia"], theme="sakura")
    room = _wheel_room(master="wh1")
    room["conns"] = {
        "wh1": {"ws": FakeWS(), "uid": 1, "name": "Host"},
        "wh2": {"ws": FakeWS(), "uid": 2, "name": "Guest"},
    }

    host = cog._wheel_state_for(room, "wh1")
    assert [s["name"] for s in host["saved"]] == ["Friday"]
    assert host["saved"][0]["count"] == 2          # item labels aren't shipped
    assert host["saved"][0]["theme"] == "sakura"
    assert "items" not in host["saved"][0]
    assert host["saved_max"] == cog.wheel_presets.max_per_user

    # The guest sees only their own (empty) slots, never the host's.
    assert cog._wheel_state_for(room, "wh2")["saved"] == []


async def test_wheel_load_preset_replaces_items_theme_and_clears_spin(tmp_path):
    cog, _ = _wheel_cog_with_presets(tmp_path)
    saved_id = (await cog.wheel_presets.save(1, name="Friday", items=["Risk", "Trivia"],
                                             theme="koi"))["preset"]["id"]
    room = _wheel_room(master="wh1")
    cog._wheel_add_item(room, "Stale")
    room["spin"] = {"nonce": 3, "target": 0, "label": "Stale", "count": 1, "duration_ms": 10}

    assert cog._wheel_load_preset(room, 1, saved_id) is True
    assert [it["label"] for it in room["items"]] == ["Risk", "Trivia"]
    assert room["theme"] == "koi"
    assert room["spin"] is None                    # old target indexed the old items
    assert len({it["id"] for it in room["items"]}) == 2   # fresh, unique item ids


async def test_wheel_load_preset_rejects_other_users_and_unknown_ids(tmp_path):
    cog, _ = _wheel_cog_with_presets(tmp_path)
    saved_id = (await cog.wheel_presets.save(1, name="Friday", items=["Risk"],
                                             theme="classic"))["preset"]["id"]
    room = _wheel_room(master="wh1")
    cog._wheel_add_item(room, "Keep")

    assert cog._wheel_load_preset(room, 2, saved_id) is False   # not uid 2's save
    assert cog._wheel_load_preset(room, 1, "ws999") is False
    assert cog._wheel_load_preset(room, 1, None) is False
    assert [it["label"] for it in room["items"]] == ["Keep"]    # untouched


async def test_wheel_load_preset_ignores_an_unknown_theme(tmp_path):
    """A save written by an older/newer build shouldn't push a junk theme into the
    room (the client would have no palette or CSS class for it)."""
    cog, _ = _wheel_cog_with_presets(tmp_path)
    saved_id = (await cog.wheel_presets.save(1, name="Odd", items=["x"],
                                             theme="retired_theme"))["preset"]["id"]
    room = _wheel_room(master="wh1")
    assert cog._wheel_load_preset(room, 1, saved_id) is True
    assert room["theme"] == "classic"               # left as-is


async def test_wheel_save_preset_snapshots_the_room(tmp_path):
    cog, _ = _wheel_cog_with_presets(tmp_path)
    ws = RecordWS()
    cog.wheel_room = _wheel_room(master="wh1")
    cog.wheel_room["conns"] = {"wh1": {"ws": ws, "uid": 1, "name": "Host"}}
    cog._wheel_add_item(cog.wheel_room, "Risk")
    cog._wheel_add_item(cog.wheel_room, "Trivia")
    cog.wheel_room["theme"] = "matcha"

    await cog._wheel_save_preset(ws, "wh1", "Friday")

    saved = cog.wheel_presets.list_for(1)
    assert [p["items"] for p in saved] == [["Risk", "Trivia"]]
    assert saved[0]["theme"] == "matcha"
    # The saver gets a fresh state frame so the bar updates (no lobby broadcast).
    assert ws.sent[-1]["type"] == "state"
    assert [s["name"] for s in ws.sent[-1]["saved"]] == ["Friday"]


async def test_wheel_save_preset_refuses_an_empty_wheel(tmp_path):
    cog, _ = _wheel_cog_with_presets(tmp_path)
    ws = RecordWS()
    cog.wheel_room = _wheel_room(master="wh1")
    cog.wheel_room["conns"] = {"wh1": {"ws": ws, "uid": 1, "name": "Host"}}

    await cog._wheel_save_preset(ws, "wh1", "Nothing")

    assert cog.wheel_presets.list_for(1) == []
    assert ws.sent[-1]["type"] == "error"


async def test_wheel_save_preset_reports_full_slots(tmp_path):
    cog, _ = _wheel_cog_with_presets(tmp_path)
    ws = RecordWS()
    for i in range(cog.wheel_presets.max_per_user):
        await cog.wheel_presets.save(1, name=f"W{i}", items=["x"], theme="classic")
    cog.wheel_room = _wheel_room(master="wh1")
    cog.wheel_room["conns"] = {"wh1": {"ws": ws, "uid": 1, "name": "Host"}}
    cog._wheel_add_item(cog.wheel_room, "Risk")

    await cog._wheel_save_preset(ws, "wh1", "One Too Many")
    assert ws.sent[-1]["type"] == "error"
    assert "delete one first" in ws.sent[-1]["error"]
    assert len(cog.wheel_presets.list_for(1)) == cog.wheel_presets.max_per_user

    # Re-using an existing name overwrites instead, even with every slot full.
    await cog._wheel_save_preset(ws, "wh1", "W0")
    assert ws.sent[-1]["type"] == "state"
    assert cog.wheel_presets.list_for(1)[0]["items"] == ["Risk"]


async def test_wheel_delete_preset_is_owner_scoped(tmp_path):
    cog, _ = _wheel_cog_with_presets(tmp_path)
    ws = RecordWS()
    mine = (await cog.wheel_presets.save(1, name="Mine", items=["x"],
                                         theme="classic"))["preset"]["id"]
    theirs = (await cog.wheel_presets.save(2, name="Theirs", items=["y"],
                                           theme="classic"))["preset"]["id"]
    cog.wheel_room = _wheel_room(master="wh1")
    cog.wheel_room["conns"] = {"wh1": {"ws": ws, "uid": 1, "name": "Host"}}

    await cog._wheel_delete_preset(ws, "wh1", theirs)       # can't touch uid 2's
    assert [p["id"] for p in cog.wheel_presets.list_for(2)] == [theirs]
    assert ws.sent == []                                    # no-op, no frame

    await cog._wheel_delete_preset(ws, "wh1", mine)
    assert cog.wheel_presets.list_for(1) == []
    assert ws.sent[-1]["type"] == "state" and ws.sent[-1]["saved"] == []


def test_wheel_theme_keys_match_the_client_palettes():
    """The server validates `set_theme` against WHEEL_THEMES and stores a theme
    inside every saved wheel, so a key it accepts must exist in themes.ts (and
    have a `.cw-theme-<key>` CSS class) or the lobby renders unstyled."""
    cog, _ = make_cog()
    base = os.path.join(os.path.dirname(__file__), "..", "activity", "src",
                        "games", "custom_wheel")
    with open(os.path.join(base, "themes.ts"), "r", encoding="utf-8") as fh:
        themes_ts = fh.read()
    with open(os.path.join(base, "custom_wheel.css"), "r", encoding="utf-8") as fh:
        css = fh.read()

    order = re.search(r"THEME_ORDER: WheelTheme\[\] = \[(.*?)\];", themes_ts, re.S).group(1)
    assert set(re.findall(r'"(\w+)"', order)) == set(cog.WHEEL_THEMES)
    for key in cog.WHEEL_THEMES:
        assert re.search(rf"^  {key}: \{{$", themes_ts, re.M), f"{key} missing from THEMES"
        if key != "classic":   # classic is the .cw base, not a modifier class
            assert f".cw-theme-{key}" in css, f".cw-theme-{key} missing from the CSS"


# ── Strip-club multiplayer sync (shared roster + acts + tips/comments) ──────
class RecordWS(FakeWS):
    """FakeWS that records send_json payloads so relays/replies can be asserted."""

    def __init__(self):
        super().__init__()
        self.sent = []

    async def send_json(self, payload):
        self.sent.append(payload)


def _seed_floor(cog, conns=None):
    cog.floor_room = {"conns": conns or {}, "loop": None, "strippers": cog._seed_strippers()}
    return cog.floor_room


def test_seed_strippers_roster_shape():
    cog, _ = make_cog()
    roster = cog._seed_strippers()
    # 5 stage dancers + 4 engageable + 6 roamers (4 casino floors + 2 sidewalk).
    assert len(roster) == 15
    assert all(s["state"] == "idle" and s["by"] is None and s["act"] is None for s in roster.values())
    assert sum(1 for s in roster.values() if s["kind"] == "floor") == 4
    assert {"rs0", "rs1", "rs2", "rsm"} <= set(roster)


def test_seed_includes_roamers():
    cog, _ = make_cog()
    roster = cog._seed_strippers()
    roamers = [s for s in roster.values() if s["kind"] == "roam"]
    assert len(roamers) == 6
    casino = [s for s in roamers if s.get("area")]
    street = [s for s in roamers if s.get("route")]
    assert sorted(s["floor"] for s in casino) == [0, 1, 2, 3]  # one per casino floor
    assert len(street) == 2 and all(s["floor"] == 0 for s in street)  # 2 sidewalk roamers
    for s in roamers:
        assert "x" in s and "anim" in s and s["look"]["gender"] == "female"


def test_floor_step_roamers_wander_and_freeze():
    cog, _ = make_cog()
    room = _seed_floor(cog)
    rm = room["strippers"]["rm0"]
    area = rm["area"]
    for _ in range(300):  # she wanders but never leaves her AABB (convex: target+pos both inside)
        cog._floor_step_roamers(room, 1 / 12)
        assert area["minX"] - 0.5 <= rm["x"] <= area["maxX"] + 0.5
        assert area["minZ"] - 0.5 <= rm["z"] <= area["maxZ"] + 0.5
    # Engaged → frozen (the engaging client owns her position during the act).
    rm["state"] = "engaged"; rm["x"], rm["z"] = 5.0, -29.0
    cog._floor_step_roamers(room, 1 / 12)
    assert (rm["x"], rm["z"]) == (5.0, -29.0) and rm["anim"] == "idle"


def test_roamer_crosses_only_on_walk():
    cog, _ = make_cog()
    room = _seed_floor(cog)
    s = room["strippers"]["swk0"]
    # Park her at the boulevard curb (route node 1, wait "blvd").
    s["node"] = 1; s["x"], s["z"] = 11.0, -87.0; s["crossing"] = False
    walk = {"on": False}
    cog._ped_walking = lambda crossing, t=None: ((walk["on"] and crossing == "blvd"), 12.0)
    # RED → she holds at the curb (idle, node unchanged, no movement).
    for _ in range(20):
        cog._floor_step_roamers(room, 1 / 12)
    assert s["node"] == 1 and s["anim"] == "idle" and (s["x"], s["z"]) == (11.0, -87.0)
    # GREEN with time to clear → she steps off and starts across (node advances, latched).
    walk["on"] = True
    cog._floor_step_roamers(room, 1 / 12)
    assert s["node"] == 2 and s["crossing"] is True
    for _ in range(220):
        cog._floor_step_roamers(room, 1 / 12)
    assert s["z"] > -75.0  # made it across the boulevard toward the north curb


def test_floor_clean_act_validation():
    cog, _ = make_cog()
    good = cog._floor_clean_act({"sid": "rs0", "kind": "hookup", "room": 0, "pos": "ride", "nude": True, "phase": 0.5})
    assert good == {"sid": "rs0", "kind": "hookup", "room": 0, "pos": "ride", "nude": True, "phase": 0.5}
    assert cog._floor_clean_act({"sid": "rs0", "kind": "evil"}) is None      # bad kind → dropped
    assert cog._floor_clean_act({"kind": "lap"}) is None                     # missing sid → dropped
    assert cog._floor_clean_act("nope") is None
    coerced = cog._floor_clean_act({"sid": "x" * 50, "kind": "lap", "room": 9, "pos": "nope", "phase": 9})
    assert coerced["room"] is None and coerced["pos"] is None                 # out-of-range → None
    assert coerced["phase"] == 1.0 and len(coerced["sid"]) == 8               # clamped/truncated


def test_floor_apply_pose_carries_act_and_striproom():
    cog, _ = make_cog()
    conn = {}
    cog._floor_apply_pose(conn, {"x": 1, "z": 2, "act": {"sid": "rs0", "kind": "lap"}, "striproom": 1})
    assert conn["pose"]["act"]["sid"] == "rs0" and conn["pose"]["striproom"] == 1
    cog._floor_apply_pose(conn, {"x": 0, "z": 0, "striproom": 7})             # invalid room
    assert conn["pose"]["striproom"] is None and conn["pose"]["act"] is None


def test_floor_snapshot_relays_kart_ride():
    """The snapshot must carry kart/kart_idx, not just store them on the pose.

    Dropping them here is invisible to the driver and total for everyone else:
    remotes only build a kart mesh when the pose says kart:true, so without the
    relay every other player sees the driver sprinting round Apex on foot.
    """
    cog, _ = make_cog()
    room = _seed_floor(cog)
    room["conns"] = {"a": {"ws": RecordWS(), "uid": 1, "name": "A"},
                     "b": {"ws": RecordWS(), "uid": 2, "name": "B"}}
    cog._floor_apply_pose(room["conns"]["a"], {"x": 1, "z": 2, "kart": True, "kart_idx": 2})
    cog._floor_apply_pose(room["conns"]["b"], {"x": 3, "z": 4})
    players = {p["pid"]: p for p in cog._floor_snapshot("b")["players"]}
    assert players["a"]["kart"] is True and players["a"]["kart_idx"] == 2
    assert players["b"]["kart"] is False and players["b"]["kart_idx"] == 0
    # Slot is clamped to the four pit bays — a bogus index must not colour-index
    # off the end of KART_COLORS on the client.
    cog._floor_apply_pose(room["conns"]["a"], {"x": 1, "z": 2, "kart": True, "kart_idx": 99})
    assert cog._floor_snapshot("b")["players"][0]["kart_idx"] == 3


async def test_strip_engage_is_exclusive():
    cog, _ = make_cog()
    room = _seed_floor(cog)
    a, b = RecordWS(), RecordWS()
    room["conns"] = {"a": {"ws": a, "uid": 1, "name": "A"}, "b": {"ws": b, "uid": 2, "name": "B"}}
    await cog._floor_strip_engage("a", a, "rs0")
    assert room["strippers"]["rs0"]["by"] == "a" and a.sent[-1]["type"] == "strip_engage_ok"
    await cog._floor_strip_engage("b", b, "rs0")                              # already taken
    assert b.sent[-1]["type"] == "strip_engage_no" and room["strippers"]["rs0"]["by"] == "a"
    # Stage dancers are not engageable.
    await cog._floor_strip_engage("a", a, "sd0")
    assert a.sent[-1]["type"] == "strip_engage_no"


async def test_strip_engage_allows_roamer():
    cog, _ = make_cog()
    room = _seed_floor(cog)
    ws = RecordWS()
    room["conns"]["a"] = {"ws": ws, "uid": 1, "name": "A"}
    await cog._floor_strip_engage("a", ws, "rm0")  # a roaming stripper is engageable
    assert room["strippers"]["rm0"]["by"] == "a" and ws.sent[-1]["type"] == "strip_engage_ok"
    await cog._floor_strip_engage("a", ws, "sd0")  # stage dancers still are not
    assert ws.sent[-1]["type"] == "strip_engage_no"
    assert room["strippers"]["rm0"]["by"] == "a"


async def test_strip_engage_allows_sidewalk_roamer():
    # The boulevard sidewalk girls (route-based roamers) must be engageable —
    # user-reported "E does nothing" regression guard.
    cog, _ = make_cog()
    room = _seed_floor(cog)
    ws = RecordWS()
    room["conns"]["a"] = {"ws": ws, "uid": 1, "name": "A"}
    for sid in ("swk0", "swk1"):
        await cog._floor_strip_engage("a", ws, sid)
        assert ws.sent[-1]["type"] == "strip_engage_ok", (sid, ws.sent[-1])
        assert room["strippers"][sid]["by"] == "a"
        cog._floor_release_by(room, "a")


def test_race_prizes_scale_and_gate_multiplayer():
    cog, _ = make_cog()
    ent = lambda uid, fin: {"name": f"P{uid}", "uid": uid, "slot": uid, "laps": 3,
                            "last_ms": 1000, "finished_at": fin, "prize": None}
    # Solo run: no payout, ever.
    race = {"state": "running", "n_start": 1, "entrants": {"a": ent(1, 10.0)}}
    assert cog._floor_race_prizes(race) == []
    # 2-up: winner only, scaled by grid size (750 * 2).
    race = {"state": "running", "n_start": 2, "entrants": {"a": ent(1, 10.0), "b": ent(2, 11.0)}}
    jobs = cog._floor_race_prizes(race)
    assert [(j["place"], j["prize"]) for j in jobs] == [(1, 1500)]
    assert race["entrants"]["a"]["prize"] == 1500 and race["entrants"]["b"]["prize"] is None
    # 4-up: podium pays 1st/2nd/3rd at base*4; DNF pays nothing.
    race = {"state": "running", "n_start": 4, "entrants": {
        "a": ent(1, 10.0), "b": ent(2, 11.0), "c": ent(3, 12.0), "d": ent(4, None)}}
    jobs = cog._floor_race_prizes(race)
    assert [(j["place"], j["prize"]) for j in jobs] == [(1, 3000), (2, 1400), (3, 800)]


async def test_strip_engage_one_per_player():
    cog, _ = make_cog()
    room = _seed_floor(cog)
    a = RecordWS()
    room["conns"] = {"a": {"ws": a, "uid": 1, "name": "A"}}
    await cog._floor_strip_engage("a", a, "rs0")
    await cog._floor_strip_engage("a", a, "rs1")                              # switching frees rs0
    assert room["strippers"]["rs0"]["by"] is None
    assert room["strippers"]["rs1"]["by"] == "a"


def test_floor_release_by_and_stale():
    cog, _ = make_cog()
    room = _seed_floor(cog)
    s = room["strippers"]["rs0"]
    s["state"], s["by"], s["last_act_ts"] = "engaged", "a", 0.0
    # Stale auto-release (no fresh act for >20s).
    cog._floor_release_stale(room)
    assert s["state"] == "idle" and s["by"] is None
    # Disconnect leak guard.
    s["state"], s["by"] = "engaged", "a"
    assert cog._floor_release_by(room, "a") is True
    assert s["by"] is None


def test_floor_snapshot_includes_roster():
    cog, _ = make_cog()
    room = _seed_floor(cog)
    room["conns"]["a"] = {"ws": RecordWS(), "uid": 1, "name": "A", "look": {},
                          "pose": {"act": {"sid": "rs0", "kind": "lap"}, "striproom": 0}}
    snap = cog._floor_snapshot("a")
    assert len(snap["strippers"]) == 15  # 9 Sapphire + 6 roamers
    roamer = next(s for s in snap["strippers"] if s["kind"] == "roam")
    assert "floor" in roamer and "anim" in roamer  # roamers carry live floor/anim
    assert snap["players"][0]["act"]["sid"] == "rs0" and snap["players"][0]["striproom"] == 0


async def test_strip_tip_room_pays_performer():
    cog, lb = make_cog(balances={1: 5000, 2: 1000})
    room = _seed_floor(cog)
    tip_ws, perf_ws = RecordWS(), RecordWS()
    s = room["strippers"]["rs0"]
    s["state"], s["by"], s["act"] = "engaged", "p", {"sid": "rs0", "kind": "hookup", "room": 0, "pos": "ride", "nude": True, "phase": 0.4}
    room["conns"] = {
        "p": {"ws": perf_ws, "uid": 2, "name": "Perf", "pose": {"striproom": 0}},
        "t": {"ws": tip_ws, "uid": 1, "name": "Tip", "pose": {"striproom": 0}},
    }
    await cog._floor_strip_tip_room("t", tip_ws, None)
    amt = cog._STRIP_ROOM_TIP
    assert lb.server_leaderboard.balances[1] == 5000 - amt   # tipper debited
    assert lb.server_leaderboard.balances[2] == 1000 + amt   # performer credited
    assert any(m["type"] == "strip_fx" for m in perf_ws.sent)
    assert any(m["type"] == "strip_tip_ok" for m in tip_ws.sent)


async def test_strip_tip_room_no_performer_is_noop():
    cog, lb = make_cog(balances={1: 5000})
    room = _seed_floor(cog)
    ws = RecordWS()
    room["conns"] = {"t": {"ws": ws, "uid": 1, "name": "Tip", "pose": {"striproom": 0}}}
    await cog._floor_strip_tip_room("t", ws, None)
    assert ws.sent[-1]["type"] == "strip_tip_no"
    assert lb.server_leaderboard.balances[1] == 5000           # nothing moved


async def test_strip_say_relays_to_same_room_only():
    cog, _ = make_cog()
    room = _seed_floor(cog)
    a, b, c = RecordWS(), RecordWS(), RecordWS()
    room["conns"] = {
        "a": {"ws": a, "uid": 1, "name": "A", "pose": {"striproom": 0}},
        "b": {"ws": b, "uid": 2, "name": "B", "pose": {"striproom": 0}},
        "c": {"ws": c, "uid": 3, "name": "C", "pose": {"striproom": 1}},   # different room
    }
    await cog._floor_strip_say("a", 0)
    assert any(m["type"] == "strip_comment" and m["pid"] == "a" for m in b.sent)
    assert not any(m["type"] == "strip_comment" for m in c.sent)
    # Out-of-range index is ignored.
    b.sent.clear()
    await cog._floor_strip_say("a", 999)
    assert not b.sent


# ── SPA cache headers ──────────────────────────────────────────────────────
# The "Update available → Refresh" path only works if the reload can actually
# reach the NEW build. index.html is the one unhashed file we serve and it names
# the hashed bundles; a redeploy deletes those, so a cached index.html boots into
# a blank frame asking for chunks that no longer exist. aiohttp sends no
# Cache-Control at all by default, which leaves that entirely to browser
# heuristics and Discord's activity proxy.

async def _static_client(tmpdir):
    import os
    cog, _ = make_cog({123: 100})
    os.makedirs(os.path.join(tmpdir, "assets"), exist_ok=True)
    with open(os.path.join(tmpdir, "index.html"), "w") as fh:
        fh.write('<html><script src="/assets/index-ABC123.js"></script></html>')
    with open(os.path.join(tmpdir, "assets", "index-ABC123.js"), "w") as fh:
        fh.write("//build")
    cog._static_dir = tmpdir
    return cog, await make_client(cog)


async def test_index_html_is_never_cached(tmp_path):
    cog, client = await _static_client(str(tmp_path))
    try:
        r = await client.get("/")
        assert r.status == 200
        assert "no-store" in r.headers.get("Cache-Control", "")
        # The SPA fallback route must say the same thing — it serves the very
        # same file for every deep link.
        r2 = await client.get("/some/deep/link")
        assert r2.status == 200
        assert "no-store" in r2.headers.get("Cache-Control", "")
    finally:
        await client.close()


async def test_hashed_assets_are_cached_hard(tmp_path):
    cog, client = await _static_client(str(tmp_path))
    try:
        r = await client.get("/assets/index-ABC123.js")
        assert r.status == 200
        cc = r.headers.get("Cache-Control", "")
        # Safe precisely because the filename carries the content hash.
        assert "immutable" in cc and "max-age=31536000" in cc
    finally:
        await client.close()


async def test_api_responses_are_not_given_asset_caching(tmp_path):
    cog, client = await _static_client(str(tmp_path))
    try:
        r = await client.get("/api/version")
        assert r.status == 200
        assert "immutable" not in r.headers.get("Cache-Control", "")
    finally:
        await client.close()
