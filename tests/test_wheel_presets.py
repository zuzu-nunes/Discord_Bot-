"""Saved Custom Wheel presets (utils/wheel_presets.py) — per-user slots that let a
wheel survive the lobby emptying, a bot restart, or a whole day passing."""

import json

import pytest

from utils.wheel_presets import WheelPresets, MAX_ITEMS, MAX_NAME


@pytest.fixture
def store(tmp_path):
    return WheelPresets(data_file=str(tmp_path / "wheel_presets.json"))


async def test_save_and_list_round_trip(store):
    res = await store.save(7, name="Friday Games", items=["Risk", "Trivia"], theme="sakura")
    assert res["success"] is True and res["overwrote"] is False

    saved = store.list_for(7)
    assert len(saved) == 1
    assert saved[0]["name"] == "Friday Games"
    assert saved[0]["items"] == ["Risk", "Trivia"]
    assert saved[0]["theme"] == "sakura"
    assert store.list_for(8) == []                       # scoped to the owner


async def test_save_cleans_names_and_labels(store):
    res = await store.save(7, name="  Movie   Night  ",
                           items=["  Dune  ", "", "   ", "Akira"], theme="classic")
    preset = res["preset"]
    assert preset["name"] == "Movie Night"               # whitespace collapsed
    assert preset["items"] == ["Dune", "Akira"]          # blanks dropped
    assert len(store.list_for(7)) == 1


async def test_save_falls_back_to_a_generated_name(store):
    res = await store.save(7, name="   ", items=["a", "b", "c"], theme="classic")
    assert res["preset"]["name"] == "Wheel of 3"


async def test_save_caps_name_and_item_count(store):
    res = await store.save(7, name="n" * 200,
                           items=[f"item {i}" for i in range(MAX_ITEMS + 10)],
                           theme="classic")
    assert len(res["preset"]["name"]) == MAX_NAME
    assert len(res["preset"]["items"]) == MAX_ITEMS


async def test_empty_wheel_is_not_saved(store):
    res = await store.save(7, name="Nothing", items=[], theme="classic")
    assert res == {"success": False, "reason": "empty"}
    assert store.list_for(7) == []


async def test_slots_are_capped_per_user(store):
    for i in range(store.max_per_user):
        assert (await store.save(7, name=f"W{i}", items=["x"], theme="classic"))["success"]
    full = await store.save(7, name="One Too Many", items=["x"], theme="classic")
    assert full["success"] is False and full["reason"] == "full"
    assert full["max"] == store.max_per_user
    assert len(store.list_for(7)) == store.max_per_user
    # Another user still has all of their own slots.
    assert (await store.save(8, name="Mine", items=["x"], theme="classic"))["success"]


async def test_reusing_a_name_overwrites_in_place_even_when_full(store):
    for i in range(store.max_per_user):
        await store.save(7, name=f"W{i}", items=["old"], theme="classic")
    # Case-insensitive match on the FIRST slot: overwrites rather than consuming
    # a slot, and keeps its position so the bar doesn't reshuffle.
    res = await store.save(7, name="w0", items=["new"], theme="koi")
    assert res["success"] is True and res["overwrote"] is True
    saved = store.list_for(7)
    assert len(saved) == store.max_per_user
    assert saved[0]["name"] == "w0" and saved[0]["items"] == ["new"]
    assert saved[0]["theme"] == "koi"


async def test_ids_are_unique_across_users_and_overwrites(store):
    await store.save(7, name="A", items=["x"], theme="classic")
    await store.save(8, name="A", items=["x"], theme="classic")
    await store.save(7, name="A", items=["y"], theme="classic")   # overwrite
    ids = {p["id"] for p in store.list_for(7)} | {p["id"] for p in store.list_for(8)}
    assert len(ids) == 2                                          # 3 saves, 2 live slots


async def test_find_is_scoped_to_the_owner(store):
    res = await store.save(7, name="A", items=["x"], theme="classic")
    pid = res["preset"]["id"]
    assert store.find(7, pid)["items"] == ["x"]
    assert store.find(8, pid) is None                # not yours -> invisible
    assert store.find(7, "nope") is None
    assert store.find(7, None) is None               # non-string id


async def test_mutating_a_returned_preset_cannot_corrupt_the_store(store):
    await store.save(7, name="A", items=["x"], theme="classic")
    store.list_for(7)[0]["name"] = "hacked"
    assert store.list_for(7)[0]["name"] == "A"


async def test_delete_removes_only_the_owner_s_slot(store):
    a = (await store.save(7, name="A", items=["x"], theme="classic"))["preset"]["id"]
    await store.save(7, name="B", items=["y"], theme="classic")
    assert await store.delete(8, a) is False         # someone else's id
    assert await store.delete(7, "ws999") is False   # unknown id
    assert await store.delete(7, a) is True
    assert [p["name"] for p in store.list_for(7)] == ["B"]
    assert await store.delete(7, a) is False         # already gone


async def test_persists_across_reloads_and_keeps_ids_unique(tmp_path):
    path = str(tmp_path / "wheel_presets.json")
    first = WheelPresets(data_file=path)
    await first.save(7, name="Friday", items=["Risk"], theme="matcha")

    second = WheelPresets(data_file=path)             # simulates a bot restart
    saved = second.list_for(7)
    assert [p["name"] for p in saved] == ["Friday"]
    assert saved[0]["items"] == ["Risk"] and saved[0]["theme"] == "matcha"
    # The seq counter resumes from the file, so a new save can't collide.
    new_id = (await second.save(7, name="Saturday", items=["Trivia"], theme="koi"))["preset"]["id"]
    assert new_id != saved[0]["id"]


async def test_corrupt_or_missing_file_degrades_to_empty(tmp_path):
    missing = WheelPresets(data_file=str(tmp_path / "nope.json"))
    assert missing.list_for(7) == []

    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert WheelPresets(data_file=str(bad)).list_for(7) == []

    # A well-formed file with junk entries keeps only the usable ones.
    mixed = tmp_path / "mixed.json"
    mixed.write_text(json.dumps({
        "7": [{"id": "ws1", "seq": 1, "name": "Keep", "theme": "classic",
               "items": ["x"], "saved_at": 1.0},
              {"id": "ws2", "seq": 2, "name": "Empty", "theme": "classic",
               "items": [], "saved_at": 1.0},
              "garbage"],
        "8": "not a list",
    }), encoding="utf-8")
    reloaded = WheelPresets(data_file=str(mixed))
    assert [p["name"] for p in reloaded.list_for(7)] == ["Keep"]
    assert reloaded.list_for(8) == []
