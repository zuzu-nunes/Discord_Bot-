"""Tests for the RPG quest system (cogs/rpg.py and utils/quest_generator.py)."""

import json
import os
import random
import types
from unittest.mock import patch

import discord
import pytest

from tests.conftest import FakeServerLeaderboard, FakeLeaderboardCog, FakeBot
from utils.quest_generator import (
    generate_quest,
    THEME_KEYS,
    TEMPLATE_IDS,
    THEMES,
    _TEMPLATES,
)


# ---------------------------------------------------------------------------
# Helper: build a minimal RPG cog without hitting real files
# ---------------------------------------------------------------------------

def _make_rpg_cog(tmp_path):
    """Instantiate the RPG cog with all file paths redirected to tmp_path."""
    import cogs.rpg as rpg_module

    progress_file = str(tmp_path / "rpg_progress.json")
    quest_file = str(tmp_path / "quests.json")

    orig_progress = rpg_module.RPG_PROGRESS_FILE

    rpg_module.RPG_PROGRESS_FILE = progress_file

    try:
        sl = FakeServerLeaderboard({1: 5000, 2: 3000})
        lb_cog = FakeLeaderboardCog(sl)
        bot = FakeBot(lb_cog)
        with open(quest_file, "w") as f:
            json.dump({}, f)

        cog = rpg_module.RPG(bot)
        cog.quest_file = quest_file
        return cog
    finally:
        rpg_module.RPG_PROGRESS_FILE = orig_progress


@pytest.fixture
def rpg_cog(tmp_path):
    return _make_rpg_cog(tmp_path)


# ===================================================================
# 1. Quest node validation — dangling node reference handled gracefully
# ===================================================================

class TestQuestNodeValidation:
    """The QuestView.make_callback must handle a next_node that doesn't exist."""

    def _make_quest_data(self):
        return {
            "title": "Test Quest",
            "nodes": {
                "start": {
                    "text": "You stand at a crossroads.",
                    "choices": [
                        {"label": "Go left", "next_node": "left_room"},
                        {"label": "Go right", "next_node": "MISSING_NODE"},
                    ],
                },
                "left_room": {
                    "text": "You found treasure!",
                    "choices": [],
                    "xp_reward": 100,
                    "item_reward": None,
                },
            },
        }

    def test_dangling_node_detected_in_data(self):
        quest_data = self._make_quest_data()
        bad_choice = quest_data["nodes"]["start"]["choices"][1]
        assert bad_choice["next_node"] not in quest_data["nodes"]

    def test_valid_node_exists_in_data(self):
        quest_data = self._make_quest_data()
        good_choice = quest_data["nodes"]["start"]["choices"][0]
        assert good_choice["next_node"] in quest_data["nodes"]

    def test_quest_view_builds_buttons_for_start(self, rpg_cog):
        from cogs.rpg import QuestView

        ctx = types.SimpleNamespace(
            author=types.SimpleNamespace(id=1, display_name="Tester", name="tester"),
        )
        quest_data = self._make_quest_data()
        view = QuestView(
            cog=rpg_cog,
            ctx=ctx,
            user_stats={"strength": 5, "agility": 5, "intelligence": 5, "luck": 5},
            quest_data=quest_data,
            quest_id="test_quest",
            current_node="start",
        )
        choice_buttons = [
            child for child in view.children
            if isinstance(child, discord.ui.Button) and child.label in ("Go left", "Go right")
        ]
        assert len(choice_buttons) == 2


# ===================================================================
# 2. Progress file atomicity — _save_progress writes .tmp then renames
# ===================================================================

class TestSaveProgressAtomicity:
    def test_save_creates_progress_file(self, rpg_cog, tmp_path):
        import cogs.rpg as rpg_module

        progress_file = str(tmp_path / "rpg_progress.json")
        rpg_module.RPG_PROGRESS_FILE = progress_file
        try:
            rpg_cog._progress = {"123": ["quest_a", "quest_b"]}
            rpg_cog._save_progress()

            assert os.path.exists(progress_file)
            with open(progress_file, "r") as f:
                data = json.load(f)
            assert data == {"123": ["quest_a", "quest_b"]}
        finally:
            rpg_module.RPG_PROGRESS_FILE = "data/rpg_progress.json"

    def test_save_does_not_leave_tmp_file(self, rpg_cog, tmp_path):
        import cogs.rpg as rpg_module

        progress_file = str(tmp_path / "rpg_progress.json")
        rpg_module.RPG_PROGRESS_FILE = progress_file
        try:
            rpg_cog._progress = {"456": ["quest_c"]}
            rpg_cog._save_progress()

            assert not os.path.exists(progress_file + ".tmp")
        finally:
            rpg_module.RPG_PROGRESS_FILE = "data/rpg_progress.json"

    def test_save_uses_tmp_then_replace(self, rpg_cog, tmp_path):
        import cogs.rpg as rpg_module

        progress_file = str(tmp_path / "rpg_progress.json")
        rpg_module.RPG_PROGRESS_FILE = progress_file

        replace_calls = []
        original_replace = os.replace

        def tracking_replace(src, dst):
            replace_calls.append((src, dst))
            return original_replace(src, dst)

        try:
            rpg_cog._progress = {"789": ["quest_d"]}
            with patch("os.replace", side_effect=tracking_replace):
                rpg_cog._save_progress()

            assert len(replace_calls) == 1
            src, dst = replace_calls[0]
            assert src.endswith(".tmp")
            assert dst == progress_file
        finally:
            rpg_module.RPG_PROGRESS_FILE = "data/rpg_progress.json"


