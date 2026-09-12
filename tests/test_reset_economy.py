"""Exhaustive tests for the !reseteconomy nuclear command and the
per-surface helpers it calls.

Covers:
- ServerLeaderboard.reset_economy_state  (per-user wipe, idempotency, preserve
  social_score / rpg / voice_seconds)
- GamblingAudit.clear_all                (empty log, index rebuild, idempotency)
- EconomyLedger.clear_all                (accounts / transactions / snapshots)
- Pets.reset_all_inventories             (pet wipe, tournament clear)
- Lottery.reset_lottery_state            (tickets / pot wipe, channel preserve)
- EconomyResetConfirmView flow           (guard, stage 1, stage 2, cancel,
  timeout, non-invoker rejection, full two-step confirmation)
- Leaderboard._execute_economy_reset     (end-to-end wipe across all surfaces
  + reset log file + reset audit row)

All tests are hermetic: tmp files for persistence, stub cogs for cross-cog
surfaces, no real Discord interaction.
"""

import asyncio
import datetime
import json
import os
import time
import types

import discord
import pytest


# ---------------------------------------------------------------------------
# ServerLeaderboard.reset_economy_state
# ---------------------------------------------------------------------------


class TestServerLeaderboardResetEconomyState:
    def _make_sl(self, tmp_path):
        from utils.ServerLeaderboard import ServerLeaderboard
        sl = ServerLeaderboard(data_file=str(tmp_path / "leaderboard.json"))
        return sl

    def _seed_user(self, sl, user_id, **overrides):
        """Populate an entry with non-default values so we can assert they
        got wiped or preserved correctly."""
        async def _seed():
            async with sl._lock:
                entry = sl._get_or_create_entry(user_id)
                entry.update({
                    "currency": 500_000,
                    "social_score": 42,
                    "voice_seconds": 9_000,
                    "heard_messages": 150,
                    "strikes": 3,
                    "last_daily_claim": 1_000.0,
                    "last_quest_time": 2_000.0,
                    "last_transfer_time": 3_000.0,
                    "dispatch_cooldowns": {"merc": 5_000.0},
                    "inventory": {"rename": 2, "rpg_iron_sword": 1},
                    "total_gambling_transactions": 99,
                    "penalty_multiplier": 0.5,
                    "penalty_expires_at": 10_000.0,
                    "penalty_reason": "spam",
                })
                # Seed a non-trivial game_stats and rpg sub-dict
                entry["game_stats"]["blackjack"] = {"wins": 10, "losses": 5, "total_bet": 50_000, "biggest_win": 1_000}
                entry["rpg"]["level"] = 15
                entry["rpg"]["xp"] = 850
                entry["rpg"]["luck"] = 20
                entry["rpg"]["unspent_stat_points"] = 3
                entry["rpg"]["perks"] = ["scavenger"]
                entry.update(overrides)
                sl._save_data()
        asyncio.get_event_loop().run_until_complete(_seed())

    @pytest.mark.asyncio
    async def test_currency_is_zeroed(self, tmp_path):
        from utils.ServerLeaderboard import ServerLeaderboard
        sl = ServerLeaderboard(data_file=str(tmp_path / "lb.json"))
        async with sl._lock:
            entry = sl._get_or_create_entry(1)
            entry["currency"] = 1_234_567
            sl._save_data()
        await sl.reset_economy_state()
        stats = await sl.get_user_stats(1)
        assert stats["currency"] == 0

    @pytest.mark.asyncio
    async def test_social_score_preserved(self, tmp_path):
        from utils.ServerLeaderboard import ServerLeaderboard
        sl = ServerLeaderboard(data_file=str(tmp_path / "lb.json"))
        async with sl._lock:
            entry = sl._get_or_create_entry(1)
            entry["social_score"] = 99
            entry["currency"] = 1000
            sl._save_data()
        await sl.reset_economy_state()
        async with sl._lock:
            entry = sl._get_or_create_entry(1)
        assert entry["social_score"] == 99, "social_score must be preserved"
        assert entry["currency"] == 0

    @pytest.mark.asyncio
    async def test_rpg_stats_preserved(self, tmp_path):
        from utils.ServerLeaderboard import ServerLeaderboard
        sl = ServerLeaderboard(data_file=str(tmp_path / "lb.json"))
        async with sl._lock:
            entry = sl._get_or_create_entry(1)
            entry["rpg"] = {
                "level": 25,
                "xp": 1_200,
                "strength": 10,
                "agility": 12,
                "intelligence": 15,
                "luck": 30,
                "degenerate": 5,
                "unspent_stat_points": 2,
                "perk_points": 1,
                "perks": ["treasure_hunter", "scavenger"],
            }
            entry["currency"] = 1000
            sl._save_data()
        await sl.reset_economy_state()
        async with sl._lock:
            entry = sl._get_or_create_entry(1)
        rpg = entry["rpg"]
        assert rpg["level"] == 25
        assert rpg["xp"] == 1_200
        assert rpg["luck"] == 30
        assert rpg["perks"] == ["treasure_hunter", "scavenger"]

    @pytest.mark.asyncio
    async def test_voice_seconds_and_heard_messages_preserved(self, tmp_path):
        from utils.ServerLeaderboard import ServerLeaderboard
        sl = ServerLeaderboard(data_file=str(tmp_path / "lb.json"))
        async with sl._lock:
            entry = sl._get_or_create_entry(1)
            entry["voice_seconds"] = 7_200
            entry["heard_messages"] = 500
            entry["strikes"] = 4
            sl._save_data()
        await sl.reset_economy_state()
        async with sl._lock:
            entry = sl._get_or_create_entry(1)
        assert entry["voice_seconds"] == 7_200, "voice_seconds is an activity tracker, preserve"
        assert entry["heard_messages"] == 500, "heard_messages is an activity tracker, preserve"
        assert entry["strikes"] == 4, "strikes are enforcement, preserve"

    @pytest.mark.asyncio
    async def test_game_stats_wiped_to_defaults(self, tmp_path):
        from utils.ServerLeaderboard import ServerLeaderboard
        sl = ServerLeaderboard(data_file=str(tmp_path / "lb.json"))
        async with sl._lock:
            entry = sl._get_or_create_entry(1)
            # Reach into the default game_stats and inflate the existing
            # per-game counters so we can prove they were reset.
            bj = entry["game_stats"].get("blackjack", {})
            for key in list(bj.keys()):
                # Push every numeric counter to something nonzero
                if isinstance(bj[key], int):
                    bj[key] = 999
            entry["game_stats"]["blackjack"] = bj
            sl._save_data()
        await sl.reset_economy_state()
        async with sl._lock:
            entry = sl._get_or_create_entry(1)
        bj = entry["game_stats"]["blackjack"]
        for key, value in bj.items():
            if isinstance(value, int):
                assert value == 0, (
                    f"blackjack.{key} should be 0 after reset, got {value}"
                )

    @pytest.mark.asyncio
    async def test_inventory_wiped(self, tmp_path):
        from utils.ServerLeaderboard import ServerLeaderboard
        sl = ServerLeaderboard(data_file=str(tmp_path / "lb.json"))
        async with sl._lock:
            entry = sl._get_or_create_entry(1)
            entry["inventory"] = {"rename": 5, "rpg_iron_sword": 1, "timeout": 3}
            sl._save_data()
        await sl.reset_economy_state()
        async with sl._lock:
            entry = sl._get_or_create_entry(1)
        assert entry["inventory"] == {}

    @pytest.mark.asyncio
    async def test_cooldowns_and_penalty_wiped(self, tmp_path):
        from utils.ServerLeaderboard import ServerLeaderboard
        sl = ServerLeaderboard(data_file=str(tmp_path / "lb.json"))
        async with sl._lock:
            entry = sl._get_or_create_entry(1)
            entry["last_daily_claim"] = 9_999.0
            entry["last_quest_time"] = 9_999.0
            entry["last_transfer_time"] = 9_999.0
            entry["dispatch_cooldowns"] = {"merc": 9_999.0, "sniper": 9_999.0}
            entry["penalty_multiplier"] = 0.25
            entry["penalty_expires_at"] = 9_999.0
            entry["penalty_reason"] = "spam"
            sl._save_data()
        await sl.reset_economy_state()
        async with sl._lock:
            entry = sl._get_or_create_entry(1)
        assert entry["last_daily_claim"] == 0.0
        assert entry["last_quest_time"] == 0.0
        assert entry["last_transfer_time"] == 0.0
        assert entry["dispatch_cooldowns"] == {}
        assert entry["penalty_multiplier"] == 1.0
        assert entry["penalty_expires_at"] == 0.0
        assert entry["penalty_reason"] == ""

    @pytest.mark.asyncio
    async def test_returns_correct_summary(self, tmp_path):
        from utils.ServerLeaderboard import ServerLeaderboard
        sl = ServerLeaderboard(data_file=str(tmp_path / "lb.json"))
        async with sl._lock:
            sl._get_or_create_entry(1)["currency"] = 1000
            sl._get_or_create_entry(2)["currency"] = 500
            sl._get_or_create_entry(3)["currency"] = 0  # not a wallet_reset case
            sl._save_data()
        summary = await sl.reset_economy_state()
        assert summary["wallets_reset"] == 2
        assert summary["total_currency_wiped"] == 1500
        assert summary["entries_touched"] == 3

    @pytest.mark.asyncio
    async def test_idempotent_on_empty_economy(self, tmp_path):
        from utils.ServerLeaderboard import ServerLeaderboard
        sl = ServerLeaderboard(data_file=str(tmp_path / "lb.json"))
        # Nothing seeded.
        first = await sl.reset_economy_state()
        second = await sl.reset_economy_state()
        assert first == {"wallets_reset": 0, "total_currency_wiped": 0, "entries_touched": 0}
        assert second == first

    @pytest.mark.asyncio
    async def test_stats_cache_invalidated(self, tmp_path):
        from utils.ServerLeaderboard import ServerLeaderboard
        sl = ServerLeaderboard(data_file=str(tmp_path / "lb.json"))
        async with sl._lock:
            sl._get_or_create_entry(1)["currency"] = 1000
            sl._save_data()
        # Prime the cache
        await sl.get_user_stats(1)
        assert 1 in sl._stats_cache
        await sl.reset_economy_state()
        assert 1 not in sl._stats_cache


