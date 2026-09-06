import asyncio
import json
import logging
import os
import random
import time

import discord
from discord import app_commands
from discord.ext import commands

logger = logging.getLogger(__name__)

from utils.constants import VIEW_TIMEOUT_MEDIUM
from utils.RPGManager import RPGManager
from utils.rpg_stats import (
    ALL_STATS, STAT_EMOJIS, PERK_CATALOG,
    get_effective_stat, get_available_perks,
    apply_quest_reward_modifiers, apply_xp_modifiers, apply_trophy_sell_modifiers,
)
from utils.embed_helpers import build_status_embed
from utils.interaction_helpers import safe_edit_interaction_message, safe_send_interaction_message
from utils.ServerLeaderboard import (
    RAPID_SPAM_COOLDOWN_THRESHOLD,
    RAPID_SPAM_PENALTY_MULTIPLIER,
    RAPID_SPAM_PENALTY_DURATION_SECONDS,
)
from utils.quest_generator import generate_quest as _gen_quest, THEME_KEYS

RPG_PROGRESS_FILE = "data/rpg_progress.json"

# ---------------------------------------------------------------------------
# RPG Shop item catalog
# "usable" items are consumed during a quest for an in-run effect.
# "equipment" items are consumed on purchase and permanently raise a stat.
# Inventory keys are stored as  "rpg_<item_id>"  to avoid collisions with
# the main leaderboard shop.
# Quest item rewards (free-form LLM strings) are stored as "rpg_trophy_<name>"
# and can be sold for a flat 50 Bucks each.
# ---------------------------------------------------------------------------
RPG_SHOP_ITEMS = {
    "lockpick": {
        "name": "🔑 Lockpick",
        "cost": 300,
        "sell_value": 100,
        "description": "Use during a quest to bypass **one** stat-locked choice.",
        "type": "usable",
        "quest_effect": "bypass_lock",
    },
    "scroll_strength": {
        "name": "📜 Strength Scroll",
        "cost": 150,
        "sell_value": 50,
        "description": "Use during a quest to gain **+5 Strength** for that adventure.",
        "type": "usable",
        "quest_effect": "stat_boost",
        "stat": "strength",
        "amount": 5,
    },
    "scroll_agility": {
        "name": "📜 Agility Scroll",
        "cost": 150,
        "sell_value": 50,
        "description": "Use during a quest to gain **+5 Agility** for that adventure.",
        "type": "usable",
        "quest_effect": "stat_boost",
        "stat": "agility",
        "amount": 5,
    },
    "scroll_intelligence": {
        "name": "📜 Intelligence Scroll",
        "cost": 150,
        "sell_value": 50,
        "description": "Use during a quest to gain **+5 Intelligence** for that adventure.",
        "type": "usable",
        "quest_effect": "stat_boost",
        "stat": "intelligence",
        "amount": 5,
    },
    "lucky_charm": {
        "name": "🍀 Lucky Charm",
        "cost": 200,
        "sell_value": 75,
        "description": "Use during a quest to gain **+5 Luck** for that adventure.",
        "type": "usable",
        "quest_effect": "stat_boost",
        "stat": "luck",
        "amount": 5,
    },
    "iron_sword": {
        "name": "🗡️ Iron Sword",
        "cost": 500,
        "sell_value": 200,
        "description": "Permanently grants **+2 Strength** to your RPG character.",
        "type": "equipment",
        "stat": "strength",
        "amount": 2,
        "max_stack": 1,
    },
    "silver_boots": {
        "name": "👢 Silver Boots",
        "cost": 500,
        "sell_value": 200,
        "description": "Permanently grants **+2 Agility** to your RPG character.",
        "type": "equipment",
        "stat": "agility",
        "amount": 2,
        "max_stack": 1,
    },
    "tome_of_wisdom": {
        "name": "📖 Tome of Wisdom",
        "cost": 500,
        "sell_value": 200,
        "description": "Permanently grants **+2 Intelligence** to your RPG character.",
        "type": "equipment",
        "stat": "intelligence",
        "amount": 2,
        "max_stack": 1,
    },
    "rabbit_foot": {
        "name": "🐇 Rabbit's Foot",
        "cost": 500,
        "sell_value": 200,
        "description": "Permanently grants **+2 Luck** to your RPG character.",
        "type": "equipment",
        "stat": "luck",
        "amount": 2,
        "max_stack": 1,
    },
}

QUEST_TROPHY_SELL_VALUE = 50  # Bucks per trophy item won from a quest

_STAT_FLAVOR: dict[str, str] = {
    "strength": "⚔️ Your strength carried you.",
    "agility": "🏃 Your agility served you well.",
    "intelligence": "🧠 Your intelligence found the answer.",
    "luck": "🍀 Fortune favored you.",
    "degenerate": "😈 Your darker nature proved useful.",
}


