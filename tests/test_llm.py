"""Tests for utils/llm.py helper functions."""

import pytest

from utils.llm import _validate_quest_structure, _validate_trivia_structure


def _make_quest(quest_id="test_quest"):
    """Return a minimal valid quest data dict."""
    return {
        quest_id: {
            "title": "Test Quest",
            "nodes": {
                "start": {
                    "text": "You begin.",
                    "choices": [
                        {"label": "Go", "next_node": "end"}
                    ],
                },
                "end": {
                    "text": "You win!",
                    "xp_reward": 500,
                    "item_reward": None,
                    "choices": [],
                },
            },
        }
    }


def test_validate_quest_structure_valid():
    data = _make_quest("q1")
    assert _validate_quest_structure(data, "q1") is True


def test_validate_quest_structure_missing_quest_id():
    data = _make_quest("q1")
    assert _validate_quest_structure(data, "wrong_id") is False


def test_validate_quest_structure_missing_start_node():
    data = _make_quest("q1")
    del data["q1"]["nodes"]["start"]
    assert _validate_quest_structure(data, "q1") is False


def test_validate_quest_structure_missing_choices():
    data = _make_quest("q1")
    del data["q1"]["nodes"]["start"]["choices"]
    assert _validate_quest_structure(data, "q1") is False


def test_validate_quest_structure_missing_title():
    data = _make_quest("q1")
    del data["q1"]["title"]
    assert _validate_quest_structure(data, "q1") is False


@pytest.mark.asyncio
async def test_generate_quest_json_remaps_wrong_key(monkeypatch):
    """If the LLM uses a different top-level key, it should be remapped."""
    import utils.llm as llm_mod
    import asyncio

    quest_data = _make_quest("wrong_key")

    # Mock the AsyncClient.chat to return the quest with wrong key
    class FakeResponse:
        pass

    async def fake_chat(**kwargs):
        import json
        resp = FakeResponse()
        resp.__getitem__ = lambda self, k: {"content": json.dumps(quest_data)}
        return {"message": {"content": json.dumps(quest_data)}}

    class FakeClient:
        def __init__(self, **kwargs):
            pass
        async def chat(self, **kwargs):
            return await fake_chat(**kwargs)

    monkeypatch.setattr(llm_mod, "AsyncClient", FakeClient)

    result = await llm_mod.generate_quest_json("test prompt", quest_id="correct_id")
    assert result is not None
    assert "correct_id" in result
    assert "wrong_key" not in result


@pytest.mark.asyncio
async def test_generate_quest_json_timeout(monkeypatch):
    """Generation should return None and set last_error on timeout."""
    import utils.llm as llm_mod
    import asyncio

    monkeypatch.setattr(llm_mod, "_GENERATE_TIMEOUT", 0.01)

    class FakeClient:
        def __init__(self, **kwargs):
            pass
        async def chat(self, **kwargs):
            await asyncio.sleep(10)

    monkeypatch.setattr(llm_mod, "AsyncClient", FakeClient)

    result = await llm_mod.generate_quest_json("test", quest_id="q1")
    assert result is None
    assert "timed out" in llm_mod.generate_quest_json.last_error


# ---------------------------------------------------------------------------
# Trivia validation tests
# ---------------------------------------------------------------------------

def _make_trivia(num_wrong=3):
    """Return a minimal valid trivia question dict."""
    return {
        "question": "What is the capital of France?",
        "correct_answer": "Paris",
        "incorrect_answers": [f"Wrong{i}" for i in range(num_wrong)],
        "category": "Geography",
        "difficulty": "easy",
    }


class TestValidateTriviaStructure:
    def test_valid_4_options(self):
        assert _validate_trivia_structure(_make_trivia(3)) is None

    def test_valid_5_options(self):
        assert _validate_trivia_structure(_make_trivia(4)) is None

    def test_valid_6_options(self):
        assert _validate_trivia_structure(_make_trivia(5)) is None

    def test_missing_question(self):
        data = _make_trivia()
        del data["question"]
        assert "Missing required key" in _validate_trivia_structure(data)

    def test_missing_correct_answer(self):
        data = _make_trivia()
        del data["correct_answer"]
        assert "Missing required key" in _validate_trivia_structure(data)

    def test_missing_incorrect_answers(self):
        data = _make_trivia()
        del data["incorrect_answers"]
        assert "Missing required key" in _validate_trivia_structure(data)

    def test_empty_question(self):
        data = _make_trivia()
        data["question"] = ""
        assert "non-empty string" in _validate_trivia_structure(data)

    def test_too_few_incorrect(self):
        data = _make_trivia()
        data["incorrect_answers"] = ["Only1", "Only2"]
        assert "3-5 entries" in _validate_trivia_structure(data)

    def test_too_many_incorrect(self):
        data = _make_trivia()
        data["incorrect_answers"] = [f"W{i}" for i in range(6)]
        assert "3-5 entries" in _validate_trivia_structure(data)

    def test_invalid_difficulty(self):
        data = _make_trivia()
        data["difficulty"] = "impossible"
        assert "difficulty must be" in _validate_trivia_structure(data)

    def test_incorrect_answer_empty_string(self):
        data = _make_trivia()
        data["incorrect_answers"][1] = ""
        assert "non-empty string" in _validate_trivia_structure(data)

    def test_not_a_dict(self):
        assert "not a JSON object" in _validate_trivia_structure("string")


@pytest.mark.asyncio
async def test_generate_trivia_json_valid(monkeypatch):
    """Happy path: mock Ollama returning a valid trivia question."""
    import utils.llm as llm_mod
    import json

    trivia_data = _make_trivia(3)

    class FakeClient:
        def __init__(self, **kwargs):
            pass
        async def chat(self, **kwargs):
            return {"message": {"content": json.dumps(trivia_data)}}

    monkeypatch.setattr(llm_mod, "AsyncClient", FakeClient)

    result = await llm_mod.generate_trivia_json(num_options=4)
    assert result is not None
    assert result["question"] == "What is the capital of France?"
    assert result["correct_answer"] == "Paris"
    assert len(result["incorrect_answers"]) == 3


@pytest.mark.asyncio
async def test_generate_trivia_json_invalid_response(monkeypatch):
    """LLM returns invalid structure → None with last_error set."""
    import utils.llm as llm_mod
    import json

    bad_data = {"question": "Q", "correct_answer": "A"}  # missing keys

    class FakeClient:
        def __init__(self, **kwargs):
            pass
        async def chat(self, **kwargs):
            return {"message": {"content": json.dumps(bad_data)}}

    monkeypatch.setattr(llm_mod, "AsyncClient", FakeClient)

    result = await llm_mod.generate_trivia_json(num_options=4)
    assert result is None
    assert llm_mod.generate_trivia_json.last_error is not None


@pytest.mark.asyncio
async def test_generate_trivia_json_timeout(monkeypatch):
    """Generation should return None on timeout."""
    import utils.llm as llm_mod
    import asyncio

    monkeypatch.setattr(llm_mod, "_GENERATE_TIMEOUT", 0.01)

    class FakeClient:
        def __init__(self, **kwargs):
            pass
        async def chat(self, **kwargs):
            await asyncio.sleep(10)

    monkeypatch.setattr(llm_mod, "AsyncClient", FakeClient)

    result = await llm_mod.generate_trivia_json(num_options=4)
    assert result is None
    assert "timed out" in llm_mod.generate_trivia_json.last_error