# ---------------------------------------------------------------------------
# GamblingAudit.clear_all
# ---------------------------------------------------------------------------


class TestGamblingAuditClearAll:
    @pytest.mark.asyncio
    async def test_clears_entries(self, tmp_path):
        from utils.GamblingAudit import GamblingAudit
        audit = GamblingAudit(data_file=str(tmp_path / "audit.json"))
        await audit.record_result(
            user_id=1, username="a", display_name="A",
            game="blackjack", amount_delta=100, balance_before=1000, balance_after=1100, outcome="win_21",
        )
        await audit.record_result(
            user_id=2, username="b", display_name="B",
            game="slots", amount_delta=-50, balance_before=500, balance_after=450, outcome="loss",
        )
        assert len(audit._data) == 2
        summary = await audit.clear_all()
        assert summary == {"entries_cleared": 2}
        assert audit._data == []

    @pytest.mark.asyncio
    async def test_rebuilds_indices(self, tmp_path):
        from utils.GamblingAudit import GamblingAudit
        audit = GamblingAudit(data_file=str(tmp_path / "audit.json"))
        rec = await audit.record_result(
            user_id=1, username="a", display_name="A",
            game="blackjack", amount_delta=100, balance_before=1000, balance_after=1100, outcome="win",
        )
        assert rec["audit_id"] in audit._index
        assert 1 in audit._recent_timestamps
        await audit.clear_all()
        assert audit._index == {}
        assert dict(audit._recent_timestamps) == {}

    @pytest.mark.asyncio
    async def test_idempotent_on_empty(self, tmp_path):
        from utils.GamblingAudit import GamblingAudit
        audit = GamblingAudit(data_file=str(tmp_path / "audit.json"))
        first = await audit.clear_all()
        second = await audit.clear_all()
        assert first == {"entries_cleared": 0}
        assert second == {"entries_cleared": 0}