# --- THE CYOA DISCORD UI VIEW ---
class QuestView(discord.ui.View):
    def __init__(self, cog, ctx, user_stats, quest_data, quest_id, current_node="start", is_random=False, inventory=None):
        super().__init__(timeout=VIEW_TIMEOUT_MEDIUM)
        self.cog = cog
        self.ctx = ctx
        self.user_stats = dict(user_stats)  # mutable copy — items can boost these in-run
        self.quest_data = quest_data
        self.quest_id = quest_id
        self.current_node = current_node
        self.is_random = is_random
        self.inventory = dict(inventory) if inventory else {}  # "rpg_<id>" -> count
        self._showing_bag = False        # toggles between quest view and bag view
        self._node_bypass = False        # True when a lockpick was used this node
        self._is_evil_path = False       # True if a degenerate-gated choice was made this quest
        self._last_stat_passed: str | None = None  # last stat gate cleared (for flavor text)
        self.build_buttons()

    # ---- helpers ----

    def _usable_items(self):
        """Return list of (item_id, item_data, count) for usable items in inventory."""
        result = []
        for inv_key, count in self.inventory.items():
            if count <= 0:
                continue
            item_id = inv_key[4:]  # strip "rpg_"
            item = RPG_SHOP_ITEMS.get(item_id)
            if item and item["type"] == "usable":
                result.append((item_id, item, count))
        return result

    # ---- button builders ----

    def build_buttons(self):
        self.clear_items()
        if self._showing_bag:
            self._build_bag_buttons()
        else:
            self._build_quest_buttons()

    def _build_quest_buttons(self):
        node_data = self.quest_data["nodes"][self.current_node]

        for choice in node_data.get("choices", []):
            req_stat = choice.get("req_stat")
            req_val = choice.get("req_val", 0)

            disabled = False
            label = choice["label"]
            if req_stat and req_stat != "null":
                user_val = self.user_stats.get(req_stat, 0)
                if user_val < req_val and not self._node_bypass:
                    disabled = True
                    suffix = f" 🔒 ({req_stat.title()} {req_val} req)"
                else:
                    suffix = " ✨"
                max_len = 80 - len(suffix)
                if len(label) > max_len:
                    label = label[:max_len - 1] + "…"
                label += suffix
            else:
                if len(label) > 80:
                    label = label[:79] + "…"

            btn = discord.ui.Button(
                label=label,
                style=discord.ButtonStyle.primary if not disabled else discord.ButtonStyle.secondary,
                disabled=disabled,
            )
            btn.callback = self.make_callback(choice["next_node"], req_stat=req_stat)
            self.add_item(btn)

        # Bag button — only shown when usable items are available
        usable = self._usable_items()
        if usable:
            total = sum(c for _, _, c in usable)
            bag_btn = discord.ui.Button(
                label=f"🎒 Bag ({total})",
                style=discord.ButtonStyle.secondary,
                row=4,
            )
            bag_btn.callback = self._open_bag_callback
            self.add_item(bag_btn)

    def _build_bag_buttons(self):
        usable = self._usable_items()
        for item_id, item, count in usable[:4]:  # max 4 item types visible
            btn = discord.ui.Button(
                label=f"Use {item['name']} (×{count})",
                style=discord.ButtonStyle.success,
            )
            btn.callback = self._make_use_item_callback(item_id, item)
            self.add_item(btn)

        back_btn = discord.ui.Button(
            label="↩ Back to Quest",
            style=discord.ButtonStyle.secondary,
            row=4,
        )
        back_btn.callback = self._close_bag_callback
        self.add_item(back_btn)

    # ---- callbacks ----

    async def _open_bag_callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ This isn't your adventure!"),
                ephemeral=True,
            )
        self._showing_bag = True
        self.build_buttons()
        usable = self._usable_items()
        embed = discord.Embed(
            title="🎒 Your Bag",
            description="Use an item to gain an advantage in your current adventure.",
            colour=discord.Colour.dark_gold(),
        )
        for _, item, count in usable:
            embed.add_field(name=f"{item['name']} × {count}", value=item["description"], inline=False)
        await safe_edit_interaction_message(interaction, embed=embed, view=self)

    async def _close_bag_callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("❌ This isn't your adventure!"),
                ephemeral=True,
            )
        self._showing_bag = False
        self.build_buttons()
        node_data = self.quest_data["nodes"][self.current_node]
        embed = discord.Embed(
            title=self.quest_data["title"],
            description=node_data["text"],
            colour=discord.Colour.green(),
        )
        await safe_edit_interaction_message(interaction, embed=embed, view=self)

    def _make_use_item_callback(self, item_id, item):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.ctx.author.id:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed("❌ This isn't your adventure!"),
                    ephemeral=True,
                )

            lb = self.cog.lb
            inv_key = f"rpg_{item_id}"

            # Consume from persistent inventory
            result = await lb.server_leaderboard.modify_inventory(self.ctx.author.id, inv_key, -1)
            if not result["success"]:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed("❌ You don't have that item!"),
                    ephemeral=True,
                )

            # Update local copy
            new_count = result["new_amount"]
            if new_count <= 0:
                self.inventory.pop(inv_key, None)
            else:
                self.inventory[inv_key] = new_count

            # Apply effect
            if item["quest_effect"] == "bypass_lock":
                self._node_bypass = True
                effect_text = "🔑 All stat-locked choices on this node are now accessible!"
            else:  # stat_boost
                stat = item["stat"]
                amount = item["amount"]
                self.user_stats[stat] = self.user_stats.get(stat, 0) + amount
                effect_text = f"📜 +{amount} {stat.title()} applied for this adventure! (Now: {self.user_stats[stat]})"

            # Return to quest view with effect notice
            self._showing_bag = False
            self.build_buttons()
            node_data = self.quest_data["nodes"][self.current_node]
            embed = discord.Embed(
                title=self.quest_data["title"],
                description=node_data["text"],
                colour=discord.Colour.green(),
            )
            embed.add_field(name=f"✅ {item['name']} Used!", value=effect_text, inline=False)
            await safe_edit_interaction_message(interaction, embed=embed, view=self)
        return callback

    def make_callback(self, next_node, req_stat: str | None = None):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.ctx.author.id:
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed("❌ This isn't your adventure!"),
                    ephemeral=True,
                )

            # Channel check on button interaction
            lb = self.cog.lb
            if not lb._is_allowed_text_channel(interaction.channel):
                return await safe_send_interaction_message(
                    interaction,
                    embed=build_status_embed("❌ Wrong channel."),
                    ephemeral=True,
                )

            # Track which stat gate was cleared (for flavor text) and evil path
            if req_stat and req_stat != "null":
                self._last_stat_passed = req_stat
            if req_stat == "degenerate":
                self._is_evil_path = True

            self._node_bypass = False  # bypass applies only to the node where it was used
            self.current_node = next_node
            if self.current_node not in self.quest_data["nodes"]:
                logger.error("Quest '%s' has dangling node reference: '%s'", self.quest_data.get("title", "?"), self.current_node)
                embed = discord.Embed(
                    title="⚠️ Quest Error",
                    description="This quest has a broken path. The adventure ends here.",
                    colour=discord.Colour.orange(),
                )
                for child in self.children:
                    child.disabled = True
                await safe_edit_interaction_message(interaction, embed=embed, view=self)
                self.stop()
                return
            node_data = self.quest_data["nodes"][self.current_node]

            # Check for quest completion (no more choices)
            if not node_data.get("choices"):
                await self.complete_quest(interaction, node_data)
            else:
                self.build_buttons()
                embed = discord.Embed(title=self.quest_data["title"], description=node_data["text"], colour=discord.Colour.green())
                await safe_edit_interaction_message(interaction, embed=embed, view=self)
        return callback

    async def complete_quest(self, interaction, node_data):
        lb = self.cog.lb
        xp = node_data.get("xp_reward", 0)
        item = node_data.get("item_reward", None)
        if item == "null":
            item = None

        game_key = "quest" if self.is_random else "rpgquest"
        is_punishment = xp < 0
        is_evil = self._is_evil_path

        # Load user perks for modifier calculations
        rpg_stats = await lb.server_leaderboard.get_rpg_stats(self.ctx.author.id)
        user_perks = rpg_stats.get("perks", [])

        # Mark quest as completed for this user (persistent) — only for named quests
        if not self.is_random:
            await self.cog._mark_quest_completed(self.ctx.author.id, self.quest_id)

        # Record game result — punishment endings count as losses
        await lb.server_leaderboard.record_game_result(self.ctx.author.id, game_key, not is_punishment)

        # Get balance for audit trail
        stats = await lb.server_leaderboard.get_user_stats(self.ctx.author.id)
        balance_before = stats.get("currency", 0)

        # Apply perk modifiers to the raw gold delta
        raw_abs = abs(xp)
        modified_abs = apply_quest_reward_modifiers(raw_abs, is_evil, is_punishment, user_perks)

        # Apply currency change. Clamp punishment so balance never goes negative.
        if xp > 0:
            actual_delta = modified_abs
            await lb.server_leaderboard.modify_currency(self.ctx.author.id, actual_delta)
        elif xp < 0:
            actual_delta = max(-modified_abs, -balance_before)
            if actual_delta != 0:
                await lb.server_leaderboard.modify_currency(self.ctx.author.id, actual_delta)
        else:
            actual_delta = 0
        balance_after = balance_before + actual_delta

        audit_outcome = f"{'loss' if is_punishment else 'win'}_{self.quest_id}_{self.current_node}"

        # Record audited transaction
        audit_result = await lb._record_audited_transaction(
            user_id=self.ctx.author.id,
            user_identity=lb._get_audit_identity(self.ctx.author),
            game_key=game_key,
            amount_delta=actual_delta,
            balance_before=balance_before,
            balance_after=balance_after,
            outcome=audit_outcome,
        )

        # Award RPG XP (apply quick_learner perk modifier)
        base_xp = max(abs(xp) // 10, 10) if is_punishment else max(xp, 10)
        rpg_xp_gained = apply_xp_modifiers(base_xp, user_perks)
        rpg_result = await lb.server_leaderboard.award_rpg_xp(self.ctx.author.id, rpg_xp_gained)

        # If obsessive perk active and evil path was taken, raise degenerate stat by 1
        if is_evil and "obsessive" in user_perks:
            await lb.server_leaderboard.modify_rpg_stat(self.ctx.author.id, "degenerate", 1)

        # Save item reward to inventory (LLM strings stored as trophy items)
        if item:
            trophy_key = f"rpg_{item.lower().replace(' ', '_')}"
            await lb.server_leaderboard.modify_inventory(self.ctx.author.id, trophy_key, 1)

        if is_punishment:
            embed = discord.Embed(title="💀 Quest Failed!", description=node_data["text"], colour=discord.Colour.red())
            reward_lines = f"💸 **{abs(actual_delta):,} Bucks** lost"
        else:
            embed = discord.Embed(title="🐉 Quest Complete!", description=node_data["text"], colour=discord.Colour.gold())
            reward_lines = f"⭐ **{actual_delta:,} Bucks** earned" if actual_delta > 0 else "No reward."
        if is_evil:
            reward_lines += " 😈"
        if item:
            display_item = item.replace("_", " ").title()
            reward_lines += f"\n📦 **{display_item}** added to your bag"
        reward_lines += f"\n🔮 **{rpg_xp_gained} RPG XP** gained"
        if self._last_stat_passed and self._last_stat_passed in _STAT_FLAVOR:
            reward_lines += f"\n*{_STAT_FLAVOR[self._last_stat_passed]}*"
        if rpg_result["leveled_up"]:
            levels = rpg_result.get("levels_gained", 1)
            new_level = rpg_result["new_level"]
            unspent = rpg_result.get("unspent_stat_points", 0)
            new_perk = rpg_result.get("perk_points", 0) > 0
            if levels > 1:
                reward_lines += f"\n\n🎉 **{levels}× LEVEL UP!** Now **Level {new_level}**!"
            else:
                reward_lines += f"\n\n🎉 **LEVEL UP!** Now **Level {new_level}**!"
            reward_lines += f"\n✨ **+{unspent} stat points** to allocate!"
            if new_perk:
                reward_lines += "\n🌟 **Perk point** earned — choose a new perk!"
        reward_lines += f"\n`XP: {rpg_result['xp']}/{rpg_result['xp_to_next']}`"
        embed.add_field(name="Outcome", value=reward_lines, inline=False)

        lb._append_rapid_gambling_warning(embed, audit_result["show_warning"])
        lb._append_audit_footer(embed, audit_result["audit_id"])

        # Track for combo bonus
        casino = self.cog.bot.get_cog('Casino')
        if casino:
            count, bonus = await casino.track_combo_external(self.ctx.author.id, game_key)
            if bonus > 0:
                await lb.server_leaderboard.modify_currency(self.ctx.author.id, bonus)
                embed.add_field(
                    name=f"🎯 Combo Bonus! ({count} games today)",
                    value=f"**+{bonus:,}** Bucks for playing different games!",
                    inline=False,
                )

        for child in self.children:
            child.disabled = True

        await safe_edit_interaction_message(interaction, embed=embed, view=self)
        self.stop()

        # If level-up granted points to allocate, send a follow-up skill tree message
        if rpg_result["leveled_up"] and (
            rpg_result.get("unspent_stat_points", 0) > 0 or rpg_result.get("perk_points", 0) > 0
        ):
            updated_rpg = rpg_result["rpg"]
            skill_view = SkillTreeView(self.cog, self.ctx, updated_rpg)
            skill_embed = discord.Embed(
                title="🌳 Skill Tree Available",
                description=(
                    f"You leveled up to **Level {rpg_result['new_level']}** and earned "
                    f"**{rpg_result.get('unspent_stat_points', 0)} stat point(s)** to allocate."
                    + ("\nYou also earned a **perk point**!" if rpg_result.get("perk_points", 0) > 0 else "")
                ),
                colour=discord.Colour.purple(),
            )
            await self.ctx.send(embed=skill_embed, view=skill_view)


# --- SKILL TREE VIEWS ---

class PerkSelectView(discord.ui.View):
    """Shows 3 random eligible perks for the user to pick one."""

    def __init__(self, cog, ctx, rpg_data: dict, offered_perks: list[str], parent_view=None):
        super().__init__(timeout=VIEW_TIMEOUT_MEDIUM)
        self.cog = cog
        self.ctx = ctx
        self.rpg_data = rpg_data
        self.offered_perks = offered_perks
        self.parent_view = parent_view
        self._build_buttons()

    def _build_buttons(self):
        self.clear_items()
        for i, perk_id in enumerate(self.offered_perks):
            pdata = PERK_CATALOG[perk_id]
            btn = discord.ui.Button(
                label=pdata["name"],
                style=discord.ButtonStyle.success,
                row=i,
            )
            btn.callback = self._make_perk_callback(perk_id, pdata)
            self.add_item(btn)
        back_btn = discord.ui.Button(label="↩ Back", style=discord.ButtonStyle.secondary, row=4)
        back_btn.callback = self._back_callback
        self.add_item(back_btn)

    def _build_embed(self) -> discord.Embed:
        embed = discord.Embed(
            title="🌟 Select a Perk",
            description="Choose one perk to unlock permanently. You cannot undo this choice.",
            colour=discord.Colour.gold(),
        )
        for perk_id in self.offered_perks:
            pdata = PERK_CATALOG[perk_id]
            embed.add_field(
                name=pdata["name"],
                value=f"_{pdata['description']}_\n*Requires Level {pdata['min_level']}*",
                inline=False,
            )
        return embed

    def _make_perk_callback(self, perk_id: str, pdata: dict):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.ctx.author.id:
                return await safe_send_interaction_message(
                    interaction, embed=build_status_embed("❌ This isn't your skill tree!"), ephemeral=True
                )
            lb = self.cog.lb
            result = await lb.server_leaderboard.unlock_perk(self.ctx.author.id, perk_id)
            if not result["success"]:
                return await safe_send_interaction_message(
                    interaction, embed=build_status_embed(f"❌ {result['reason']}"), ephemeral=True
                )
            self.rpg_data["perks"] = result["perks"]
            self.rpg_data["perk_points"] = max(0, self.rpg_data.get("perk_points", 1) - 1)
            if self.parent_view is not None:
                self.parent_view.rpg_data = self.rpg_data
                self.parent_view._build_buttons()
                embed = self.parent_view._build_embed()
                embed.add_field(name=f"✅ Perk Unlocked: {pdata['name']}", value=pdata["description"], inline=False)
                await safe_edit_interaction_message(interaction, embed=embed, view=self.parent_view)
            else:
                embed = discord.Embed(
                    title=f"✅ Perk Unlocked: {pdata['name']}",
                    description=pdata["description"],
                    colour=discord.Colour.gold(),
                )
                await safe_edit_interaction_message(interaction, embed=embed, view=None)
            self.stop()
        return callback

    async def _back_callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction, embed=build_status_embed("❌ This isn't your skill tree!"), ephemeral=True
            )
        if self.parent_view is not None:
            await safe_edit_interaction_message(
                interaction, embed=self.parent_view._build_embed(), view=self.parent_view
            )
        self.stop()


