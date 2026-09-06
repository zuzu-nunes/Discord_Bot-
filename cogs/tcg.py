"""cogs/tcg.py — Trading Card Game cog.

Commands:
  !openpack    — Spend BSB to rip open a pack of 7 cards (sequential reveal UI)
  !mycards     — Browse your collection with pagination
  !cardinfo    — Look up a specific card by ID or name
  !cardstats   — Summary breakdown of your collection by rarity
"""

import asyncio
import logging

import discord
from discord.ext import commands

from utils.constants import VIEW_TIMEOUT_SHORT, VIEW_TIMEOUT_MEDIUM
from utils.embed_helpers import build_status_embed
from utils.interaction_helpers import safe_edit_interaction_message, safe_send_interaction_message
from utils.TCGManager import (
    TCGManager,
    PACK_COST,
    CARDS_PER_PACK,
    RARITY_COLORS,
    RARITY_LABELS,
    RARITY_BADGES,
    _card_key,
)

logger = logging.getLogger(__name__)

# Rarity display order, most-rare first (used to find "best" pull)
_RARITY_ORDER = ["ultra", "holo", "rare", "uncommon", "common"]

CATEGORY_DISPLAY: dict[str, str] = {
    "member":      "Discord Member",
    "pop_culture": "Pop Culture",
    "video_game":  "Video Game",
}

_CARDS_PER_COLLECTION_PAGE = 15


def _best_rarity(pulls: list[dict]) -> str:
    """Return the rarity key of the rarest card in a list of pulls."""
    best = "common"
    for pull in pulls:
        er = TCGManager.effective_rarity(pull["card"], pull["variant"])
        if _RARITY_ORDER.index(er) < _RARITY_ORDER.index(best):
            best = er
    return best


# ── Views ─────────────────────────────────────────────────────────────────────

class PackSealedView(discord.ui.View):
    """Initial sealed-pack embed with an 'Open Pack' button."""

    def __init__(self, tcg_cog: "TCG", ctx: commands.Context):
        super().__init__(timeout=VIEW_TIMEOUT_SHORT)
        self.tcg_cog = tcg_cog
        self.ctx = ctx
        self.message: discord.Message | None = None
        self._opened = False

    @discord.ui.button(label="🎴 Open Pack", style=discord.ButtonStyle.primary)
    async def open_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ This isn't your pack!"),
                ephemeral=True,
            )
        if self._opened:
            return
        self._opened = True

        lb = self.tcg_cog.lb
        deduct = await lb.server_leaderboard.modify_currency(interaction.user.id, -PACK_COST)
        if not deduct["success"]:
            self._opened = False
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed(
                    f"❌ You need **{PACK_COST:,} Bot Bucks** to open a pack.\n"
                    f"Your balance: **{deduct.get('previous_balance', 0):,} BSB**",
                    title="Insufficient Funds",
                    colour=discord.Colour.red(),
                ),
                ephemeral=True,
            )

        pulls = self.tcg_cog.tcg_manager.open_pack()
        asyncio.create_task(
            self.tcg_cog.tcg_manager.add_to_collection(interaction.user.id, pulls)
        )

        self.stop()
        reveal_view = PackRevealView(self.tcg_cog, self.ctx, pulls)
        embed = reveal_view.build_card_embed(0)
        await safe_edit_interaction_message(interaction, embed=embed, view=reveal_view)
        reveal_view.message = self.message

    async def on_timeout(self):
        if self.message:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass


class PackRevealView(discord.ui.View):
    """Reveals the 7 pack cards one at a time, then shows a summary."""

    def __init__(self, tcg_cog: "TCG", ctx: commands.Context, pulls: list[dict]):
        super().__init__(timeout=VIEW_TIMEOUT_MEDIUM)
        self.tcg_cog = tcg_cog
        self.ctx = ctx
        self.pulls = pulls
        self.current_index = 0
        self.message: discord.Message | None = None
        self._lock = asyncio.Lock()

    # ── Embed builders ────────────────────────────────────────────────────

    def build_card_embed(self, index: int) -> discord.Embed:
        pull  = self.pulls[index]
        card  = pull["card"]
        variant = pull["variant"]
        rarity  = TCGManager.effective_rarity(card, variant)

        badge = RARITY_BADGES[rarity]
        label = RARITY_LABELS[rarity]
        color = RARITY_COLORS[rarity]
        cat   = CATEGORY_DISPLAY.get(card.get("category", ""), card.get("category", "Unknown").title())

        title = f"{badge} {card['name']}"
        if variant == "holo":
            title += "  ✨"
        elif variant == "ultra":
            title += "  💎"

        embed = discord.Embed(title=title, color=color)

        if card.get("description"):
            embed.description = card["description"]

        if card.get("flavor_text"):
            embed.add_field(name="\u200b", value=f"*{card['flavor_text']}*", inline=False)

        embed.add_field(name="Rarity",    value=label, inline=True)
        embed.add_field(name="Category",  value=cat,   inline=True)
        embed.add_field(name="Card No.",  value=f"#{card['id']:03d}", inline=True)

        image_url = ""
        if variant in ("holo", "ultra"):
            image_url = card.get("image_holo") or card.get("image_normal") or ""
        else:
            image_url = card.get("image_normal") or ""
        if image_url:
            embed.set_image(url=image_url)

        embed.set_footer(text=f"Card {index + 1} of {CARDS_PER_PACK}  •  {label}")
        return embed

    def build_summary_embed(self) -> discord.Embed:
        best  = _best_rarity(self.pulls)
        embed = discord.Embed(
            title="🎴 Pack Opened!",
            description="Here's everything you pulled:",
            color=RARITY_COLORS[best],
        )
        for pull in self.pulls:
            card    = pull["card"]
            variant = pull["variant"]
            rarity  = TCGManager.effective_rarity(card, variant)
            badge   = RARITY_BADGES[rarity]
            label   = RARITY_LABELS[rarity]
            holo_tag = "  ✨" if variant == "holo" else ("  💎" if variant == "ultra" else "")
            embed.add_field(
                name=f"{badge} #{card['id']:03d} — {card['name']}{holo_tag}",
                value=label,
                inline=False,
            )
        embed.set_footer(text=f"Pack complete  •  {PACK_COST:,} BSB spent")
        return embed

    # ── Button ────────────────────────────────────────────────────────────

    @discord.ui.button(label="Next Card →", style=discord.ButtonStyle.primary)
    async def next_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ This isn't your pack!"),
                ephemeral=True,
            )

        async with self._lock:
            self.current_index += 1
            if self.current_index >= len(self.pulls):
                # All cards revealed — show summary
                self.stop()
                await safe_edit_interaction_message(
                    interaction, embed=self.build_summary_embed(), view=None
                )
            else:
                # Advance to next card; update button label on the final card
                if self.current_index == len(self.pulls) - 1:
                    button.label = "See Summary →"
                await safe_edit_interaction_message(
                    interaction, embed=self.build_card_embed(self.current_index), view=self
                )

    async def on_timeout(self):
        if self.message:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass


class CollectionView(discord.ui.View):
    """Paginated collection browser sorted rarest-first."""

    def __init__(
        self,
        tcg_cog: "TCG",
        ctx: commands.Context,
        collection: dict[str, int],
        page: int = 0,
    ):
        super().__init__(timeout=VIEW_TIMEOUT_MEDIUM)
        self.tcg_cog = tcg_cog
        self.ctx = ctx
        self.collection = collection
        self.page = page
        self.message: discord.Message | None = None

        self.entries = self._build_entries()
        self.total_pages = max(
            1,
            (len(self.entries) + _CARDS_PER_COLLECTION_PAGE - 1) // _CARDS_PER_COLLECTION_PAGE,
        )
        self._refresh_nav()

    def _build_entries(self) -> list[tuple[dict, str, int]]:
        mgr = self.tcg_cog.tcg_manager
        rarity_rank = {"ultra": 0, "holo": 1, "rare": 2, "uncommon": 3, "common": 4}
        entries: list[tuple[dict, str, int]] = []
        for key, count in self.collection.items():
            try:
                card_id_str, variant = key.rsplit("_", 1)
                card = mgr.get_card_by_id(int(card_id_str))
                if card:
                    entries.append((card, variant, count))
            except (ValueError, AttributeError):
                continue
        entries.sort(key=lambda e: (
            rarity_rank.get(TCGManager.effective_rarity(e[0], e[1]), 5),
            e[0]["id"],
        ))
        return entries

    def _refresh_nav(self):
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                if child.custom_id == "col_prev":
                    child.disabled = self.page == 0
                elif child.custom_id == "col_next":
                    child.disabled = self.page >= self.total_pages - 1

    def build_page_embed(self) -> discord.Embed:
        mgr     = self.tcg_cog.tcg_manager
        unique  = len(self.entries)
        total   = sum(c for _, _, c in self.entries)
        set_sz  = mgr.total_cards()

        embed = discord.Embed(
            title=f"🃏 {self.ctx.author.display_name}'s Collection",
            description=f"**{unique}** unique cards  •  **{total}** total  •  Set size: {set_sz}",
            color=0x3498DB,
        )

        start        = self.page * _CARDS_PER_COLLECTION_PAGE
        page_entries = self.entries[start : start + _CARDS_PER_COLLECTION_PAGE]

        for card, variant, count in page_entries:
            rarity   = TCGManager.effective_rarity(card, variant)
            badge    = RARITY_BADGES[rarity]
            label    = RARITY_LABELS[rarity]
            holo_tag = "  ✨" if variant == "holo" else ("  💎" if variant == "ultra" else "")
            name_str = f"{badge} #{card['id']:03d} — {card['name']}{holo_tag}"
            val_str  = label + (f"  ×{count}" if count > 1 else "")
            embed.add_field(name=name_str, value=val_str, inline=False)

        embed.set_footer(text=f"Page {self.page + 1} of {self.total_pages}")
        return embed

    @discord.ui.button(label="◀", style=discord.ButtonStyle.secondary, custom_id="col_prev")
    async def prev_page(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction, embed=build_status_embed("❌ Not your collection!"), ephemeral=True
            )
        self.page -= 1
        self._refresh_nav()
        await safe_edit_interaction_message(interaction, embed=self.build_page_embed(), view=self)

    @discord.ui.button(label="▶", style=discord.ButtonStyle.secondary, custom_id="col_next")
    async def next_page(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction, embed=build_status_embed("❌ Not your collection!"), ephemeral=True
            )
        self.page += 1
        self._refresh_nav()
        await safe_edit_interaction_message(interaction, embed=self.build_page_embed(), view=self)

    async def on_timeout(self):
        if self.message:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass


# ── Cog ───────────────────────────────────────────────────────────────────────