# ---------------------------------------------------------------------------
# EconomyLedger.clear_all
# ---------------------------------------------------------------------------


class TestEconomyLedgerClearAll:
    @pytest.mark.asyncio
    async def test_wipes_accounts_and_transactions(self, tmp_path):
        from utils.EconomyLedger import EconomyLedger
        ledger = EconomyLedger(data_file=str(tmp_path / "economy.json"))
        # Seed a couple accounts directly
        ledger._data["accounts"] = {
            "1": {"balance": 1_000_000, "bonds": [], "stocks": {}, "crypto": {}, "commodities": {}, "index_funds": {}},
            "2": {"balance": 250_000, "bonds": [], "stocks": {}, "crypto": {}, "commodities": {}, "index_funds": {}},
        }
        ledger._data["transactions"] = [
            {"tx_id": "t1", "user_id": 1, "tx_type": "deposit", "amount": 500_000, "timestamp": 1.0},
            {"tx_id": "t2", "user_id": 2, "tx_type": "deposit", "amount": 250_000, "timestamp": 2.0},
        ]
        ledger._data["portfolio_snapshots"] = {"1": {"2026-04-10": {"total_value": 1}, "2026-04-11": {"total_value": 2}}}
        ledger._tx_index = {tx["tx_id"]: tx for tx in ledger._data["transactions"]}
        await ledger._save()

        summary = await ledger.clear_all()
        assert summary["accounts_cleared"] == 2
        assert summary["transactions_cleared"] == 2
        assert summary["snapshots_cleared"] == 2
        assert summary["total_bank_balance_wiped"] == 1_250_000
        assert ledger._data["accounts"] == {}
        assert ledger._data["transactions"] == []
        assert ledger._data["portfolio_snapshots"] == {}
        assert ledger._tx_index == {}

    @pytest.mark.asyncio
    async def test_idempotent_on_empty(self, tmp_path):
        from utils.EconomyLedger import EconomyLedger
        ledger = EconomyLedger(data_file=str(tmp_path / "economy.json"))
        first = await ledger.clear_all()
        second = await ledger.clear_all()
        assert first["accounts_cleared"] == 0
        assert first["transactions_cleared"] == 0
        assert first["snapshots_cleared"] == 0
        assert first["total_bank_balance_wiped"] == 0
        assert second == first


