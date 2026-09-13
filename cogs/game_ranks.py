# cogs/game_ranks.py
# Lightweight gaming-utility cog for League of Legends / Apex Legends / Marvel
# Rivals — no external APIs. Self-reported rank flex (!gamerank) and a random
# squad-maker (!squad) that splits the caller's current voice channel into
# teams sized for the chosen game.
#
# NOTE: named !gamerank, not !rank — cogs/leaderboard.py already registers
# !rank (aliases: bal/balance/score/stats/...) for the economy/RPG profile
# command, and a name collision raises CommandRegistrationError which fails
# this ENTIRE cog's load (silently taking !squad down with it).

import random

import discord
from discord.ext import commands

from utils.game_ranks import GAMES, TEAM_SIZE, GameRankStore, resolve_game


class GameRanks(commands.Cog, name="GameRanks"):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._ranks = GameRankStore()

    @property
    def lb(self):
        return self.bot.get_cog("Leaderboard")

    @staticmethod
    def _known_games_hint() -> str:
        return ", ".join(f"`{k}`" for k in GAMES)

    # ── !gamerank ────────────────────────────────────────────────────────────

    @commands.group(
        name="gamerank",
        invoke_without_command=True,
        help="Show your (or someone's) self-reported game ranks.",
    )
    async def rank_group(
        self, ctx: commands.Context, target: discord.Member | None = None
    ) -> None:
        lb = self.lb
        if lb and not await lb._ensure_allowed_channel(ctx):
            return
        person = target or ctx.author
        ranks = self._ranks.get(person.id)
        if not ranks:
            await ctx.send(embed=discord.Embed(
                description=(
                    f"{person.display_name} hasn't set any ranks yet. "
                    f"Use `{ctx.clean_prefix}gamerank set <game> <rank>`."
                ),
                colour=discord.Colour.blurple(),
            ))
            return

        lines = [f"**{GAMES.get(k, k)}:** {v}" for k, v in ranks.items()]
        embed = discord.Embed(
            title=f"🏆 {person.display_name}'s Ranks",
            description="\n".join(lines),
            colour=discord.Colour.gold(),
        )
        await ctx.send(embed=embed)

    @rank_group.command(
        name="set",
        help="Set your rank for a game. Usage: !gamerank set <lol|apex|rivals> <rank>",
    )
    async def rank_set(self, ctx: commands.Context, game: str, *, rank_text: str) -> None:
        lb = self.lb
        if lb and not await lb._ensure_allowed_channel(ctx):
            return
        key = resolve_game(game)
        if key is None:
            await ctx.send(f"Unknown game `{game}`. Try: {self._known_games_hint()}")
            return

        rank_text = rank_text.strip()[:60]
        await self._ranks.set_rank(ctx.author.id, key, rank_text)
        await ctx.send(embed=discord.Embed(
            description=f"Set your **{GAMES[key]}** rank to **{rank_text}**.",
            colour=discord.Colour.green(),
        ))

    @rank_group.command(name="clear", help="Clear your rank for a game.")
    async def rank_clear(self, ctx: commands.Context, game: str) -> None:
        lb = self.lb
        if lb and not await lb._ensure_allowed_channel(ctx):
            return
        key = resolve_game(game)
        if key is None:
            await ctx.send(f"Unknown game `{game}`. Try: {self._known_games_hint()}")
            return

        removed = await self._ranks.clear_rank(ctx.author.id, key)
        desc = (
            f"Cleared your **{GAMES[key]}** rank."
            if removed else
            f"You didn't have a **{GAMES[key]}** rank set."
        )
        await ctx.send(embed=discord.Embed(description=desc, colour=discord.Colour.blurple()))

    # ── !squad ────────────────────────────────────────────────────────────────

    @commands.command(
        name="squad",
        help="Randomly split your voice channel into teams. Usage: !squad <lol|apex|rivals>",
    )
    async def squad_cmd(self, ctx: commands.Context, game: str) -> None:
        lb = self.lb
        if lb and not await lb._ensure_allowed_channel(ctx):
            return
        key = resolve_game(game)
        if key is None:
            await ctx.send(f"Unknown game `{game}`. Try: {self._known_games_hint()}")
            return

        voice_state = ctx.author.voice
        if voice_state is None or voice_state.channel is None:
            await ctx.send("You need to be in a voice channel first.")
            return

        members = [m for m in voice_state.channel.members if not m.bot]
        if len(members) < 2:
            await ctx.send("Need at least 2 people in voice to make teams.")
            return

        random.shuffle(members)
        size = TEAM_SIZE[key]
        teams = [members[i:i + size] for i in range(0, len(members), size)]

        lines = []
        for i, team in enumerate(teams, start=1):
            names = ", ".join(m.display_name for m in team)
            short = f"  *(short {size - len(team)})*" if len(team) < size else ""
            lines.append(f"**Team {i}** ({len(team)}/{size}){short}: {names}")

        embed = discord.Embed(
            title=f"🎮 {GAMES[key]} — Random Teams",
            description="\n".join(lines),
            colour=discord.Colour.blurple(),
        )
        embed.set_footer(text=f"{len(members)} shuffled from #{voice_state.channel.name}")
        await ctx.send(embed=embed)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(GameRanks(bot))
