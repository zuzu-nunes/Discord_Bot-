"""Unit tests for the freedom250 challenge store (utils/freedom250.py).

Covers the risky logic that can't be eyeballed in Discord: the running total is always
summed from submissions, group-total milestone crossings (including several thresholds
crossed by one submission), idempotency, the every-25 hype excluding milestone values,
undo, participants, medals, polls, and the proof/beat countdown window.
"""

import pytest

from utils.freedom250 import FreedomStore


@pytest.fixture
def store(tmp_path):
    return FreedomStore(data_file=str(tmp_path / "freedom250.json"))


def _keys(milestones):
    return [m["key"] for m in milestones]


# --------------------------------------------------------------------------- totals
async def test_total_is_summed_from_submissions(store):
    await store.add_submission(1, 3, None)
    await store.add_submission(2, 4, "IPA")
    assert store.total() == 7
    assert store.per_user_totals() == {1: 3, 2: 4}


# ----------------------------------------------------------------------- milestones
async def test_single_milestone_crossing(store):
    r = await store.add_submission(1, 50, None)
    assert _keys(r["crossed_milestones"]) == ["m50"]
    assert r["old_total"] == 0 and r["new_total"] == 50


async def test_multiple_milestones_crossed_in_one_submission(store):
    r = await store.add_submission(1, 250, None)
    # All five group milestones fire, in ascending order.
    assert _keys(r["crossed_milestones"]) == ["m50", "m100", "m150", "m200", "m250"]


async def test_milestone_is_idempotent_across_submissions(store):
    r1 = await store.add_submission(1, 50, None)
    assert _keys(r1["crossed_milestones"]) == ["m50"]
    # Crossing further should fire only the NEW milestone, never re-fire m50.
    r2 = await store.add_submission(1, 60, None)  # total 110
    assert _keys(r2["crossed_milestones"]) == ["m100"]


# ------------------------------------------------------------------------- quarters
async def test_quarter_hype_fires_and_excludes_milestone_values(store):
    r1 = await store.add_submission(1, 25, None)      # 0 -> 25
    assert r1["crossed_quarters"] == [25]
    assert r1["crossed_milestones"] == []
    r2 = await store.add_submission(1, 25, None)      # 25 -> 50 (milestone, not a quarter)
    assert r2["crossed_quarters"] == []
    assert _keys(r2["crossed_milestones"]) == ["m50"]


async def test_quarters_across_big_jump_exclude_milestones(store):
    r = await store.add_submission(1, 250, None)
    assert r["crossed_quarters"] == [25, 75, 125, 175, 225]


# ----------------------------------------------------------------------------- undo
async def test_undo_removes_submission_and_lowers_total(store):
    r = await store.add_submission(1, 50, None)
    sid = r["submission_id"]
    removed = await store.remove_submission(sid, user_id=1)
    assert removed == 50
    assert store.total() == 0


async def test_undo_wrong_user_is_rejected(store):
    r = await store.add_submission(1, 3, None)
    assert await store.remove_submission(r["submission_id"], user_id=999) is None
    assert store.total() == 3


async def test_undo_does_not_refire_milestone_on_recross(store):
    r = await store.add_submission(1, 50, None)         # fires m50
    await store.remove_submission(r["submission_id"], 1)  # back to 0
    r2 = await store.add_submission(1, 50, None)          # re-cross 50
    assert r2["crossed_milestones"] == []                # already fired — no repeat announcement


# ---------------------------------------------------------------- manual override
async def test_set_user_total_from_scratch(store):
    r = await store.set_user_total(1, 12)
    assert r["delta"] == 12
    assert r["old_user_total"] == 0 and r["new_user_total"] == 12
    assert store.total() == 12
    assert store.per_user_totals() == {1: 12}


async def test_set_user_total_is_net_not_additive(store):
    await store.add_submission(1, 5, None)
    r = await store.set_user_total(1, 12)
    assert r["delta"] == 7
    assert store.per_user_totals() == {1: 12}


