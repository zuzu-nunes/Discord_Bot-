"""Tests for the shop expansion (18 new items + pagination + DM routing).

Covers:
- ServerLeaderboard.DEFAULT_BUFFS schema + backfill for legacy users
- get_buffs / set_buff round-trip
- consume_immunity (one-shot consumption semantics)
- consume_inventory_item (decrement / removal at zero)
- get_winnings_multiplier integration: luck_charm bumps the multiplier,
  curse zeros it and self-consumes, curse takes priority over luck_charm
- WordleView.reveal_random_letter (pure logic; avoids duplicate reveals)
- ShopPagesView / _build_shop_pages produce one page per layout entry
- PANDORAS_PACT_EVENTS event keys match the hooks in trivia / lottery / Leaderboard
"""

import json
import time

import pytest

from utils.ServerLeaderboard import (
    DEFAULT_BUFFS,
    SHOP_CURSE_DURATION,
    SHOP_IMMUNITY_DURATION,
    SHOP_LUCK_CHARM_DURATION,
    SHOP_LUCK_CHARM_MULTIPLIER,
    ServerLeaderboard,
    _wrap_versioned,
)


@pytest.fixture
def lb(tmp_path):
    """Real ServerLeaderboard backed by a temp file."""
    return ServerLeaderboard(data_file=str(tmp_path / "lb.json"))


# ────────────────────────────────────────────────────────────────────────
# Buff state — defaults + backfill
# ────────────────────────────────────────────────────────────────────────


async def test_new_user_gets_default_buffs(lb):
    buffs = await lb.get_buffs(101)
    # Every key in DEFAULT_BUFFS must be present
    for key, default in DEFAULT_BUFFS.items():
        assert key in buffs, f"missing default buff key: {key}"
        assert buffs[key] == default


async def test_legacy_user_without_buffs_field_gets_backfilled(tmp_path):
    """A user record written before the buffs field existed must be backfilled."""
    data_file = str(tmp_path / "legacy.json")
    legacy = {
        "777": {
            "heard_messages": 0,
            "strikes": 0,
            "social_score": 10,
            "voice_seconds": 0,
            "currency": 5000,
            "last_daily_claim": 0.0,
            "last_quest_time": 0.0,
            "last_transfer_time": 0.0,
            "inventory": {},
            "game_stats": {},
            # NB: no "buffs" key
        }
    }
    with open(data_file, "w", encoding="utf-8") as fh:
        json.dump(_wrap_versioned(legacy), fh)

    lb = ServerLeaderboard(data_file=data_file)
    buffs = await lb.get_buffs(777)
    for key, default in DEFAULT_BUFFS.items():
        assert buffs[key] == default


async def test_legacy_user_with_partial_buffs_gets_missing_keys(tmp_path):
    """A user with some buff keys but not all should keep what they have + fill gaps."""
    data_file = str(tmp_path / "partial.json")
    legacy = {
        "888": {
            "heard_messages": 0, "strikes": 0, "social_score": 0,
            "voice_seconds": 0, "currency": 0,
            "last_daily_claim": 0.0, "last_quest_time": 0.0, "last_transfer_time": 0.0,
            "inventory": {}, "game_stats": {},
            "buffs": {"luck_charm_expires_at": 12345.0},  # missing every other key
        }
    }
    with open(data_file, "w", encoding="utf-8") as fh:
        json.dump(_wrap_versioned(legacy), fh)

    lb = ServerLeaderboard(data_file=data_file)
    buffs = await lb.get_buffs(888)
    assert buffs["luck_charm_expires_at"] == 12345.0       # preserved
    assert buffs["immunity_expires_at"] == 0.0              # backfilled
    assert buffs["flair_text"] == ""                        # backfilled


# ────────────────────────────────────────────────────────────────────────
# set_buff / get_buffs round-trip
# ────────────────────────────────────────────────────────────────────────


async def test_set_buff_persists_multiple_fields(lb):
    now = time.time()
    new = await lb.set_buff(
        50, luck_charm_expires_at=now + 60, flair_text="Whale", flair_expires_at=now + 100,
    )
    assert new["luck_charm_expires_at"] == pytest.approx(now + 60, abs=1)
    assert new["flair_text"] == "Whale"
    # Re-read should match
    again = await lb.get_buffs(50)
    assert again["luck_charm_expires_at"] == pytest.approx(now + 60, abs=1)
    assert again["flair_text"] == "Whale"


async def test_set_buff_only_touches_specified_fields(lb):
    await lb.set_buff(99, flair_text="OG")
    await lb.set_buff(99, immunity_expires_at=time.time() + 100)
    buffs = await lb.get_buffs(99)
    assert buffs["flair_text"] == "OG"  # not clobbered by the second call
    assert buffs["immunity_expires_at"] > 0


