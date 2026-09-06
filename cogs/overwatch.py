# cogs/overwatch.py
# Overwatch information cog — powered by the OverFast API.

import asyncio
import json
import logging
import math
import os
import random

import aiohttp
import discord
from discord.ext import commands

from utils.constants import VIEW_TIMEOUT_MEDIUM, VIEW_TIMEOUT_SHORT
from utils.overwatch_api import (
    OverwatchAPI,
    OverwatchAPIError,
    PlayerNotFoundError,
    RateLimitError,
    BlizzardUnavailableError,
)
import utils.overwatch_constants as _ow_const
from utils.overwatch_constants import (
    OW_COLOR_PRIMARY, OW_COLOR_META,
    ROLE_EMOJI, DIVISION_EMOJI, ALL_HERO_KEYS,
    DEFAULT_PLATFORM, DEFAULT_GAMEMODE, DEFAULT_REGION,
    DIVISION_ALIASES, REGION_ALIASES, PLATFORM_ALIASES,
    DIVISION_DISPLAY,
    resolve_hero, _load_custom_emojis,
)
from utils.overwatch_embeds import (
    error_embed,
    build_hero_embed, build_hero_embed_with_stats,
    build_abilities_embed,
    build_hero_list_page,
    build_roles_embed,
    build_meta_role_embed,
    build_pickrate_embed,
    build_winrate_embed,
    build_compare_embed,
    build_gamemodes_page,
    build_map_embed,
    build_map_list_page,
    build_player_profile_embed,
    build_player_stats_embed,
    build_player_hero_career_embed,
    build_player_top_heroes_page,
    build_counter_embed,
    build_swap_embed,
    build_random_hero_embed,
    build_rotation_embed,
)

logger = logging.getLogger(__name__)

HEROES_PER_PAGE = 10
MODES_PER_PAGE = 5
MAPS_PER_PAGE = 8
TOP_HEROES_PER_PAGE = 10

COUNTERS_FILE = os.path.join("data", "ow_counters.json")
LINKED_TAGS_FILE = os.path.join("data", "ow_linked.json")
OW_CONFIG_FILE = os.path.join("data", "ow_config.json")
QUIZ_REWARD_MIN = 5    # Min bucks for correct quiz answer
QUIZ_REWARD_MAX = 20   # Max bucks for correct quiz answer
QUIZ_TIMEOUT = 15      # seconds
QUIZ_GAME_KEY = "owquiz"


# ---------------------------------------------------------------------------
# Paginated view (shared by hero list, map list, game modes)
# ---------------------------------------------------------------------------

class OWPaginatedView(discord.ui.View):
    """Button-driven page navigation for embed lists."""

    def __init__(self, pages: list[discord.Embed], author_id: int):
        super().__init__(timeout=VIEW_TIMEOUT_MEDIUM)
        self.pages = pages
        self.author_id = author_id
        self.current = 0
        self.message: discord.Message | None = None
        self._update_buttons()

    def _update_buttons(self):
        self.prev_btn.disabled = self.current <= 0
        self.next_btn.disabled = self.current >= len(self.pages) - 1

    @discord.ui.button(label="\u25c0 Prev", style=discord.ButtonStyle.secondary)
    async def prev_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.author_id:
            return await interaction.response.send_message(
                "This menu belongs to someone else.", ephemeral=True)
        self.current = max(0, self.current - 1)
        self._update_buttons()
        await interaction.response.edit_message(embed=self.pages[self.current], view=self)

    @discord.ui.button(label="Next \u25b6", style=discord.ButtonStyle.secondary)
    async def next_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.author_id:
            return await interaction.response.send_message(
                "This menu belongs to someone else.", ephemeral=True)
        self.current = min(len(self.pages) - 1, self.current + 1)
        self._update_buttons()
        await interaction.response.edit_message(embed=self.pages[self.current], view=self)

    async def on_timeout(self):
        for item in self.children:
            item.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


# ---------------------------------------------------------------------------
# OW Help view
# ---------------------------------------------------------------------------

class OWHelpView(discord.ui.View):
    """Paginated help menu for Overwatch commands."""

    PAGES = ["heroes", "meta", "maps", "players", "counters", "fun"]

    def __init__(self, prefix: str, author_id: int):
        super().__init__(timeout=VIEW_TIMEOUT_MEDIUM)
        self.prefix = prefix
        self.author_id = author_id
        self.current = 0
        self.message: discord.Message | None = None

    def _build_page(self) -> discord.Embed:
        p = self.prefix
        page_key = self.PAGES[self.current]

        if page_key == "heroes":
            embed = discord.Embed(
                title="\U0001f3ae Overwatch Help \u2014 Hero Commands",
                colour=OW_COLOR_PRIMARY,
            )
            embed.add_field(
                name="Hero Information",
                value=(
                    f"**{p}hero** `<name>` \u2014 Quick hero card (abilities, HP, info)\n"
                    f"**{p}herodetails** / **{p}hd** `<name>` \u2014 Full profile with live stats\n"
                    f"**{p}abilities** / **{p}abs** `<name>` \u2014 Deep dive on ability kit\n"
                    f"**{p}herolist** / **{p}heroes** `[role]` \u2014 Browse all heroes\n"
                    f"**{p}roles** \u2014 Overview of Tank, Damage, Support"
                ),
                inline=False,
            )
            embed.add_field(
                name="Tips",
                value=(
                    "Hero names support nicknames: `dva`, `d.va`, `ball`, `widow`, "
                    "`soldier`, `s76`, `brig`, `cass`, `zen`, `rein`, etc."
                ),
                inline=False,
            )
        elif page_key == "meta":
            embed = discord.Embed(
                title="\U0001f4ca Overwatch Help \u2014 Meta & Statistics",
                colour=OW_COLOR_META,
            )
            embed.add_field(
                name="Meta Commands",
                value=(
                    f"**{p}owmeta** / **{p}meta** `[flags]` \u2014 Current competitive meta snapshot\n"
                    f"**{p}pickrate** / **{p}pr** `[hero]` \u2014 Pick rate (single hero or top 10)\n"
                    f"**{p}winrate** / **{p}wr** `[hero]` \u2014 Win rate (single hero or top 10)\n"
                    f"**{p}owcompare** / **{p}owvs** `<hero1> <hero2>` \u2014 Side-by-side comparison"
                ),
                inline=False,
            )
            embed.add_field(
                name="Meta Flags",
                value=(
                    f"Add flags after `{p}owmeta` to customize:\n"
                    f"`console` \u2014 console stats (default: PC)\n"
                    f"`eu` / `asia` \u2014 region (default: Americas)\n"
                    f"`quickplay` \u2014 QP instead of competitive\n"
                    f"`gold` / `diamond` / `gm` \u2014 filter by rank"
                ),
                inline=False,
            )
        elif page_key == "maps":
            embed = discord.Embed(
                title="\U0001f5fa\ufe0f Overwatch Help \u2014 Maps & Modes",
                colour=0x2F3D4E,
            )
            embed.add_field(
                name="Map & Mode Commands",
                value=(
                    f"**{p}owmodes** / **{p}gamemodes** \u2014 Browse all game modes\n"
                    f"**{p}owmap** / **{p}map** `<name>` \u2014 Detailed map info with screenshot\n"
                    f"**{p}maplist** / **{p}maps** `[mode]` \u2014 Browse maps by game mode"
                ),
                inline=False,
            )
        elif page_key == "players":
            embed = discord.Embed(
                title="\U0001f464 Overwatch Help \u2014 Player Lookup",
                colour=0xF99E1A,
            )
            embed.add_field(
                name="Player Commands",
                value=(
                    f"**{p}owprofile** / **{p}owp** `[battletag]` \u2014 Player profile + ranks\n"
                    f"**{p}owstats** `[battletag]` `[comp|qp]` \u2014 Stats summary\n"
                    f"**{p}owherostats** / **{p}owhs** `[battletag] <hero>` \u2014 Per-hero career stats\n"
                    f"**{p}owtop** `[battletag]` `[comp|qp]` \u2014 Top heroes by playtime"
                ),
                inline=False,
            )
            embed.add_field(
                name="BattleTag Linking",
                value=(
                    f"**{p}owlink** `<tag>` \u2014 Link your BattleTag (skip typing it each time!)\n"
                    f"**{p}owunlink** \u2014 Remove linked tag\n"
                    "Once linked, all player commands work without a BattleTag argument."
                ),
                inline=False,
            )
        elif page_key == "counters":
            embed = discord.Embed(
                title="\U0001f6e1\ufe0f Overwatch Help \u2014 Counter-Picks",
                colour=0xE67E22,
            )
            embed.add_field(
                name="Counter Commands",
                value=(
                    f"**{p}counter** / **{p}counters** `<hero>` \u2014 Full counter matchup info\n"
                    f"**{p}owswap** / **{p}swap** `<hero>` \u2014 Quick swap recommendations\n"
                    f"**{p}herodetailsfull** / **{p}hdf** `<hero>` \u2014 Complete profile + counters"
                ),
                inline=False,
            )
            embed.add_field(
                name="How It Works",
                value=(
                    "\U0001f534 **Hard counters** \u2014 Strong advantage in the matchup\n"
                    "\U0001f7e0 **Soft counters** \u2014 Moderate advantage\n"
                    "\U0001f7e2 **Strong against** \u2014 This hero wins the matchup\n"
                    "\U0001f91d **Synergies** \u2014 Great hero pairings\n\n"
                    "Counter data is community-sourced and enriched with live win rates."
                ),
                inline=False,
            )
        elif page_key == "fun":
            embed = discord.Embed(
                title="\U0001f3b2 Overwatch Help \u2014 Fun, Stadium & Admin",
                colour=0x1ABC9C,
            )
            embed.add_field(
                name="Fun Commands",
                value=(
                    f"**{p}owrandom** / **{p}owrand** `[role]` \u2014 Random hero picker\n"
                    f"**{p}owquiz** \u2014 Ability quiz ({QUIZ_REWARD_MIN}-{QUIZ_REWARD_MAX} Bucks, audited!)\n"
                    f"**{p}owrotation** / **{p}owdaily** \u2014 Daily meta digest + sleeper picks"
                ),
                inline=False,
            )
            embed.add_field(
                name="Stadium Mode",
                value=(
                    f"**{p}stadium** `<hero>` \u2014 Show Stadium powers for a hero\n"
                    f"**{p}stadiumheroes** \u2014 List heroes available in Stadium mode"
                ),
                inline=False,
            )
            embed.add_field(
                name="Admin",
                value=(
                    f"**{p}owconfig** `<key> <value>` \u2014 Configure OW settings (region, etc.)\n"
                    f"**{p}owemoji** `[reload]` \u2014 View or reload custom emoji config"
                ),
                inline=False,
            )

        page_num = self.current + 1
        total = len(self.PAGES)
        embed.set_footer(text=f"Page {page_num}/{total} \u2022 Use the buttons to navigate")
        return embed

    @discord.ui.button(label="\U0001f3ae Heroes", style=discord.ButtonStyle.secondary, row=0)
    async def heroes_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.author_id:
            return await interaction.response.send_message("This menu belongs to someone else.", ephemeral=True)
        self.current = 0
        await interaction.response.edit_message(embed=self._build_page(), view=self)

    @discord.ui.button(label="\U0001f4ca Meta", style=discord.ButtonStyle.secondary, row=0)
    async def meta_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.author_id:
            return await interaction.response.send_message("This menu belongs to someone else.", ephemeral=True)
        self.current = 1
        await interaction.response.edit_message(embed=self._build_page(), view=self)

    @discord.ui.button(label="\U0001f5fa\ufe0f Maps", style=discord.ButtonStyle.secondary, row=0)
    async def maps_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.author_id:
            return await interaction.response.send_message("This menu belongs to someone else.", ephemeral=True)
        self.current = 2
        await interaction.response.edit_message(embed=self._build_page(), view=self)

    @discord.ui.button(label="\U0001f464 Players", style=discord.ButtonStyle.secondary, row=1)
    async def players_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.author_id:
            return await interaction.response.send_message("This menu belongs to someone else.", ephemeral=True)
        self.current = 3
        await interaction.response.edit_message(embed=self._build_page(), view=self)

    @discord.ui.button(label="\U0001f6e1\ufe0f Counters", style=discord.ButtonStyle.secondary, row=1)
    async def counters_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.author_id:
            return await interaction.response.send_message("This menu belongs to someone else.", ephemeral=True)
        self.current = 4
        await interaction.response.edit_message(embed=self._build_page(), view=self)

    @discord.ui.button(label="\U0001f3b2 Fun", style=discord.ButtonStyle.secondary, row=1)
    async def fun_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.author_id:
            return await interaction.response.send_message("This menu belongs to someone else.", ephemeral=True)
        self.current = 5
        await interaction.response.edit_message(embed=self._build_page(), view=self)

    async def on_timeout(self):
        for item in self.children:
            item.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


