"""Helpers for building Discord embeds that respect API limits.

Discord limits:
- 25 fields per embed
- 6000 total characters (title + description + fields + footer + author)
- 256 characters per field name
- 1024 characters per field value
- 4096 characters per description

These helpers silently truncate when content would exceed limits, so the bot
never hits a Discord API error from oversized embeds.
"""

from __future__ import annotations

import discord

# Leave a buffer below Discord's hard 6000-char total.
_EMBED_CHAR_BUDGET = 5900
_MAX_DATA_FIELDS = 24  # reserve 1 slot for an overflow footer
_FIELD_NAME_MAX = 256
_FIELD_VALUE_MAX = 1024
_DESCRIPTION_MAX = 4000  # leave room for title/footer/fields

# Wins at or above this threshold get a gold embed + celebration message
BIG_WIN_THRESHOLD = 50_000
BIG_WIN_MESSAGE = "💎 **MASSIVE WIN!** 💎"


def _truncate(text: str, limit: int, suffix: str = "...") -> str:
    """Truncate *text* to *limit* characters, appending *suffix* if trimmed."""
    if len(text) <= limit:
        return text
    return text[: limit - len(suffix)] + suffix


def safe_add_fields(
    embed: discord.Embed,
    fields: list[tuple[str, str, bool]],
    *,
    max_fields: int = _MAX_DATA_FIELDS,
) -> int:
    """Add fields to *embed*, respecting Discord limits.

    Parameters
    ----------
    embed:
        The embed to mutate.
    fields:
        Each element is ``(name, value, inline)``.
    max_fields:
        Hard cap on the number of data fields to add (default 24, leaving room
        for the overflow footer field).

    Returns
    -------
    int
        Number of items from *fields* that could not be shown.
    """
    added = 0
    for name, value, inline in fields:
        if added >= max_fields:
            break
        name = _truncate(name, _FIELD_NAME_MAX)
        value = _truncate(value, _FIELD_VALUE_MAX)
        # Check that total embed length stays within budget.
        if len(embed) + len(name) + len(value) > _EMBED_CHAR_BUDGET:
            break
        embed.add_field(name=name, value=value, inline=inline)
        added += 1

    remaining = len(fields) - added
    if remaining > 0:
        embed.set_footer(text=f"...and {remaining} more not shown")
    return remaining


def safe_description(embed: discord.Embed, text: str, *, limit: int = _DESCRIPTION_MAX) -> None:
    """Set *embed.description*, truncating if it would exceed *limit* chars."""
    embed.description = _truncate(text, limit)


# ---------------------------------------------------------------------------
# Common embed builders
# ---------------------------------------------------------------------------

def build_game_result_embed(
    title: str,
    description: str,
    won: bool,
    fields: list[tuple[str, str, bool]] | None = None,
    payout: int = 0,
) -> discord.Embed:
    """Build a standard win/loss embed with consistent styling.

    Parameters
    ----------
    title:
        Embed title (e.g. ``"🎰 Slots"``).
    description:
        Full description text including game narrative, result line, and
        balance line.
    won:
        ``True`` → green, ``False`` → red.  Wins ≥ ``BIG_WIN_THRESHOLD``
        get gold instead with a celebration message prepended.
    fields:
        Optional list of ``(name, value, inline)`` tuples to add.
    payout:
        Net profit for the player.  If ≥ ``BIG_WIN_THRESHOLD`` and *won*
        is True, the embed uses gold colour and prepends a big-win message.
    """
    big_win = won and payout >= BIG_WIN_THRESHOLD
    if big_win:
        colour = discord.Colour.gold()
        description = f"{BIG_WIN_MESSAGE}\n\n{description}"
    else:
        colour = discord.Colour.green() if won else discord.Colour.red()
    embed = discord.Embed(title=title, description=description, colour=colour)
    if fields:
        for name, value, inline in fields:
            embed.add_field(name=name, value=value, inline=inline)
    return embed


def build_game_push_embed(
    title: str,
    description: str,
) -> discord.Embed:
    """Build a standard push/tie embed (blue)."""
    return discord.Embed(title=title, description=description, colour=discord.Colour.blue())


def build_game_timeout_embed(
    title: str,
    display_name: str,
    new_balance: int | str,
    *,
    extra_text: str = "",
) -> discord.Embed:
    """Build a standard timeout-refund embed (grey).

    Parameters
    ----------
    title:
        Embed title (e.g. ``"🃏 High-Low"``).
    display_name:
        The player's display name.
    new_balance:
        Balance after refund.
    extra_text:
        Optional extra lines inserted between the header and the timeout line.
    """
    parts = [f"**{display_name}**'s game timed out.\n"]
    if extra_text:
        parts.append(f"{extra_text}\n")
    parts.append(f"⏱️ **TIMED OUT!** Bet refunded.\n💰 **New Balance:** {new_balance}")
    return discord.Embed(
        title=title,
        description="\n".join(parts),
        colour=discord.Colour.greyple(),
    )


def build_status_embed(
    message: str,
    *,
    title: str | None = None,
    colour: discord.Colour | None = None,
) -> discord.Embed:
    """Build a consistent status embed for general user-facing feedback.

    When *title* or *colour* are omitted, they are inferred from common leading
    emoji markers in the message text.
    """
    stripped = (message or "").strip()

    # Map leading emoji → (title, colour).  Checked in order; first match wins.
    _EMOJI_MAP = [
        ("❌", "Error",       discord.Colour.red()),
        ("🚫", "Not Allowed", discord.Colour.red()),
        ("✅", "Success",     discord.Colour.green()),
        ("⚠️", "Warning",     discord.Colour.orange()),
        ("⏳", "Please Wait", discord.Colour.orange()),
        ("ℹ️", "Info",        discord.Colour.blurple()),
        ("🔍", "Searching",   discord.Colour.blurple()),
        ("🎵", "Music",       discord.Colour.blurple()),
        ("🎶", "Music",       discord.Colour.blurple()),
        ("📋", "Info",        discord.Colour.blurple()),
        ("⏹️", "Stopped",     discord.Colour.greyple()),
        ("⏸️", "Paused",      discord.Colour.orange()),
        ("▶️", "Resumed",     discord.Colour.green()),
        ("⏭️", "Skipped",     discord.Colour.blurple()),
        ("🔀", "Shuffled",    discord.Colour.blurple()),
        ("🔁", "Repeat",      discord.Colour.blurple()),
        ("🗑️", "Removed",     discord.Colour.orange()),
        ("🧹", "Cleared",     discord.Colour.orange()),
        ("👋", "Goodbye",     discord.Colour.greyple()),
        ("💾", "Saved",       discord.Colour.green()),
        ("📥", "Loading",     discord.Colour.blurple()),
        ("🃏", "Poker",       discord.Colour.blurple()),
    ]

    inferred_title = "Heads Up"
    inferred_colour = discord.Colour.blurple()
    for emoji, etitle, ecolour in _EMOJI_MAP:
        if stripped.startswith(emoji):
            inferred_title = etitle
            inferred_colour = ecolour
            break

    return discord.Embed(
        title=title or inferred_title,
        description=stripped,
        colour=colour or inferred_colour,
    )


def build_error_embed(message: str) -> discord.Embed:
    """Build a standard error embed (red) with a cross-mark prefix."""
    return build_status_embed(f"❌ {message}", title="Error", colour=discord.Colour.red())
