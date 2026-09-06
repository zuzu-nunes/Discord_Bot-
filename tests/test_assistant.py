"""Tests for cogs/assistant.py and utils/assistant_memory.py."""

import asyncio
import types
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


class _AsyncCM:
    """Minimal async context manager for mocking channel.typing()."""
    async def __aenter__(self):
        return self
    async def __aexit__(self, *_):
        pass


async def _empty_history(*_args, **_kwargs):
    """Async generator that yields nothing — stubs channel.history() in tests."""
    return
    yield  # makes it an async generator


def _make_channel(channel_id: int = 100) -> MagicMock:
    ch = MagicMock()
    ch.id = channel_id
    ch.typing = MagicMock(return_value=_AsyncCM())
    ch.history = _empty_history
    return ch


def _make_ctx(user_id: int = 1, channel_id: int = 100) -> types.SimpleNamespace:
    author = types.SimpleNamespace(id=user_id, display_name=f"User{user_id}", bot=False)
    ctx = types.SimpleNamespace(
        author=author,
        channel=_make_channel(channel_id),
        send=AsyncMock(),
        reply=AsyncMock(),
        # _resolve_mention_target reads ctx.message.mentions; with no mention
        # the author is the target. Tests that exercise mention-targeting set
        # ctx.message.mentions themselves.
        message=types.SimpleNamespace(mentions=[]),
    )
    return ctx


def _make_lb(*, allowed: bool = True) -> MagicMock:
    lb = MagicMock()
    lb._ensure_allowed_channel = AsyncMock(return_value=allowed)
    lb._is_allowed_text_channel = MagicMock(return_value=allowed)
    return lb


def _make_bot(lb: MagicMock) -> MagicMock:
    bot_user = types.SimpleNamespace(id=99)
    bot = MagicMock()
    bot.user = bot_user
    bot.get_cog = MagicMock(return_value=lb)
    return bot


def _make_mention_message(bot_user, *, user_id: int = 1, allowed: bool = True) -> MagicMock:
    ch = _make_channel()
    msg = MagicMock()
    msg.author = types.SimpleNamespace(id=user_id, display_name=f"User{user_id}", bot=False)
    msg.author.bot = False
    msg.channel = ch
    msg.content = f"<@{bot_user.id}> what's up"
    msg.mentions = [bot_user]
    msg.reply = AsyncMock()
    return msg


# ---------------------------------------------------------------------------
# Channel gating — !ai command
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ai_command_allowed_channel_sends_reply():
    """!ai in an allowed channel calls generate_chat and sends a reply."""
    from cogs.assistant import Assistant

    lb = _make_lb(allowed=True)
    bot = _make_bot(lb)
    cog = Assistant(bot)
    cog._memory = MagicMock()
    cog._memory.search = AsyncMock(return_value="")
    cog._memory.search_skills = AsyncMock(return_value="")
    cog._memory.store = AsyncMock()

    ctx = _make_ctx()

    with patch("cogs.assistant.generate_chat", new=AsyncMock(return_value="Nice roast!")):
        await cog.ai_cmd.callback(cog, ctx, message="hello")

    ctx.reply.assert_called_once()
    sent_embed = ctx.reply.call_args.kwargs.get("embed")
    assert sent_embed is not None
    assert "Nice roast!" in sent_embed.description


@pytest.mark.asyncio
async def test_ai_command_disallowed_channel_is_blocked():
    """!ai in a disallowed channel: lb returns False, generate_chat never called."""
    from cogs.assistant import Assistant

    lb = _make_lb(allowed=False)
    bot = _make_bot(lb)
    cog = Assistant(bot)
    cog._memory = MagicMock()
    cog._memory.search = AsyncMock(return_value="")

    ctx = _make_ctx()

    with patch("cogs.assistant.generate_chat", new=AsyncMock()) as mock_gen:
        await cog.ai_cmd.callback(cog, ctx, message="hello")

    mock_gen.assert_not_called()
    ctx.reply.assert_not_called()


# ---------------------------------------------------------------------------
# Channel gating — @mention via on_message
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_mention_in_allowed_channel_sends_reply():
    """@mention in an allowed channel → _respond called, reply sent."""
    from cogs.assistant import Assistant

    lb = _make_lb(allowed=True)
    bot = _make_bot(lb)
    cog = Assistant(bot)
    cog._memory = MagicMock()
    cog._memory.search = AsyncMock(return_value="")
    cog._memory.search_skills = AsyncMock(return_value="")
    cog._memory.store = AsyncMock()

    msg = _make_mention_message(bot.user)

    with patch("cogs.assistant.generate_chat", new=AsyncMock(return_value="Roasted!")):
        await cog.on_message(msg)

    msg.reply.assert_called_once()


@pytest.mark.asyncio
async def test_mention_in_disallowed_channel_is_silent():
    """@mention in a disallowed channel → silent, no reply, no LLM call."""
    from cogs.assistant import Assistant

    lb = _make_lb(allowed=False)
    bot = _make_bot(lb)
    cog = Assistant(bot)

    msg = _make_mention_message(bot.user)

    with patch("cogs.assistant.generate_chat", new=AsyncMock()) as mock_gen:
        await cog.on_message(msg)

    mock_gen.assert_not_called()
    msg.reply.assert_not_called()