class TCG(commands.Cog):
    """Trading Card Game — open packs, collect cards, and browse your binder."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.tcg_manager = TCGManager()

    @property
    def lb(self):
        """Shortcut to the Leaderboard cog."""
        return self.bot.get_cog("Leaderboard")

    # ── !openpack ─────────────────────────────────────────────────────────

    @commands.command(name="openpack", aliases=["pack"])
    async def openpack(self, ctx: commands.Context):
        """Open a trading card pack for 500 BSB and receive 7 random cards."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "tcg"):
            return

        stats   = await lb.server_leaderboard.get_user_stats(ctx.author.id)
        balance = int(stats.get("currency", 0))

        embed = discord.Embed(
            title="🎴 Trading Card Pack",
            description=(
                f"Ready to rip into a fresh pack of **{CARDS_PER_PACK} cards**?\n\n"
                f"💰 Cost: **{PACK_COST:,} Bot Bucks**\n"
                f"👝 Your balance: **{balance:,} BSB**\n\n"
                "Each pack contains:\n"
                "• 4×  ⬜ Common\n"
                "• 2×  🟩 Uncommon\n"
                "• 1×  🟦 Rare or better  *(✨ 25% holo  •  💎 8% ultra)*"
            ),
            color=0x3498DB,
        )
        embed.set_footer(text=f"Set: {self.tcg_manager.total_cards()} cards  •  25 holo-eligible  •  10 ultra rare")

        view = PackSealedView(self, ctx)
        msg  = await ctx.send(embed=embed, view=view)
        view.message = msg

    # ── !mycards ──────────────────────────────────────────────────────────

    @commands.command(name="mycards", aliases=["collection", "binder", "tcg"])
    async def mycards(self, ctx: commands.Context, page: int = 1):
        """Browse your trading card collection. Optional page number."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return

        collection = self.tcg_manager.get_collection(ctx.author.id)
        if not collection:
            return await ctx.send(
                embed=build_status_embed(
                    "You don't have any cards yet! Use `!openpack` to get started.",
                    title="📭 Empty Collection",
                )
            )

        view = CollectionView(self, ctx, collection, page=max(0, page - 1))
        msg  = await ctx.send(embed=view.build_page_embed(), view=view)
        view.message = msg

    # ── !cardinfo ─────────────────────────────────────────────────────────

    @commands.command(name="cardinfo", aliases=["card"])
    async def cardinfo(self, ctx: commands.Context, *, query: str):
        """Look up a card by number or name.  Example: !cardinfo 42  or  !cardinfo Dragon"""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return

        card = None
        if query.strip().isdigit():
            card = self.tcg_manager.get_card_by_id(int(query.strip()))
        if not card:
            results = self.tcg_manager.search_cards(query)
            if not results:
                return await ctx.send(
                    embed=build_status_embed(f"❌ No card found matching **{query}**.")
                )
            card = results[0]

        # Ownership across all variants
        collection   = self.tcg_manager.get_collection(ctx.author.id)
        normal_count = collection.get(_card_key(card["id"], "normal"), 0)
        holo_count   = collection.get(_card_key(card["id"], "holo"),   0)
        ultra_count  = collection.get(_card_key(card["id"], "ultra"),  0)

        base_rarity    = card.get("base_rarity", "common")
        holo_variant   = card.get("holo_variant", "none")

        # Pick embed colour based on rarest version
        if holo_variant == "ultra":
            color = RARITY_COLORS["ultra"]
        elif holo_variant == "holo":
            color = RARITY_COLORS["holo"]
        else:
            color = RARITY_COLORS.get(base_rarity, 0x95A5A6)

        embed = discord.Embed(title=f"#{card['id']:03d} — {card['name']}", color=color)

        if card.get("description"):
            embed.description = card["description"]
        if card.get("flavor_text"):
            embed.add_field(name="\u200b", value=f"*{card['flavor_text']}*", inline=False)

        cat = CATEGORY_DISPLAY.get(card.get("category", ""), card.get("category", "Unknown").title())
        embed.add_field(name="Base Rarity", value=RARITY_LABELS.get(base_rarity, base_rarity.title()), inline=True)
        embed.add_field(name="Category",    value=cat, inline=True)

        if holo_variant == "ultra":
            special = "💎 Ultra Rare (unique art)"
        elif holo_variant == "holo":
            special = "✨ Holo version available"
        else:
            special = "None"
        embed.add_field(name="Special Variant", value=special, inline=True)

        owned_parts = []
        if normal_count:
            owned_parts.append(f"Normal ×{normal_count}")
        if holo_count:
            owned_parts.append(f"Holo ×{holo_count}")
        if ultra_count:
            owned_parts.append(f"Ultra ×{ultra_count}")
        embed.add_field(name="You Own", value=", ".join(owned_parts) or "Not owned", inline=False)

        if card.get("image_normal"):
            embed.set_image(url=card["image_normal"])

        await ctx.send(embed=embed)

    # ── !cardstats ────────────────────────────────────────────────────────

    @commands.command(name="cardstats", aliases=["tcgstats"])
    async def cardstats(self, ctx: commands.Context):
        """See a rarity breakdown of your trading card collection."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return

        collection = self.tcg_manager.get_collection(ctx.author.id)
        if not collection:
            return await ctx.send(
                embed=build_status_embed("You don't have any cards yet! Use `!openpack` to start.")
            )

        counts: dict[str, int] = {r: 0 for r in ("ultra", "holo", "rare", "uncommon", "common")}
        for key, qty in collection.items():
            try:
                card_id_str, variant = key.rsplit("_", 1)
                card = self.tcg_manager.get_card_by_id(int(card_id_str))
                if card:
                    rarity = TCGManager.effective_rarity(card, variant)
                    counts[rarity] = counts.get(rarity, 0) + qty
            except (ValueError, AttributeError):
                continue

        unique  = self.tcg_manager.get_unique_count(ctx.author.id)
        total   = self.tcg_manager.get_total_count(ctx.author.id)
        set_sz  = self.tcg_manager.total_cards()
        pct     = round(unique / set_sz * 100, 1) if set_sz else 0

        embed = discord.Embed(
            title=f"📊 {ctx.author.display_name}'s Card Stats",
            description=f"**{unique}** unique variants  •  **{total}** total cards",
            color=0x3498DB,
        )
        for rarity in ("ultra", "holo", "rare", "uncommon", "common"):
            embed.add_field(
                name=f"{RARITY_BADGES[rarity]} {RARITY_LABELS[rarity]}",
                value=str(counts.get(rarity, 0)),
                inline=True,
            )
        embed.set_footer(text=f"Set completion: {unique}/{set_sz} unique variants ({pct}%)")
        await ctx.send(embed=embed)


async def setup(bot: commands.Bot):
    await bot.add_cog(TCG(bot))