# ===================================================================
# 3. Quest generator — static procedural engine
# ===================================================================

class TestQuestGenerator:
    def test_returns_correct_top_level_key(self):
        result = generate_quest("my_quest_id")
        assert "my_quest_id" in result

    def test_has_title_and_nodes(self):
        result = generate_quest("q1")
        quest = result["q1"]
        assert isinstance(quest["title"], str) and quest["title"]
        assert isinstance(quest["nodes"], dict) and quest["nodes"]

    def test_start_node_always_present(self):
        result = generate_quest("q2")
        assert "start" in result["q2"]["nodes"]

    def test_start_node_has_choices(self):
        result = generate_quest("q3")
        start = result["q3"]["nodes"]["start"]
        assert len(start["choices"]) >= 2

    def test_terminal_nodes_have_xp_reward(self):
        result = generate_quest("q4")
        nodes = result["q4"]["nodes"]
        terminal_nodes = [n for n in nodes.values() if not n.get("choices")]
        assert terminal_nodes, "Must have at least one terminal node"
        for node in terminal_nodes:
            assert "xp_reward" in node
            assert isinstance(node["xp_reward"], int)

    def test_terminal_nodes_have_item_reward_field(self):
        result = generate_quest("q5")
        nodes = result["q5"]["nodes"]
        for node in nodes.values():
            if not node.get("choices"):
                assert "item_reward" in node  # may be None or a string

    def test_no_dangling_next_node_refs(self):
        """All next_node references must point to existing nodes."""
        rng = random.Random(42)
        for i in range(20):
            result = generate_quest(f"check_{i}", rng=rng)
            quest = next(iter(result.values()))
            node_keys = set(quest["nodes"].keys())
            for node_key, node in quest["nodes"].items():
                for choice in node.get("choices", []):
                    ref = choice["next_node"]
                    assert ref in node_keys, (
                        f"Node '{node_key}' has dangling ref '{ref}' (nodes: {node_keys})"
                    )

    def test_xp_reward_is_multiple_of_50(self):
        rng = random.Random(99)
        for i in range(20):
            result = generate_quest(f"xp_{i}", rng=rng)
            quest = next(iter(result.values()))
            for node in quest["nodes"].values():
                if not node.get("choices"):
                    xp = node["xp_reward"]
                    assert xp % 50 == 0, f"xp_reward {xp} is not a multiple of 50"

    def test_specific_theme_used(self):
        result = generate_quest("themed", theme_key="dungeon")
        quest = result["themed"]
        # Dungeon items are used in item_reward
        dungeon_items = set(THEMES["dungeon"]["items"])
        all_item_rewards = {
            node["item_reward"]
            for node in quest["nodes"].values()
            if not node.get("choices") and node.get("item_reward")
        }
        assert all_item_rewards <= dungeon_items

    def test_specific_template_used(self):
        rng = random.Random(1)
        result = generate_quest("heist_q", template_id="heist", rng=rng)
        quest = result["heist_q"]
        # heist template always has a "vault_cracked" node
        assert "vault_cracked" in quest["nodes"]

    def test_seeded_rng_is_deterministic(self):
        r1 = random.Random(12345)
        r2 = random.Random(12345)
        result1 = generate_quest("seed_test", rng=r1)
        result2 = generate_quest("seed_test", rng=r2)
        assert result1 == result2

    def test_all_theme_keys_produce_valid_quests(self):
        for theme_key in THEME_KEYS:
            result = generate_quest(f"t_{theme_key}", theme_key=theme_key)
            quest = next(iter(result.values()))
            assert "start" in quest["nodes"]

    def test_all_template_ids_produce_valid_quests(self):
        for template_id in TEMPLATE_IDS:
            result = generate_quest(f"tmpl_{template_id}", template_id=template_id)
            quest = next(iter(result.values()))
            assert "start" in quest["nodes"]

    def test_invalid_theme_key_falls_back_to_random(self):
        # Should not raise, just pick a random theme
        result = generate_quest("fallback", theme_key="nonexistent_theme_xyz")
        assert "fallback" in result

    def test_invalid_template_id_falls_back_to_random(self):
        result = generate_quest("fallback2", template_id="nonexistent_template_xyz")
        assert "fallback2" in result

    def test_degenerate_gated_choices_exist_in_some_templates(self):
        """At least some templates include degenerate-gated choices."""
        degen_found = False
        for template in _TEMPLATES:
            for node_spec in template["nodes"].values():
                for choice in node_spec.get("choices", []):
                    if choice.get("req_stat") == "degenerate":
                        degen_found = True
                        break
        assert degen_found, "Expected at least one degenerate-gated choice in templates"


