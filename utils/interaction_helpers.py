import logging
from typing import Any

import discord


logger = logging.getLogger(__name__)


def _interaction_context(interaction: discord.Interaction) -> str:
    user_id = getattr(getattr(interaction, "user", None), "id", None)
    guild_id = getattr(getattr(interaction, "guild", None), "id", None)
    channel_id = getattr(getattr(interaction, "channel", None), "id", None)
    custom_id = None
    data = getattr(interaction, "data", None)
    if isinstance(data, dict):
        custom_id = data.get("custom_id")
    return f"user={user_id} guild={guild_id} channel={channel_id} custom_id={custom_id}"


async def _best_effort_channel_notice(interaction: discord.Interaction, notice: str) -> None:
    channel = getattr(interaction, "channel", None)
    if channel is None:
        return
    try:
        await channel.send(notice)
    except discord.HTTPException as exc:
        logger.warning("failed interaction notice channel send: %s (%s)", exc, _interaction_context(interaction))


async def safe_send_interaction_message(
    interaction: discord.Interaction,
    *,
    content: str | None = None,
    embed: discord.Embed | None = None,
    ephemeral: bool = True,
    fallback_notice: str | None = None,
) -> Any:
    """Send an interaction message without letting stale tokens raise in views."""
    is_expired = getattr(interaction, "is_expired", None)
    if callable(is_expired) and is_expired():
        logger.warning("failed interaction send: expired interaction (%s)", _interaction_context(interaction))
        if fallback_notice:
            await _best_effort_channel_notice(interaction, fallback_notice)
        return None

    try:
        if interaction.response.is_done():
            return await interaction.followup.send(content=content, embed=embed, ephemeral=ephemeral)
        return await interaction.response.send_message(content=content, embed=embed, ephemeral=ephemeral)
    except discord.NotFound:
        logger.warning("failed interaction send: unknown interaction (%s)", _interaction_context(interaction))
    except discord.HTTPException as exc:
        logger.warning("failed interaction send: %s (%s)", exc, _interaction_context(interaction))
    if fallback_notice:
        await _best_effort_channel_notice(interaction, fallback_notice)
    return None


async def safe_edit_interaction_message(
    interaction: discord.Interaction,
    *,
    content: str | None = None,
    embed: discord.Embed | None = None,
    view: discord.ui.View | None = None,
) -> Any:
    """Edit the source message for an interaction without surfacing stale-token errors."""
    is_expired = getattr(interaction, "is_expired", None)
    if callable(is_expired) and is_expired():
        logger.warning("failed interaction edit: expired interaction (%s)", _interaction_context(interaction))
        return None

    try:
        if interaction.response.is_done():
            return await interaction.edit_original_response(content=content, embed=embed, view=view)
        return await interaction.response.edit_message(content=content, embed=embed, view=view)
    except discord.NotFound:
        logger.warning("failed interaction edit: unknown interaction (%s)", _interaction_context(interaction))
    except discord.HTTPException as exc:
        logger.warning("failed interaction edit: %s (%s)", exc, _interaction_context(interaction))
    return None


async def safe_defer_interaction(interaction: discord.Interaction, *, ephemeral: bool = False) -> bool:
    """Acknowledge an interaction if possible; return False when acknowledgement fails."""
    is_expired = getattr(interaction, "is_expired", None)
    if callable(is_expired) and is_expired():
        logger.warning("failed interaction defer: expired interaction (%s)", _interaction_context(interaction))
        return False

    try:
        if not interaction.response.is_done():
            try:
                await interaction.response.defer(ephemeral=ephemeral)
            except TypeError:
                # Test doubles and some response shims may not accept ephemeral.
                await interaction.response.defer()
        return True
    except discord.NotFound:
        logger.warning("failed interaction defer: unknown interaction (%s)", _interaction_context(interaction))
    except discord.HTTPException as exc:
        logger.warning("failed interaction defer: %s (%s)", exc, _interaction_context(interaction))
    return False


async def safe_send_interaction_modal(interaction: discord.Interaction, modal: discord.ui.Modal) -> bool:
    """Open a modal safely, returning False when the interaction is stale or invalid."""
    is_expired = getattr(interaction, "is_expired", None)
    if callable(is_expired) and is_expired():
        logger.warning("failed interaction modal: expired interaction (%s)", _interaction_context(interaction))
        return False

    try:
        await interaction.response.send_modal(modal)
        return True
    except discord.NotFound:
        logger.warning("failed interaction modal: unknown interaction (%s)", _interaction_context(interaction))
    except discord.HTTPException as exc:
        logger.warning("failed interaction modal: %s (%s)", exc, _interaction_context(interaction))
    return False