# ---------------------------------------------------------------------------
# Cog
# ---------------------------------------------------------------------------

class Overwatch(commands.Cog):
    """Overwatch hero info, meta stats, maps, and player lookups."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.api = OverwatchAPI()
        self._preload_task: asyncio.Task | None = None
        self._linked_tags: dict[str, str] = {}   # user_id_str -> battletag
        self._ow_config: dict = {}                # global OW config
        self._load_linked_tags()
        self._load_ow_config()

    async def cog_check(self, ctx):
        lb = self.bot.get_cog("Leaderboard")
        if lb and lb._is_high_roller_channel(ctx.channel):
            await lb._send_response(ctx, "❌ This command is not available in the **High Roller Club**. This channel is for high-stakes gambling only!")
            return False
        return True

    @property
    def lb(self):
        return self.bot.get_cog("Leaderboard")

    async def cog_load(self):
        """Preload static data in background on cog startup."""
        self._preload_task = self.bot.loop.create_task(self._preload_static())

    async def cog_unload(self):
        if self._preload_task and not self._preload_task.done():
            self._preload_task.cancel()
        await self.api.close()

    # -- linked tags persistence --

    def _load_linked_tags(self):
        if os.path.exists(LINKED_TAGS_FILE):
            try:
                with open(LINKED_TAGS_FILE, "r", encoding="utf-8") as f:
                    self._linked_tags = json.load(f)
            except (json.JSONDecodeError, OSError):
                self._linked_tags = {}

    def _save_linked_tags(self):
        with open(LINKED_TAGS_FILE, "w", encoding="utf-8") as f:
            json.dump(self._linked_tags, f, indent=2)

    def _get_linked_tag(self, user_id: int) -> str | None:
        return self._linked_tags.get(str(user_id))

    # -- OW config persistence (default region, etc.) --

    def _load_ow_config(self):
        if os.path.exists(OW_CONFIG_FILE):
            try:
                with open(OW_CONFIG_FILE, "r", encoding="utf-8") as f:
                    self._ow_config = json.load(f)
            except (json.JSONDecodeError, OSError):
                self._ow_config = {}

    def _save_ow_config(self):
        with open(OW_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(self._ow_config, f, indent=2)

    def _get_default_region(self) -> str:
        return self._ow_config.get("default_region", DEFAULT_REGION)

    async def _preload_static(self):
        """Warm the cache with heroes, roles, gamemodes, maps."""
        await self.bot.wait_until_ready()
        try:
            await asyncio.gather(
                self.api.get_heroes(),
                self.api.get_roles(),
                self.api.get_gamemodes(),
                self.api.get_maps(),
                return_exceptions=True,
            )
            logger.info("Overwatch cog: static data preloaded.")
        except Exception as e:
            logger.warning("Overwatch cog: preload failed — %s", e)

    # -- helpers --

    async def _ensure_channel(self, ctx) -> bool:
        lb = self.lb
        if lb:
            return await lb._ensure_allowed_channel(ctx)
        return True

    async def _send(self, ctx, embed=None, view=None):
        """Send a response, attaching view.message for timeout cleanup."""
        msg = await ctx.send(embed=embed, view=view)
        if view is not None and hasattr(view, "message"):
            view.message = msg
        return msg

    async def _api_call(self, ctx, coro):
        """Wrap an API coroutine with standard error handling."""
        try:
            return await coro
        except PlayerNotFoundError:
            await ctx.send(embed=error_embed(
                "Player Not Found",
                "Could not find that player. Check the BattleTag spelling.\nFormat: `Username-1234` or `Username#1234`"))
        except RateLimitError:
            await ctx.send(embed=error_embed(
                "Rate Limited",
                "Too many requests. Please try again in a few seconds."))
        except BlizzardUnavailableError:
            await ctx.send(embed=error_embed(
                "Blizzard Unavailable",
                "Overwatch servers are not responding. Try again later."))
        except OverwatchAPIError as e:
            await ctx.send(embed=error_embed("API Error", str(e)))
        return None

    def _resolve_hero_or_error(self, name: str) -> str | None:
        """Resolve hero name, returning the API key or None."""
        return resolve_hero(name)

    def _cache_footer(self, cache_key: str, base: str = "Data from OverFast API") -> str:
        """Build a footer string that includes cache age if data was cached."""
        age = self.api.get_cache_age(cache_key)
        if age is not None and age > 2:
            if age < 60:
                age_str = f"{int(age)}s ago"
            elif age < 3600:
                age_str = f"{int(age // 60)}m ago"
            else:
                age_str = f"{int(age // 3600)}h {int((age % 3600) // 60)}m ago"
            return f"{base} \u2022 Cached {age_str}"
        return base

    async def _send_meta_help(self, ctx, command_name: str, extra: str = ""):
        """Send a help embed explaining meta-style command flags."""
        p = ctx.clean_prefix
        embed = discord.Embed(
            title=f"Help \u2014 {p}{command_name}",
            colour=OW_COLOR_META,
        )
        embed.add_field(
            name="Usage",
            value=f"`{p}{command_name} [flags]`\n{extra}" if extra else f"`{p}{command_name} [flags]`",
            inline=False,
        )
        embed.add_field(
            name="Platform",
            value="`pc` (default), `console`, `xbox`, `ps`",
            inline=True,
        )
        embed.add_field(
            name="Region",
            value="`na` / `americas` (default), `eu`, `asia`",
            inline=True,
        )
        embed.add_field(
            name="Game Mode",
            value="`competitive` / `comp` (default), `quickplay` / `qp`",
            inline=True,
        )
        embed.add_field(
            name="Competitive Division",
            value=(
                "`bronze` / `b`, `silver` / `s`, `gold` / `g`, `plat` / `p`,\n"
                "`diamond` / `dia` / `d`, `master` / `m`, `gm`, `ultimate` / `ult`\n\n"
                "When specified, stats are filtered to only that rank bracket."
            ),
            inline=False,
        )
        embed.add_field(
            name="Examples",
            value=(
                f"`{p}{command_name}` \u2014 PC Competitive, Americas, all ranks\n"
                f"`{p}{command_name} eu diamond` \u2014 PC Comp, Europe, Diamond only\n"
                f"`{p}{command_name} console gm` \u2014 Console Comp, Americas, GM only\n"
                f"`{p}{command_name} qp asia` \u2014 PC Quick Play, Asia"
            ),
            inline=False,
        )
        await ctx.send(embed=embed)

    def _is_help_request(self, text: str) -> bool:
        """Check if the user typed 'help' as their argument."""
        return text.strip().lower() == "help"

    # ======================================================================
    # PHASE 1 — Hero information commands
    # ======================================================================

    @commands.command(name="hero")
    async def hero_cmd(self, ctx, *, name: str):
        """Quick hero card — abilities, HP, info, and live stats."""
        if not await self._ensure_channel(ctx):
            return

        if self._is_help_request(name):
            p = ctx.clean_prefix
            embed = discord.Embed(title=f"Help \u2014 {p}hero", colour=OW_COLOR_PRIMARY)
            embed.add_field(name="Usage", value=f"`{p}hero <name>`", inline=False)
            embed.add_field(
                name="Description",
                value="Shows a quick hero card with role, HP, abilities, and current competitive stats.",
                inline=False)
            embed.add_field(
                name="Nicknames Supported",
                value="`dva`, `d.va`, `soldier`, `s76`, `ball`, `hammond`, `widow`, `brig`, `cass`, `mccree`, `zen`, `rein`, `doom`, `hog`, `jq`, `bap`, `kiri`, `lw`, `torb`, `sig`, `sym`, `ram`",
                inline=False)
            return await ctx.send(embed=embed)

        key = self._resolve_hero_or_error(name)
        if not key:
            return await ctx.send(embed=error_embed(
                "Hero Not Found",
                f"Could not find a hero matching **{name}**.\n"
                f"Try `!herolist` to see all heroes, or use a nickname like `dva`, `soldier`, `ball`."))

        async with ctx.typing():
            hero, stats = await asyncio.gather(
                self._api_call(ctx, self.api.get_hero(key)),
                self._api_call(ctx, self.api.get_hero_stats(
                    DEFAULT_PLATFORM, DEFAULT_GAMEMODE, DEFAULT_REGION)),
                return_exceptions=False,
            )

        if hero is None:
            return

        stats_entry = None
        if stats:
            stats_entry = next((s for s in stats if s.get("hero") == key), None)

        embed = build_hero_embed_with_stats(hero, stats_entry)
        await ctx.send(embed=embed)

    @commands.command(name="herodetails", aliases=["hd"])
    async def herodetails_cmd(self, ctx, *, name: str):
        """Comprehensive hero profile — stats, abilities, and lore."""
        if not await self._ensure_channel(ctx):
            return

        key = self._resolve_hero_or_error(name)
        if not key:
            return await ctx.send(embed=error_embed(
                "Hero Not Found",
                f"Could not find a hero matching **{name}**.\nTry `!herolist` to see all heroes."))

        async with ctx.typing():
            hero, stats = await asyncio.gather(
                self._api_call(ctx, self.api.get_hero(key)),
                self._api_call(ctx, self.api.get_hero_stats(
                    DEFAULT_PLATFORM, DEFAULT_GAMEMODE, DEFAULT_REGION)),
                return_exceptions=False,
            )

        if hero is None:
            return

        stats_entry = None
        if stats:
            stats_entry = next((s for s in stats if s.get("hero") == key), None)

        embed = build_hero_embed_with_stats(hero, stats_entry)

        # Add lore section
        story = hero.get("story")
        if story:
            summary = story.get("summary", "")
            if summary:
                if len(summary) > 1024:
                    summary = summary[:1021] + "..."
                embed.add_field(name="Lore", value=summary, inline=False)
            media = story.get("media")
            if media and media.get("link"):
                embed.add_field(name="Origin Story", value=f"[Watch]({media['link']})", inline=True)

        await ctx.send(embed=embed)

    @commands.command(name="abilities", aliases=["abs"])
    async def abilities_cmd(self, ctx, *, name: str):
        """Deep dive on a hero's ability kit."""
        if not await self._ensure_channel(ctx):
            return

        key = self._resolve_hero_or_error(name)
        if not key:
            return await ctx.send(embed=error_embed(
                "Hero Not Found",
                f"Could not find a hero matching **{name}**."))

        async with ctx.typing():
            hero = await self._api_call(ctx, self.api.get_hero(key))

        if hero is None:
            return

        embed = build_abilities_embed(hero)
        await ctx.send(embed=embed)

    @commands.command(name="herolist", aliases=["heroes", "heroles"])
    async def herolist_cmd(self, ctx, *, role: str = None):
        """Browse all heroes, optionally filtered by role."""
        if not await self._ensure_channel(ctx):
            return

        # Validate role filter
        role_key = None
        if role:
            role_lower = role.lower().strip()
            if role_lower in ("tank", "damage", "support"):
                role_key = role_lower
            elif role_lower in ("dps", "dd"):
                role_key = "damage"
            elif role_lower in ("heal", "healer", "healers"):
                role_key = "support"
            else:
                return await ctx.send(embed=error_embed(
                    "Invalid Role",
                    "Valid roles: `tank`, `damage`, `support`"))

        async with ctx.typing():
            heroes = await self._api_call(ctx, self.api.get_heroes(role=role_key))

        if heroes is None:
            return

        # Sort alphabetically
        heroes.sort(key=lambda h: h.get("name", ""))

        # Paginate
        total_pages = max(1, math.ceil(len(heroes) / HEROES_PER_PAGE))
        pages = []
        for i in range(total_pages):
            chunk = heroes[i * HEROES_PER_PAGE:(i + 1) * HEROES_PER_PAGE]
            pages.append(build_hero_list_page(chunk, i + 1, total_pages, role_key))

        if len(pages) == 1:
            await ctx.send(embed=pages[0])
        else:
            view = OWPaginatedView(pages, ctx.author.id)
            await self._send(ctx, embed=pages[0], view=view)

    @commands.command(name="roles", aliases=["owroles"])
    async def roles_cmd(self, ctx):
        """Display the three OW2 roles."""
        if not await self._ensure_channel(ctx):
            return

        async with ctx.typing():
            roles = await self._api_call(ctx, self.api.get_roles())

        if roles is None:
            return

        embed = build_roles_embed(roles)
        await ctx.send(embed=embed)

    # ======================================================================
    # PHASE 2 — Meta & statistics commands
    # ======================================================================

    def _parse_meta_flags(self, flags: str) -> tuple[str, str, str, str | None]:
        """Parse optional flags for meta commands.

        Returns (platform, gamemode, region, division).
        """
        platform = DEFAULT_PLATFORM
        gamemode = DEFAULT_GAMEMODE
        region = self._get_default_region()
        division = None

        for token in flags.lower().split():
            if token in PLATFORM_ALIASES:
                platform = PLATFORM_ALIASES[token]
            elif token in REGION_ALIASES:
                region = REGION_ALIASES[token]
            elif token in ("quickplay", "qp"):
                gamemode = "quickplay"
            elif token in ("competitive", "comp"):
                gamemode = "competitive"
            elif token in DIVISION_ALIASES:
                division = DIVISION_ALIASES[token]

        return platform, gamemode, region, division

    @commands.command(name="owmeta", aliases=["meta"])
    async def owmeta_cmd(self, ctx, *, flags: str = ""):
        """Current competitive meta snapshot — top picks and win rates per role."""
        if not await self._ensure_channel(ctx):
            return

        if self._is_help_request(flags):
            return await self._send_meta_help(ctx, "owmeta",
                "Shows the top 5 heroes by pick rate and win rate for each role.")

        platform, gamemode, region, division = self._parse_meta_flags(flags)

        async with ctx.typing():
            # Fetch stats for all three roles in parallel
            tank_coro = self.api.get_hero_stats(
                platform, gamemode, region, role="tank", competitive_division=division)
            damage_coro = self.api.get_hero_stats(
                platform, gamemode, region, role="damage", competitive_division=division)
            support_coro = self.api.get_hero_stats(
                platform, gamemode, region, role="support", competitive_division=division)

            results = await asyncio.gather(
                self._api_call(ctx, tank_coro),
                self._api_call(ctx, damage_coro),
                self._api_call(ctx, support_coro),
            )

        # Build one embed per role
        role_names = ("tank", "damage", "support")
        embeds_sent = 0
        for role_name, stats in zip(role_names, results):
            if stats is None:
                continue
            embed = build_meta_role_embed(role_name, stats, platform, gamemode, region, division)
            await ctx.send(embed=embed)
            embeds_sent += 1

        if embeds_sent == 0:
            await ctx.send(embed=error_embed(
                "No Data",
                "Could not retrieve meta data. The API may be temporarily unavailable."))

    @commands.command(name="pickrate", aliases=["pr"])
    async def pickrate_cmd(self, ctx, *, args: str = None):
        """Pick rate for a specific hero or top 10. Supports division flags."""
        if not await self._ensure_channel(ctx):
            return

        if args and self._is_help_request(args):
            return await self._send_meta_help(ctx, "pickrate",
                "Shows pick rate for a hero or top 10 overall.\n"
                f"Usage: `{ctx.clean_prefix}pickrate [hero] [flags]`")

        hero_key = None
        platform, gamemode, region, division = DEFAULT_PLATFORM, DEFAULT_GAMEMODE, DEFAULT_REGION, None
        if args:
            # Parse flags from args — anything that isn't a hero name is a flag
            tokens = args.split()
            flag_tokens = []
            hero_tokens = []
            for t in tokens:
                tl = t.lower()
                if tl in PLATFORM_ALIASES or tl in REGION_ALIASES or tl in DIVISION_ALIASES or tl in ("qp", "quickplay", "comp", "competitive"):
                    flag_tokens.append(t)
                else:
                    hero_tokens.append(t)
            if hero_tokens:
                hero_key = self._resolve_hero_or_error(" ".join(hero_tokens))
                if not hero_key:
                    return await ctx.send(embed=error_embed(
                        "Hero Not Found",
                        f"Could not find a hero matching **{' '.join(hero_tokens)}**."))
            if flag_tokens:
                platform, gamemode, region, division = self._parse_meta_flags(" ".join(flag_tokens))

        async with ctx.typing():
            stats = await self._api_call(ctx, self.api.get_hero_stats(
                platform, gamemode, region, competitive_division=division))

        if stats is None:
            return

        embed = build_pickrate_embed(stats, hero_key)
        await ctx.send(embed=embed)

    @commands.command(name="winrate", aliases=["wr"])
    async def winrate_cmd(self, ctx, *, args: str = None):
        """Win rate for a specific hero or top 10. Supports division flags."""
        if not await self._ensure_channel(ctx):
            return

        if args and self._is_help_request(args):
            return await self._send_meta_help(ctx, "winrate",
                "Shows win rate for a hero or top 10 overall.\n"
                f"Usage: `{ctx.clean_prefix}winrate [hero] [flags]`")

        hero_key = None
        platform, gamemode, region, division = DEFAULT_PLATFORM, DEFAULT_GAMEMODE, DEFAULT_REGION, None
        if args:
            tokens = args.split()
            flag_tokens = []
            hero_tokens = []
            for t in tokens:
                tl = t.lower()
                if tl in PLATFORM_ALIASES or tl in REGION_ALIASES or tl in DIVISION_ALIASES or tl in ("qp", "quickplay", "comp", "competitive"):
                    flag_tokens.append(t)
                else:
                    hero_tokens.append(t)
            if hero_tokens:
                hero_key = self._resolve_hero_or_error(" ".join(hero_tokens))
                if not hero_key:
                    return await ctx.send(embed=error_embed(
                        "Hero Not Found",
                        f"Could not find a hero matching **{' '.join(hero_tokens)}**."))
            if flag_tokens:
                platform, gamemode, region, division = self._parse_meta_flags(" ".join(flag_tokens))

        async with ctx.typing():
            stats = await self._api_call(ctx, self.api.get_hero_stats(
                platform, gamemode, region, competitive_division=division))

        if stats is None:
            return

        embed = build_winrate_embed(stats, hero_key)
        await ctx.send(embed=embed)

    @commands.command(name="owcompare", aliases=["owvs"])
    async def owcompare_cmd(self, ctx, hero1_name: str = None, *, hero2_name: str = None):
        """Side-by-side hero comparison — stats, HP, abilities."""
        if not await self._ensure_channel(ctx):
            return

        if not hero1_name or hero1_name.lower() == "help":
            p = ctx.clean_prefix
            embed = discord.Embed(title=f"Help \u2014 {p}owcompare", colour=OW_COLOR_PRIMARY)
            embed.add_field(name="Usage", value=f"`{p}owcompare <hero1> <hero2>`", inline=False)
            embed.add_field(name="Description", value=(
                "Side-by-side comparison of two heroes showing role, HP, pick rate, "
                "win rate, abilities, and which hero has the statistical edge in the current meta."
            ), inline=False)
            embed.add_field(name="Examples", value=(
                f"`{p}owcompare ana zen` \u2014 Compare Ana vs Zenyatta\n"
                f"`{p}owvs rein winston` \u2014 Compare Reinhardt vs Winston"
            ), inline=False)
            return await ctx.send(embed=embed)

        if not hero2_name:
            return await ctx.send(embed=error_embed(
                "Missing Argument", f"Usage: `{ctx.clean_prefix}owcompare <hero1> <hero2>`"))

        key1 = self._resolve_hero_or_error(hero1_name)
        key2 = self._resolve_hero_or_error(hero2_name)
        if not key1:
            return await ctx.send(embed=error_embed(
                "Hero Not Found", f"Could not find a hero matching **{hero1_name}**."))
        if not key2:
            return await ctx.send(embed=error_embed(
                "Hero Not Found", f"Could not find a hero matching **{hero2_name}**."))
        if key1 == key2:
            return await ctx.send(embed=error_embed(
                "Same Hero", "You can't compare a hero to themselves!"))

        async with ctx.typing():
            hero1, hero2, stats = await asyncio.gather(
                self._api_call(ctx, self.api.get_hero(key1)),
                self._api_call(ctx, self.api.get_hero(key2)),
                self._api_call(ctx, self.api.get_hero_stats(
                    DEFAULT_PLATFORM, DEFAULT_GAMEMODE, DEFAULT_REGION)),
            )

        if hero1 is None or hero2 is None:
            return

        stats1 = stats2 = None
        if stats:
            stats1 = next((s for s in stats if s.get("hero") == key1), None)
            stats2 = next((s for s in stats if s.get("hero") == key2), None)

        embed = build_compare_embed(hero1, hero2, stats1, stats2)
        await ctx.send(embed=embed)

    # ======================================================================
    # PHASE 3 (partial) — Maps & Game Modes
    # ======================================================================

    @commands.command(name="owmodes", aliases=["gamemodes"])
    async def owmodes_cmd(self, ctx):
        """Browse all Overwatch game modes."""
        if not await self._ensure_channel(ctx):
            return

        async with ctx.typing():
            modes = await self._api_call(ctx, self.api.get_gamemodes())

        if modes is None:
            return

        total_pages = max(1, math.ceil(len(modes) / MODES_PER_PAGE))
        pages = []
        for i in range(total_pages):
            chunk = modes[i * MODES_PER_PAGE:(i + 1) * MODES_PER_PAGE]
            pages.append(build_gamemodes_page(chunk, i + 1, total_pages))

        if len(pages) == 1:
            await ctx.send(embed=pages[0])
        else:
            view = OWPaginatedView(pages, ctx.author.id)
            await self._send(ctx, embed=pages[0], view=view)

    @commands.command(name="owmap", aliases=["map"])
    async def owmap_cmd(self, ctx, *, name: str):
        """Detailed map information with screenshot."""
        if not await self._ensure_channel(ctx):
            return

        async with ctx.typing():
            maps = await self._api_call(ctx, self.api.get_maps())

        if maps is None:
            return

        # Fuzzy match the map name
        search = name.lower().strip().replace(" ", "-")
        match = None
        for m in maps:
            if m["key"] == search or m["name"].lower() == name.lower().strip():
                match = m
                break
        if not match:
            # Substring search
            candidates = [m for m in maps if search in m["key"] or search in m["name"].lower()]
            if len(candidates) == 1:
                match = candidates[0]
            elif len(candidates) > 1:
                names = ", ".join(f"`{c['name']}`" for c in candidates[:10])
                return await ctx.send(embed=error_embed(
                    "Multiple Matches",
                    f"Did you mean one of: {names}?"))

        if not match:
            return await ctx.send(embed=error_embed(
                "Map Not Found",
                f"Could not find a map matching **{name}**.\nTry `!maplist` to see all maps."))

        embed = build_map_embed(match)
        await ctx.send(embed=embed)

    @commands.command(name="maplist", aliases=["maps", "owmaps"])
    async def maplist_cmd(self, ctx, *, mode: str = None):
        """Browse all maps, optionally filtered by game mode."""
        if not await self._ensure_channel(ctx):
            return

        gamemode_filter = None
        if mode:
            gamemode_filter = mode.lower().strip().replace(" ", "-")

        async with ctx.typing():
            maps = await self._api_call(ctx, self.api.get_maps(gamemode=gamemode_filter))

        if maps is None:
            return

        if not maps:
            return await ctx.send(embed=error_embed(
                "No Maps",
                f"No maps found for game mode `{mode}`. Try: escort, control, push, clash, flashpoint, hybrid."))

        maps.sort(key=lambda m: m.get("name", ""))

        total_pages = max(1, math.ceil(len(maps) / MAPS_PER_PAGE))
        pages = []
        for i in range(total_pages):
            chunk = maps[i * MAPS_PER_PAGE:(i + 1) * MAPS_PER_PAGE]
            pages.append(build_map_list_page(chunk, i + 1, total_pages, gamemode_filter))

        if len(pages) == 1:
            await ctx.send(embed=pages[0])
        else:
            view = OWPaginatedView(pages, ctx.author.id)
            await self._send(ctx, embed=pages[0], view=view)

    # ======================================================================
    # PHASE 4 — Player profiles
    # ======================================================================

    async def _resolve_player_id(self, ctx, battletag: str) -> str | None:
        """Search for a player and return their player_id, or None."""
        # If it already looks like a BattleTag (has dash or # + digits), use directly
        # Accept both 'Username-1234' and 'Username#1234' (Battle.net copy format)
        for sep in ("-", "#"):
            if sep in battletag and battletag.split(sep)[-1].isdigit():
                # OverFast API expects the dash format
                return battletag.replace("#", "-")


        # Otherwise search
        result = await self._api_call(ctx, self.api.search_players(battletag, limit=5))
        if result is None:
            return None

        players = result.get("results", [])
        if not players:
            await ctx.send(embed=error_embed(
                "Player Not Found",
                f"No players found matching **{battletag}**.\n"
                f"Try the full BattleTag format: `Username-1234` or `Username#1234`"))
            return None

        # Prefer public profiles
        public = [p for p in players if p.get("is_public")]
        pick = public[0] if public else players[0]
        return pick.get("player_id")

    @commands.command(name="owprofile", aliases=["owp"])
    async def owprofile_cmd(self, ctx, *, battletag: str = None):
        """Player profile card with competitive ranks and endorsement."""
        if not await self._ensure_channel(ctx):
            return

        if battletag and self._is_help_request(battletag):
            p = ctx.clean_prefix
            embed = discord.Embed(title=f"Help \u2014 {p}owprofile", colour=0xF99E1A)
            embed.add_field(name="Usage", value=f"`{p}owprofile [battletag]`", inline=False)
            embed.add_field(name="Description", value=(
                "Shows a player's profile card including avatar, namecard, endorsement level, "
                "and competitive ranks for each role.\n"
                "Omit the BattleTag to use your linked tag (see `!owlink`)."
            ), inline=False)
            embed.add_field(name="BattleTag Format", value=(
                "`Username-1234` or `Username#1234` \u2014 exact BattleTag\n"
                "`Username` \u2014 searches and picks the first public result"
            ), inline=False)
            return await ctx.send(embed=embed)

        if not battletag:
            battletag = self._get_linked_tag(ctx.author.id)
            if not battletag:
                return await ctx.send(embed=error_embed(
                    "No BattleTag",
                    f"Provide a BattleTag or link one with `{ctx.clean_prefix}owlink Player-1234` or `Player#1234`."))

        async with ctx.typing():
            player_id = await self._resolve_player_id(ctx, battletag)
            if not player_id:
                return

            summary = await self._api_call(ctx, self.api.get_player_summary(player_id))

        if summary is None:
            return

        embed = build_player_profile_embed(summary)
        ck = f"player_summary:{player_id}"
        embed.set_footer(text=self._cache_footer(ck))
        await ctx.send(embed=embed)

    @commands.command(name="owstats")
    async def owstats_cmd(self, ctx, battletag: str = None, gamemode: str = "competitive"):
        """Player statistics summary — overall, per-role, and top heroes."""
        if not await self._ensure_channel(ctx):
            return

        if battletag and self._is_help_request(battletag):
            p = ctx.clean_prefix
            embed = discord.Embed(title=f"Help \u2014 {p}owstats", colour=0xF99E1A)
            embed.add_field(name="Usage", value=f"`{p}owstats [battletag] [comp|qp]`", inline=False)
            embed.add_field(name="Description", value=(
                "Shows a player's overall stats, per-role breakdown, and top 3 most played heroes.\n"
                "Defaults to competitive; add `qp` for Quick Play.\n"
                "Omit the BattleTag to use your linked tag (see `!owlink`)."
            ), inline=False)
            embed.add_field(name="Related Commands", value=(
                f"`{p}owprofile <tag>` \u2014 Profile + ranks\n"
                f"`{p}owherostats <tag> <hero>` \u2014 Per-hero career stats\n"
                f"`{p}owtop <tag>` \u2014 All heroes by playtime"
            ), inline=False)
            return await ctx.send(embed=embed)

        if not battletag:
            battletag = self._get_linked_tag(ctx.author.id)
            if not battletag:
                return await ctx.send(embed=error_embed(
                    "No BattleTag",
                    f"Provide a BattleTag or link one with `{ctx.clean_prefix}owlink Player-1234` or `Player#1234`."))

        gm = "quickplay" if gamemode.lower() in ("qp", "quickplay", "quick") else "competitive"

        async with ctx.typing():
            player_id = await self._resolve_player_id(ctx, battletag)
            if not player_id:
                return

            summary, stats = await asyncio.gather(
                self._api_call(ctx, self.api.get_player_summary(player_id)),
                self._api_call(ctx, self.api.get_player_stats_summary(player_id, gamemode=gm)),
            )

        if stats is None:
            return

        username = summary.get("username", battletag) if summary else battletag
        embed = build_player_stats_embed(username, stats, gm)
        ck = f"player_stats_summary:{player_id}:{gm}:None"
        embed.set_footer(text=self._cache_footer(ck))
        await ctx.send(embed=embed)

    @commands.command(name="owherostats", aliases=["owhs"])
    async def owherostats_cmd(self, ctx, battletag: str = None, hero_name: str = None, gamemode: str = "competitive"):
        """Detailed per-hero career stats for a player."""
        if not await self._ensure_channel(ctx):
            return

        if battletag and self._is_help_request(battletag):
            p = ctx.clean_prefix
            embed = discord.Embed(title=f"Help \u2014 {p}owherostats", colour=0xF99E1A)
            embed.add_field(name="Usage", value=(
                f"`{p}owherostats [battletag] <hero> [comp|qp]`\n"
                f"Omit BattleTag to use linked tag. If linked, just: `{p}owherostats ana`"
            ), inline=False)
            return await ctx.send(embed=embed)

        # Smart arg handling: if only battletag given and it resolves to a hero, use linked tag
        if battletag and not hero_name:
            key_check = self._resolve_hero_or_error(battletag)
            if key_check:
                hero_name = battletag
                battletag = self._get_linked_tag(ctx.author.id)
                if not battletag:
                    return await ctx.send(embed=error_embed(
                        "No BattleTag",
                        f"Provide a BattleTag or link one with `{ctx.clean_prefix}owlink Player-1234` or `Player#1234`."))
            else:
                return await ctx.send(embed=error_embed(
                    "Missing Hero",
                    f"Usage: `{ctx.clean_prefix}owherostats [battletag] <hero> [comp|qp]`"))

        if not battletag:
            return await ctx.send(embed=error_embed(
                "Missing Arguments",
                f"Usage: `{ctx.clean_prefix}owherostats [battletag] <hero> [comp|qp]`"))

        hero_key = self._resolve_hero_or_error(hero_name)
        if not hero_key:
            return await ctx.send(embed=error_embed(
                "Hero Not Found", f"Could not find a hero matching **{hero_name}**."))

        gm = "quickplay" if gamemode.lower() in ("qp", "quickplay", "quick") else "competitive"

        async with ctx.typing():
            player_id = await self._resolve_player_id(ctx, battletag)
            if not player_id:
                return

            summary, career = await asyncio.gather(
                self._api_call(ctx, self.api.get_player_summary(player_id)),
                self._api_call(ctx, self.api.get_player_career(player_id, gm, hero=hero_key)),
            )

        if career is None:
            return

        username = summary.get("username", battletag) if summary else battletag
        embed = build_player_hero_career_embed(username, hero_key, career, gm)
        ck = f"player_career:{player_id}:{gm}:None:{hero_key}"
        embed.set_footer(text=self._cache_footer(ck))
        await ctx.send(embed=embed)

    @commands.command(name="owtop")
    async def owtop_cmd(self, ctx, battletag: str = None, gamemode: str = "competitive"):
        """Top heroes ranked by playtime for a player."""
        if not await self._ensure_channel(ctx):
            return

        if battletag and self._is_help_request(battletag):
            p = ctx.clean_prefix
            embed = discord.Embed(title=f"Help \u2014 {p}owtop", colour=0xF99E1A)
            embed.add_field(name="Usage", value=f"`{p}owtop [battletag] [comp|qp]`", inline=False)
            embed.add_field(name="Description", value="Top heroes by playtime. Omit tag to use linked BattleTag.", inline=False)
            return await ctx.send(embed=embed)

        if not battletag:
            battletag = self._get_linked_tag(ctx.author.id)
            if not battletag:
                return await ctx.send(embed=error_embed(
                    "No BattleTag",
                    f"Provide a BattleTag or link one with `{ctx.clean_prefix}owlink Player-1234` or `Player#1234`."))

        gm = "quickplay" if gamemode.lower() in ("qp", "quickplay", "quick") else "competitive"

        async with ctx.typing():
            player_id = await self._resolve_player_id(ctx, battletag)
            if not player_id:
                return

            summary, stats = await asyncio.gather(
                self._api_call(ctx, self.api.get_player_summary(player_id)),
                self._api_call(ctx, self.api.get_player_stats_summary(player_id, gamemode=gm)),
            )

        if stats is None:
            return

        username = summary.get("username", battletag) if summary else battletag

        heroes = stats.get("heroes")
        if not heroes or not isinstance(heroes, dict):
            return await ctx.send(embed=error_embed(
                "No Data",
                "This player's profile is private or has no hero data."))

        hero_list = []
        for hk, hd in heroes.items():
            if isinstance(hd, dict) and hd.get("time_played", 0) > 0:
                hero_list.append((hk, hd))
        hero_list.sort(key=lambda x: x[1].get("time_played", 0), reverse=True)

        if not hero_list:
            return await ctx.send(embed=error_embed("No Data", "No hero playtime data available."))

        total_pages = max(1, math.ceil(len(hero_list) / TOP_HEROES_PER_PAGE))
        ck = f"player_stats_summary:{player_id}:{gm}:None"
        cache_footer = self._cache_footer(ck)
        pages = []
        for i in range(total_pages):
            chunk = hero_list[i * TOP_HEROES_PER_PAGE:(i + 1) * TOP_HEROES_PER_PAGE]
            page = build_player_top_heroes_page(username, chunk, i + 1, total_pages, gm)
            page.set_footer(text=f"Page {i + 1}/{total_pages} \u2022 {cache_footer}")
            pages.append(page)

        if len(pages) == 1:
            await ctx.send(embed=pages[0])
        else:
            view = OWPaginatedView(pages, ctx.author.id)
            await self._send(ctx, embed=pages[0], view=view)

    # ======================================================================
    # PHASE 5 — Counter-pick system
    # ======================================================================

    def _load_counters(self) -> dict:
        """Load counter-pick data from JSON file."""
        if not os.path.exists(COUNTERS_FILE):
            return {}
        try:
            with open(COUNTERS_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError) as e:
            logger.warning("Failed to load counter data: %s", e)
            return {}

    def _counter_staleness_notice(self, counters: dict) -> str:
        """Return a staleness notice string based on the _meta.last_updated field."""
        meta = counters.get("_meta", {})
        updated = meta.get("last_updated", "unknown")
        patch = meta.get("patch", "unknown patch")
        return (
            f"\u26a0\ufe0f *Counter data last updated: **{updated}** ({patch}). "
            f"Info may be outdated \u2014 ask an admin to update if the meta has shifted.*"
        )

    @commands.command(name="counter", aliases=["counters"])
    async def counter_cmd(self, ctx, *, name: str):
        """Who counters this hero and who they counter — with synergies."""
        if not await self._ensure_channel(ctx):
            return

        if self._is_help_request(name):
            p = ctx.clean_prefix
            embed = discord.Embed(title=f"Help \u2014 {p}counter", colour=0xE67E22)
            embed.add_field(name="Usage", value=f"`{p}counter <hero>`", inline=False)
            embed.add_field(name="Description", value=(
                "Shows who counters this hero (hard + soft), who this hero is strong against, "
                "and best synergy pairings. Data is community-sourced and enriched with live win rates."
            ), inline=False)
            embed.add_field(name="Related", value=(
                f"`{p}owswap <hero>` \u2014 Quick swap recommendations\n"
                f"`{p}herodetailsfull <hero>` \u2014 Full profile + counters"
            ), inline=False)
            return await ctx.send(embed=embed)

        key = self._resolve_hero_or_error(name)
        if not key:
            return await ctx.send(embed=error_embed(
                "Hero Not Found", f"Could not find a hero matching **{name}**."))

        counters = self._load_counters()
        hero_data = counters.get(key)
        if not hero_data:
            return await ctx.send(embed=error_embed(
                "No Counter Data",
                f"No counter data available for **{key.replace('-', ' ').title()}** yet.\n"
                f"Try `!owmeta` for live meta statistics instead."))

        async with ctx.typing():
            stats = await self._api_call(ctx, self.api.get_hero_stats(
                DEFAULT_PLATFORM, DEFAULT_GAMEMODE, DEFAULT_REGION))

        stats_entry = None
        if stats:
            stats_entry = next((s for s in stats if s.get("hero") == key), None)

        embed = build_counter_embed(key, hero_data, stats_entry)
        await ctx.send(content=self._counter_staleness_notice(counters), embed=embed)

    @commands.command(name="owswap", aliases=["swap"])
    async def owswap_cmd(self, ctx, *, name: str):
        """Struggling against a hero? Get swap recommendations."""
        if not await self._ensure_channel(ctx):
            return

        if self._is_help_request(name):
            p = ctx.clean_prefix
            embed = discord.Embed(title=f"Help \u2014 {p}owswap", colour=0xE67E22)
            embed.add_field(name="Usage", value=f"`{p}owswap <hero>`", inline=False)
            embed.add_field(name="Description", value=(
                "Quick recommendations for who to swap to when struggling against a specific hero. "
                "Shows the top counter picks with reasoning and live win rates."
            ), inline=False)
            return await ctx.send(embed=embed)

        key = self._resolve_hero_or_error(name)
        if not key:
            return await ctx.send(embed=error_embed(
                "Hero Not Found", f"Could not find a hero matching **{name}**."))

        counters = self._load_counters()
        hero_data = counters.get(key)
        if not hero_data:
            return await ctx.send(embed=error_embed(
                "No Counter Data",
                f"No counter data available for **{key.replace('-', ' ').title()}** yet."))

        async with ctx.typing():
            stats = await self._api_call(ctx, self.api.get_hero_stats(
                DEFAULT_PLATFORM, DEFAULT_GAMEMODE, DEFAULT_REGION))

        embed = build_swap_embed(key, hero_data, stats)
        await ctx.send(content=self._counter_staleness_notice(counters), embed=embed)

    @commands.command(name="herodetailsfull", aliases=["hdf"])
    async def herodetails_full_cmd(self, ctx, *, name: str):
        """Full hero profile with stats, abilities, lore, AND counter data."""
        if not await self._ensure_channel(ctx):
            return

        key = self._resolve_hero_or_error(name)
        if not key:
            return await ctx.send(embed=error_embed(
                "Hero Not Found", f"Could not find a hero matching **{name}**."))

        async with ctx.typing():
            hero, stats = await asyncio.gather(
                self._api_call(ctx, self.api.get_hero(key)),
                self._api_call(ctx, self.api.get_hero_stats(
                    DEFAULT_PLATFORM, DEFAULT_GAMEMODE, DEFAULT_REGION)),
            )

        if hero is None:
            return

        stats_entry = None
        if stats:
            stats_entry = next((s for s in stats if s.get("hero") == key), None)

        # First embed: hero card with stats + lore
        embed = build_hero_embed_with_stats(hero, stats_entry)
        story = hero.get("story")
        if story:
            summary = story.get("summary", "")
            if summary:
                if len(summary) > 1024:
                    summary = summary[:1021] + "..."
                embed.add_field(name="Lore", value=summary, inline=False)
            media = story.get("media")
            if media and media.get("link"):
                embed.add_field(name="Origin Story", value=f"[Watch]({media['link']})", inline=True)
        await ctx.send(embed=embed)

        # Second embed: counter data (if available)
        counters = self._load_counters()
        hero_counter_data = counters.get(key)
        if hero_counter_data:
            counter_embed = build_counter_embed(key, hero_counter_data, stats_entry)
            await ctx.send(content=self._counter_staleness_notice(counters), embed=counter_embed)

    # ======================================================================
    # PHASE 6 — Fun & social
    # ======================================================================

    @commands.command(name="owrandom", aliases=["owrand"])
    async def owrandom_cmd(self, ctx, *, role: str = None):
        """Random hero picker — for when you can't decide."""
        if not await self._ensure_channel(ctx):
            return

        role_key = None
        if role:
            role_lower = role.lower().strip()
            if role_lower in ("tank", "damage", "support"):
                role_key = role_lower
            elif role_lower in ("dps", "dd"):
                role_key = "damage"
            elif role_lower in ("heal", "healer", "healers"):
                role_key = "support"

        async with ctx.typing():
            heroes = await self._api_call(ctx, self.api.get_heroes(role=role_key))
            stats = await self._api_call(ctx, self.api.get_hero_stats(
                DEFAULT_PLATFORM, DEFAULT_GAMEMODE, DEFAULT_REGION))

        if heroes is None:
            return

        chosen_short = random.choice(heroes)
        hero = await self._api_call(ctx, self.api.get_hero(chosen_short["key"]))
        if hero is None:
            return

        stats_entry = None
        if stats:
            stats_entry = next((s for s in stats if s.get("hero") == chosen_short["key"]), None)

        embed = build_random_hero_embed(hero, stats_entry)
        await ctx.send(embed=embed)

    @commands.command(name="owquiz")
    async def owquiz_cmd(self, ctx):
        """Overwatch ability quiz — guess which hero has the ability!"""
        if not await self._ensure_channel(ctx):
            return

        lb = self.lb
        if lb and not await lb._check_game_enabled(ctx, QUIZ_GAME_KEY):
            return

        async with ctx.typing():
            heroes = await self._api_call(ctx, self.api.get_heroes())

        if heroes is None:
            return

        if len(heroes) < 4:
            return await ctx.send(embed=error_embed("Error", "Not enough hero data for a quiz."))

        sample = random.sample(heroes, 4)
        correct_hero_short = random.choice(sample)

        correct_hero = await self._api_call(ctx, self.api.get_hero(correct_hero_short["key"]))
        if not correct_hero or not correct_hero.get("abilities"):
            return await ctx.send(embed=error_embed("Error", "Could not load hero ability data."))

        ability = random.choice(correct_hero["abilities"])
        correct_name = correct_hero["name"]

        options = [h["name"] for h in sample]
        random.shuffle(options)
        correct_idx = options.index(correct_name)

        labels = ["\U0001f1e6", "\U0001f1e7", "\U0001f1e8", "\U0001f1e9"]
        lines = [f"{labels[i]} **{opt}**" for i, opt in enumerate(options)]

        embed = discord.Embed(
            title="\U0001f9e0 Overwatch Ability Quiz",
            description=(
                f"**Which hero has this ability?**\n\n"
                f"**{ability['name']}**\n"
                f"*{ability.get('description', 'No description.')}*\n\n"
                + "\n".join(lines)
            ),
            colour=0x1ABC9C,
        )

        view = OWQuizView(ctx.author, correct_idx, correct_name, lb)
        msg = await ctx.send(embed=embed, view=view)
        view.message = msg
        # Start the countdown progress bar
        self.bot.loop.create_task(view.run_countdown(msg, embed))

    @commands.command(name="owrotation", aliases=["owdigest", "owdaily"])
    async def owrotation_cmd(self, ctx):
        """Daily meta digest — top picks, highest WR, and sleeper picks per role."""
        if not await self._ensure_channel(ctx):
            return

        region = self._get_default_region()
        async with ctx.typing():
            tank, damage, support = await asyncio.gather(
                self._api_call(ctx, self.api.get_hero_stats(
                    DEFAULT_PLATFORM, DEFAULT_GAMEMODE, region, role="tank")),
                self._api_call(ctx, self.api.get_hero_stats(
                    DEFAULT_PLATFORM, DEFAULT_GAMEMODE, region, role="damage")),
                self._api_call(ctx, self.api.get_hero_stats(
                    DEFAULT_PLATFORM, DEFAULT_GAMEMODE, region, role="support")),
            )

        if not any([tank, damage, support]):
            return await ctx.send(embed=error_embed("No Data", "Could not retrieve meta statistics."))

        embed = build_rotation_embed(tank or [], damage or [], support or [])
        await ctx.send(embed=embed)

    # ======================================================================
    # BattleTag linking
    # ======================================================================

    @commands.command(name="owlink")
    async def owlink_cmd(self, ctx, *, battletag: str = None):
        """Link your BattleTag so player commands work without typing it each time."""
        if not await self._ensure_channel(ctx):
            return

        if not battletag or self._is_help_request(battletag):
            p = ctx.clean_prefix
            current = self._get_linked_tag(ctx.author.id)
            embed = discord.Embed(title=f"Help \u2014 {p}owlink", colour=OW_COLOR_PRIMARY)
            embed.add_field(name="Usage", value=(
                f"`{p}owlink <BattleTag>` \u2014 Link your tag (e.g. `{p}owlink Player-1234` or `Player#1234`)\n"
                f"`{p}owlink show` \u2014 Show your linked tag\n"
                f"`{p}owunlink` \u2014 Remove your linked tag"
            ), inline=False)
            if current:
                embed.add_field(name="Currently Linked", value=f"`{current}`", inline=False)
            else:
                embed.add_field(name="Currently Linked", value="None", inline=False)
            embed.add_field(name="Benefit", value=(
                "Once linked, you can use `!owprofile`, `!owstats`, `!owtop` "
                "without typing your BattleTag every time."
            ), inline=False)
            return await ctx.send(embed=embed)

        if battletag.lower() == "show":
            current = self._get_linked_tag(ctx.author.id)
            if current:
                return await ctx.send(embed=discord.Embed(
                    title="Linked BattleTag",
                    description=f"Your linked tag: `{current}`",
                    colour=OW_COLOR_PRIMARY,
                ))
            return await ctx.send(embed=error_embed(
                "Not Linked",
                f"You haven't linked a BattleTag yet. Use `{ctx.clean_prefix}owlink Player-1234` or `Player#1234`."))

        # Normalize '#' to '-' for OverFast API compatibility
        battletag = battletag.replace("#", "-")
        self._linked_tags[str(ctx.author.id)] = battletag
        self._save_linked_tags()
        await ctx.send(embed=discord.Embed(
            title="\u2705 BattleTag Linked",
            description=f"Linked **{battletag}** to your account.\nNow you can use `!owprofile`, `!owstats`, etc. without typing your tag!",
            colour=0x2ECC71,
        ))

    @commands.command(name="owunlink")
    async def owunlink_cmd(self, ctx):
        """Remove your linked BattleTag."""
        if not await self._ensure_channel(ctx):
            return

        uid = str(ctx.author.id)
        if uid in self._linked_tags:
            del self._linked_tags[uid]
            self._save_linked_tags()
            await ctx.send(embed=discord.Embed(
                title="\u2705 BattleTag Unlinked",
                description="Your BattleTag has been removed.",
                colour=0x2ECC71,
            ))
        else:
            await ctx.send(embed=error_embed("Not Linked", "You don't have a linked BattleTag."))

    # ======================================================================
    # Server config (!owconfig)
    # ======================================================================

    @commands.command(name="owconfig")
    async def owconfig_cmd(self, ctx, key: str = None, *, value: str = None):
        """Configure Overwatch cog settings. Admin only."""
        if not await self._ensure_channel(ctx):
            return

        lb = self.lb
        if lb and not lb._is_admin_user(ctx.author.id):
            return await ctx.send(embed=error_embed("Permission Denied", "Admin only."))

        if not key or self._is_help_request(key):
            p = ctx.clean_prefix
            embed = discord.Embed(title=f"Help \u2014 {p}owconfig", colour=OW_COLOR_PRIMARY)
            embed.add_field(name="Available Settings", value=(
                f"**{p}owconfig region `<na|eu|asia>`** \u2014 Set default region for all OW commands\n"
            ), inline=False)
            embed.add_field(name="Current Settings", value=(
                f"**Default region:** `{self._get_default_region()}`"
            ), inline=False)
            return await ctx.send(embed=embed)

        if key.lower() == "region":
            if not value:
                return await ctx.send(embed=error_embed("Missing Value", "Usage: `!owconfig region na|eu|asia`"))
            from utils.overwatch_constants import REGION_ALIASES
            resolved = REGION_ALIASES.get(value.lower())
            if not resolved:
                return await ctx.send(embed=error_embed(
                    "Invalid Region", "Valid regions: `na`, `americas`, `eu`, `europe`, `asia`"))
            self._ow_config["default_region"] = resolved
            self._save_ow_config()
            await ctx.send(embed=discord.Embed(
                title="\u2705 Default Region Updated",
                description=f"Default region set to **{resolved.title()}**.",
                colour=0x2ECC71,
            ))
        else:
            await ctx.send(embed=error_embed("Unknown Setting", f"Unknown config key `{key}`. Use `!owconfig help`."))

    # ======================================================================
    # Stadium mode commands
    # ======================================================================

    @commands.command(name="stadium")
    async def stadium_cmd(self, ctx, *, name: str = None):
        """Show a hero's Stadium mode powers."""
        if not await self._ensure_channel(ctx):
            return

        if not name or self._is_help_request(name):
            p = ctx.clean_prefix
            embed = discord.Embed(title=f"Help \u2014 {p}stadium", colour=OW_COLOR_PRIMARY)
            embed.add_field(name="Usage", value=(
                f"`{p}stadium <hero>` \u2014 Show Stadium powers for a hero\n"
                f"`{p}stadiumheroes` \u2014 List all heroes available in Stadium mode"
            ), inline=False)
            return await ctx.send(embed=embed)

        key = self._resolve_hero_or_error(name)
        if not key:
            return await ctx.send(embed=error_embed(
                "Hero Not Found", f"Could not find a hero matching **{name}**."))

        async with ctx.typing():
            hero = await self._api_call(ctx, self.api.get_hero(key))

        if hero is None:
            return

        powers = hero.get("stadium_powers", [])
        role = hero.get("role", "damage")
        colour = ROLE_COLOR.get(role, OW_COLOR_PRIMARY) if "ROLE_COLOR" in dir() else OW_COLOR_PRIMARY
        from utils.overwatch_constants import ROLE_COLOR
        colour = ROLE_COLOR.get(role, OW_COLOR_PRIMARY)
        emoji = ROLE_EMOJI.get(role, "")

        embed = discord.Embed(
            title=f"\U0001f3df\ufe0f {hero['name']} \u2014 Stadium Powers",
            colour=colour,
        )
        portrait = hero.get("portrait")
        if portrait:
            embed.set_thumbnail(url=portrait)

        if not powers:
            embed.description = f"{emoji} **{hero['name']}** has no Stadium powers listed, or may not be available in Stadium mode."
        else:
            for power in powers:
                desc = power.get("description", "No description.")
                if len(desc) > 1024:
                    desc = desc[:1021] + "..."
                embed.add_field(name=power["name"], value=desc, inline=False)

        embed.set_footer(text="Data from OverFast API")
        await ctx.send(embed=embed)

    @commands.command(name="stadiumheroes", aliases=["stadheroes"])
    async def stadiumheroes_cmd(self, ctx):
        """List all heroes available in Stadium mode."""
        if not await self._ensure_channel(ctx):
            return

        async with ctx.typing():
            heroes = await self._api_call(ctx, self.api.get_heroes())

        if heroes is None:
            return

        stadium_heroes = [h for h in heroes if "stadium" in h.get("gamemodes", [])]

        if not stadium_heroes:
            return await ctx.send(embed=error_embed(
                "No Stadium Heroes",
                "No heroes are currently listed for Stadium mode."))

        stadium_heroes.sort(key=lambda h: h.get("name", ""))

        total_pages = max(1, math.ceil(len(stadium_heroes) / HEROES_PER_PAGE))
        pages = []
        for i in range(total_pages):
            chunk = stadium_heroes[i * HEROES_PER_PAGE:(i + 1) * HEROES_PER_PAGE]
            page = build_hero_list_page(chunk, i + 1, total_pages, None)
            page.title = "\U0001f3df\ufe0f Stadium Mode Heroes"
            pages.append(page)

        if len(pages) == 1:
            await ctx.send(embed=pages[0])
        else:
            view = OWPaginatedView(pages, ctx.author.id)
            await self._send(ctx, embed=pages[0], view=view)

    # ======================================================================
    # Help command
    # ======================================================================

    @commands.command(name="owhelp")
    async def owhelp_cmd(self, ctx):
        """Detailed help for all Overwatch commands."""
        if not await self._ensure_channel(ctx):
            return

        view = OWHelpView(ctx.clean_prefix, ctx.author.id)
        embed = view._build_page()
        await self._send(ctx, embed=embed, view=view)

    # ======================================================================
    # Admin — emoji config
    # ======================================================================

    @commands.command(name="owemoji")
    async def owemoji_cmd(self, ctx, action: str = None):
        """View or reload custom Overwatch emojis. Admin only."""
        if not await self._ensure_channel(ctx):
            return

        lb = self.lb
        if lb and not lb._is_admin_user(ctx.author.id):
            return await ctx.send(embed=error_embed("Permission Denied", "Admin only."))

        if action and action.lower() == "reload":
            _ow_const.ROLE_EMOJI, _ow_const.DIVISION_EMOJI = _load_custom_emojis()
            return await ctx.send(embed=discord.Embed(
                title="Overwatch Emojis Reloaded",
                description="Custom emojis reloaded from `data/ow_emojis.json`.",
                colour=OW_COLOR_PRIMARY,
            ))

        embed = discord.Embed(
            title="Overwatch Emoji Config",
            description="Current emoji mappings. Edit `data/ow_emojis.json` and run `!owemoji reload`.",
            colour=OW_COLOR_PRIMARY,
        )
        role_lines = [f"**{k.title()}:** {v}" for k, v in _ow_const.ROLE_EMOJI.items()]
        embed.add_field(name="Roles", value="\n".join(role_lines), inline=False)
        div_lines = [f"**{DIVISION_DISPLAY.get(k, k)}:** {v}" for k, v in _ow_const.DIVISION_EMOJI.items()]
        embed.add_field(name="Divisions", value="\n".join(div_lines), inline=False)
        embed.set_footer(
            text="Copy data/templates/ow_emojis_template.json to data/ow_emojis.json to customize"
        )
        await ctx.send(embed=embed)