# ---------------------------------------------------------------------------
# Pets.reset_all_inventories and Lottery.reset_lottery_state
# ---------------------------------------------------------------------------


class TestPetsResetAllInventories:
    @pytest.mark.asyncio
    async def test_wipes_user_inventories(self, tmp_path, monkeypatch):
        """Use __new__ to skip Pets.__init__ (which loads several files at
        module-level paths). The reset method only needs self._data,
        self._tournament, self._lock, and the DATA_FILE module constant,
        which we monkeypatch to a tmp path."""
        import cogs.pets as pets_module
        monkeypatch.setattr(pets_module, "DATA_FILE", str(tmp_path / "pet_inventory.json"))

        cog = pets_module.Pets.__new__(pets_module.Pets)
        cog._lock = asyncio.Lock()
        cog._data = {
            "1": {"pets": [{"pet_id": "a"}, {"pet_id": "b"}], "active_pet_id": None, "max_slots": 6},
            "2": {"pets": [{"pet_id": "c"}], "active_pet_id": "c", "max_slots": 6},
            "3": {"pets": [], "active_pet_id": None, "max_slots": 6},
        }
        cog._tournament = {"state": "active"}

        summary = await cog.reset_all_inventories()
        assert summary["users_cleared"] == 2  # user 3 had no pets
        assert summary["pets_cleared"] == 3
        assert cog._data == {}
        assert cog._tournament is None

    @pytest.mark.asyncio
    async def test_idempotent_on_empty_pets(self, tmp_path, monkeypatch):
        import cogs.pets as pets_module
        monkeypatch.setattr(pets_module, "DATA_FILE", str(tmp_path / "pet_inventory.json"))
        cog = pets_module.Pets.__new__(pets_module.Pets)
        cog._lock = asyncio.Lock()
        cog._data = {}
        cog._tournament = None
        summary = await cog.reset_all_inventories()
        assert summary == {"users_cleared": 0, "pets_cleared": 0}


class TestLotteryResetState:
    def _make_lottery(self, tmp_path, monkeypatch):
        import cogs.lottery as lottery_module
        bot = types.SimpleNamespace(get_cog=lambda name: None)
        # Instantiate without running on_ready — just need the state object
        cog = lottery_module.Lottery.__new__(lottery_module.Lottery)
        cog.bot = bot
        cog.data_file = str(tmp_path / "lottery.json")
        cog.data = {
            "pot": 5_000_000,
            "ticket_price": 100,
            "tickets": [
                {"user_id": 1, "number": 42},
                {"user_id": 1, "number": 43},
                {"user_id": 2, "number": 99},
            ],
            "channel_ids": [111, 222],
        }
        cog.save_data()
        return cog

    def test_wipes_tickets_and_pot(self, tmp_path, monkeypatch):
        cog = self._make_lottery(tmp_path, monkeypatch)
        summary = cog.reset_lottery_state()
        assert summary["tickets_cleared"] == 3
        assert summary["pot_wiped"] == 5_000_000
        assert cog.data["tickets"] == []
        from utils.constants import LOTTERY_INITIAL_POT
        assert cog.data["pot"] == LOTTERY_INITIAL_POT

    def test_preserves_channel_ids(self, tmp_path, monkeypatch):
        cog = self._make_lottery(tmp_path, monkeypatch)
        cog.reset_lottery_state()
        assert cog.data["channel_ids"] == [111, 222]

    def test_idempotent_on_empty_lottery(self, tmp_path, monkeypatch):
        cog = self._make_lottery(tmp_path, monkeypatch)
        cog.reset_lottery_state()
        second = cog.reset_lottery_state()
        assert second["tickets_cleared"] == 0
        assert second["pot_wiped"] == 1000  # LOTTERY_INITIAL_POT