@pytest.mark.asyncio
async def test_mention_from_bot_ignored():
    """Messages from other bots are silently dropped even when @mentioned."""
    from cogs.assistant import Assistant

    lb = _make_lb(allowed=True)
    bot = _make_bot(lb)
    cog = Assistant(bot)

    msg = _make_mention_message(bot.user)
    msg.author.bot = True

    with patch("cogs.assistant.generate_chat", new=AsyncMock()) as mock_gen:
        await cog.on_message(msg)

    mock_gen.assert_not_called()


# ---------------------------------------------------------------------------
# !forgetme
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_forgetme_calls_delete_all_with_invoker_id():
    """!forgetme calls memory.delete_all with the caller's user_id."""
    from cogs.assistant import Assistant

    lb = _make_lb(allowed=True)
    bot = _make_bot(lb)
    cog = Assistant(bot)
    cog._memory = MagicMock()
    cog._memory.delete_all = AsyncMock()

    ctx = _make_ctx(user_id=42)
    await cog.forgetme_cmd.callback(cog, ctx)

    cog._memory.delete_all.assert_called_once_with(42)


@pytest.mark.asyncio
async def test_forgetme_blocked_in_disallowed_channel():
    """!forgetme in a disallowed channel: delete_all never called."""
    from cogs.assistant import Assistant

    lb = _make_lb(allowed=False)
    bot = _make_bot(lb)
    cog = Assistant(bot)
    cog._memory = MagicMock()
    cog._memory.delete_all = AsyncMock()

    ctx = _make_ctx()
    await cog.forgetme_cmd.callback(cog, ctx)

    cog._memory.delete_all.assert_not_called()


# ---------------------------------------------------------------------------
# Memory namespace scoping — utils/assistant_memory.py
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_memory_search_passes_string_user_id():
    """AssistantMemory.search() converts int user_id to str for mem0 keying."""
    from utils.assistant_memory import AssistantMemory

    calls: list = []

    # mem0 >= 2.0 API: search(query, filters={"user_id": uid}, top_k=n)
    def fake_search(query, filters=None, top_k=5):
        calls.append((filters or {}).get("user_id"))
        return []

    mem = AssistantMemory()
    fake_mem = MagicMock()
    fake_mem.search = fake_search
    mem._mem = fake_mem

    await mem.search(user_id=12345, query="test query")

    assert calls == ["12345"], f"Expected ['12345'], got {calls}"


@pytest.mark.asyncio
async def test_memory_store_passes_string_user_id():
    """AssistantMemory.store() converts int user_id to str for mem0 keying."""
    from utils.assistant_memory import AssistantMemory

    calls: list = []

    def fake_add(messages, user_id):
        calls.append(user_id)

    mem = AssistantMemory()
    fake_mem = MagicMock()
    fake_mem.add = fake_add
    mem._mem = fake_mem

    await mem.store(user_id=99, messages=[{"role": "user", "content": "hi"}])

    assert calls == ["99"], f"Expected ['99'], got {calls}"


@pytest.mark.asyncio
async def test_memory_owner_and_user_get_separate_namespaces():
    """Owner and a non-owner user are stored under distinct string keys."""
    from utils.assistant_memory import AssistantMemory

    owner_id = 123456789012345678
    user_id = 999
    store: dict[str, list] = {}

    def fake_add(messages, user_id):
        store[user_id] = messages

    mem = AssistantMemory()
    fake_mem = MagicMock()
    fake_mem.add = fake_add
    mem._mem = fake_mem

    await mem.store(owner_id, [{"role": "user", "content": "owner msg"}])
    await mem.store(user_id, [{"role": "user", "content": "user msg"}])

    assert str(owner_id) in store
    assert str(user_id) in store
    assert store[str(owner_id)] != store[str(user_id)]
    assert store[str(owner_id)][0]["content"] == "owner msg"
    assert store[str(user_id)][0]["content"] == "user msg"


@pytest.mark.asyncio
async def test_memory_delete_all_passes_string_user_id():
    """AssistantMemory.delete_all() passes str(user_id) to mem0."""
    from utils.assistant_memory import AssistantMemory

    calls: list = []

    def fake_delete_all(user_id):
        calls.append(user_id)

    mem = AssistantMemory()
    fake_mem = MagicMock()
    fake_mem.delete_all = fake_delete_all
    mem._mem = fake_mem

    await mem.delete_all(user_id=7777)

    assert calls == ["7777"], f"Expected ['7777'], got {calls}"


@pytest.mark.asyncio
async def test_memory_search_error_returns_empty_string():
    """search() swallows exceptions and returns '' so the bot doesn't crash."""
    from utils.assistant_memory import AssistantMemory

    def boom(*_, **__):
        raise RuntimeError("db exploded")

    mem = AssistantMemory()
    fake_mem = MagicMock()
    fake_mem.search = boom
    mem._mem = fake_mem

    result = await mem.search(user_id=1, query="hello")
    assert result == ""