async def test_set_user_total_can_lower(store):
    await store.add_submission(1, 20, None)
    r = await store.set_user_total(1, 8)
    assert r["delta"] == -12
    assert store.total() == 8
    assert store.per_user_totals() == {1: 8}


async def test_set_user_total_noop_adds_no_submission(store):
    await store.add_submission(1, 5, None)
    r = await store.set_user_total(1, 5)
    assert r["delta"] == 0 and r["submission_id"] is None
    assert len(store._data["submissions"]) == 1


async def test_set_user_total_marks_passed_milestones_silently(store):
    r = await store.set_user_total(1, 120)
    # Passed thresholds are marked (returned separately, never as crossings to announce).
    assert r["marked_milestones"] == ["m50", "m100"]
    assert r["marked_quarters"] == [25, 75]
    # A later real chug must not re-fire what the backfill skipped over, but
    # thresholds beyond the backfill (125, 150) fire normally.
    r2 = await store.add_submission(2, 40, None)  # 120 -> 160
    assert _keys(r2["crossed_milestones"]) == ["m150"]
    assert r2["crossed_quarters"] == [125]


async def test_set_user_total_lowering_does_not_unfire(store):
    await store.add_submission(1, 60, None)       # fires m50
    await store.set_user_total(1, 40)             # back below 50
    r = await store.add_submission(2, 20, None)   # re-cross 50
    assert r["crossed_milestones"] == []


async def test_set_user_total_persists(store):
    await store.set_user_total(1, 12)
    reloaded = FreedomStore(data_file=store.data_file)
    assert reloaded.total() == 12
    assert reloaded.per_user_totals() == {1: 12}


# --------------------------------------------------------------------- participants
async def test_participants_reflect_net_positive_only(store):
    await store.add_submission(1, 10, None)
    r = await store.add_submission(2, 5, None)
    assert set(store.participants()) == {1, 2}
    await store.remove_submission(r["submission_id"], 2)  # user 2 nets to zero
    assert store.participants() == [1]
    assert store.per_user_totals() == {1: 10}


# --------------------------------------------------------------------------- medals
async def test_record_and_read_medals(store):
    await store.record_medal("washinghammered", 42)
    assert store.get_medals() == {"washinghammered": 42}
    assert store.get_user_medal_emojis(42) == ["🎖️"]
    assert store.get_user_medal_emojis(1) == []


# ---------------------------------------------------------------------------- polls
async def test_poll_save_open_resolve_roundtrip(store):
    await store.save_poll("dranklin", 111, 222, close_ts=9999.0, option_user_ids=[7, 8])
    open_polls = dict(store.get_open_polls())
    assert "dranklin" in open_polls
    assert open_polls["dranklin"]["option_user_ids"] == [7, 8]
    await store.mark_poll_resolved("dranklin")
    assert store.get_open_polls() == []


# --------------------------------------------------------------- proof/beat windows
async def test_proof_window_tracks_submitters_once(store):
    await store.start_countdown("m100", deadline_ts=9999.0, kind="proof")
    assert store.get_countdown()["kind"] == "proof"
    assert await store.add_proof(1) is True
    assert await store.add_proof(1) is False      # already counted
    assert store.get_proof_submitters() == [1]


async def test_proof_rejected_after_resolution(store):
    await store.start_countdown("beat", deadline_ts=9999.0, kind="beat")
    assert store.get_countdown()["kind"] == "beat"
    await store.resolve_countdown()
    assert store.get_countdown()["resolved"] is True
    assert await store.add_proof(1) is False


# ------------------------------------------------------------------------ home chan
async def test_home_channel_persists(store):
    assert store.get_home_channel() is None
    await store.set_home_channel(123456)
    assert store.get_home_channel() == 123456


# --------------------------------------------------------------------- persistence
async def test_state_survives_reload(store, tmp_path):
    await store.add_submission(1, 40, None)
    await store.record_medal("eagle", 1)
    # A fresh instance on the same file (simulating a bot restart) sees the same state.
    reloaded = FreedomStore(data_file=store.data_file)
    assert reloaded.total() == 40
    assert reloaded.get_medals() == {"eagle": 1}