# ---------------------------------------------------------------------------
# EconomyResetConfirmView — confirmation flow
# ---------------------------------------------------------------------------


class TestEconomyResetConfirmView:
    """End-to-end behavior tests for the two-step confirmation flow. Uses a
    stub cog with stubbed _execute_economy_reset so the tests stay focused on
    the view logic rather than the wipe itself (which is tested separately)."""

    class _StubCog:
        def __init__(self):
            self.execute_calls = 0
            self.last_invoker = None

        async def _execute_economy_reset(self, invoker):
            self.execute_calls += 1
            self.last_invoker = invoker
            return {
                "server_leaderboard": {"wallets_reset": 5, "total_currency_wiped": 10_000, "entries_touched": 10},
                "gambling_audit": {"entries_cleared": 42},
                "economy_ledger": {
                    "accounts_cleared": 2, "transactions_cleared": 8,
                    "snapshots_cleared": 3, "total_bank_balance_wiped": 1_000_000,
                },
                "pets": {"users_cleared": 3, "pets_cleared": 9},
                "lottery": {"tickets_cleared": 15, "pot_wiped": 2_500_000},
                "audit_id": "RESETABC",
            }

        @staticmethod
        def _build_reset_result_embed(summary, invoker):
            return discord.Embed(title="💥 Economy reset complete")

    class _FakeResponse:
        def __init__(self):
            self.deferred = False
            self.edits = []
            self._done = False
        def is_done(self):
            return self._done
        async def defer(self, *a, **kw):
            self.deferred = True
            self._done = True
        async def send_message(self, *a, **kw):
            self._done = True
        async def edit_message(self, **kw):
            self.edits.append(kw)
            self._done = True

    class _FakeInteraction:
        def __init__(self, user_id: int):
            self.user = types.SimpleNamespace(id=user_id, display_name=f"U{user_id}", name=f"u{user_id}")
            self.response = TestEconomyResetConfirmView._FakeResponse()
            self.message = None
            self.original_edits = []
        def is_expired(self):
            return False
        async def edit_original_response(self, **kw):
            self.original_edits.append(kw)

    def _make_view(self):
        from cogs.leaderboard import EconomyResetConfirmView
        stub_cog = self._StubCog()
        author = types.SimpleNamespace(id=123456789012345678, display_name="God", name="god")
        ctx = types.SimpleNamespace(author=author)
        view = EconomyResetConfirmView(stub_cog, ctx)
        view.message = types.SimpleNamespace(edits=[])

        async def _edit(**kwargs):
            view.message.edits.append(kwargs)
        view.message.edit = _edit
        return view, stub_cog

    @pytest.mark.asyncio
    async def test_stage_one_embed_has_both_wipe_and_preserve_sections(self):
        from cogs.leaderboard import EconomyResetConfirmView
        embed = EconomyResetConfirmView._build_stage_one_embed()
        field_names = [f.name for f in embed.fields]
        assert "Will be wiped" in field_names
        assert "Will be preserved" in field_names
        wiped_value = next(f.value for f in embed.fields if f.name == "Will be wiped")
        preserved_value = next(f.value for f in embed.fields if f.name == "Will be preserved")
        # Key items user explicitly called out
        assert "wallet" in wiped_value.lower()
        assert "pet" in wiped_value.lower()
        assert "social score" in preserved_value.lower()
        assert "rpg" in preserved_value.lower()

    @pytest.mark.asyncio
    async def test_cancel_at_stage_one_does_not_execute(self):
        from cogs.leaderboard import EconomyResetConfirmView
        view, stub_cog = self._make_view()
        interaction = self._FakeInteraction(view.ctx.author.id)
        await EconomyResetConfirmView.cancel_button(view, interaction, None)
        assert stub_cog.execute_calls == 0
        assert view._finalized is True

    @pytest.mark.asyncio
    async def test_continue_advances_to_stage_two(self):
        from cogs.leaderboard import EconomyResetConfirmView
        view, stub_cog = self._make_view()
        interaction = self._FakeInteraction(view.ctx.author.id)
        await EconomyResetConfirmView.continue_button(view, interaction, None)
        assert view._stage == 2
        assert stub_cog.execute_calls == 0
        # After advancing, the view should have swapped its buttons to Reset + Cancel
        labels = [getattr(c, "label", None) for c in view.children]
        assert any("Reset" in (lbl or "") for lbl in labels)
        assert "Cancel" in labels

    @pytest.mark.asyncio
    async def test_cancel_at_stage_two_does_not_execute(self):
        from cogs.leaderboard import EconomyResetConfirmView
        view, stub_cog = self._make_view()
        interaction = self._FakeInteraction(view.ctx.author.id)
        await EconomyResetConfirmView.continue_button(view, interaction, None)
        # Find the stage-2 cancel button
        cancel_btn = next(c for c in view.children if getattr(c, "label", "") == "Cancel")
        await cancel_btn.callback(self._FakeInteraction(view.ctx.author.id))
        assert stub_cog.execute_calls == 0
        assert view._finalized is True

    @pytest.mark.asyncio
    async def test_full_flow_executes_wipe(self):
        from cogs.leaderboard import EconomyResetConfirmView
        view, stub_cog = self._make_view()
        # Stage 1 → 2
        await EconomyResetConfirmView.continue_button(
            view, self._FakeInteraction(view.ctx.author.id), None,
        )
        # Click the Reset button
        reset_btn = next(c for c in view.children if "Reset" in (getattr(c, "label", "") or ""))
        await reset_btn.callback(self._FakeInteraction(view.ctx.author.id))
        assert stub_cog.execute_calls == 1, "Final Reset click should execute the wipe exactly once"
        assert view._finalized is True

    @pytest.mark.asyncio
    async def test_double_reset_click_is_idempotent(self):
        """If the user somehow manages to click Reset twice (or the button
        handler is re-entered), the wipe must NOT run twice."""
        from cogs.leaderboard import EconomyResetConfirmView
        view, stub_cog = self._make_view()
        await EconomyResetConfirmView.continue_button(
            view, self._FakeInteraction(view.ctx.author.id), None,
        )
        reset_btn = next(c for c in view.children if "Reset" in (getattr(c, "label", "") or ""))
        await reset_btn.callback(self._FakeInteraction(view.ctx.author.id))
        await reset_btn.callback(self._FakeInteraction(view.ctx.author.id))
        assert stub_cog.execute_calls == 1

    @pytest.mark.asyncio
    async def test_interaction_check_rejects_non_invoker(self):
        from cogs.leaderboard import EconomyResetConfirmView
        view, stub_cog = self._make_view()
        other_interaction = self._FakeInteraction(user_id=999)  # not the invoker
        allowed = await view.interaction_check(other_interaction)
        assert allowed is False

    @pytest.mark.asyncio
    async def test_interaction_check_allows_invoker(self):
        from cogs.leaderboard import EconomyResetConfirmView
        view, stub_cog = self._make_view()
        invoker_interaction = self._FakeInteraction(view.ctx.author.id)
        allowed = await view.interaction_check(invoker_interaction)
        assert allowed is True

    @pytest.mark.asyncio
    async def test_timeout_without_confirmation_does_not_execute(self):
        from cogs.leaderboard import EconomyResetConfirmView
        view, stub_cog = self._make_view()
        await view.on_timeout()
        assert stub_cog.execute_calls == 0
        assert view._finalized is True