class SkillTreeView(discord.ui.View):
    """Interactive stat allocation and perk selection panel."""

    def __init__(self, cog, ctx, rpg_data: dict):
        super().__init__(timeout=VIEW_TIMEOUT_MEDIUM)
        self.cog = cog
        self.ctx = ctx
        self.rpg_data = dict(rpg_data)
        self._build_buttons()

    # ---- button construction ----

    def _build_buttons(self):
        self.clear_items()
        unspent = self.rpg_data.get("unspent_stat_points", 0)
        perk_points = self.rpg_data.get("perk_points", 0)

        # Row 0: STR AGI INT  |  Row 1: LCK DEGEN
        stat_rows = [
            [("strength", "⚔️ STR"), ("agility", "🏃 AGI"), ("intelligence", "🧠 INT")],
            [("luck", "🍀 LCK"), ("degenerate", "😈 DEGEN")],
        ]
        for row_idx, row_stats in enumerate(stat_rows):
            for stat_key, label in row_stats:
                btn = discord.ui.Button(
                    label=f"{label} +1",
                    style=discord.ButtonStyle.danger if stat_key == "degenerate" else discord.ButtonStyle.primary,
                    disabled=unspent <= 0,
                    row=row_idx,
                )
                btn.callback = self._make_stat_callback(stat_key)
                self.add_item(btn)

        if perk_points > 0:
            perk_btn = discord.ui.Button(
                label=f"🌟 Select Perk ({perk_points})",
                style=discord.ButtonStyle.success,
                row=2,
            )
            perk_btn.callback = self._open_perk_select
            self.add_item(perk_btn)

        done_btn = discord.ui.Button(label="✅ Done", style=discord.ButtonStyle.secondary, row=4)
        done_btn.callback = self._done_callback
        self.add_item(done_btn)

    # ---- embed ----

    def _build_embed(self) -> discord.Embed:
        perks = self.rpg_data.get("perks", [])
        level = self.rpg_data.get("level", 1)
        xp = self.rpg_data.get("xp", 0)
        xp_to_next = level * 100
        unspent = self.rpg_data.get("unspent_stat_points", 0)
        perk_points = self.rpg_data.get("perk_points", 0)

        embed = discord.Embed(title=f"🌳 Skill Tree — Level {level}", colour=discord.Colour.purple())

        stats_lines = []
        for stat in ALL_STATS:
            base = self.rpg_data.get(stat, 0)
            effective = get_effective_stat(self.rpg_data, stat, perks)
            emoji = STAT_EMOJIS[stat]
            if effective != base:
                stats_lines.append(f"{emoji} **{stat.title()}**: {base} *(+{effective - base} perks → **{effective}**)*")
            else:
                stats_lines.append(f"{emoji} **{stat.title()}**: **{base}**")
        embed.add_field(name="📊 Stats", value="\n".join(stats_lines), inline=False)

        progress_bar = "█" * int(min(xp / xp_to_next, 1.0) * 10) + "░" * (10 - int(min(xp / xp_to_next, 1.0) * 10))
        embed.add_field(name="📈 Progress", value=f"`{progress_bar}` {xp}/{xp_to_next} XP", inline=True)

        if unspent > 0:
            embed.add_field(name="✨ Unspent Points", value=f"**{unspent}** to spend", inline=True)
        if perk_points > 0:
            embed.add_field(name="🌟 Perk Points", value=f"**{perk_points}** available", inline=True)

        if perks:
            perk_lines = [PERK_CATALOG[pid]["name"] for pid in perks if pid in PERK_CATALOG]
            embed.add_field(name="🎯 Active Perks", value="\n".join(perk_lines) or "—", inline=False)

        embed.set_footer(text="Points never expire — use !skilltree any time to continue allocating")
        return embed

    # ---- callbacks ----

    def _make_stat_callback(self, stat: str):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.ctx.author.id:
                return await safe_send_interaction_message(
                    interaction, embed=build_status_embed("❌ This isn't your skill tree!"), ephemeral=True
                )
            lb = self.cog.lb
            result = await lb.server_leaderboard.spend_stat_point(self.ctx.author.id, stat)
            if not result["success"]:
                return await safe_send_interaction_message(
                    interaction, embed=build_status_embed(f"❌ {result['reason']}"), ephemeral=True
                )
            self.rpg_data[stat] = result["new_value"]
            self.rpg_data["unspent_stat_points"] = result["remaining_points"]
            self._build_buttons()
            await safe_edit_interaction_message(interaction, embed=self._build_embed(), view=self)
        return callback

    async def _open_perk_select(self, interaction: discord.Interaction):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction, embed=build_status_embed("❌ This isn't your skill tree!"), ephemeral=True
            )
        level = self.rpg_data.get("level", 1)
        owned = self.rpg_data.get("perks", [])
        available = get_available_perks(level, owned)
        if not available:
            return await safe_send_interaction_message(
                interaction,
                embed=build_status_embed("No new perks are available at your current level yet."),
                ephemeral=True,
            )
        offered = random.sample(available, min(3, len(available)))
        perk_view = PerkSelectView(self.cog, self.ctx, self.rpg_data, offered, parent_view=self)
        await safe_edit_interaction_message(interaction, embed=perk_view._build_embed(), view=perk_view)

    async def _done_callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.ctx.author.id:
            return await safe_send_interaction_message(
                interaction, embed=build_status_embed("❌ This isn't your skill tree!"), ephemeral=True
            )
        for child in self.children:
            child.disabled = True
        embed = self._build_embed()
        embed.set_footer(text="Skill tree closed · !skilltree to reopen")
        await safe_edit_interaction_message(interaction, embed=embed, view=self)
        self.stop()