# ────────────────────────────────────────────────────────────────────────
# consume_immunity — one-shot semantics
# ────────────────────────────────────────────────────────────────────────


async def test_consume_immunity_when_inactive_returns_false(lb):
    assert await lb.consume_immunity(5) is False


async def test_consume_immunity_consumes_then_inactive(lb):
    await lb.set_buff(5, immunity_expires_at=time.time() + 1000)
    assert await lb.consume_immunity(5) is True
    assert await lb.consume_immunity(5) is False
    buffs = await lb.get_buffs(5)
    assert buffs["immunity_expires_at"] == 0.0


async def test_consume_immunity_expired_buff_treated_as_inactive(lb):
    await lb.set_buff(6, immunity_expires_at=time.time() - 5)  # already past
    assert await lb.consume_immunity(6) is False


# ────────────────────────────────────────────────────────────────────────
# consume_inventory_item — decrement semantics
# ────────────────────────────────────────────────────────────────────────


async def test_consume_inventory_item_decrements_and_removes_at_zero(lb):
    await lb.modify_inventory(7, "streak_save", 2)
    assert await lb.consume_inventory_item(7, "streak_save") is True
    stats = await lb.get_user_stats(7)
    assert stats["inventory"]["streak_save"] == 1

    assert await lb.consume_inventory_item(7, "streak_save") is True
    stats = await lb.get_user_stats(7)
    assert "streak_save" not in stats["inventory"]

    # nothing left
    assert await lb.consume_inventory_item(7, "streak_save") is False


async def test_consume_inventory_item_missing_returns_false(lb):
    assert await lb.consume_inventory_item(8, "wordle_hint") is False


# ────────────────────────────────────────────────────────────────────────
# get_winnings_multiplier — curse + luck_charm integration
# ────────────────────────────────────────────────────────────────────────


async def test_winnings_multiplier_baseline_is_1(lb):
    mult, penalties = await lb.get_winnings_multiplier(1000)
    assert mult == 1.0
    assert penalties == []


async def test_luck_charm_bumps_multiplier(lb):
    await lb.set_buff(1001, luck_charm_expires_at=time.time() + SHOP_LUCK_CHARM_DURATION)
    mult, penalties = await lb.get_winnings_multiplier(1001)
    assert mult == pytest.approx(SHOP_LUCK_CHARM_MULTIPLIER, abs=1e-6)
    assert any(p["type"] == "luck_charm" for p in penalties)


async def test_luck_charm_not_consumed_by_check(lb):
    await lb.set_buff(1002, luck_charm_expires_at=time.time() + SHOP_LUCK_CHARM_DURATION)
    await lb.get_winnings_multiplier(1002)
    buffs = await lb.get_buffs(1002)
    assert buffs["luck_charm_expires_at"] > time.time()


async def test_curse_zeros_multiplier_and_consumes(lb):
    await lb.set_buff(1003, curse_expires_at=time.time() + SHOP_CURSE_DURATION)
    mult, penalties = await lb.get_winnings_multiplier(1003)
    assert mult == 0.0
    assert any(p["type"] == "curse_applied" for p in penalties)
    # Consumed → next check returns the baseline
    mult2, _ = await lb.get_winnings_multiplier(1003)
    assert mult2 == 1.0


async def test_curse_takes_priority_over_luck_charm(lb):
    """If both are active, curse zeros the win and luck_charm doesn't fire."""
    now = time.time()
    await lb.set_buff(
        1004,
        luck_charm_expires_at=now + SHOP_LUCK_CHARM_DURATION,
        curse_expires_at=now + SHOP_CURSE_DURATION,
    )
    mult, penalties = await lb.get_winnings_multiplier(1004)
    assert mult == 0.0
    types = [p["type"] for p in penalties]
    assert "curse_applied" in types
    assert "luck_charm" not in types  # short-circuited before luck_charm applied


async def test_expired_luck_charm_does_not_apply(lb):
    await lb.set_buff(1005, luck_charm_expires_at=time.time() - 10)  # already expired
    mult, penalties = await lb.get_winnings_multiplier(1005)
    assert mult == 1.0
    assert not any(p["type"] == "luck_charm" for p in penalties)


# ────────────────────────────────────────────────────────────────────────
# WordleView.reveal_random_letter — pure logic
# ────────────────────────────────────────────────────────────────────────


def test_wordle_hint_reveals_a_letter_in_the_answer():
    """A fresh game should always reveal a letter that's actually in the answer."""
    import types as _types

    # Skip if discord.py isn't importable in this env.
    pytest.importorskip("discord")
    from cogs.casino_views.wordle_view import WordleView

    # Build a WordleView without going through __init__ (which needs a ctx + cog).
    view = WordleView.__new__(WordleView)
    view.answer = "robot"
    view.guesses = []
    view._hint_revealed = set()

    pick = view.reveal_random_letter()
    assert pick in set("robot")
    assert pick in view._hint_revealed