# ---------------------------------------------------------------------------
# Leaderboard._execute_economy_reset — end-to-end across every surface
# ---------------------------------------------------------------------------


class TestExecuteEconomyResetEndToEnd:
    """Drives Leaderboard._execute_economy_reset directly. Real
    ServerLeaderboard, real GamblingAudit, fake Economy/Pets/Lottery cogs
    that stub the clear methods so we can verify they were called."""

    def _build_leaderboard(self, tmp_path, monkeypatch):
        from cogs.leaderboard import Leaderboard
        from utils.ServerLeaderboard import ServerLeaderboard
        from utils.GamblingAudit import GamblingAudit
        from utils.GameMgmt import GameMgmt

        sl = ServerLeaderboard(data_file=str(tmp_path / "lb.json"))
        audit = GamblingAudit(data_file=str(tmp_path / "audit.json"))

        lb = Leaderboard.__new__(Leaderboard)
        lb.server_leaderboard = sl
        lb.gambling_audit = audit
        lb.game_mgmt = GameMgmt.__new__(GameMgmt)
        lb._gambling_xp_tracker = {1: (time.time(), 20)}
        lb._loss_streak = {1: 4}
        lb._broke_gambling_counter = {1: (time.time(), 3)}
        lb._cooldown_violations = {1: [1.0, 2.0]}
        lb._cmd_flood_timestamps = {1: [1.0]}
        lb._cmd_flood_last_allowed = {1: 1.0}
        lb._cmd_flood_last_warn = {1: 1.0}
        lb._cmd_flood_penalised = {1}
        lb._insult_cooldowns = {1: time.time()}

        # Stub bot.get_cog to return fake Economy/Pets/Lottery cogs with
        # clear_all-style methods we can watch.
        class _FakeLedger:
            def __init__(self):
                self.calls = 0
            async def clear_all(self):
                self.calls += 1
                return {
                    "accounts_cleared": 1, "transactions_cleared": 2,
                    "snapshots_cleared": 3, "total_bank_balance_wiped": 1_000,
                }
        class _FakeEconomy:
            def __init__(self, ledger):
                self.ledger = ledger
        class _FakePets:
            def __init__(self):
                self.calls = 0
            async def reset_all_inventories(self):
                self.calls += 1
                return {"users_cleared": 2, "pets_cleared": 5}
        class _FakeLottery:
            def __init__(self):
                self.calls = 0
            def reset_lottery_state(self):
                self.calls += 1
                return {"tickets_cleared": 10, "pot_wiped": 5_000}
        class _FakeCasino:
            def __init__(self):
                self._gamble_win_times = {1: [1.0]}
                self._gamble_cooldown_until = {1: 2.0}
                self._hot_streak_wins = {1: [1.0]}
                self._hot_streak_last_fired = {1: 2.0}
                self._combo_tracker = {1: {}}
                self._active_blackjack_players = {1}
                self._active_mines_players = {1}
                self._active_hangman_players = {1}
                self._active_xtreme_players = {1}
                self._active_xh_lobbies = {}
        class _FakeTrivia:
            def __init__(self):
                self._trivia_streaks = {1: 5}
                self._trivia_streak_cooldowns = {1: 100.0}
                self._trivia_cooldowns = {1: 1.0}
                self._triviaall_cooldowns = {1: 1.0}
                self._aitrivia_cooldowns = {1: 1.0}
                self._aitriviaall_cooldowns = {1: 1.0}

        ledger = _FakeLedger()
        economy = _FakeEconomy(ledger)
        pets = _FakePets()
        lottery = _FakeLottery()
        casino = _FakeCasino()
        trivia = _FakeTrivia()

        cogs_map = {
            "Economy": economy, "Pets": pets, "Lottery": lottery,
            "Casino": casino, "Trivia": trivia,
        }
        lb.bot = types.SimpleNamespace(get_cog=lambda name: cogs_map.get(name))
        return lb, {
            "sl": sl, "audit": audit, "ledger": ledger, "pets": pets,
            "lottery": lottery, "casino": casino, "trivia": trivia,
        }

    @pytest.mark.asyncio
    async def test_full_reset_wipes_every_surface(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)  # economy_reset_log.json lands under tmp
        lb, refs = self._build_leaderboard(tmp_path, monkeypatch)
        sl = refs["sl"]
        audit = refs["audit"]

        # Seed: user with currency, an audit row, streak state
        async with sl._lock:
            entry = sl._get_or_create_entry(42)
            entry["currency"] = 5_000_000
            entry["social_score"] = 77
            entry["rpg"]["level"] = 10
            entry["rpg"]["luck"] = 25
            entry["voice_seconds"] = 3_600
            sl._save_data()
        await audit.record_result(
            user_id=42, username="god", display_name="God",
            game="blackjack", amount_delta=100, balance_before=1000, balance_after=1100, outcome="win",
        )

        invoker = types.SimpleNamespace(
            id=123456789012345678, display_name="God",
            name="god", nick=None,
        )
        summary = await lb._execute_economy_reset(invoker)

        # Core user state wiped
        async with sl._lock:
            entry = sl._get_or_create_entry(42)
        assert entry["currency"] == 0
        # Preserves
        assert entry["social_score"] == 77
        assert entry["rpg"]["level"] == 10
        assert entry["rpg"]["luck"] == 25
        assert entry["voice_seconds"] == 3_600

        # Audit log contains exactly one row — the reset audit row itself
        assert len(audit._data) == 1
        assert audit._data[0]["game"] == "economy_reset"
        assert audit._data[0]["user_id"] == 123456789012345678

        # Fake cogs' clear methods were each called once
        assert refs["ledger"].calls == 1
        assert refs["pets"].calls == 1
        assert refs["lottery"].calls == 1

        # Casino transient state cleared
        casino = refs["casino"]
        assert casino._gamble_win_times == {}
        assert casino._gamble_cooldown_until == {}
        assert casino._hot_streak_wins == {}
        assert casino._hot_streak_last_fired == {}
        assert casino._combo_tracker == {}
        assert casino._active_blackjack_players == set()
        assert casino._active_mines_players == set()
        assert casino._active_hangman_players == set()
        assert casino._active_xtreme_players == set()

        # Trivia transient state cleared
        trivia = refs["trivia"]
        assert trivia._trivia_streaks == {}
        assert trivia._trivia_streak_cooldowns == {}
        assert trivia._trivia_cooldowns == {}

        # Leaderboard's own trackers cleared
        assert lb._gambling_xp_tracker == {}
        assert lb._loss_streak == {}
        assert lb._cooldown_violations == {}
        assert lb._cmd_flood_timestamps == {}
        assert lb._cmd_flood_penalised == set()
        assert lb._insult_cooldowns == {}

        # Summary dict has all the per-surface numbers the embed builder needs
        assert summary["server_leaderboard"]["wallets_reset"] == 1
        assert summary["server_leaderboard"]["total_currency_wiped"] == 5_000_000
        assert summary["gambling_audit"]["entries_cleared"] == 1  # the seeded audit row
        assert summary["economy_ledger"]["accounts_cleared"] == 1
        assert summary["pets"]["pets_cleared"] == 5
        assert summary["lottery"]["tickets_cleared"] == 10
        assert summary["audit_id"] is not None

        # Reset log file was written
        log_path = tmp_path / "data" / "economy_reset_log.json"
        assert log_path.exists(), "data/economy_reset_log.json must be created"
        with open(log_path, "r", encoding="utf-8") as f:
            log_rows = json.load(f)
        assert isinstance(log_rows, list)
        assert len(log_rows) == 1
        row = log_rows[0]
        assert row["executor_id"] == 123456789012345678
        assert row["executor_display_name"] == "God"
        assert row["server_leaderboard"]["wallets_reset"] == 1
        assert row["gambling_audit"]["entries_cleared"] == 1

    @pytest.mark.asyncio
    async def test_reset_is_idempotent(self, tmp_path, monkeypatch):
        """Running reset twice on the same state should produce zero-delta
        summaries the second time and should NOT crash."""
        monkeypatch.chdir(tmp_path)
        lb, refs = self._build_leaderboard(tmp_path, monkeypatch)

        invoker = types.SimpleNamespace(
            id=123456789012345678, display_name="God",
            name="god", nick=None,
        )
        first = await lb._execute_economy_reset(invoker)
        second = await lb._execute_economy_reset(invoker)

        assert second["server_leaderboard"]["wallets_reset"] == 0
        assert second["server_leaderboard"]["total_currency_wiped"] == 0
        # The second run clears an audit log that had exactly one entry (the
        # first reset's own audit row)
        assert second["gambling_audit"]["entries_cleared"] == 1

        # Reset log should now have two entries (one per invocation)
        log_path = tmp_path / "data" / "economy_reset_log.json"
        with open(log_path, "r", encoding="utf-8") as f:
            log_rows = json.load(f)
        assert len(log_rows) == 2

    @pytest.mark.asyncio
    async def test_reset_result_embed_has_expected_fields(self):
        from cogs.leaderboard import Leaderboard
        summary = {
            "server_leaderboard": {"wallets_reset": 5, "total_currency_wiped": 10_000, "entries_touched": 10},
            "gambling_audit": {"entries_cleared": 42},
            "economy_ledger": {
                "accounts_cleared": 2, "transactions_cleared": 8,
                "snapshots_cleared": 3, "total_bank_balance_wiped": 1_000_000,
            },
            "pets": {"users_cleared": 3, "pets_cleared": 9},
            "lottery": {"tickets_cleared": 15, "pot_wiped": 2_500_000},
            "audit_id": "RESETABC",
        }
        invoker = types.SimpleNamespace(display_name="God")
        embed = Leaderboard._build_reset_result_embed(summary, invoker)
        assert "complete" in embed.title.lower()
        field_names = [f.name for f in embed.fields]
        assert "Wallets" in field_names
        assert "Bank / Investments" in field_names
        assert "Audit / Pets / Lottery" in field_names
        # The audit id lands in the footer
        assert "RESETABC" in (embed.footer.text or "")


# ---------------------------------------------------------------------------
# ECONOMY_GODS constant
# ---------------------------------------------------------------------------


class TestEconomyGodsConstant:
    def test_single_member(self):
        from utils.constants import ECONOMY_GODS
        assert isinstance(ECONOMY_GODS, frozenset)
        assert len(ECONOMY_GODS) == 1
        member = next(iter(ECONOMY_GODS))
        assert isinstance(member, int) and member > 0

    def test_non_member_not_in_set(self):
        from utils.constants import ECONOMY_GODS
        assert 1 not in ECONOMY_GODS
        assert 0 not in ECONOMY_GODS
