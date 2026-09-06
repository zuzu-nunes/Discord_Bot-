"""Temporary game voice channels — the `!gamevc` command.

Anyone can spawn a throwaway voice channel under a dedicated category. The
creator (and any @mentioned members who are already in voice) are pulled into
it; anyone else can hop in freely. The moment the last person leaves, the
channel is auto-deleted. Empty channels left behind by a restart are swept on
startup, and a freshly-made channel that nobody ever joins is reaped after a
short grace period.

This is a normal command (NOT a Discord activity), so moving people into voice
is fine here — the activity-binding caveat that applies to the Wavelength voice
code does not apply.
"""

from __future__ import annotations

import asyncio
import logging

import discord
from discord.ext import commands

logger = logging.getLogger(__name__)

GAME_VC_CATEGORY_ID = 0  # <-- set to the category ID where game voice channels are created (0 = disabled)
GAME_VC_PREFIX = "game-voice-"
BREAKOUT_VC_PREFIX = "breakout-voice-"
GAME_VC_PREFIXES = (GAME_VC_PREFIX, BREAKOUT_VC_PREFIX)
GAME_VC_EMPTY_GRACE = 180  # seconds a just-created, never-joined channel may sit empty
GAME_VC_MAX_USER_LIMIT = 99  # Discord's hard cap on voice channel user_limit

# Type keyword → channel-name prefix.
GAME_VC_KINDS = {
    "game": GAME_VC_PREFIX, "g": GAME_VC_PREFIX,
    "breakout": BREAKOUT_VC_PREFIX, "b": BREAKOUT_VC_PREFIX,
}


def next_game_vc_name(existing_names: list[str], prefix: str = GAME_VC_PREFIX) -> str:
    """Lowest free `<prefix>00N` name given the channels already present."""
    used: set[int] = set()
    for name in existing_names:
        if name.startswith(prefix):
            suffix = name[len(prefix):]
            if suffix.isdigit():
                used.add(int(suffix))
    n = 1
    while n in used:
        n += 1
    return f"{prefix}{n:03d}"


def _has_game_vc_prefix(name: str) -> bool:
    return any(name.startswith(p) for p in GAME_VC_PREFIXES)