# ===================================================================
# RPG shop — BALANCE_PLAN S13: equipment cannot be sold back
# ===================================================================


class TestRpgShopEquipmentNotSellable:
    """Equipment items grant a permanent stat boost on purchase. Allowing
    them to be sold back created a farming loop: buy sword → +2 STR
    permanently → sell for partial refund → inventory empty → buy again →
    +2 STR stacks. Repeat for arbitrary stat gain. The fix rejects sell
    attempts on equipment outright."""

    def test_all_equipment_items_are_permanent(self):
        """All items of type=equipment in the RPG shop must be the ones the
        sell handler rejects. Regression guard in case a new equipment item
        is added later."""
        from cogs.rpg import RPG_SHOP_ITEMS
        equipment_items = [
            item_id for item_id, item in RPG_SHOP_ITEMS.items()
            if item.get("type") == "equipment"
        ]
        # At minimum: the original four stat-boost items exist
        assert set(equipment_items) >= {
            "iron_sword", "silver_boots", "tome_of_wisdom", "rabbit_foot",
        }, "Expected the core permanent-stat equipment items"

    @pytest.mark.asyncio
    async def test_sell_equipment_is_rejected(self, rpg_cog):
        """sell_item should refuse equipment items and leave inventory /
        balance / stats untouched."""
        # Seed: user owns an iron_sword. The real RPG cog's sell handler
        # walks through _ensure_allowed_channel / _check_game_enabled on the
        # leaderboard cog before reaching the equipment check, so stub those
        # too.
        sl = rpg_cog.lb.server_leaderboard
        sl.balances[1] = 1_000

        async def _fake_get_user_stats(user_id):
            return {
                "currency": sl.balances.get(int(user_id), 0),
                "inventory": {"rpg_iron_sword": 1},
            }

        async def _fake_modify_inventory(user_id, inv_key, delta):
            raise AssertionError(
                f"modify_inventory should not be called when selling equipment, "
                f"got ({user_id}, {inv_key}, {delta})"
            )

        sl.get_user_stats = _fake_get_user_stats
        sl.modify_inventory = _fake_modify_inventory

        async def _ensure_allowed_channel(ctx):
            return True

        async def _check_game_enabled(ctx, game_key):
            return True

        sent: list = []

        async def _send_response(ctx, content=None, embed=None):
            sent.append({"content": content, "embed": embed})

        rpg_cog.lb._ensure_allowed_channel = _ensure_allowed_channel
        rpg_cog.lb._check_game_enabled = _check_game_enabled
        rpg_cog.lb._send_response = _send_response

        ctx = types.SimpleNamespace(
            author=types.SimpleNamespace(id=1, display_name="Alice"),
        )

        # Run the unbound sell_item.callback so we exercise the real coroutine
        await rpg_cog.sell_item.callback(rpg_cog, ctx, "iron_sword", 1)

        assert len(sent) == 1, f"Expected one response, got {len(sent)}"
        reply = sent[0]["content"] or ""
        assert "permanent" in reply.lower() or "cannot be sold" in reply.lower(), (
            f"Expected a permanent-equipment rejection message, got: {reply!r}"
        )
        # Balance unchanged — no refund was issued
        assert sl.balances[1] == 1_000

    @pytest.mark.asyncio
    async def test_sell_usable_item_still_works(self, rpg_cog):
        """Usable items (lockpick, scrolls, charm) are consumables, so selling
        them remains valid and must not be affected by the equipment guard."""
        sl = rpg_cog.lb.server_leaderboard
        sl.balances[1] = 0

        async def _fake_get_user_stats(user_id):
            return {
                "currency": sl.balances.get(int(user_id), 0),
                "inventory": {"rpg_lockpick": 2},
            }

        async def _fake_modify_inventory(user_id, inv_key, delta):
            return {"success": True, "new_count": 1}

        sl.get_user_stats = _fake_get_user_stats
        sl.modify_inventory = _fake_modify_inventory

        async def _ensure_allowed_channel(ctx):
            return True

        async def _check_game_enabled(ctx, game_key):
            return True

        async def _send_response(ctx, content=None, embed=None):
            pass

        rpg_cog.lb._ensure_allowed_channel = _ensure_allowed_channel
        rpg_cog.lb._check_game_enabled = _check_game_enabled
        rpg_cog.lb._send_response = _send_response

        ctx = types.SimpleNamespace(
            author=types.SimpleNamespace(id=1, display_name="Alice"),
        )

        await rpg_cog.sell_item.callback(rpg_cog, ctx, "lockpick", 1)
        # Lockpick sells for 100 each
        assert sl.balances[1] == 100, (
            f"Expected 100 Bucks from selling 1 lockpick, got {sl.balances[1]}"
        )