def test_wordle_hint_returns_none_when_all_letters_known():
    pytest.importorskip("discord")
    from cogs.casino_views.wordle_view import WordleView

    view = WordleView.__new__(WordleView)
    view.answer = "abc"
    view.guesses = []
    # All distinct letters already revealed via prior hints
    view._hint_revealed = set("abc")
    assert view.reveal_random_letter() is None


def test_wordle_hint_skips_letters_already_guessed_green():
    pytest.importorskip("discord")
    from cogs.casino_views.wordle_view import WordleView

    view = WordleView.__new__(WordleView)
    view.answer = "happy"
    # User guessed "happy" → all greens. Nothing left to reveal.
    view.guesses = [("happy", ["🟩", "🟩", "🟩", "🟩", "🟩"])]
    view._hint_revealed = set()
    assert view.reveal_random_letter() is None


# ────────────────────────────────────────────────────────────────────────
# Shop pagination + Pandora's Pact event keys
# ────────────────────────────────────────────────────────────────────────


def test_shop_pages_build_one_per_layout_entry():
    pytest.importorskip("discord")
    from cogs.leaderboard import _build_shop_pages, SHOP_PAGE_LAYOUT

    pages = _build_shop_pages()
    assert len(pages) == len(SHOP_PAGE_LAYOUT)
    # First page must mention "General" category
    field_names = [f.name for f in pages[0].fields]
    assert any("General" in n for n in field_names)


def test_buy_help_pages_fit_discord_limits():
    """Regression test: `!buy help` is paginated; every page must respect Discord's
    embed limits (25 fields, 1024/field, 256/name, 6000 total) so the command never
    400's the way it did when 18 new items overflowed a single field.
    """
    pytest.importorskip("discord")
    from cogs.leaderboard import _build_buy_help_pages, SHOP_PAGE_LAYOUT

    pages = _build_buy_help_pages("!")
    assert len(pages) == len(SHOP_PAGE_LAYOUT), "one buy-help page per shop layout group"
    for idx, embed in enumerate(pages, start=1):
        assert len(embed.fields) <= 25, f"page {idx} has {len(embed.fields)} fields"
        total_chars = len(embed.title or "") + len(embed.description or "") + len((embed.footer.text if embed.footer else "") or "")
        for field in embed.fields:
            assert len(field.name) <= 256, f"page {idx} field name too long: {field.name!r}"
            assert len(field.value) <= 1024, (
                f"page {idx} field {field.name!r} value is {len(field.value)} chars"
            )
            total_chars += len(field.name) + len(field.value)
        assert total_chars <= 6000, f"page {idx} total {total_chars} exceeds 6000-char limit"


def test_buy_help_pages_include_item_descriptions():
    """Each item's `desc` text must actually appear on the buy-help pages — the
    whole point of paginating was to surface usage instructions per item.
    """
    pytest.importorskip("discord")
    from cogs.leaderboard import _build_buy_help_pages, SHOP_ITEMS

    pages = _build_buy_help_pages("!")
    all_field_values = "\n".join(f.value for p in pages for f in p.fields)
    # Spot-check a few representative items across the categories.
    for item_id in ("flex", "luck_charm", "mystery_box", "heist", "echo"):
        marker = SHOP_ITEMS[item_id]["desc"].split("\n", 1)[0][:40]
        assert marker in all_field_values, f"item {item_id!r} description missing from buy-help"


def test_use_help_embed_fields_within_discord_limits():
    """Same regression guard for `!use help` — its rewrite added new categories
    and could overflow similarly if items keep growing.
    """
    pytest.importorskip("discord")
    from cogs.leaderboard import Leaderboard

    embed = Leaderboard._build_use_help_embed("!")
    assert len(embed.fields) <= 25
    total_chars = len(embed.title or "") + len(embed.description or "")
    for field in embed.fields:
        assert len(field.value) <= 1024, f"field {field.name!r} value is {len(field.value)} chars"
        total_chars += len(field.name) + len(field.value)
    assert total_chars <= 6000


def test_pandoras_pact_event_keys_are_recognized():
    """Every event_key in the pact pool must be handled by at least one downstream hook."""
    pytest.importorskip("discord")
    from cogs.leaderboard import Leaderboard

    keys = {e["key"] for e in Leaderboard.PANDORAS_PACT_EVENTS}
    # These are the four downstream branches that exist in trivia/leaderboard/lottery.
    expected = {"trivia_2x", "daily_2x", "lucky_hour", "lottery_double"}
    assert keys == expected