class GameVCInviteView(discord.ui.View):
    """A 'Join the call' button shown to @mentioned invitees. Clicking it moves
    that invitee into the channel (consent-based, vs. auto-pulling them)."""

    def __init__(self, vc_id: int, invitee_ids: set[int], vc_name: str, timeout: float = 300):
        super().__init__(timeout=timeout)
        self.vc_id = vc_id
        self.invitee_ids = invitee_ids
        self.vc_name = vc_name

    @discord.ui.button(label="Join the call", style=discord.ButtonStyle.success, emoji="🔊")
    async def join(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id not in self.invitee_ids:
            return await interaction.response.send_message(
                "This invite isn't for you — but the channel's open, just click into it!",
                ephemeral=True,
            )
        vc = interaction.guild.get_channel(self.vc_id) if interaction.guild else None
        if vc is None:
            return await interaction.response.send_message(
                "That voice channel is gone now.", ephemeral=True)
        member = interaction.user
        if not (getattr(member, "voice", None) and member.voice.channel):
            return await interaction.response.send_message(
                f"Join any voice channel first, then click again — or just click straight into **{vc.name}**.",
                ephemeral=True,
            )
        try:
            await member.move_to(vc, reason="!gamevc invite accepted")
            await interaction.response.send_message(f"Moved you into **{vc.name}**! 🔊", ephemeral=True)
        except discord.HTTPException:
            await interaction.response.send_message(
                f"Couldn't move you — try clicking into **{vc.name}** manually.", ephemeral=True)


class GameVC(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def _category(self, guild) -> "discord.CategoryChannel | None":
        ch = guild.get_channel(GAME_VC_CATEGORY_ID) if guild else None
        return ch if isinstance(ch, discord.CategoryChannel) else None

    def _is_game_vc(self, ch) -> bool:
        return (
            isinstance(ch, discord.VoiceChannel)
            and getattr(ch, "category_id", None) == GAME_VC_CATEGORY_ID
            and _has_game_vc_prefix(ch.name)
        )

    @staticmethod
    async def _try_move(member, vc) -> bool:
        """Move a member into vc if they're connected to voice. Returns success."""
        if not (getattr(member, "voice", None) and member.voice.channel):
            return False
        try:
            await member.move_to(vc, reason="!gamevc")
            return True
        except discord.HTTPException:
            return False

    @commands.command(name="gamevc", aliases=["gvc"])
    @commands.guild_only()
    async def gamevc(self, ctx, *args: str):
        """Spawn a temporary game voice channel. You get pulled in; anyone you
        @mention gets a Join button to confirm (admins/bots skip the confirm and
        pull people in directly). It deletes itself when empty.

        Args are order-flexible:
        • a type — `game`/`g` (→ game-voice-00N) or `breakout`/`b` (→ breakout-voice-00N)
        • a number — caps how many people can be in the channel (1–99)
        • @mentions — people to invite

        Usage: `!gamevc` · `!gamevc @friend` · `!gamevc breakout 5 @a @b`
        """
        guild = ctx.guild
        cat = self._category(guild)
        if cat is None:
            return await ctx.reply("❌ The game-voice category isn't set up on this server.", mention_author=False)

        # Order-flexible parse: a type keyword, a number (max users), and mentions.
        prefix = GAME_VC_PREFIX
        max_count: int | None = None
        members: list[discord.Member] = []
        seen_ids: set[int] = set()
        for tok in args:
            low = tok.lower()
            if low in GAME_VC_KINDS:
                prefix = GAME_VC_KINDS[low]
            elif tok.isdigit():
                max_count = int(tok)
            else:
                try:
                    m = await commands.MemberConverter().convert(ctx, tok)
                except commands.BadArgument:
                    continue  # ignore tokens we can't resolve to a member
                if m.id not in seen_ids:
                    seen_ids.add(m.id)
                    members.append(m)

        user_limit = max(0, min(GAME_VC_MAX_USER_LIMIT, max_count)) if max_count is not None else 0

        name = next_game_vc_name([c.name for c in cat.voice_channels], prefix)
        try:
            vc = await guild.create_voice_channel(
                name, category=cat, user_limit=user_limit, reason=f"!gamevc by {ctx.author}")
        except discord.Forbidden:
            return await ctx.reply("❌ I don't have permission to create voice channels there.", mention_author=False)
        except discord.HTTPException:
            logger.exception("gamevc: failed to create channel")
            return await ctx.reply("❌ Couldn't create the voice channel — try again.", mention_author=False)

        # The creator consented by running the command → move them straight in.
        creator_moved = await self._try_move(ctx.author, vc)

        # Dedupe invitees, drop the creator.
        invitees, seen = [], {ctx.author.id}
        for m in members:
            if m.id not in seen:
                seen.add(m.id)
                invitees.append(m)

        limit_note = f" · max **{user_limit}**" if user_limit else ""
        header = f"🔊 Created **{vc.name}**{limit_note} — open to everyone, deletes itself when empty."
        if not creator_moved:
            header += f"\n*(Join a voice channel and click into **{vc.name}** — you weren't in voice to be moved.)*"

        # Admins (and bots) skip the confirm step and pull invitees in directly.
        perms = getattr(ctx.author, "guild_permissions", None)
        skip_confirm = bool(getattr(ctx.author, "bot", False) or (perms and perms.administrator))

        if invitees and skip_confirm:
            moved, missed = [], []
            for m in invitees:
                (moved if await self._try_move(m, vc) else missed).append(m)
            lines = [header]
            if moved:
                lines.append("Pulled in: " + ", ".join(m.mention for m in moved))
            if missed:
                lines.append("Not in voice (join manually): " + ", ".join(m.mention for m in missed))
            await ctx.reply("\n".join(lines), mention_author=False)
        elif invitees:
            embed = discord.Embed(
                title="🔊 Game Voice Invite",
                description=(
                    f"{ctx.author.mention} started **{vc.name}**!\n\n"
                    f"{' '.join(m.mention for m in invitees)} — click **Join the call** to hop in "
                    f"(you'll be moved automatically if you're in voice)."
                ),
                colour=discord.Colour.green(),
            )
            embed.set_footer(text="Open to everyone — anyone can join the channel directly too.")
            view = GameVCInviteView(vc.id, {m.id for m in invitees}, vc.name)
            await ctx.reply(content=header, embed=embed, view=view, mention_author=False)
        else:
            await ctx.reply(header, mention_author=False)

        # Reap it if nobody is ever in it (e.g. the creator wasn't in voice).
        self.bot.loop.create_task(self._empty_grace(vc.id))

    async def _empty_grace(self, vc_id: int):
        await asyncio.sleep(GAME_VC_EMPTY_GRACE)
        ch = self.bot.get_channel(vc_id)
        if self._is_game_vc(ch) and len(ch.members) == 0:
            try:
                await ch.delete(reason="game VC never occupied")
            except discord.HTTPException:
                pass

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        # When someone leaves a game VC and it's now empty, delete it.
        ch = before.channel
        if ch is None or ch == after.channel or not self._is_game_vc(ch):
            return
        if len(ch.members) == 0:
            try:
                await ch.delete(reason="game VC empty")
            except discord.HTTPException:
                pass

    @commands.Cog.listener()
    async def on_ready(self):
        # Sweep empty game VCs orphaned by a previous run.
        for guild in self.bot.guilds:
            cat = self._category(guild)
            if cat is None:
                continue
            for vc in list(cat.voice_channels):
                if _has_game_vc_prefix(vc.name) and len(vc.members) == 0:
                    try:
                        await vc.delete(reason="orphaned game VC sweep")
                    except discord.HTTPException:
                        pass


async def setup(bot):
    await bot.add_cog(GameVC(bot))