# ---------------------------------------------------------------------------
# Quiz view with countdown progress bar and full audit integration
# ---------------------------------------------------------------------------

PROGRESS_BAR_LEN = 15
COUNTDOWN_UPDATE_INTERVAL = 2  # seconds


def _progress_bar(remaining: int, total: int, length: int = PROGRESS_BAR_LEN) -> str:
    """Build a countdown progress bar."""
    fraction = max(0, min(1, remaining / total)) if total else 0
    filled = round(fraction * length)
    return "\u2588" * filled + "\u2591" * (length - filled)


class OWQuizView(discord.ui.View):
    """Multiple-choice quiz with audit integration and countdown bar."""

    LABELS = ["A", "B", "C", "D"]

    def __init__(self, author: discord.abc.User, correct_idx: int, correct_name: str, lb_cog):
        super().__init__(timeout=QUIZ_TIMEOUT + 2)  # slight buffer so countdown finishes
        self.author = author
        self.author_id = author.id
        self.correct_idx = correct_idx
        self.correct_name = correct_name
        self.lb_cog = lb_cog
        self.answered = False
        self.message: discord.Message | None = None
        self._countdown_done = False

        for i, label in enumerate(self.LABELS):
            btn = discord.ui.Button(label=label, style=discord.ButtonStyle.secondary)
            btn.callback = self._make_callback(i)
            self.add_item(btn)

    async def run_countdown(self, msg: discord.Message, embed: discord.Embed):
        """Update the embed footer with a countdown progress bar every 2s."""
        total = QUIZ_TIMEOUT
        remaining = total
        try:
            while remaining > 0 and not self.answered:
                bar = _progress_bar(remaining, total)
                embed.set_footer(text=f"Time: {bar} {remaining}s")
                try:
                    await msg.edit(embed=embed)
                except discord.HTTPException:
                    return
                wait = min(COUNTDOWN_UPDATE_INTERVAL, remaining)
                await asyncio.sleep(wait)
                remaining -= wait

            # Final update at 0 if not answered
            if not self.answered:
                bar = _progress_bar(0, total)
                embed.set_footer(text=f"Time: {bar} 0s")
                try:
                    await msg.edit(embed=embed)
                except discord.HTTPException:
                    pass
        finally:
            self._countdown_done = True

    async def _record_quiz_result(self, user: discord.abc.User, won: bool, reward: int):
        """Record quiz result in audit and game stats, matching trivia pattern."""
        lb = self.lb_cog
        if not lb:
            return None

        try:
            stats = await lb.server_leaderboard.get_user_stats(user.id)
            balance_before = stats["currency"]

            if won and reward > 0:
                result = await lb.server_leaderboard.modify_currency(user.id, reward)
                balance_after = result.get("new_balance", balance_before + reward)
            else:
                balance_after = balance_before

            await lb.server_leaderboard.record_game_result(user.id, QUIZ_GAME_KEY, won)

            audit_result = await lb._record_audited_transaction(
                user_id=user.id,
                user_identity=lb._get_audit_identity(user),
                game_key=QUIZ_GAME_KEY,
                amount_delta=reward if won else 0,
                balance_before=balance_before,
                balance_after=balance_after,
                outcome="win" if won else "loss",
            )
            return audit_result
        except Exception as e:
            logger.warning("Failed to record quiz audit: %s", e)
            return None

    def _make_callback(self, idx: int):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.author_id:
                return await interaction.response.send_message(
                    "This quiz isn't for you!", ephemeral=True)
            if self.answered:
                return await interaction.response.send_message(
                    "You already answered!", ephemeral=True)

            self.answered = True
            for item in self.children:
                item.disabled = True

            if idx == self.correct_idx:
                reward = random.randint(QUIZ_REWARD_MIN, QUIZ_REWARD_MAX)
                audit_result = await self._record_quiz_result(interaction.user, True, reward)

                embed = discord.Embed(
                    title="\u2705 Correct!",
                    description=f"The answer was **{self.correct_name}**!\n\U0001f4b0 **+{reward} Bucks** awarded!",
                    colour=0x2ECC71,
                )
                if audit_result:
                    if self.lb_cog:
                        self.lb_cog._append_rapid_gambling_warning(embed, audit_result.get("show_warning", False))
                        self.lb_cog._append_audit_footer(embed, audit_result.get("audit_id", "?"))
            else:
                audit_result = await self._record_quiz_result(interaction.user, False, 0)

                embed = discord.Embed(
                    title="\u274c Wrong!",
                    description=f"The correct answer was **{self.correct_name}**.",
                    colour=0xE74C3C,
                )
                if audit_result:
                    if self.lb_cog:
                        self.lb_cog._append_rapid_gambling_warning(embed, audit_result.get("show_warning", False))
                        self.lb_cog._append_audit_footer(embed, audit_result.get("audit_id", "?"))

            await interaction.response.edit_message(embed=embed, view=self)
            self.stop()

        return callback

    async def on_timeout(self):
        if self.answered:
            return
        self.answered = True
        for item in self.children:
            item.disabled = True

        # Record as a loss (timeout)
        audit_result = await self._record_quiz_result(self.author, False, 0)

        embed = discord.Embed(
            title="\u23f0 Time's Up!",
            description=f"The correct answer was **{self.correct_name}**.",
            colour=0xE67E22,
        )
        if audit_result and self.lb_cog:
            self.lb_cog._append_audit_footer(embed, audit_result.get("audit_id", "?"))

        if self.message:
            try:
                await self.message.edit(embed=embed, view=self)
            except discord.HTTPException:
                pass


async def setup(bot: commands.Bot):
    await bot.add_cog(Overwatch(bot))
