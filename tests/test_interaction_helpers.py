import types

import pytest

from utils import interaction_helpers as ih


class _Response:
    def __init__(self, *, done=False):
        self._done = done
        self.sent = []
        self.edited = []
        self.deferred = False
        self.modal = None

    def is_done(self):
        return self._done

    async def send_message(self, content=None, embed=None, ephemeral=False):
        self._done = True
        self.sent.append({"content": content, "embed": embed, "ephemeral": ephemeral})
        return "sent"

    async def edit_message(self, content=None, embed=None, view=None):
        self._done = True
        self.edited.append({"content": content, "embed": embed, "view": view})
        return "edited"

    async def defer(self, ephemeral=False):
        self._done = True
        self.deferred = True
        return None

    async def send_modal(self, modal):
        self._done = True
        self.modal = modal
        return None


class _Followup:
    def __init__(self):
        self.calls = []

    async def send(self, content=None, embed=None, ephemeral=False):
        self.calls.append({"content": content, "embed": embed, "ephemeral": ephemeral})
        return "followup"


class _Channel:
    def __init__(self):
        self.sent = []

    async def send(self, content):
        self.sent.append(content)


@pytest.mark.asyncio
async def test_safe_send_interaction_message_uses_followup_when_done():
    interaction = types.SimpleNamespace(
        response=_Response(done=True),
        followup=_Followup(),
        is_expired=lambda: False,
        channel=_Channel(),
    )

    result = await ih.safe_send_interaction_message(interaction, content="hello", ephemeral=True)

    assert result == "followup"
    assert interaction.followup.calls[0]["content"] == "hello"


@pytest.mark.asyncio
async def test_safe_send_interaction_message_expired_uses_fallback_notice():
    channel = _Channel()
    interaction = types.SimpleNamespace(
        response=_Response(done=False),
        followup=_Followup(),
        is_expired=lambda: True,
        channel=channel,
        user=types.SimpleNamespace(id=1),
        guild=types.SimpleNamespace(id=2),
        data={"custom_id": "abc"},
    )

    result = await ih.safe_send_interaction_message(
        interaction,
        content="won't send",
        fallback_notice="failed interaction notice",
    )

    assert result is None
    assert channel.sent == ["failed interaction notice"]


@pytest.mark.asyncio
async def test_safe_edit_interaction_message_uses_edit_original_when_done():
    interaction = types.SimpleNamespace(
        response=_Response(done=True),
        is_expired=lambda: False,
    )

    async def _edit_original_response(content=None, embed=None, view=None):
        return "edited-original"

    interaction.edit_original_response = _edit_original_response

    result = await ih.safe_edit_interaction_message(interaction, content="ok")

    assert result == "edited-original"


@pytest.mark.asyncio
async def test_safe_defer_interaction_handles_typeerror_shim():
    class _ShimResponse(_Response):
        async def defer(self):
            self._done = True
            self.deferred = True

    interaction = types.SimpleNamespace(
        response=_ShimResponse(done=False),
        is_expired=lambda: False,
        user=types.SimpleNamespace(id=1),
        guild=types.SimpleNamespace(id=2),
        data={},
    )

    ok = await ih.safe_defer_interaction(interaction, ephemeral=True)
    assert ok is True
    assert interaction.response.deferred is True


@pytest.mark.asyncio
async def test_safe_send_interaction_modal_returns_false_on_notfound(monkeypatch):
    class FakeNotFound(Exception):
        pass

    monkeypatch.setattr(ih.discord, "NotFound", FakeNotFound)

    class _ModalResponse(_Response):
        async def send_modal(self, modal):
            raise FakeNotFound()

    interaction = types.SimpleNamespace(
        response=_ModalResponse(done=False),
        is_expired=lambda: False,
        user=types.SimpleNamespace(id=1),
        guild=types.SimpleNamespace(id=2),
        data={},
    )

    ok = await ih.safe_send_interaction_modal(interaction, modal=object())
    assert ok is False