# --- THE COMMAND COG ---
class RPG(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.rpg_manager = RPGManager()
        self.quest_file = "data/quests.json"
        self._progress_lock = asyncio.Lock()
        self._rng = random.Random()

        # Load quests safely on startup
        if os.path.exists(self.quest_file):
            with open(self.quest_file, "r", encoding="utf-8") as f:
                self.quests = json.load(f)
        else:
            self.quests = {}

        # Load persistent quest completion progress
        if os.path.exists(RPG_PROGRESS_FILE):
            with open(RPG_PROGRESS_FILE, "r", encoding="utf-8") as f:
                self._progress = json.load(f)
        else:
            self._progress = {}

        # Lock to protect quests dict + file writes from concurrent generation requests
        self._quest_gen_lock = asyncio.Lock()

    @commands.Cog.listener()
    async def on_ready(self):
        if self.bot.get_cog('Leaderboard') is None:
            logger.error(
                "%s cog requires Leaderboard cog but it is not loaded. "
                "Commands will not function correctly.",
                self.__class__.__name__,
            )

    async def cog_check(self, ctx):
        lb = self.bot.get_cog("Leaderboard")
        if lb and lb._is_high_roller_channel(ctx.channel):
            await lb._send_response(ctx, "❌ This command is not available in the **High Roller Club**. This channel is for high-stakes gambling only!")
            return False
        return True

    @property
    def lb(self):
        """Shortcut to the Leaderboard cog to access the existing economy."""
        return self.bot.get_cog('Leaderboard')

    # ---------------------------------------------------------
    # PROGRESS TRACKING
    # ---------------------------------------------------------

    async def _mark_quest_completed(self, user_id: int, quest_id: str):
        """Mark a quest as completed for a user. Persists to disk."""
        async with self._progress_lock:
            key = str(user_id)
            if key not in self._progress:
                self._progress[key] = []
            if quest_id not in self._progress[key]:
                self._progress[key].append(quest_id)
            self._save_progress()

    def _has_completed_quest(self, user_id: int, quest_id: str) -> bool:
        """Check if a user has already completed a specific quest."""
        key = str(user_id)
        return quest_id in self._progress.get(key, [])

    def _save_progress(self):
        os.makedirs(os.path.dirname(RPG_PROGRESS_FILE), exist_ok=True)
        temp_path = RPG_PROGRESS_FILE + ".tmp"
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump(self._progress, f, indent=2)
        os.replace(temp_path, RPG_PROGRESS_FILE)

    # ---------------------------------------------------------
    # PLAYER COMMANDS
    # ---------------------------------------------------------

    @commands.hybrid_command(name='quest', aliases=['qs', 'adventure', 'sq', 'startquest'])
    @app_commands.describe(args="Quest ID to start a custom quest, 'help', 'available', or leave blank for a random quest")
    async def quest(self, ctx, *, args: str = None):
        """Unified quest command. No args = random quest. Use a quest ID for custom quests."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return

        # Parse sub-command / quest ID from args
        sub = args.strip().lower() if args else None

        # --- !quest help ---
        if sub == "help":
            p = ctx.clean_prefix
            embed = discord.Embed(title="🐉 Quest Help", colour=discord.Colour.blurple())
            embed.description = (
                f"**`{p}quest`** — Generate a random adventure (45-min cooldown)\n"
                f"**`{p}quest <quest_id>`** — Play a custom quest by ID\n"
                f"**`{p}quest available`** — List all available custom quests\n"
                f"**`{p}quest help`** — Show this help message\n\n"
                f"**`{p}skilltree`** — Allocate stat points and select perks after leveling up\n"
                f"**Aliases:** `quest`, `qs`, `adventure`, `sq`, `startquest`\n\n"
                "💰 Good endings: +500–1000 Bucks · 💀 Bad endings: –200–500 Bucks\n"
                "⏱ Random quests have a 45-minute cooldown. Custom quests can be played once each."
            )
            return await lb._send_response(ctx, embed=embed)

        # --- !quest available ---
        if sub == "available":
            if not await lb._check_game_enabled(ctx, "rpgquest"):
                return
            valid_quests = ", ".join(f"`{q}`" for q in self.quests.keys()) if self.quests else "None yet!"
            embed = discord.Embed(
                title="🐉 Available Quests",
                description=f"Use `{ctx.clean_prefix}quest <quest_id>` to begin.\n\n{valid_quests}",
                colour=discord.Colour.blurple(),
            )
            return await lb._send_response(ctx, embed=embed)

        # --- !quest <quest_id> (custom quest) ---
        if sub and sub in self.quests:
            if not await lb._check_game_enabled(ctx, "rpgquest"):
                return
            return await self._start_named_quest(ctx, sub)

        # --- !quest (random quest) — also fallback for unknown sub-commands ---
        if not await lb._check_game_enabled(ctx, "quest"):
            return

        # If they typed something that isn't a valid quest ID or sub-command, let them know
        if sub is not None:
            return await lb._send_response(
                ctx,
                f"❌ Unknown quest ID `{sub}`. Use `{ctx.clean_prefix}quest available` to see custom quests, "
                f"or `{ctx.clean_prefix}quest` with no arguments for a random adventure.",
            )

        await self._start_random_quest(ctx)

    async def _start_named_quest(self, ctx, quest_id: str):
        """Start a named/custom quest by ID."""
        lb = self.lb

        # Check if user already completed this quest
        if self._has_completed_quest(ctx.author.id, quest_id):
            spam_penalty_applied = await lb._check_and_maybe_apply_spam_penalty(ctx.author.id)

            stats = await lb.server_leaderboard.get_user_stats(ctx.author.id)
            balance = stats.get("currency", 0)

            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="rpgquest",
                amount_delta=0,
                balance_before=balance,
                balance_after=balance,
                outcome="cooldown_no_outcome",
            )

            embed = discord.Embed(
                title="🐉 Quest Already Completed",
                description=(
                    f"You have already completed **{self.quests[quest_id]['title']}**.\n"
                    f"Rewards were already issued — no additional rewards given."
                ),
                colour=discord.Colour.orange(),
            )
            if spam_penalty_applied:
                embed.add_field(
                    name="⚠️ Spam Penalty Applied!",
                    value=(
                        f"You hit the cooldown **{RAPID_SPAM_COOLDOWN_THRESHOLD}** times in under a minute.\n"
                        f"Your winnings are reduced to **{int(RAPID_SPAM_PENALTY_MULTIPLIER * 100)}%** "
                        f"for the next **{RAPID_SPAM_PENALTY_DURATION_SECONDS // 60} minutes**."
                    ),
                    inline=False,
                )
            lb._append_rapid_gambling_warning(embed, audit_result["show_warning"])
            lb._append_audit_footer(embed, audit_result["audit_id"])
            return await lb._send_response(ctx, embed=embed)

        # Fetch the user's real RPG stats and inventory
        rpg_stats = await lb.server_leaderboard.get_rpg_stats(ctx.author.id)
        user_stats = {
            "strength": rpg_stats.get("strength", 5),
            "agility": rpg_stats.get("agility", 5),
            "intelligence": rpg_stats.get("intelligence", 5),
            "luck": rpg_stats.get("luck", 5),
            "degenerate": rpg_stats.get("degenerate", 0),
        }
        full_stats = await lb.server_leaderboard.get_user_stats(ctx.author.id)
        rpg_inventory = {k: v for k, v in full_stats["inventory"].items() if k.startswith("rpg_")}
        quest_data = self.quests[quest_id]

        view = QuestView(self, ctx, user_stats, quest_data, quest_id, inventory=rpg_inventory)
        embed = discord.Embed(
            title=quest_data["title"],
            description=quest_data["nodes"]["start"]["text"],
            colour=discord.Colour.blurple()
        )
        await lb._send_response(ctx, embed=embed, view=view)

    async def _start_random_quest(self, ctx):
        """Generate and start a random quest using the static procedural engine."""
        lb = self.lb

        # Check cooldown (social tier reduces it)
        from utils.ServerLeaderboard import get_social_tier
        user_stats = await lb.server_leaderboard.get_user_stats(ctx.author.id)
        tier = get_social_tier(user_stats["social_score"])
        cooldown_result = await lb.server_leaderboard.check_and_set_quest_cooldown(
            ctx.author.id, cooldown_reduction=tier["cooldown_reduction"],
        )
        if cooldown_result["on_cooldown"]:
            spam_penalty_applied = await lb._check_and_maybe_apply_spam_penalty(ctx.author.id)
            rem = int(cooldown_result["remaining_seconds"])
            minutes, seconds = divmod(rem, 60)
            embed = discord.Embed(title="🛡️ Resting...", colour=discord.Colour.orange())
            embed.description = (
                "You are still recovering from your last adventure.\n"
                f"Your stamina will be restored in **{minutes}m {seconds}s**."
            )
            if spam_penalty_applied:
                embed.add_field(
                    name="⚠️ Spam Penalty Applied!",
                    value=(
                        f"You hit the cooldown **{RAPID_SPAM_COOLDOWN_THRESHOLD}** times in under a minute.\n"
                        f"Your winnings are reduced to **{int(RAPID_SPAM_PENALTY_MULTIPLIER * 100)}%** "
                        f"for the next **{RAPID_SPAM_PENALTY_DURATION_SECONDS // 60} minutes**."
                    ),
                    inline=False,
                )
            stats = await lb.server_leaderboard.get_user_stats(ctx.author.id)
            balance = stats.get("currency", 0)
            audit_result = await lb._record_audited_transaction(
                user_id=ctx.author.id,
                user_identity=lb._get_audit_identity(ctx.author),
                game_key="quest",
                amount_delta=0,
                balance_before=balance,
                balance_after=balance,
                outcome="cooldown_no_outcome",
            )
            lb._append_rapid_gambling_warning(embed, audit_result["show_warning"])
            lb._append_audit_footer(embed, audit_result["audit_id"])
            return await lb._send_response(ctx, embed=embed)

        quest_id = f"auto_{ctx.author.id}_{int(time.time())}"
        quest_raw = _gen_quest(quest_id, rng=self._rng)
        quest_data = quest_raw[quest_id]

        rpg_stats = await lb.server_leaderboard.get_rpg_stats(ctx.author.id)
        user_stats = {
            "strength": rpg_stats.get("strength", 5),
            "agility": rpg_stats.get("agility", 5),
            "intelligence": rpg_stats.get("intelligence", 5),
            "luck": rpg_stats.get("luck", 5),
            "degenerate": rpg_stats.get("degenerate", 0),
        }
        full_stats = await lb.server_leaderboard.get_user_stats(ctx.author.id)
        rpg_inventory = {k: v for k, v in full_stats["inventory"].items() if k.startswith("rpg_")}

        view = QuestView(self, ctx, user_stats, quest_data, quest_id, is_random=True, inventory=rpg_inventory)
        embed = discord.Embed(
            title=quest_data.get("title", "⚔️ A New Adventure"),
            description=quest_data["nodes"]["start"]["text"],
            colour=discord.Colour.blurple(),
        )
        embed.set_footer(text="💰 Good endings: +500–1000 Bucks · 💀 Bad endings: –200–500 Bucks · ⏱ 45-minute cooldown")
        await lb._send_response(ctx, embed=embed, view=view)

    @commands.hybrid_group(invoke_without_command=True)
    async def rpgshop(self, ctx):
        """Browse the RPG item shop."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "rpgshop"):
            return

        p = ctx.clean_prefix
        embed = discord.Embed(
            title="🛒 RPG Shop",
            description=(
                f"`{p}rpgshop buy <item_id> [qty]` · `{p}rpgshop sell <item_id> [qty]` · `{p}rpgshop sellall`\n"
                f"`{p}rpginventory` to see what you own."
            ),
            colour=discord.Colour.dark_purple(),
        )

        usable_lines = []
        equip_lines = []
        for item_id, item in RPG_SHOP_ITEMS.items():
            line = f"`{item_id}` — {item['name']} · **{item['cost']:,} Bucks**\n  _{item['description']}_"
            if item["type"] == "usable":
                usable_lines.append(line)
            else:
                equip_lines.append(line)

        if usable_lines:
            embed.add_field(name="🧪 Usable (consumed during a quest)", value="\n".join(usable_lines), inline=False)
        if equip_lines:
            embed.add_field(name="⚔️ Equipment (permanent stat boost, 1 per type)", value="\n".join(equip_lines), inline=False)

        embed.set_footer(text="Quest trophy items won from adventures can be sold for 50 Bucks each.")
        await lb._send_response(ctx, embed=embed)

    @rpgshop.command(name="buy")
    @app_commands.describe(item_id="Item ID from the shop listing", quantity="How many to buy (default 1)")
    async def buy_item(self, ctx, item_id: str, quantity: int = 1):
        """Purchase an RPG item from the shop."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "rpgshop"):
            return

        item_id = item_id.lower().replace(" ", "_")
        if item_id not in RPG_SHOP_ITEMS:
            valid = ", ".join(f"`{k}`" for k in RPG_SHOP_ITEMS)
            return await lb._send_response(ctx, f"❌ Unknown item `{item_id}`. Available: {valid}")

        item = RPG_SHOP_ITEMS[item_id]
        inv_key = f"rpg_{item_id}"
        quantity = max(1, quantity)

        # Equipment: only one of each allowed
        if item["type"] == "equipment":
            full_stats = await lb.server_leaderboard.get_user_stats(ctx.author.id)
            if full_stats["inventory"].get(inv_key, 0) >= 1:
                return await lb._send_response(ctx, f"❌ You already own **{item['name']}**. Each equipment piece can only be held once.")
            quantity = 1

        total_cost = item["cost"] * quantity
        full_stats = await lb.server_leaderboard.get_user_stats(ctx.author.id)
        balance = full_stats.get("currency", 0)

        if balance < total_cost:
            return await lb._send_response(
                ctx,
                f"❌ You need **{total_cost:,} Bucks** but only have **{balance:,}**."
            )

        await lb.server_leaderboard.modify_currency(ctx.author.id, -total_cost)
        await lb.server_leaderboard.modify_inventory(ctx.author.id, inv_key, quantity)

        embed = discord.Embed(title="🛒 Purchase Successful!", colour=discord.Colour.green())
        embed.add_field(name="Item", value=f"{item['name']} × {quantity}", inline=True)
        embed.add_field(name="Cost", value=f"{total_cost:,} Bucks", inline=True)
        embed.add_field(name="Balance", value=f"{balance - total_cost:,} Bucks", inline=True)

        # Equipment: apply permanent stat boost immediately
        if item["type"] == "equipment":
            stat_result = await lb.server_leaderboard.modify_rpg_stat(ctx.author.id, item["stat"], item["amount"])
            embed.add_field(
                name="✨ Stat Applied",
                value=f"+{item['amount']} {item['stat'].title()} permanently! (Now: {stat_result['new_value']})",
                inline=False,
            )
        else:
            embed.set_footer(text="Use this item during a quest from the 🎒 Bag button.")

        await lb._send_response(ctx, embed=embed)

    @rpgshop.command(name="sell")
    @app_commands.describe(item_id="Item ID or trophy name to sell", quantity="How many to sell (default 1)")
    async def sell_item(self, ctx, item_id: str, quantity: int = 1):
        """Sell an RPG item or quest trophy from your inventory."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "rpgshop"):
            return

        item_id = item_id.lower().replace(" ", "_")
        inv_key = f"rpg_{item_id}"
        quantity = max(1, quantity)

        full_stats = await lb.server_leaderboard.get_user_stats(ctx.author.id)
        owned = full_stats["inventory"].get(inv_key, 0)

        if owned == 0:
            return await lb._send_response(ctx, f"❌ You don't have any `{item_id}` to sell.")

        actual_qty = min(quantity, owned)
        shop_item = RPG_SHOP_ITEMS.get(item_id)

        if shop_item:
            # Equipment grants a permanent stat boost on purchase. Allowing a
            # sell-back refund here created an exploit: buy sword → +2 STR
            # permanently → sell sword → inventory clears → buy sword again →
            # +2 STR STACKS on top. Repeat for arbitrary stat gain at ~300
            # Bucks per +2. Equipment is listed as "permanent" in the shop UI
            # (1 per type), so the fix is to reject equipment sales outright.
            # Affects BALANCE_PLAN S13.
            if shop_item.get("type") == "equipment":
                return await lb._send_response(
                    ctx,
                    f"❌ **{shop_item['name']}** is permanent equipment and "
                    "cannot be sold back. (The stat boost is already applied "
                    "to your character.)"
                )
            sell_value = shop_item["sell_value"] * actual_qty
            display_name = shop_item["name"]
        else:
            # Quest trophy — flat rate with scavenger perk modifier
            rpg_stats = await lb.server_leaderboard.get_rpg_stats(ctx.author.id)
            user_perks = rpg_stats.get("perks", [])
            unit_value = apply_trophy_sell_modifiers(QUEST_TROPHY_SELL_VALUE, user_perks)
            sell_value = unit_value * actual_qty
            display_name = f"📦 {item_id.replace('_', ' ').title()}"

        # Atomically remove from inventory — checks ownership inside the lock
        inv_result = await lb.server_leaderboard.modify_inventory(ctx.author.id, inv_key, -actual_qty)
        if not inv_result["success"]:
            return await lb._send_response(ctx, f"❌ You don't have enough `{item_id}` to sell.")

        await lb.server_leaderboard.modify_currency(ctx.author.id, sell_value)

        # Re-read balance for accurate display
        updated_stats = await lb.server_leaderboard.get_user_stats(ctx.author.id)
        new_balance = updated_stats.get("currency", 0)

        embed = discord.Embed(title="💰 Item Sold!", colour=discord.Colour.gold())
        embed.add_field(name="Item", value=f"{display_name} × {actual_qty}", inline=True)
        embed.add_field(name="Received", value=f"{sell_value:,} Bucks", inline=True)
        embed.add_field(name="Balance", value=f"{new_balance:,} Bucks", inline=True)
        await lb._send_response(ctx, embed=embed)

    @rpgshop.command(name="sellall")
    async def sell_all_items(self, ctx):
        """Sell all sellable RPG items in your inventory at once."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "rpgshop"):
            return

        full_stats = await lb.server_leaderboard.get_user_stats(ctx.author.id)
        rpg_items = {k: v for k, v in full_stats["inventory"].items() if k.startswith("rpg_") and v > 0}

        if not rpg_items:
            return await lb._send_response(ctx, "❌ Your RPG inventory is empty — nothing to sell.")

        # Load perks once for trophy modifier
        rpg_stats = await lb.server_leaderboard.get_rpg_stats(ctx.author.id)
        user_perks = rpg_stats.get("perks", [])
        trophy_unit_value = apply_trophy_sell_modifiers(QUEST_TROPHY_SELL_VALUE, user_perks)

        total_bucks = 0
        sold_lines = []
        skipped_lines = []

        for inv_key, count in sorted(rpg_items.items()):
            item_id = inv_key[4:]  # strip "rpg_"
            shop_item = RPG_SHOP_ITEMS.get(item_id)

            if shop_item:
                if shop_item["type"] == "equipment":
                    skipped_lines.append(f"{shop_item['name']} *(permanent — cannot sell)*")
                    continue
                line_value = shop_item["sell_value"] * count
                total_bucks += line_value
                sold_lines.append(f"{shop_item['name']} × {count} → **{line_value:,} Bucks**")
            else:
                # Quest trophy
                line_value = trophy_unit_value * count
                total_bucks += line_value
                display = item_id.replace("_", " ").title()
                sold_lines.append(f"📦 {display} × {count} → **{line_value:,} Bucks**")

        if not sold_lines:
            skip_text = "\n".join(skipped_lines) if skipped_lines else "—"
            return await lb._send_response(
                ctx,
                embed=discord.Embed(
                    title="💼 Nothing to Sell",
                    description=f"All your RPG items are permanent equipment and cannot be sold.\n\n{skip_text}",
                    colour=discord.Colour.orange(),
                ),
            )

        # Remove all sellable items from inventory
        for inv_key, count in sorted(rpg_items.items()):
            item_id = inv_key[4:]
            shop_item = RPG_SHOP_ITEMS.get(item_id)
            if shop_item and shop_item["type"] == "equipment":
                continue
            await lb.server_leaderboard.modify_inventory(ctx.author.id, inv_key, -count)

        await lb.server_leaderboard.modify_currency(ctx.author.id, total_bucks)

        updated = await lb.server_leaderboard.get_user_stats(ctx.author.id)
        new_balance = updated.get("currency", 0)

        embed = discord.Embed(title="💰 Sold Everything!", colour=discord.Colour.gold())
        embed.add_field(name="Items Sold", value="\n".join(sold_lines), inline=False)
        if skipped_lines:
            embed.add_field(name="Kept (Equipment)", value="\n".join(skipped_lines), inline=False)
        embed.add_field(name="Total Received", value=f"**{total_bucks:,} Bucks**", inline=True)
        embed.add_field(name="New Balance", value=f"**{new_balance:,} Bucks**", inline=True)
        if "scavenger" in user_perks and any(
            inv_key[4:] not in RPG_SHOP_ITEMS for inv_key in rpg_items
        ):
            embed.set_footer(text="🗑️ Scavenger perk applied — trophies sold at 2× value.")
        await lb._send_response(ctx, embed=embed)

    # NOTE: rpgstats/rpgprofile/charstats are now aliases of the unified
    # !rank command in the Leaderboard cog, which includes RPG stats.

    @commands.hybrid_command(name="rpginventory", aliases=["rpginv", "rpgbag"])
    async def rpg_inventory(self, ctx):
        """View your RPG item inventory."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return

        full_stats = await lb.server_leaderboard.get_user_stats(ctx.author.id)
        rpg_items = {k: v for k, v in full_stats["inventory"].items() if k.startswith("rpg_")}

        embed = discord.Embed(
            title=f"🎒 {ctx.author.display_name}'s RPG Bag",
            colour=discord.Colour.dark_gold(),
        )

        if not rpg_items:
            embed.description = f"Your bag is empty.\nBuy items with `{ctx.clean_prefix}rpgshop`."
        else:
            usable_lines = []
            equip_lines = []
            trophy_lines = []

            for inv_key, count in sorted(rpg_items.items()):
                item_id = inv_key[4:]  # strip "rpg_"
                shop_item = RPG_SHOP_ITEMS.get(item_id)
                if shop_item:
                    if shop_item["type"] == "usable":
                        usable_lines.append(
                            f"{shop_item['name']} × **{count}** — _{shop_item['description']}_"
                        )
                    else:
                        equip_lines.append(
                            f"{shop_item['name']} ✓ — _{shop_item['description']}_"
                        )
                else:
                    display = item_id.replace("_", " ").title()
                    trophy_lines.append(f"📦 {display} × **{count}** — _Sell for {QUEST_TROPHY_SELL_VALUE} Bucks each_")

            if usable_lines:
                embed.add_field(name="🧪 Usable", value="\n".join(usable_lines), inline=False)
            if equip_lines:
                embed.add_field(name="⚔️ Equipment (equipped)", value="\n".join(equip_lines), inline=False)
            if trophy_lines:
                embed.add_field(name="🏆 Quest Trophies", value="\n".join(trophy_lines), inline=False)

        p = ctx.clean_prefix
        embed.set_footer(text=f"Usable items activate during a quest · {p}rpgshop to buy · {p}rpgshop sell <id> to sell · {p}rpgshop sellall to sell everything")
        await lb._send_response(ctx, embed=embed)

    @commands.command(name="skilltree", aliases=["st", "allocate", "skills", "perks"])
    async def skill_tree(self, ctx):
        """View your RPG skill tree and allocate unspent stat and perk points."""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        rpg_data = await lb.server_leaderboard.get_rpg_stats(ctx.author.id)
        view = SkillTreeView(self, ctx, rpg_data)
        await lb._send_response(ctx, embed=view._build_embed(), view=view)

    # ---------------------------------------------------------
    # ADMIN COMMANDS
    # ---------------------------------------------------------

    @commands.hybrid_command(name="resetquestcd", aliases=["rqcd"])
    @app_commands.describe(member="User whose quest cooldown to reset (defaults to yourself)")
    async def reset_quest_cd(self, ctx, member: discord.Member = None):
        """Reset a user's random quest cooldown. (Admin Only)"""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not lb._is_admin_user(ctx.author.id):
            return await lb._send_response(ctx, "❌ This command is restricted to bot admins.")

        target = member or ctx.author
        await lb.server_leaderboard.reset_quest_cooldown(target.id)
        await lb._send_response(ctx, f"✅ Quest cooldown cleared for **{target.display_name}**. They can use `!quest` immediately.")

    @commands.hybrid_command(name="generatequest", aliases=["gq"])
    @app_commands.describe(quest_id="Unique ID for the new quest", theme="Optional theme key (dungeon/forest/city/tavern/sea/mountain/wasteland/castle)")
    async def generate_quest_cmd(self, ctx, quest_id: str, *, theme: str = None):
        """Generate a new CYOA quest using the static engine. (Admin Only)"""
        lb = self.lb
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not lb._is_admin_user(ctx.author.id):
            return await lb._send_response(ctx, "❌ This command is restricted to bot admins.")
        if not await lb._check_game_enabled(ctx, "rpgquest"):
            return

        if quest_id in self.quests:
            return await lb._send_response(ctx, f"❌ A quest with the ID `{quest_id}` already exists!")

        theme_key = theme.lower().strip() if theme else None
        if theme_key and theme_key not in THEME_KEYS:
            valid = ", ".join(f"`{k}`" for k in THEME_KEYS)
            return await lb._send_response(ctx, f"❌ Unknown theme `{theme_key}`. Valid: {valid}")

        quest_raw = _gen_quest(quest_id, theme_key=theme_key, rng=self._rng)
        quest_data = quest_raw[quest_id]

        async with self._quest_gen_lock:
            self.quests.update(quest_raw)
            os.makedirs(os.path.dirname(self.quest_file), exist_ok=True)
            with open(self.quest_file, "w", encoding="utf-8") as f:
                json.dump(self.quests, f, indent=2)

        stats = await lb.server_leaderboard.get_user_stats(ctx.author.id)
        balance = stats.get("currency", 0)
        audit_result = await lb._record_audited_transaction(
            user_id=ctx.author.id,
            user_identity=lb._get_audit_identity(ctx.author),
            game_key="rpgquest",
            amount_delta=0,
            balance_before=balance,
            balance_after=balance,
            outcome=f"admin_generate_{quest_id}",
        )

        embed = discord.Embed(
            title="✅ Quest Generated!",
            description=f"**{quest_data['title']}** (`{quest_id}`) added to the database.",
            colour=discord.Colour.green(),
        )
        if theme_key:
            embed.add_field(name="Theme", value=theme_key, inline=True)
        embed.add_field(name="Nodes", value=str(len(quest_data["nodes"])), inline=True)
        embed.set_footer(text=f"Players can now use: {ctx.clean_prefix}quest {quest_id}")
        lb._append_audit_footer(embed, audit_result["audit_id"])
        await lb._send_response(ctx, embed=embed)


async def setup(bot):
    await bot.add_cog(RPG(bot))
