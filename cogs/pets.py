# cogs/pets.py
# Collectible battle pets with leveling, type advantages, and PvE battles.

import asyncio
import json
import logging
import math
import os
import random
import time

import discord
from discord.ext import commands

from utils.constants import VIEW_TIMEOUT_MEDIUM
from utils.pet_data import (
    SPECIES, MOVES, TYPE_EMOJIS, RARITY_TIERS, TYPE_CHART, TYPES,
    get_species, get_species_by_rarity, get_move, get_type_multiplier,
)
from utils.pet_models import (
    MAX_LEVEL, PVE_DAILY_LIMIT, PVE_LOSS_XP, PVE_WAGER_CAP,
    PVE_WIN_BUCKS_BASE, PVE_WIN_BUCKS_PER_LEVEL, PVE_WIN_XP_RANGE,
    BattlePet, award_xp, calculate_damage, create_npc_pet,
    create_pet_instance, xp_to_next_level,
    get_care_stats, care_bonus_xp_percent, CARE_BONUS_XP_PERCENT,
    apply_toy_boost, CARE_TOY_COOLDOWN_SECONDS,
)

logger = logging.getLogger(__name__)

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
DATA_FILE = os.path.join(DATA_DIR, "pet_inventory.json")
CUSTOM_PETS_FILE = os.path.join(DATA_DIR, "custom_pets.json")
CUSTOM_TYPES_FILE = os.path.join(DATA_DIR, "custom_types.json")
BOSS_DATA_FILE = os.path.join(DATA_DIR, "boss_battle.json")
PROPOSALS_FILE = os.path.join(DATA_DIR, "pet_proposals.json")

# Egg prices
EGG_PRICES = {
    "pet_egg_common":   10_000,
    "pet_egg_uncommon": 50_000,
    "pet_egg_rare":     200_000,
}
PET_SLOT_PRICE = 15_000
PET_ENERGY_PRICE = 2_500
DEFAULT_MAX_SLOTS = 6
MAX_SLOTS_CAP = 12

BATTLE_COOLDOWN_SECONDS = 60
WALK_REWARD_BUCKS = 100
FEED_REWARD_BUCKS = 100
FEED_XP_BONUS = 15
GROOM_REWARD_BUCKS = 75
GROOM_XP_BONUS = 10
PLAY_REWARD_BUCKS = 50
PLAY_XP_BONUS = 20
CARE_COOLDOWN_SECONDS = 86_400  # 24 hours per care action
BREED_COST = 10_000

# Toy mini-game data — happiness and XP rewards per successful hit
TOY_DATA = {
    "toy_ball":   {"name": "Rubber Ball",   "emoji": "🎾", "happiness_per_hit": 20, "xp_per_hit": 15},
    "toy_rope":   {"name": "Rope Toy",      "emoji": "🪢", "happiness_per_hit": 30, "xp_per_hit": 20},
    "toy_puzzle": {"name": "Puzzle Feeder", "emoji": "🧩", "happiness_per_hit": 40, "xp_per_hit": 30},
}
TOY_PRIORITY = ["toy_puzzle", "toy_rope", "toy_ball"]  # auto-select best first

# Direct adopt prices per rarity (pick your species, no egg randomness)
ADOPT_PRICES = {
    "common":   8_000,
    "uncommon": 35_000,
    "rare":     150_000,
}
BREED_COOLDOWN_SECONDS = 86400  # 24 hours
BOSS_HP_MULTIPLIER = 10  # Boss has 10x the HP of a normal Lv.50 pet
BOSS_REWARD_BUCKS_PER_DMG = 2  # Bucks per damage dealt
TOURNAMENT_ENTRY_FEE = 5_000
TOURNAMENT_MIN_PLAYERS = 4
TOURNAMENT_MAX_PLAYERS = 16
PVP_COOLDOWN_SECONDS = 300  # 5 minutes between PvP challenges
PVP_TURN_TIMEOUT = 30  # seconds per turn
PVP_AFK_FORFEIT_COUNT = 2  # consecutive timeouts = auto-forfeit
PVP_WIN_XP_RANGE = (50, 80)
PVP_LOSS_XP = 15
PVP_BASE_BUCKS = 100  # awarded on no-wager wins
PVP_LEVEL_GAP_WARNING = 10


class Pets(commands.Cog):
    """Collectible battle pets — buy, raise, and fight!"""

    def __init__(self, bot):
        self.bot = bot
        self._lock = asyncio.Lock()
        self._data: dict = {}
        self._boss_data: dict | None = None
        self._tournament: dict | None = None
        self._load_data()
        self._load_custom_content()

    @property
    def lb(self):
        return self.bot.get_cog("Leaderboard")

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def _load_data(self):
        if os.path.exists(DATA_FILE):
            try:
                with open(DATA_FILE, "r", encoding="utf-8") as f:
                    self._data = json.load(f)
            except (json.JSONDecodeError, OSError):
                logger.warning("Failed to load %s, starting fresh", DATA_FILE)
                self._data = {}
        else:
            self._data = {}

    def _save_data(self):
        try:
            with open(DATA_FILE, "w", encoding="utf-8") as f:
                json.dump(self._data, f, indent=2)
        except OSError:
            logger.error("Failed to save pet data", exc_info=True)

    async def reset_all_inventories(self) -> dict:
        """Nuclear wipe of every user's pet inventory. Called by the
        !reseteconomy command.

        Pets are purchased with Bucks (eggs cost 10K-200K), so they count
        as economy state and must not survive the reset. Also clears active
        tournament state if any. Idempotent.

        Returns a summary dict:
            users_cleared: int — number of users who owned at least one pet
            pets_cleared: int — total number of pets across all users
        """
        async with self._lock:
            users_cleared = 0
            pets_cleared = 0
            for user_data in self._data.values():
                if not isinstance(user_data, dict):
                    continue
                pets = user_data.get("pets", [])
                if pets:
                    users_cleared += 1
                    pets_cleared += len(pets)

            self._data = {}
            self._tournament = None
            self._save_data()
            return {
                "users_cleared": users_cleared,
                "pets_cleared": pets_cleared,
            }

    def _load_custom_content(self):
        """Load custom pets, types, and boss data from JSON files and merge into global dicts."""
        # Custom types
        if os.path.exists(CUSTOM_TYPES_FILE):
            try:
                with open(CUSTOM_TYPES_FILE, "r", encoding="utf-8") as f:
                    custom_types = json.load(f)
                for type_id, tdata in custom_types.items():
                    TYPE_EMOJIS[type_id] = tdata.get("emoji", "❓")
                    # Build type chart row
                    TYPE_CHART[type_id] = {}
                    for existing_type in list(TYPE_CHART.keys()):
                        if existing_type == type_id:
                            continue
                        TYPE_CHART[type_id][existing_type] = 1.0
                        if type_id not in TYPE_CHART[existing_type]:
                            TYPE_CHART[existing_type][type_id] = 1.0
                    TYPE_CHART[type_id][type_id] = 1.0
                    # Apply strengths/weaknesses
                    for strong_t in tdata.get("strong_against", []):
                        if strong_t in TYPE_CHART:
                            TYPE_CHART[type_id][strong_t] = 1.5
                            TYPE_CHART[strong_t][type_id] = 0.67
                    for weak_t in tdata.get("weak_against", []):
                        if weak_t in TYPE_CHART:
                            TYPE_CHART[type_id][weak_t] = 0.67
                            TYPE_CHART[weak_t][type_id] = 1.5
                logger.info("Loaded %d custom types", len(custom_types))
            except (json.JSONDecodeError, OSError):
                logger.warning("Failed to load custom types")

        # Custom pets
        if os.path.exists(CUSTOM_PETS_FILE):
            try:
                with open(CUSTOM_PETS_FILE, "r", encoding="utf-8") as f:
                    custom_pets = json.load(f)
                for section_key in ("species", "moves"):
                    if section_key == "species":
                        for sid, sdata in custom_pets.get("species", {}).items():
                            SPECIES[sid] = sdata
                    elif section_key == "moves":
                        for mid, mdata in custom_pets.get("moves", {}).items():
                            MOVES[mid] = mdata
                logger.info("Loaded %d custom species, %d custom moves",
                            len(custom_pets.get("species", {})),
                            len(custom_pets.get("moves", {})))
            except (json.JSONDecodeError, OSError):
                logger.warning("Failed to load custom pets")

        # Boss data
        if os.path.exists(BOSS_DATA_FILE):
            try:
                with open(BOSS_DATA_FILE, "r", encoding="utf-8") as f:
                    self._boss_data = json.load(f)
            except (json.JSONDecodeError, OSError):
                self._boss_data = None

    def _save_custom_pets(self):
        """Save custom species and moves to disk."""
        # Separate custom from built-in by checking a 'custom' flag
        custom_species = {sid: s for sid, s in SPECIES.items() if s.get("custom")}
        custom_moves = {mid: m for mid, m in MOVES.items() if m.get("custom")}
        data = {"species": custom_species, "moves": custom_moves}
        try:
            with open(CUSTOM_PETS_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except OSError:
            logger.error("Failed to save custom pets", exc_info=True)

    def _save_custom_types(self):
        """Save custom types to disk."""
        # Custom types are those not in the original TYPES tuple
        from utils.pet_data import TYPES as BUILTIN_TYPES
        custom = {}
        for type_id in TYPE_CHART:
            if type_id not in BUILTIN_TYPES:
                strong = [t for t in TYPE_CHART.get(type_id, {}) if TYPE_CHART[type_id].get(t, 1.0) >= 1.5]
                weak = [t for t in TYPE_CHART.get(type_id, {}) if TYPE_CHART[type_id].get(t, 1.0) <= 0.67]
                custom[type_id] = {
                    "display_name": type_id.title(),
                    "emoji": TYPE_EMOJIS.get(type_id, "❓"),
                    "strong_against": strong,
                    "weak_against": weak,
                }
        try:
            with open(CUSTOM_TYPES_FILE, "w", encoding="utf-8") as f:
                json.dump(custom, f, indent=2)
        except OSError:
            logger.error("Failed to save custom types", exc_info=True)

    def _save_boss_data(self):
        if self._boss_data:
            try:
                with open(BOSS_DATA_FILE, "w", encoding="utf-8") as f:
                    json.dump(self._boss_data, f, indent=2)
            except OSError:
                logger.error("Failed to save boss data", exc_info=True)

    # ------------------------------------------------------------------
    # Proposal persistence
    # ------------------------------------------------------------------

    def _load_proposals(self) -> dict:
        """Load pending community proposals from disk."""
        if os.path.exists(PROPOSALS_FILE):
            try:
                with open(PROPOSALS_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except (json.JSONDecodeError, OSError):
                logger.warning("Failed to load proposals file")
        return {"pets": [], "moves": [], "types": []}

    def _save_proposals(self, proposals: dict):
        """Save proposals to disk."""
        try:
            with open(PROPOSALS_FILE, "w", encoding="utf-8") as f:
                json.dump(proposals, f, indent=2)
        except OSError:
            logger.error("Failed to save proposals", exc_info=True)

    def _next_proposal_id(self, proposals: dict) -> int:
        """Return the next available proposal ID."""
        all_ids = []
        for category in ("pets", "moves", "types"):
            for p in proposals.get(category, []):
                all_ids.append(p.get("id", 0))
        return max(all_ids, default=0) + 1

    def _get_user_data(self, user_id: int) -> dict:
        key = str(user_id)
        if key not in self._data:
            self._data[key] = {
                "pets": [],
                "active_pet_id": None,
                "max_slots": DEFAULT_MAX_SLOTS,
                "battle_cooldown": 0.0,
                "daily_pve_count": 0,
                "daily_pve_date": "",
                "extra_energy": 0,
            }
        return self._data[key]

    # ------------------------------------------------------------------
    # Pet helpers
    # ------------------------------------------------------------------

    def _find_pet(self, user_data: dict, query: str) -> dict | None:
        """Find a pet by nickname (case-insensitive) or pet_id prefix."""
        query_lower = query.lower()
        # Try nickname first
        for pet in user_data["pets"]:
            if pet["nickname"].lower() == query_lower:
                return pet
        # Try pet_id prefix
        for pet in user_data["pets"]:
            if pet["pet_id"].lower().startswith(query_lower):
                return pet
        # Try species name
        for pet in user_data["pets"]:
            species = get_species(pet["species_id"])
            if species and species["name"].lower() == query_lower:
                return pet
        return None

    def _get_active_pet(self, user_data: dict) -> dict | None:
        active_id = user_data.get("active_pet_id")
        if not active_id:
            return None
        for pet in user_data["pets"]:
            if pet["pet_id"] == active_id:
                return pet
        return None

    def _check_daily_reset(self, user_data: dict) -> None:
        """Reset daily PvE count if the date has changed."""
        import datetime
        today = datetime.date.today().isoformat()
        if user_data.get("daily_pve_date") != today:
            user_data["daily_pve_count"] = 0
            user_data["daily_pve_date"] = today
            user_data["extra_energy"] = 0

    def _pet_summary_line(self, pet: dict) -> str:
        species = get_species(pet["species_id"])
        if not species:
            return f"??? — Unknown species"
        type_emoji = TYPE_EMOJIS.get(species["type"], "")
        active = " ⭐" if pet.get("is_active") else ""
        shiny = "✨ " if pet.get("is_shiny") else ""
        return f"{shiny}{species['emoji']} **{pet['nickname']}** — Lv.{pet['level']} {type_emoji} {species['type'].title()}{active}"

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------

    @commands.command(name="pet", aliases=["pets"])
    async def pet_cmd(self, ctx, action: str = None, *, args: str = None):
        """Pet system — view, manage, and battle your pets."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "pets"):
            return

        if action and action.lower() == "help":
            return await self._pet_help(ctx)

        if action is None:
            return await self._pet_list(ctx)

        action = action.lower()
        if action in ("info", "view", "check"):
            return await self._pet_info(ctx, args)
        elif action in ("active", "select", "set"):
            return await self._pet_active(ctx, args)
        elif action in ("nickname", "name", "rename"):
            return await self._pet_nickname(ctx, args)
        elif action in ("release", "free"):
            return await self._pet_release(ctx, args)
        elif action in ("moves", "moveset", "movelist"):
            return await self._pet_moves(ctx, args)
        elif action in ("swap", "switchmove", "move"):
            return await self._pet_swap(ctx, args)
        elif action in ("evolve",):
            return await self._pet_evolve(ctx, args)
        elif action in ("walk",):
            return await self._pet_walk(ctx)
        elif action in ("care", "status", "tamagotchi"):
            return await self._pet_care_status(ctx, args)
        elif action in ("toy", "toys"):
            return await self._pet_toy(ctx, args)
        elif action in ("groom", "bathe", "brush"):
            return await self._pet_groom(ctx)
        elif action in ("play", "playdate"):
            return await self._pet_play(ctx)
        elif action in ("feed",):
            return await self._pet_feed(ctx, args)
        elif action in ("equip",):
            return await self._pet_equip(ctx, args)
        elif action in ("unequip",):
            return await self._pet_unequip(ctx, args)
        elif action in ("breed",):
            return await self._pet_breed(ctx, args)
        else:
            # Maybe they typed a pet name directly: !pet Flamepup
            return await self._pet_info(ctx, action if not args else f"{action} {args}")

    @commands.command(name="adopt")
    async def adopt_cmd(self, ctx):
        """Browse and adopt real animals directly — no egg needed."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "pets"):
            return

        async with self._lock:
            user_data = self._get_user_data(ctx.author.id)
            slot_count = len(user_data["pets"])
            max_slots = user_data["max_slots"]

        if slot_count >= max_slots:
            return await lb._send_response(
                ctx,
                f"❌ You're at max pet slots ({max_slots}). Buy a `pet_slot` from the shop to make room!"
            )

        embed = _build_adopt_overview_embed()
        view = AdoptPickView(self, ctx)
        msg = await lb._send_response(ctx, embed=embed, view=view)
        if msg:
            view.message = msg

    @commands.command(name="bestiary", aliases=["pokedex", "petdex"])
    async def bestiary_cmd(self, ctx, *, query: str = None):
        """Browse all discoverable pet species."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return

        if query and query.lower() == "help":
            return await lb._send_response(ctx, embed=discord.Embed(
                title="📖 Bestiary Help",
                description=f"`{ctx.clean_prefix}bestiary` — Browse all species\n`{ctx.clean_prefix}bestiary <name>` — View a specific species",
                colour=discord.Colour.dark_purple(),
            ))

        if query:
            return await self._bestiary_detail(ctx, query)
        return await self._bestiary_list(ctx)

    @commands.command(name="petbattle", aliases=["pb"])
    async def pet_battle_cmd(self, ctx, wager: str = None):
        """Battle your active pet against a wild NPC opponent."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "pets"):
            return

        if wager and wager.lower() == "help":
            p = ctx.clean_prefix
            embed = discord.Embed(
                title="⚔️ Pet Battle Help",
                description="Fight your active pet against a random wild opponent!",
                colour=discord.Colour.red(),
            )
            embed.add_field(
                name="Usage",
                value=(
                    f"`{p}petbattle` — Free PvE battle\n"
                    f"`{p}petbattle <wager>` — Wager Bucks (win = 2x, max {PVE_WAGER_CAP:,})\n"
                    f"`{p}petbattle help` — This help text"
                ),
                inline=False,
            )
            embed.add_field(
                name="Details",
                value=(
                    f"You get **{PVE_DAILY_LIMIT}** free battles per day.\n"
                    f"Win XP: **{PVE_WIN_XP_RANGE[0]}-{PVE_WIN_XP_RANGE[1]}** · Loss XP: **{PVE_LOSS_XP}**\n"
                    f"Type advantages deal 1.5x damage, disadvantages 0.67x.\n"
                    f"Cooldown: **{BATTLE_COOLDOWN_SECONDS}s** between battles."
                ),
                inline=False,
            )
            return await lb._send_response(ctx, embed=embed)

        # Validate active pet
        async with self._lock:
            user_data = self._get_user_data(ctx.author.id)
            active_pet = self._get_active_pet(user_data)

        if not active_pet:
            return await lb._send_response(ctx, "❌ You don't have an active pet! Use `!pet active <name>` to set one.")

        # Check battle cooldown
        now = time.time()
        cd = user_data.get("battle_cooldown", 0.0)
        if now < cd:
            remaining = int(cd - now)
            return await lb._send_response(ctx, f"❌ Battle cooldown: **{remaining}s** remaining.")

        # Check daily limit
        self._check_daily_reset(user_data)
        total_allowed = PVE_DAILY_LIMIT + user_data.get("extra_energy", 0)
        if user_data["daily_pve_count"] >= total_allowed:
            return await lb._send_response(ctx, f"❌ You've used all **{total_allowed}** battles for today. Buy `pet_energy` from the shop for more!")

        # Parse and validate wager
        wager_amount = 0
        if wager:
            try:
                wager_amount = int(wager.replace(",", ""))
            except ValueError:
                return await lb._send_response(ctx, "❌ Invalid wager amount.")
            if wager_amount < 0:
                return await lb._send_response(ctx, "❌ Wager must be positive.")
            if wager_amount > PVE_WAGER_CAP:
                return await lb._send_response(ctx, f"❌ Max PvE wager is **{PVE_WAGER_CAP:,}** Bucks.")

        # Deduct wager
        if wager_amount > 0:
            res = await lb._deduct_and_audit_wager(ctx, "pet_battle", wager_amount)
            if not res["success"]:
                return await lb._send_response(ctx, f"❌ You don't have enough Bucks! Need **{wager_amount:,}**.")

        # Set cooldown and increment count
        async with self._lock:
            user_data["battle_cooldown"] = now + BATTLE_COOLDOWN_SECONDS
            user_data["daily_pve_count"] += 1
            self._save_data()

        # Create battle
        player_pet = BattlePet(active_pet)
        npc_pet = create_npc_pet(active_pet["level"])

        view = PvEBattleView(self, ctx, player_pet, npc_pet, active_pet, wager_amount)
        embed = view.build_battle_embed()
        msg = await lb._send_response(ctx, embed=embed, view=view)
        if msg:
            view.message = msg

    @commands.command(name="petfight", aliases=["pf"])
    async def pet_fight_cmd(self, ctx, opponent: discord.Member = None, wager: str = None):
        """Challenge another player to a pet battle."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "pets"):
            return

        p = ctx.clean_prefix

        if opponent and isinstance(opponent, discord.Member) and opponent.display_name.lower() == "help":
            # Edge case: they typed !petfight help
            opponent = None

        if opponent is None:
            embed = discord.Embed(
                title="⚔️ PvP Pet Battle Help",
                description="Challenge another player's pet to a battle!",
                colour=discord.Colour.red(),
            )
            embed.add_field(
                name="Usage",
                value=(
                    f"`{p}petfight @opponent` — Challenge with no wager\n"
                    f"`{p}petfight @opponent <wager>` — Challenge with a Bucks wager\n"
                    f"`{p}petfight help` — This help text"
                ),
                inline=False,
            )
            embed.add_field(
                name="Rules",
                value=(
                    f"Both players must have an active pet.\n"
                    f"**{PVP_TURN_TIMEOUT}s** per turn · {PVP_AFK_FORFEIT_COUNT} consecutive timeouts = forfeit\n"
                    f"**{PVP_COOLDOWN_SECONDS // 60}-minute** cooldown between challenges.\n"
                    f"Win XP: **{PVP_WIN_XP_RANGE[0]}-{PVP_WIN_XP_RANGE[1]}** · Loss XP: **{PVP_LOSS_XP}**"
                ),
                inline=False,
            )
            return await lb._send_response(ctx, embed=embed)

        if opponent.id == ctx.author.id:
            return await lb._send_response(ctx, "❌ You can't challenge yourself!")
        if opponent.bot:
            return await lb._send_response(ctx, "❌ You can't challenge a bot! Use `!petbattle` for PvE.")

        # Validate both players have active pets
        async with self._lock:
            challenger_data = self._get_user_data(ctx.author.id)
            challenger_pet = self._get_active_pet(challenger_data)
            opponent_data = self._get_user_data(opponent.id)
            opponent_pet = self._get_active_pet(opponent_data)

        if not challenger_pet:
            return await lb._send_response(ctx, "❌ You don't have an active pet! Use `!pet active <name>` first.")
        if not opponent_pet:
            return await lb._send_response(ctx, f"❌ **{opponent.display_name}** doesn't have an active pet!")

        # PvP cooldown check
        now = time.time()
        challenger_pvp_cd = challenger_data.get("pvp_cooldown", 0.0)
        if now < challenger_pvp_cd:
            remaining = int(challenger_pvp_cd - now)
            mins, secs = divmod(remaining, 60)
            return await lb._send_response(ctx, f"❌ PvP cooldown: **{mins}m {secs}s** remaining.")

        # Parse wager
        wager_amount = 0
        if wager:
            try:
                wager_amount = int(wager.replace(",", ""))
            except ValueError:
                return await lb._send_response(ctx, "❌ Invalid wager amount.")
            if wager_amount < 0:
                return await lb._send_response(ctx, "❌ Wager must be positive.")

        # Level gap warning
        level_gap = abs(challenger_pet["level"] - opponent_pet["level"])
        gap_warning = f"\n\n⚠️ **Level gap: {level_gap}** — this may be an uneven fight!" if level_gap > PVP_LEVEL_GAP_WARNING else ""

        # Build challenge embed
        c_species = get_species(challenger_pet["species_id"])
        o_species = get_species(opponent_pet["species_id"])
        c_type = TYPE_EMOJIS.get(c_species["type"], "") if c_species else ""
        o_type = TYPE_EMOJIS.get(o_species["type"], "") if o_species else ""

        embed = discord.Embed(
            title="⚔️ PvP Pet Battle Challenge!",
            description=(
                f"{ctx.author.mention} challenges {opponent.mention} to a pet battle!\n\n"
                f"{c_species['emoji']} **{challenger_pet['nickname']}** (Lv.{challenger_pet['level']}) {c_type}\n"
                f"vs\n"
                f"{o_species['emoji']} **{opponent_pet['nickname']}** (Lv.{opponent_pet['level']}) {o_type}"
                + (f"\n\n💰 **Wager: {wager_amount:,} Bucks**" if wager_amount > 0 else "")
                + gap_warning
            ),
            colour=discord.Colour.orange(),
        )
        embed.set_footer(text=f"{opponent.display_name} — click Accept or Decline!")

        view = PvPChallengeView(
            self, ctx, opponent, challenger_pet, opponent_pet, wager_amount,
        )
        msg = await lb._send_response(ctx, embed=embed, view=view)
        if msg:
            view.message = msg

    @commands.command(name="petrank", aliases=["petleaderboard", "petlb"])
    async def pet_rank_cmd(self, ctx):
        """View the PvP pet battle leaderboard."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return

        # Gather all users with pets that have PvP wins
        async with self._lock:
            rankings = []
            for uid_str, udata in self._data.items():
                pvp_wins = 0
                pvp_losses = 0
                for pet in udata.get("pets", []):
                    pvp_wins += pet.get("pvp_wins", 0)
                    pvp_losses += pet.get("pvp_losses", 0)
                if pvp_wins + pvp_losses > 0:
                    rankings.append({
                        "user_id": int(uid_str),
                        "wins": pvp_wins,
                        "losses": pvp_losses,
                        "total": pvp_wins + pvp_losses,
                        "win_rate": (pvp_wins / (pvp_wins + pvp_losses)) * 100,
                    })

        if not rankings:
            return await lb._send_response(ctx, "🐾 No PvP battles have been fought yet!")

        rankings.sort(key=lambda r: (r["wins"], r["win_rate"]), reverse=True)
        rankings = rankings[:15]

        lines = []
        medals = ["🥇", "🥈", "🥉"]
        for i, r in enumerate(rankings):
            prefix = medals[i] if i < 3 else f"**{i+1}.**"
            member = ctx.guild.get_member(r["user_id"])
            name = member.display_name if member else f"User#{r['user_id']}"
            lines.append(f"{prefix} **{name}** — {r['wins']}W/{r['losses']}L ({r['win_rate']:.0f}%)")

        embed = discord.Embed(
            title="🏆 PvP Pet Battle Leaderboard",
            description="\n".join(lines),
            colour=discord.Colour.gold(),
        )
        embed.set_footer(text="Ranked by wins, then win rate")
        await lb._send_response(ctx, embed=embed)

    @commands.command(name="hatchegg")
    async def hatch_egg_cmd(self, ctx, egg_type: str = None):
        """Hatch a pet egg from your inventory."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "pets"):
            return

        if not egg_type or egg_type.lower() == "help":
            p = ctx.clean_prefix
            embed = discord.Embed(
                title="🥚 Hatch Egg Help",
                description=(
                    f"`{p}hatchegg common` — Hatch a Common Pet Egg\n"
                    f"`{p}hatchegg uncommon` — Hatch an Uncommon Pet Egg\n"
                    f"`{p}hatchegg rare` — Hatch a Rare Pet Egg\n\n"
                    f"Buy eggs from the shop first with `{p}buy pet_egg_common` etc."
                ),
                colour=discord.Colour.gold(),
            )
            return await lb._send_response(ctx, embed=embed)

        egg_type = egg_type.lower()
        egg_map = {
            "common": "pet_egg_common",
            "uncommon": "pet_egg_uncommon",
            "rare": "pet_egg_rare",
        }
        item_id = egg_map.get(egg_type)
        if not item_id:
            return await lb._send_response(ctx, "❌ Invalid egg type. Use `common`, `uncommon`, or `rare`.")

        # Consume egg from inventory
        use_result = await lb.server_leaderboard.modify_inventory(ctx.author.id, item_id, -1)
        if not use_result["success"]:
            return await lb._send_response(ctx, f"❌ You don't have a **{egg_type}** pet egg! Buy one from the shop first.")

        # Check slot capacity
        async with self._lock:
            user_data = self._get_user_data(ctx.author.id)
            if len(user_data["pets"]) >= user_data["max_slots"]:
                # Refund egg
                await lb.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await lb._send_response(ctx, f"❌ Your pet storage is full! ({len(user_data['pets'])}/{user_data['max_slots']}) Release a pet or buy a `pet_slot` from the shop.")

            # Roll a species
            rarity = egg_type
            available = get_species_by_rarity(rarity)
            if not available:
                await lb.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await lb._send_response(ctx, "❌ No species available for this rarity!")

            species_id = random.choice(available)
            is_shiny = random.randint(1, 200) == 1
            pet = create_pet_instance(ctx.author.id, species_id, is_shiny)

            # Auto-activate if first pet
            if not user_data["pets"]:
                pet["is_active"] = True
                user_data["active_pet_id"] = pet["pet_id"]

            user_data["pets"].append(pet)
            self._save_data()

        species = get_species(species_id)
        shiny_text = "✨ **SHINY!** ✨ " if is_shiny else ""
        type_emoji = TYPE_EMOJIS.get(species["type"], "")

        embed = discord.Embed(
            title="🥚 Egg Hatched!",
            description=f"{shiny_text}Your {egg_type} egg hatched into...\n\n{species['emoji']} **{species['name']}**!",
            colour=RARITY_TIERS[rarity]["color"],
        )
        embed.add_field(name="Type", value=f"{type_emoji} {species['type'].title()}", inline=True)
        embed.add_field(name="Rarity", value=rarity.title(), inline=True)
        embed.add_field(name="Level", value="1", inline=True)
        embed.add_field(name="Description", value=species["description"], inline=False)
        stats = pet["stats"]
        embed.add_field(
            name="Stats",
            value=f"❤️ HP: {stats['hp']} · ⚔️ ATK: {stats['attack']} · 🛡️ DEF: {stats['defense']} · 💨 SPD: {stats['speed']}",
            inline=False,
        )
        if species.get("evolution"):
            embed.add_field(name="Evolves Into", value=f"**{SPECIES[species['evolution']['into']]['name']}** at Lv.{species['evolution']['level']}", inline=False)
        embed.set_footer(text=f"Pet storage: {len(user_data['pets'])}/{user_data['max_slots']}")
        await lb._send_response(ctx, embed=embed)

        # Audit
        await lb._record_audited_transaction(
            user_id=ctx.author.id,
            user_identity=lb._get_audit_identity(ctx.author),
            game_key="pet_shop",
            amount_delta=0,
            balance_before=0,
            balance_after=0,
            outcome=f"egg_hatch_{species_id}{'_shiny' if is_shiny else ''}",
        )

    # ------------------------------------------------------------------
    # Pet subcommands
    # ------------------------------------------------------------------

    async def _pet_help(self, ctx):
        lb = self.lb
        p = ctx.clean_prefix
        embed = discord.Embed(
            title="🐾 Pet Commands — Usage Guide",
            colour=discord.Colour.dark_purple(),
        )
        embed.add_field(
            name="Collection",
            value=(
                f"`{p}pet` / `{p}pets` — View your pet collection\n"
                f"`{p}pet info <name>` — Detailed pet stats\n"
                f"`{p}pet active <name>` — Set your active battle pet\n"
                f"`{p}pet nickname <name> <new_name>` — Rename a pet\n"
                f"`{p}pet release <name>` — Release a pet permanently"
            ),
            inline=False,
        )
        embed.add_field(
            name="Getting Pets",
            value=(
                f"`{p}adopt` — Browse & adopt real animals directly (cats, dogs, rabbits…)\n"
                f"`{p}buy pet_egg_common` — Buy a Common Egg ({EGG_PRICES['pet_egg_common']:,} Bucks)\n"
                f"`{p}buy pet_egg_uncommon` — Buy an Uncommon Egg ({EGG_PRICES['pet_egg_uncommon']:,} Bucks)\n"
                f"`{p}buy pet_egg_rare` — Buy a Rare Egg ({EGG_PRICES['pet_egg_rare']:,} Bucks)\n"
                f"`{p}hatchegg <common|uncommon|rare>` — Hatch an egg from your inventory"
            ),
            inline=False,
        )
        embed.add_field(
            name="PvE Battles",
            value=(
                f"`{p}petbattle` / `{p}pb` — Free PvE battle\n"
                f"`{p}petbattle <wager>` — Wager Bucks on a PvE battle\n"
                f"{PVE_DAILY_LIMIT} free battles per day · {BATTLE_COOLDOWN_SECONDS}s cooldown"
            ),
            inline=False,
        )
        embed.add_field(
            name="PvP Battles",
            value=(
                f"`{p}petfight @opponent` / `{p}pf @opponent` — Challenge a player\n"
                f"`{p}petfight @opponent <wager>` — Challenge with Bucks wager\n"
                f"`{p}petrank` — PvP leaderboard\n"
                f"{PVP_TURN_TIMEOUT}s per turn · {PVP_COOLDOWN_SECONDS // 60}m cooldown"
            ),
            inline=False,
        )
        embed.add_field(
            name="Evolution & Moves",
            value=(
                f"`{p}pet evolve <name>` — Evolve a pet that's reached its evolution level\n"
                f"`{p}pet moves <name>` — View equipped and available moves\n"
                f"`{p}pet swap <name> <old_move> <new_move>` — Swap a move slot"
            ),
            inline=False,
        )
        embed.add_field(
            name="Care & Tamagotchi",
            value=(
                f"`{p}pet care [name]` — Care dashboard: hunger, happiness, hygiene, energy\n"
                f"`{p}pet feed` — Feed your pet (+{FEED_REWARD_BUCKS} Bucks +{FEED_XP_BONUS} XP, 24h)\n"
                f"`{p}pet walk` — Walk your pet (+{WALK_REWARD_BUCKS} Bucks, 24h)\n"
                f"`{p}pet play` — Playtime (+{PLAY_REWARD_BUCKS} Bucks +{PLAY_XP_BONUS} XP, 24h)\n"
                f"`{p}pet groom` — Groom your pet (+{GROOM_REWARD_BUCKS} Bucks +{GROOM_XP_BONUS} XP, 24h)\n"
                f"`{p}pet toy [toy_id]` — Fetch mini-game with a toy (6h) · buy: `{p}buy toy_ball/toy_rope/toy_puzzle`\n"
                f"Keep all stats ≥70% for a 💚 **+{CARE_BONUS_XP_PERCENT}% XP bonus** on every battle!"
            ),
            inline=False,
        )
        embed.add_field(
            name="Breeding & Gear",
            value=(
                f"`{p}pet breed <pet1> <pet2>` — Breed two Lv.{MAX_LEVEL} pets ({BREED_COST:,} Bucks)\n"
                f"`{p}pet equip <pet> <item>` — Equip gear · `{p}pet unequip <pet> <slot>`"
            ),
            inline=False,
        )
        embed.add_field(
            name="Raids & Tournaments",
            value=(
                f"`{p}bossbattle` — Attack the raid boss\n"
                f"`{p}pettournament join` — Enter a tournament"
            ),
            inline=False,
        )
        embed.add_field(
            name="Reference",
            value=(
                f"`{p}bestiary` / `{p}pokedex` — Browse all species\n"
                f"`{p}typelist` — View all types · `{p}typechart <type>` — Type matchups"
            ),
            inline=False,
        )
        await lb._send_response(ctx, embed=embed)

    async def _pet_list(self, ctx):
        lb = self.lb
        async with self._lock:
            user_data = self._get_user_data(ctx.author.id)

        if not user_data["pets"]:
            return await lb._send_response(ctx, f"🐾 You don't have any pets yet! Buy an egg from the shop with `{ctx.clean_prefix}buy pet_egg_common`.")

        lines = [self._pet_summary_line(pet) for pet in user_data["pets"]]
        embed = discord.Embed(
            title=f"🐾 {ctx.author.display_name}'s Pets",
            description="\n".join(lines),
            colour=discord.Colour.dark_purple(),
        )
        embed.set_footer(text=f"Slots: {len(user_data['pets'])}/{user_data['max_slots']} · ⭐ = Active battle pet")
        await lb._send_response(ctx, embed=embed)

    async def _pet_info(self, ctx, query: str | None):
        lb = self.lb
        if not query:
            return await lb._send_response(ctx, f"❌ Specify a pet name. Usage: `{ctx.clean_prefix}pet info <name>`")

        async with self._lock:
            user_data = self._get_user_data(ctx.author.id)
            pet = self._find_pet(user_data, query)

        if not pet:
            return await lb._send_response(ctx, f"❌ No pet found matching **{query}**.")

        species = get_species(pet["species_id"])
        if not species:
            return await lb._send_response(ctx, "❌ Unknown species data.")

        type_emoji = TYPE_EMOJIS.get(species["type"], "")
        shiny = "✨ " if pet.get("is_shiny") else ""
        active = " ⭐ Active" if pet.get("is_active") else ""
        rarity_color = RARITY_TIERS.get(species["rarity"], {}).get("color", 0x95a5a6)

        embed = discord.Embed(
            title=f"{shiny}{species['emoji']} {pet['nickname']}{active}",
            description=species["description"],
            colour=rarity_color,
        )
        embed.add_field(name="Species", value=species["name"], inline=True)
        embed.add_field(name="Type", value=f"{type_emoji} {species['type'].title()}", inline=True)
        embed.add_field(name="Rarity", value=species["rarity"].title(), inline=True)
        embed.add_field(name="Level", value=str(pet["level"]), inline=True)
        xp_display = f"{pet['xp']}/{pet['xp_to_next']}" if pet["level"] < MAX_LEVEL else "MAX"
        embed.add_field(name="XP", value=xp_display, inline=True)
        embed.add_field(name="Record", value=f"{pet['wins']}W / {pet['losses']}L", inline=True)

        stats = pet["stats"]
        embed.add_field(
            name="Stats",
            value=f"❤️ HP: **{stats['hp']}** · ⚔️ ATK: **{stats['attack']}** · 🛡️ DEF: **{stats['defense']}** · 💨 SPD: **{stats['speed']}**",
            inline=False,
        )

        move_lines = []
        for mid in species["moves"][:4]:
            m = get_move(mid)
            if m:
                mt_emoji = TYPE_EMOJIS.get(m["type"], "")
                pow_str = f"Pow:{m['power']}" if m["power"] > 0 else "Status"
                move_lines.append(f"{mt_emoji} **{m['name']}** — {pow_str} · Acc:{m['accuracy']}%")
        embed.add_field(name="Moves", value="\n".join(move_lines) if move_lines else "None", inline=False)

        if species.get("evolution"):
            evo = species["evolution"]
            evo_species = get_species(evo["into"])
            evo_name = evo_species["name"] if evo_species else evo["into"]
            progress = f" (Ready!)" if pet["level"] >= evo["level"] else f" ({evo['level'] - pet['level']} levels to go)"
            embed.add_field(name="Evolution", value=f"→ **{evo_name}** at Lv.{evo['level']}{progress}", inline=False)

        embed.set_footer(text=f"ID: {pet['pet_id'][:8]}")
        await lb._send_response(ctx, embed=embed)

    async def _pet_active(self, ctx, query: str | None):
        lb = self.lb
        if not query:
            return await lb._send_response(ctx, f"❌ Specify a pet. Usage: `{ctx.clean_prefix}pet active <name>`")

        async with self._lock:
            user_data = self._get_user_data(ctx.author.id)
            pet = self._find_pet(user_data, query)
            if not pet:
                return await lb._send_response(ctx, f"❌ No pet found matching **{query}**.")

            # Deactivate all, activate selected
            for p in user_data["pets"]:
                p["is_active"] = False
            pet["is_active"] = True
            user_data["active_pet_id"] = pet["pet_id"]
            self._save_data()

        species = get_species(pet["species_id"])
        emoji = species["emoji"] if species else "🐾"
        await lb._send_response(ctx, embed=discord.Embed(
            title="⭐ Active Pet Set!",
            description=f"{emoji} **{pet['nickname']}** (Lv.{pet['level']}) is now your active battle pet!",
            colour=discord.Colour.green(),
        ))

    async def _pet_nickname(self, ctx, args: str | None):
        lb = self.lb
        if not args:
            return await lb._send_response(ctx, f"❌ Usage: `{ctx.clean_prefix}pet nickname <current_name> <new_name>`")

        parts = args.split(None, 1)
        if len(parts) < 2:
            return await lb._send_response(ctx, f"❌ Usage: `{ctx.clean_prefix}pet nickname <current_name> <new_name>`")

        query, new_name = parts[0], parts[1].strip()[:16]

        async with self._lock:
            user_data = self._get_user_data(ctx.author.id)
            pet = self._find_pet(user_data, query)
            if not pet:
                return await lb._send_response(ctx, f"❌ No pet found matching **{query}**.")

            old_name = pet["nickname"]
            pet["nickname"] = new_name
            self._save_data()

        await lb._send_response(ctx, embed=discord.Embed(
            title="🏷️ Pet Renamed!",
            description=f"**{old_name}** is now known as **{new_name}**!",
            colour=discord.Colour.green(),
        ))

    async def _pet_release(self, ctx, query: str | None):
        lb = self.lb
        if not query:
            return await lb._send_response(ctx, f"❌ Usage: `{ctx.clean_prefix}pet release <name>`")

        async with self._lock:
            user_data = self._get_user_data(ctx.author.id)
            pet = self._find_pet(user_data, query)
            if not pet:
                return await lb._send_response(ctx, f"❌ No pet found matching **{query}**.")

            pet_name = pet["nickname"]
            pet_id = pet["pet_id"]
            species = get_species(pet["species_id"])

        # Confirmation view
        view = ReleaseConfirmView(ctx.author.id)
        embed = discord.Embed(
            title="⚠️ Release Pet?",
            description=f"Are you sure you want to release **{pet_name}** (Lv.{pet['level']})?\n\nThis cannot be undone!",
            colour=discord.Colour.orange(),
        )
        msg = await lb._send_response(ctx, embed=embed, view=view)
        if msg:
            view.message = msg

        await view.wait()

        if not view.confirmed:
            return

        async with self._lock:
            user_data = self._get_user_data(ctx.author.id)
            user_data["pets"] = [p for p in user_data["pets"] if p["pet_id"] != pet_id]
            if user_data.get("active_pet_id") == pet_id:
                user_data["active_pet_id"] = None
                # Auto-activate first remaining pet if any
                if user_data["pets"]:
                    user_data["pets"][0]["is_active"] = True
                    user_data["active_pet_id"] = user_data["pets"][0]["pet_id"]
            self._save_data()

        emoji = species["emoji"] if species else "🐾"
        await lb._send_response(ctx, embed=discord.Embed(
            title="👋 Pet Released",
            description=f"{emoji} **{pet_name}** has been released into the wild. Goodbye, friend!",
            colour=discord.Colour.greyple(),
        ))

    # ------------------------------------------------------------------
    # Moves & Evolution
    # ------------------------------------------------------------------

    @staticmethod
    def _get_pet_moves(pet: dict) -> list[str]:
        """Get the pet's move list — uses custom_moves if set, otherwise species default."""
        if "custom_moves" in pet and pet["custom_moves"]:
            return list(pet["custom_moves"])
        species = get_species(pet["species_id"])
        return list(species["moves"]) if species else []

    async def _pet_moves(self, ctx, query: str | None):
        """Show a pet's available move pool (including unlocked-but-not-equipped moves)."""
        lb = self.lb
        if not query:
            return await lb._send_response(ctx, f"❌ Usage: `{ctx.clean_prefix}pet moves <name>`")

        async with self._lock:
            user_data = self._get_user_data(ctx.author.id)
            pet = self._find_pet(user_data, query)

        if not pet:
            return await lb._send_response(ctx, f"❌ No pet found matching **{query}**.")

        species = get_species(pet["species_id"])
        if not species:
            return await lb._send_response(ctx, "❌ Unknown species.")

        all_moves = self._get_pet_moves(pet)
        equipped = all_moves[:4]
        available = all_moves[4:] if len(all_moves) > 4 else []

        lines = ["**Equipped Moves:**"]
        for i, mid in enumerate(equipped, 1):
            m = get_move(mid)
            if m:
                te = TYPE_EMOJIS.get(m["type"], "")
                pow_str = f"Pow:{m['power']}" if m["power"] > 0 else "Status"
                eff = f" · {m['effect'].replace('_', ' ').title()}" if m.get("effect") else ""
                lines.append(f"{i}. {te} **{m['name']}** (`{mid}`) — {pow_str} · Acc:{m['accuracy']}%{eff}")

        if available:
            lines.append("\n**Available to Swap In:**")
            for mid in available:
                m = get_move(mid)
                if m:
                    te = TYPE_EMOJIS.get(m["type"], "")
                    pow_str = f"Pow:{m['power']}" if m["power"] > 0 else "Status"
                    eff = f" · {m['effect'].replace('_', ' ').title()}" if m.get("effect") else ""
                    lines.append(f"• {te} **{m['name']}** (`{mid}`) — {pow_str} · Acc:{m['accuracy']}%{eff}")
        else:
            lines.append("\n*No additional moves available. Evolve to unlock more!*")

        embed = discord.Embed(
            title=f"📋 {pet['nickname']}'s Moves",
            description="\n".join(lines),
            colour=discord.Colour.dark_purple(),
        )
        embed.set_footer(text=f"Swap moves with: {ctx.clean_prefix}pet swap {pet['nickname']} <old_move> <new_move>")
        await lb._send_response(ctx, embed=embed)

    async def _pet_swap(self, ctx, args: str | None):
        """Swap an equipped move for an available one."""
        lb = self.lb
        if not args:
            return await lb._send_response(ctx, f"❌ Usage: `{ctx.clean_prefix}pet swap <pet_name> <old_move> <new_move>`")

        parts = args.split()
        if len(parts) < 3:
            return await lb._send_response(ctx, f"❌ Usage: `{ctx.clean_prefix}pet swap <pet_name> <old_move> <new_move>`")

        pet_query = parts[0]
        old_move_id = parts[1].lower()
        new_move_id = parts[2].lower()

        async with self._lock:
            user_data = self._get_user_data(ctx.author.id)
            pet = self._find_pet(user_data, pet_query)

            if not pet:
                return await lb._send_response(ctx, f"❌ No pet found matching **{pet_query}**.")

            species = get_species(pet["species_id"])
            if not species:
                return await lb._send_response(ctx, "❌ Unknown species.")

            all_moves = self._get_pet_moves(pet)
            equipped = all_moves[:4]
            available = all_moves[4:]

            if old_move_id not in equipped:
                return await lb._send_response(ctx, f"❌ `{old_move_id}` is not currently equipped.")
            if new_move_id not in available:
                valid = ", ".join(f"`{m}`" for m in available) if available else "none"
                return await lb._send_response(ctx, f"❌ `{new_move_id}` is not available. Available: {valid}")

            # Perform the swap and persist as custom_moves on the pet instance
            old_idx = all_moves.index(old_move_id)
            new_idx = all_moves.index(new_move_id)
            all_moves[old_idx], all_moves[new_idx] = all_moves[new_idx], all_moves[old_idx]
            pet["custom_moves"] = all_moves
            self._save_data()

        old_m = get_move(old_move_id)
        new_m = get_move(new_move_id)
        old_name = old_m["name"] if old_m else old_move_id
        new_name = new_m["name"] if new_m else new_move_id

        await lb._send_response(ctx, embed=discord.Embed(
            title="🔄 Move Swapped!",
            description=f"**{pet['nickname']}** forgot **{old_name}** and learned **{new_name}**!",
            colour=discord.Colour.green(),
        ))

    async def _pet_evolve(self, ctx, args: str | None):
        """Manually trigger evolution for a pet that's ready."""
        lb = self.lb
        if not args:
            return await lb._send_response(ctx, f"❌ Usage: `{ctx.clean_prefix}pet evolve <name>`")

        async with self._lock:
            user_data = self._get_user_data(ctx.author.id)
            pet = self._find_pet(user_data, args)

        if not pet:
            return await lb._send_response(ctx, f"❌ No pet found matching **{args}**.")

        species = get_species(pet["species_id"])
        if not species or not species.get("evolution"):
            return await lb._send_response(ctx, f"❌ **{pet['nickname']}** cannot evolve.")

        evo = species["evolution"]
        if pet["level"] < evo["level"]:
            return await lb._send_response(ctx, f"❌ **{pet['nickname']}** needs to be Lv.{evo['level']} to evolve (currently Lv.{pet['level']}).")

        evo_species = get_species(evo["into"])
        if not evo_species:
            return await lb._send_response(ctx, "❌ Evolution target species not found.")

        # Show confirmation
        view = EvolutionConfirmView(ctx.author.id)
        embed = discord.Embed(
            title="✨ Evolution Ready!",
            description=(
                f"{species['emoji']} **{pet['nickname']}** is ready to evolve into "
                f"{evo_species['emoji']} **{evo_species['name']}**!\n\n"
                f"**New Base Stats:** ❤️ HP:{evo_species['base_stats']['hp']} · "
                f"⚔️ ATK:{evo_species['base_stats']['attack']} · "
                f"🛡️ DEF:{evo_species['base_stats']['defense']} · "
                f"💨 SPD:{evo_species['base_stats']['speed']}\n\n"
                f"*Evolution is permanent. Your pet keeps its nickname, wins, and XP.*"
            ),
            colour=discord.Colour.gold(),
        )
        msg = await lb._send_response(ctx, embed=embed, view=view)
        if msg:
            view.message = msg

        await view.wait()

        if not view.confirmed:
            return

        # Perform evolution
        async with self._lock:
            # Re-fetch in case data changed
            user_data = self._get_user_data(ctx.author.id)
            pet = None
            for p in user_data["pets"]:
                if p["pet_id"] == view.pet_id_cache or self._find_pet(user_data, args) == p:
                    pet = p
                    break
            if not pet:
                pet = self._find_pet(user_data, args)
            if not pet:
                return

            old_name = pet["nickname"]
            old_species = get_species(pet["species_id"])
            # If nickname matches old species name, update it to new species name
            if old_name == old_species["name"]:
                pet["nickname"] = evo_species["name"]

            pet["species_id"] = evo["into"]
            # Recalculate stats with new base stats
            from utils.pet_models import compute_all_stats
            pet["stats"] = compute_all_stats(evo_species["base_stats"], pet["level"])
            pet["xp_to_next"] = xp_to_next_level(pet["level"])
            self._save_data()

        type_emoji = TYPE_EMOJIS.get(evo_species["type"], "")
        shiny = "✨ " if pet.get("is_shiny") else ""
        embed = discord.Embed(
            title="🌟 Evolution Complete!",
            description=(
                f"{shiny}{old_species['emoji']} **{old_name}** evolved into "
                f"{evo_species['emoji']} **{pet['nickname']}**! 🎉"
            ),
            colour=discord.Colour.gold(),
        )
        embed.add_field(name="Type", value=f"{type_emoji} {evo_species['type'].title()}", inline=True)
        embed.add_field(name="Level", value=str(pet["level"]), inline=True)
        stats = pet["stats"]
        embed.add_field(
            name="New Stats",
            value=f"❤️ HP: **{stats['hp']}** · ⚔️ ATK: **{stats['attack']}** · 🛡️ DEF: **{stats['defense']}** · 💨 SPD: **{stats['speed']}**",
            inline=False,
        )
        # Show new moves if any
        new_moves = evo_species["moves"][4:] if len(evo_species["moves"]) > 4 else []
        if new_moves:
            move_names = []
            for mid in new_moves:
                m = get_move(mid)
                if m:
                    move_names.append(f"**{m['name']}**")
            if move_names:
                embed.add_field(name="New Moves Unlocked!", value=", ".join(move_names) + f"\nUse `{ctx.clean_prefix}pet moves {pet['nickname']}` to view and swap.", inline=False)

        embed.add_field(name="Description", value=evo_species["description"], inline=False)
        await lb._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # Walk & Feed (5F)
    # ------------------------------------------------------------------

    async def _pet_walk(self, ctx):
        """Walk your active pet for a daily Bucks reward."""
        lb = self.lb
        if not lb:
            return

        async with self._lock:
            user_data = self._get_user_data(ctx.author.id)
            active_pet = self._get_active_pet(user_data)

        if not active_pet:
            return await lb._send_response(ctx, "❌ You don't have an active pet! Set one with `!pet active <name>`.")

        now = time.time()
        last_walk = active_pet.get("care_walked_at", 0)
        remaining = CARE_COOLDOWN_SECONDS - (now - last_walk)
        if remaining > 0:
            h = int(remaining) // 3600
            m = (int(remaining) % 3600) // 60
            return await lb._send_response(ctx, f"❌ Your pet needs rest after the last walk! Ready again in **{h}h {m}m**.")

        async with self._lock:
            active_pet["care_walked_at"] = now
            self._save_data()

        # Award bucks
        res = await lb.server_leaderboard.modify_currency(ctx.author.id, WALK_REWARD_BUCKS)
        audit = await lb._record_audited_transaction(
            user_id=ctx.author.id,
            user_identity=lb._get_audit_identity(ctx.author),
            game_key="pet_shop",
            amount_delta=WALK_REWARD_BUCKS,
            balance_before=res["previous_balance"],
            balance_after=res["new_balance"],
            outcome="pet_walk",
        )

        species = get_species(active_pet["species_id"])
        emoji = species["emoji"] if species else "🐾"
        care = get_care_stats(active_pet)

        walk_messages = [
            "enjoyed sniffing every fire hydrant in town",
            "chased butterflies through the park",
            "made friends with a squirrel (briefly)",
            "found a shiny rock and brought it back",
            "splashed in every puddle along the way",
            "tried to befriend a cat (it didn't go well)",
            "discovered a secret trail through the woods",
            "did zoomies across the whole field",
        ]
        msg = random.choice(walk_messages)

        embed = discord.Embed(
            title="🦮 Pet Walk!",
            description=f"{emoji} **{active_pet['nickname']}** {msg}!",
            colour=discord.Colour.green(),
        )
        embed.add_field(name="Bucks", value=f"+**{WALK_REWARD_BUCKS:,}**", inline=True)
        embed.add_field(name="Balance", value=f"**{res['new_balance']:,}**", inline=True)
        embed.add_field(name="Energy", value=f"⚡ **{care['energy']}%**", inline=True)
        lb._append_audit_footer(embed, audit["audit_id"])
        await lb._send_response(ctx, embed=embed)

    async def _pet_feed(self, ctx, args: str | None):
        """Feed your active pet for a daily XP + Bucks reward."""
        lb = self.lb
        if not lb:
            return

        if args and args.strip().lower() == "help":
            p = ctx.clean_prefix
            embed = discord.Embed(
                title="🍖 Pet Feed — Help",
                description=(
                    f"`{p}pet feed` — Feed your active pet (free, once per day)\n\n"
                    f"Rewards: **+{FEED_REWARD_BUCKS:,} Bucks** and **+{FEED_XP_BONUS} XP** for your pet."
                ),
                colour=discord.Colour.green(),
            )
            return await lb._send_response(ctx, embed=embed)

        async with self._lock:
            user_data = self._get_user_data(ctx.author.id)
            active_pet = self._get_active_pet(user_data)

        if not active_pet:
            return await lb._send_response(ctx, "❌ You don't have an active pet! Set one with `!pet active <name>`.")

        now = time.time()
        last_feed = active_pet.get("care_fed_at", 0)
        remaining = CARE_COOLDOWN_SECONDS - (now - last_feed)
        if remaining > 0:
            h = int(remaining) // 3600
            m = (int(remaining) % 3600) // 60
            return await lb._send_response(ctx, f"❌ Your pet is still full! Ready to feed again in **{h}h {m}m**.")

        async with self._lock:
            active_pet["care_fed_at"] = now
            xp_result = award_xp(active_pet, FEED_XP_BONUS)
            self._save_data()

        # Award bucks
        res = await lb.server_leaderboard.modify_currency(ctx.author.id, FEED_REWARD_BUCKS)
        audit = await lb._record_audited_transaction(
            user_id=ctx.author.id,
            user_identity=lb._get_audit_identity(ctx.author),
            game_key="pet_shop",
            amount_delta=FEED_REWARD_BUCKS,
            balance_before=res["previous_balance"],
            balance_after=res["new_balance"],
            outcome="pet_feed",
        )

        species = get_species(active_pet["species_id"])
        emoji = species["emoji"] if species else "🐾"
        care = get_care_stats(active_pet)

        feed_messages = [
            "gobbled it up in seconds",
            "savored every bite like a gourmet",
            "did a happy dance before eating",
            "shared a bit with a passing bird (what a pal)",
            "ate so fast it got the hiccups",
            "sniffed it suspiciously, then devoured it",
        ]
        msg = random.choice(feed_messages)

        embed = discord.Embed(
            title="🍖 Pet Fed!",
            description=f"{emoji} **{active_pet['nickname']}** {msg}!",
            colour=discord.Colour.green(),
        )
        embed.add_field(name="Bucks", value=f"+**{FEED_REWARD_BUCKS:,}**", inline=True)
        embed.add_field(name="XP", value=f"+**{FEED_XP_BONUS}**", inline=True)
        embed.add_field(name="Hunger", value=f"❤️ **{care['hunger']}%**", inline=True)
        if xp_result["level_ups"] > 0:
            embed.add_field(name="Level Up!", value=f"⬆️ Now Lv.**{active_pet['level']}**!", inline=True)
        lb._append_audit_footer(embed, audit["audit_id"])
        await lb._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # Groom, Play & Care Status (5G)
    # ------------------------------------------------------------------

    async def _pet_groom(self, ctx):
        """Groom your active pet for a daily hygiene boost, XP, and Bucks reward."""
        lb = self.lb
        if not lb:
            return

        async with self._lock:
            user_data = self._get_user_data(ctx.author.id)
            active_pet = self._get_active_pet(user_data)

        if not active_pet:
            return await lb._send_response(ctx, "❌ You don't have an active pet! Set one with `!pet active <name>`.")

        now = time.time()
        last_groom = active_pet.get("care_groomed_at", 0)
        remaining = CARE_COOLDOWN_SECONDS - (now - last_groom)
        if remaining > 0:
            h = int(remaining) // 3600
            m = (int(remaining) % 3600) // 60
            return await lb._send_response(ctx, f"❌ You already groomed your pet recently! Ready again in **{h}h {m}m**.")

        async with self._lock:
            active_pet["care_groomed_at"] = now
            xp_result = award_xp(active_pet, GROOM_XP_BONUS)
            self._save_data()

        res = await lb.server_leaderboard.modify_currency(ctx.author.id, GROOM_REWARD_BUCKS)
        audit = await lb._record_audited_transaction(
            user_id=ctx.author.id,
            user_identity=lb._get_audit_identity(ctx.author),
            game_key="pet_shop",
            amount_delta=GROOM_REWARD_BUCKS,
            balance_before=res["previous_balance"],
            balance_after=res["new_balance"],
            outcome="pet_groom",
        )

        species = get_species(active_pet["species_id"])
        emoji = species["emoji"] if species else "🐾"
        care = get_care_stats(active_pet)

        groom_messages = [
            "got a luxurious brush-out and emerged sparkling",
            "was brushed until their coat gleamed",
            "enjoyed a full spa treatment and looked smug about it",
            "had every knot untangled with patient care",
            "got the deluxe grooming package and strutted afterward",
            "sat perfectly still for once during grooming",
        ]

        embed = discord.Embed(
            title="🛁 Pet Groomed!",
            description=f"{emoji} **{active_pet['nickname']}** {random.choice(groom_messages)}!",
            colour=discord.Colour.blue(),
        )
        embed.add_field(name="Bucks", value=f"+**{GROOM_REWARD_BUCKS:,}**", inline=True)
        embed.add_field(name="XP", value=f"+**{GROOM_XP_BONUS}**", inline=True)
        embed.add_field(name="Hygiene", value=f"🛁 **{care['hygiene']}%**", inline=True)
        if xp_result["level_ups"] > 0:
            embed.add_field(name="Level Up!", value=f"⬆️ Now Lv.**{active_pet['level']}**!", inline=True)
        lb._append_audit_footer(embed, audit["audit_id"])
        await lb._send_response(ctx, embed=embed)

    async def _pet_play(self, ctx):
        """Play with your active pet for a daily happiness boost, XP, and Bucks reward."""
        lb = self.lb
        if not lb:
            return

        async with self._lock:
            user_data = self._get_user_data(ctx.author.id)
            active_pet = self._get_active_pet(user_data)

        if not active_pet:
            return await lb._send_response(ctx, "❌ You don't have an active pet! Set one with `!pet active <name>`.")

        now = time.time()
        last_play = active_pet.get("care_played_at", 0)
        remaining = CARE_COOLDOWN_SECONDS - (now - last_play)
        if remaining > 0:
            h = int(remaining) // 3600
            m = (int(remaining) % 3600) // 60
            return await lb._send_response(ctx, f"❌ Your pet is still worn out from playing! Ready again in **{h}h {m}m**.")

        async with self._lock:
            active_pet["care_played_at"] = now
            xp_result = award_xp(active_pet, PLAY_XP_BONUS)
            self._save_data()

        res = await lb.server_leaderboard.modify_currency(ctx.author.id, PLAY_REWARD_BUCKS)
        audit = await lb._record_audited_transaction(
            user_id=ctx.author.id,
            user_identity=lb._get_audit_identity(ctx.author),
            game_key="pet_shop",
            amount_delta=PLAY_REWARD_BUCKS,
            balance_before=res["previous_balance"],
            balance_after=res["new_balance"],
            outcome="pet_play",
        )

        species = get_species(active_pet["species_id"])
        emoji = species["emoji"] if species else "🐾"
        care = get_care_stats(active_pet)

        play_messages = [
            "chased a laser pointer around the room for 20 minutes",
            "had the best game of tug-of-war ever recorded",
            "leapt and caught a thrown toy mid-air with style",
            "played hide and seek and somehow won every round",
            "figured out a puzzle toy in record time",
            "did zoomies through a makeshift agility course",
            "had an absolutely iconic fetch session",
            "bounced around until completely and happily exhausted",
        ]

        embed = discord.Embed(
            title="🎾 Playtime!",
            description=f"{emoji} **{active_pet['nickname']}** {random.choice(play_messages)}!",
            colour=discord.Colour.gold(),
        )
        embed.add_field(name="Bucks", value=f"+**{PLAY_REWARD_BUCKS:,}**", inline=True)
        embed.add_field(name="XP", value=f"+**{PLAY_XP_BONUS}**", inline=True)
        embed.add_field(name="Happiness", value=f"😄 **{care['happiness']}%**", inline=True)
        if xp_result["level_ups"] > 0:
            embed.add_field(name="Level Up!", value=f"⬆️ Now Lv.**{active_pet['level']}**!", inline=True)
        lb._append_audit_footer(embed, audit["audit_id"])
        await lb._send_response(ctx, embed=embed)

    async def _pet_care_status(self, ctx, args: str | None = None):
        """Show the tamagotchi-style care dashboard for a pet."""
        lb = self.lb
        if not lb:
            return

        async with self._lock:
            user_data = self._get_user_data(ctx.author.id)
            pet = self._find_pet(user_data, args) if args else self._get_active_pet(user_data)

        if not pet:
            if args:
                return await lb._send_response(ctx, f"❌ No pet found matching **{args}**.")
            return await lb._send_response(ctx, "❌ You don't have an active pet! Set one with `!pet active <name>`.")

        species = get_species(pet["species_id"])
        emoji = species["emoji"] if species else "🐾"
        species_name = species["name"] if species else "Unknown"
        care = get_care_stats(pet)
        now = time.time()

        def bar(value: int) -> str:
            filled = round(value / 10)
            return "█" * filled + "░" * (10 - filled)

        def label(value: int) -> str:
            if value >= 80: return "Great"
            if value >= 60: return "Good"
            if value >= 40: return "Okay"
            if value >= 20: return "Low"
            return "Critical!"

        def cooldown_str(key: str) -> str:
            remaining = CARE_COOLDOWN_SECONDS - (now - pet.get(key, 0))
            if remaining <= 0:
                return "✅ Ready"
            h = int(remaining) // 3600
            m = (int(remaining) % 3600) // 60
            return f"⏳ {h}h {m}m"

        def toy_cooldown_str() -> str:
            remaining = CARE_TOY_COOLDOWN_SECONDS - (now - pet.get("care_toy_at", 0))
            if remaining <= 0:
                return "✅ Ready"
            h = int(remaining) // 3600
            m = (int(remaining) % 3600) // 60
            return f"⏳ {h}h {m}m"

        lines = [
            f"❤️ **Hunger**    {bar(care['hunger'])} {care['hunger']:>3}%  {label(care['hunger'])} — feed: {cooldown_str('care_fed_at')}",
            f"😄 **Happiness** {bar(care['happiness'])} {care['happiness']:>3}%  {label(care['happiness'])} — play: {cooldown_str('care_played_at')}",
            f"🛁 **Hygiene**   {bar(care['hygiene'])} {care['hygiene']:>3}%  {label(care['hygiene'])} — groom: {cooldown_str('care_groomed_at')}",
            f"⚡ **Energy**    {bar(care['energy'])} {care['energy']:>3}%  {label(care['energy'])} — walk: {cooldown_str('care_walked_at')}",
            f"🎾 **Toy Game**  {'─' * 10}        — toy: {toy_cooldown_str()}",
        ]

        overall = sum(care.values()) // 4
        if overall >= 80:
            overall_str = "💚 Thriving!"
            note = f"✨ **Well-loved bonus active:** +{CARE_BONUS_XP_PERCENT}% XP from all battles!"
            colour = discord.Colour.green()
        elif overall >= 60:
            overall_str = "💛 Doing well"
            note = f"Reach 70%+ on all stats for the well-loved XP bonus!"
            colour = discord.Colour.yellow()
        elif overall >= 40:
            overall_str = "🟠 Could be better"
            note = "Your pet needs some attention soon."
            colour = discord.Colour.orange()
        else:
            overall_str = "❤️ Needs attention!"
            note = "⚠️ Neglected pets lose their will to fight — care for them!"
            colour = discord.Colour.red()

        embed = discord.Embed(
            title=f"🐾 {pet['nickname']}'s Care Status",
            description=f"{emoji} **{species_name}** · Lv.{pet['level']}\n\n" + "\n".join(lines) + f"\n\n**Overall:** {overall_str}\n{note}",
            colour=colour,
        )
        embed.set_footer(text="24h: feed · walk · play · groom  |  6h: toy game (buy toys from !shop)")
        await lb._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # Toy mini-game (5T)
    # ------------------------------------------------------------------

    async def _pet_toy(self, ctx, args: str | None):
        """Play a fetch mini-game using a toy from inventory."""
        lb = self.lb
        if not lb:
            return

        async with self._lock:
            user_data = self._get_user_data(ctx.author.id)
            active_pet = self._get_active_pet(user_data)

        if not active_pet:
            return await lb._send_response(ctx, "❌ You don't have an active pet! Set one with `!pet active <name>`.")

        # Check toy cooldown
        now = time.time()
        last_toy = active_pet.get("care_toy_at", 0)
        remaining = CARE_TOY_COOLDOWN_SECONDS - (now - last_toy)
        if remaining > 0:
            h = int(remaining) // 3600
            m = (int(remaining) % 3600) // 60
            return await lb._send_response(ctx, f"❌ Your pet is still worn out from the last toy session! Ready again in **{h}h {m}m**.")

        # Determine which toy to use
        toy_id = args.strip().lower() if args and args.strip().lower() in TOY_DATA else None
        stats = await lb.server_leaderboard.get_user_stats(ctx.author.id)
        inventory = stats.get("inventory", {})

        if toy_id:
            if inventory.get(toy_id, 0) <= 0:
                return await lb._send_response(ctx, f"❌ You don't have any **{TOY_DATA[toy_id]['name']}** in your bag!")
        else:
            # Auto-select best toy available
            toy_id = next((t for t in TOY_PRIORITY if inventory.get(t, 0) > 0), None)
            if not toy_id:
                p = ctx.clean_prefix
                return await lb._send_response(
                    ctx,
                    f"❌ You have no toys in your bag!\n"
                    f"• `{p}buy toy_ball` — Rubber Ball (500 Bucks)\n"
                    f"• `{p}buy toy_rope` — Rope Toy (1,000 Bucks)\n"
                    f"• `{p}buy toy_puzzle` — Puzzle Feeder (2,500 Bucks)"
                )

        # Consume toy and set cooldown before the game starts
        await lb.server_leaderboard.modify_inventory(ctx.author.id, toy_id, -1)
        async with self._lock:
            active_pet["care_toy_at"] = now
            self._save_data()

        toy_info = TOY_DATA[toy_id]
        species = get_species(active_pet["species_id"])
        pet_emoji = species["emoji"] if species else "🐾"

        embed = discord.Embed(
            title=f"🎾 Toy Time — {toy_info['emoji']} {toy_info['name']}!",
            description=(
                f"{pet_emoji} **{active_pet['nickname']}** spotted the **{toy_info['name']}** and went absolutely feral!\n\n"
                f"**Round 1/{FetchMiniGameView.TOTAL_ROUNDS}** — The ball flew somewhere... click a spot to find it!"
            ),
            colour=discord.Colour.gold(),
        )
        embed.set_footer(text=f"+{toy_info['happiness_per_hit']} happiness & +{toy_info['xp_per_hit']} XP per hit · Next session in {CARE_TOY_COOLDOWN_SECONDS // 3600}h")

        view = FetchMiniGameView(self, ctx, active_pet, toy_id)
        msg = await lb._send_response(ctx, embed=embed, view=view)
        if msg:
            view.message = msg

    # ------------------------------------------------------------------
    # Equipment (5C)
    # ------------------------------------------------------------------

    PET_EQUIPMENT = {
        "iron_collar":  {"name": "Iron Collar",  "stat": "defense", "bonus": 5,  "slot": "accessory"},
        "swift_boots":  {"name": "Swift Boots",  "stat": "speed",   "bonus": 5,  "slot": "accessory"},
        "power_fang":   {"name": "Power Fang",   "stat": "attack",  "bonus": 5,  "slot": "accessory"},
        "vitality_gem": {"name": "Vitality Gem", "stat": "hp",      "bonus": 10, "slot": "accessory"},
        "type_charm":   {"name": "Type Charm",   "stat": "type_dmg","bonus": 10, "slot": "charm"},
    }

    async def _pet_equip(self, ctx, args: str | None):
        """Equip an item from inventory onto a pet."""
        lb = self.lb
        if not args:
            return await lb._send_response(ctx, f"❌ Usage: `{ctx.clean_prefix}pet equip <pet_name> <item_id>`")

        if args.strip().lower() == "help":
            p = ctx.clean_prefix
            lines = [f"`{iid}` — {info['name']} (+{info['bonus']} {info['stat'].replace('_', ' ').upper()}, {info['slot']})" for iid, info in self.PET_EQUIPMENT.items()]
            embed = discord.Embed(
                title="🛡️ Pet Equipment — Help",
                description=(
                    f"Equip items to boost your pet's stats.\n\n"
                    f"**Usage:** `{p}pet equip <pet_name> <item_id>`\n"
                    f"**Unequip:** `{p}pet unequip <pet_name> <slot>`\n\n"
                    f"Each pet has **1 accessory** slot and **1 charm** slot.\n"
                    f"Items are consumed on equip.\n\n"
                    f"**Available Equipment:**\n" + "\n".join(lines)
                ),
                colour=discord.Colour.blue(),
            )
            return await lb._send_response(ctx, embed=embed)

        parts = args.split()
        if len(parts) < 2:
            return await lb._send_response(ctx, f"❌ Usage: `{ctx.clean_prefix}pet equip <pet_name> <item_id>`")

        pet_query = parts[0]
        item_id = parts[1].lower()

        if item_id not in self.PET_EQUIPMENT:
            return await lb._send_response(ctx, f"❌ Unknown equipment `{item_id}`. Use `!pet equip help` to see available items.")

        equip_info = self.PET_EQUIPMENT[item_id]
        slot = equip_info["slot"]

        # Take item from inventory
        use_result = await lb.server_leaderboard.modify_inventory(ctx.author.id, item_id, -1)
        if not use_result["success"]:
            return await lb._send_response(ctx, f"❌ You don't have a **{equip_info['name']}** in your inventory! Buy one from the shop first.")

        async with self._lock:
            user_data = self._get_user_data(ctx.author.id)
            pet = self._find_pet(user_data, pet_query)
            if not pet:
                # Refund
                await lb.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                return await lb._send_response(ctx, f"❌ No pet found matching **{pet_query}**. (Item returned)")

            equipment = pet.get("equipment", {})
            if slot in equipment:
                # Refund
                await lb.server_leaderboard.modify_inventory(ctx.author.id, item_id, 1)
                old_item = equipment[slot]
                return await lb._send_response(ctx, f"❌ **{pet['nickname']}** already has a {slot} equipped (`{old_item}`). Unequip it first with `!pet unequip {pet['nickname']} {slot}`.")

            equipment[slot] = item_id
            pet["equipment"] = equipment
            self._save_data()

        embed = discord.Embed(
            title="🛡️ Equipment Equipped!",
            description=f"**{pet['nickname']}** equipped **{equip_info['name']}**!\n+{equip_info['bonus']} {equip_info['stat'].replace('_', ' ').upper()}",
            colour=discord.Colour.green(),
        )
        await lb._send_response(ctx, embed=embed)

    async def _pet_unequip(self, ctx, args: str | None):
        """Unequip an item from a pet (item is lost)."""
        lb = self.lb
        if not args:
            return await lb._send_response(ctx, f"❌ Usage: `{ctx.clean_prefix}pet unequip <pet_name> <slot>`\nSlots: `accessory`, `charm`")

        if args.strip().lower() == "help":
            p = ctx.clean_prefix
            return await lb._send_response(ctx, embed=discord.Embed(
                title="🛡️ Unequip — Help",
                description=f"`{p}pet unequip <pet_name> accessory` — Remove accessory\n`{p}pet unequip <pet_name> charm` — Remove charm\n\n⚠️ Unequipped items are **destroyed**, not returned.",
                colour=discord.Colour.blue(),
            ))

        parts = args.split()
        if len(parts) < 2:
            return await lb._send_response(ctx, f"❌ Usage: `{ctx.clean_prefix}pet unequip <pet_name> <slot>`")

        pet_query = parts[0]
        slot = parts[1].lower()
        if slot not in ("accessory", "charm"):
            return await lb._send_response(ctx, "❌ Slot must be `accessory` or `charm`.")

        async with self._lock:
            user_data = self._get_user_data(ctx.author.id)
            pet = self._find_pet(user_data, pet_query)
            if not pet:
                return await lb._send_response(ctx, f"❌ No pet found matching **{pet_query}**.")

            equipment = pet.get("equipment", {})
            if slot not in equipment:
                return await lb._send_response(ctx, f"❌ **{pet['nickname']}** has nothing in the {slot} slot.")

            removed_id = equipment.pop(slot)
            pet["equipment"] = equipment
            self._save_data()

        equip_info = self.PET_EQUIPMENT.get(removed_id, {})
        name = equip_info.get("name", removed_id)
        await lb._send_response(ctx, embed=discord.Embed(
            title="🛡️ Equipment Removed",
            description=f"**{pet['nickname']}** unequipped **{name}**.\n⚠️ The item has been destroyed.",
            colour=discord.Colour.orange(),
        ))

    # ------------------------------------------------------------------
    # Breeding (5B)
    # ------------------------------------------------------------------

    async def _pet_breed(self, ctx, args: str | None):
        """Breed two max-level pets to produce a new egg."""
        lb = self.lb
        if not lb:
            return

        p = ctx.clean_prefix
        if not args or args.strip().lower() == "help":
            embed = discord.Embed(
                title="🥚 Pet Breeding — Help",
                description=(
                    f"Combine two max-level (Lv.{MAX_LEVEL}) pets to create a new egg!\n\n"
                    f"**Usage:** `{p}pet breed <pet1> <pet2>`\n\n"
                    f"**Rules:**\n"
                    f"• Both pets must be **Lv.{MAX_LEVEL}**\n"
                    f"• Costs **{BREED_COST:,}** Bucks (stud fee)\n"
                    f"• Both parents are **retired** (consumed)\n"
                    f"• Offspring is a random species from the parents' type pools\n"
                    f"• Offspring may inherit a small stat bonus (+2-5%)\n"
                    f"• **24-hour** cooldown between breeds"
                ),
                colour=discord.Colour.purple(),
            )
            return await lb._send_response(ctx, embed=embed)

        parts = args.split(None, 1)
        if len(parts) < 2:
            return await lb._send_response(ctx, f"❌ Usage: `{p}pet breed <pet1> <pet2>`")

        pet1_query, pet2_query = parts[0], parts[1]

        async with self._lock:
            user_data = self._get_user_data(ctx.author.id)
            pet1 = self._find_pet(user_data, pet1_query)
            pet2 = self._find_pet(user_data, pet2_query)

        if not pet1:
            return await lb._send_response(ctx, f"❌ No pet found matching **{pet1_query}**.")
        if not pet2:
            return await lb._send_response(ctx, f"❌ No pet found matching **{pet2_query}**.")
        if pet1["pet_id"] == pet2["pet_id"]:
            return await lb._send_response(ctx, "❌ You can't breed a pet with itself!")
        if pet1["level"] < MAX_LEVEL:
            return await lb._send_response(ctx, f"❌ **{pet1['nickname']}** must be Lv.{MAX_LEVEL} to breed (currently Lv.{pet1['level']}).")
        if pet2["level"] < MAX_LEVEL:
            return await lb._send_response(ctx, f"❌ **{pet2['nickname']}** must be Lv.{MAX_LEVEL} to breed (currently Lv.{pet2['level']}).")

        # Breed cooldown
        now = time.time()
        last_breed = user_data.get("last_breed_time", 0.0)
        if now - last_breed < BREED_COOLDOWN_SECONDS:
            remaining = int(BREED_COOLDOWN_SECONDS - (now - last_breed))
            hours, remainder = divmod(remaining, 3600)
            minutes = remainder // 60
            return await lb._send_response(ctx, f"❌ Breed cooldown: **{hours}h {minutes}m** remaining.")

        # Check slot space
        if len(user_data["pets"]) - 2 + 1 > user_data["max_slots"]:
            # After removing 2 parents and adding 1 offspring
            pass  # This is fine since we're removing 2 and adding 1

        # Deduct cost
        res = await lb.server_leaderboard.modify_currency(ctx.author.id, -BREED_COST)
        if not res["success"]:
            return await lb._send_response(ctx, f"❌ You need **{BREED_COST:,}** Bucks for the stud fee!")

        # Determine offspring
        sp1 = get_species(pet1["species_id"])
        sp2 = get_species(pet2["species_id"])
        parent_types = list({sp1["type"], sp2["type"]}) if sp1 and sp2 else ["fire"]

        # Get base species matching parent types
        offspring_pool = []
        evolved_ids = set()
        for sp in SPECIES.values():
            if sp.get("evolution") and sp["evolution"].get("into"):
                evolved_ids.add(sp["evolution"]["into"])
        for sid, sp in SPECIES.items():
            if sp["type"] in parent_types and sid not in evolved_ids:
                offspring_pool.append(sid)

        if not offspring_pool:
            offspring_pool = list(get_species_by_rarity("common"))

        offspring_species_id = random.choice(offspring_pool)
        is_shiny = random.randint(1, 200) == 1
        offspring = create_pet_instance(ctx.author.id, offspring_species_id, is_shiny)

        # Stat bonus inheritance (+2-5% to one random stat)
        bonus_stat = random.choice(["hp", "attack", "defense", "speed"])
        bonus_pct = random.uniform(0.02, 0.05)
        offspring["stats"][bonus_stat] = math.floor(offspring["stats"][bonus_stat] * (1 + bonus_pct))
        offspring["inherited_bonus"] = {bonus_stat: round(bonus_pct * 100, 1)}

        # Remove parents, add offspring, set cooldown
        async with self._lock:
            user_data = self._get_user_data(ctx.author.id)
            pet1_id = pet1["pet_id"]
            pet2_id = pet2["pet_id"]
            user_data["pets"] = [p for p in user_data["pets"] if p["pet_id"] not in (pet1_id, pet2_id)]
            if user_data.get("active_pet_id") in (pet1_id, pet2_id):
                user_data["active_pet_id"] = None
            user_data["pets"].append(offspring)
            if not user_data.get("active_pet_id") and user_data["pets"]:
                user_data["pets"][0]["is_active"] = True
                user_data["active_pet_id"] = user_data["pets"][0]["pet_id"]
            user_data["last_breed_time"] = now
            self._save_data()

        off_species = get_species(offspring_species_id)
        type_emoji = TYPE_EMOJIS.get(off_species["type"], "")
        shiny_text = "✨ **SHINY!** ✨ " if is_shiny else ""

        embed = discord.Embed(
            title="🥚 Breeding Complete!",
            description=(
                f"**{pet1['nickname']}** and **{pet2['nickname']}** have retired.\n\n"
                f"{shiny_text}Their offspring hatched:\n"
                f"{off_species['emoji']} **{off_species['name']}** — {type_emoji} {off_species['type'].title()}"
            ),
            colour=discord.Colour.purple(),
        )
        embed.add_field(name="Level", value="1", inline=True)
        embed.add_field(name="Inherited Bonus", value=f"+{offspring['inherited_bonus'][bonus_stat]}% {bonus_stat.upper()}", inline=True)
        embed.add_field(name="Cost", value=f"-{BREED_COST:,} Bucks", inline=True)
        embed.set_footer(text=f"Slots: {len(user_data['pets'])}/{user_data['max_slots']}")
        await lb._send_response(ctx, embed=embed)

        # Audit
        await lb._record_audited_transaction(
            user_id=ctx.author.id,
            user_identity=lb._get_audit_identity(ctx.author),
            game_key="pet_shop",
            amount_delta=-BREED_COST,
            balance_before=res["previous_balance"],
            balance_after=res["new_balance"],
            outcome=f"breed_{offspring_species_id}",
        )

    # ------------------------------------------------------------------
    # Bestiary
    # ------------------------------------------------------------------

    async def _bestiary_list(self, ctx):
        lb = self.lb
        async with self._lock:
            user_data = self._get_user_data(ctx.author.id)
        owned_species = {p["species_id"] for p in user_data["pets"]}

        # Group by rarity, excluding evolved forms
        evolved_ids = set()
        for sp in SPECIES.values():
            if sp.get("evolution") and sp["evolution"].get("into"):
                evolved_ids.add(sp["evolution"]["into"])

        sections = []
        for rarity in ("common", "uncommon", "rare"):
            lines = []
            for sid, sp in SPECIES.items():
                if sp["rarity"] != rarity or sid in evolved_ids:
                    continue
                if sid in owned_species:
                    type_emoji = TYPE_EMOJIS.get(sp["type"], "")
                    lines.append(f"{sp['emoji']} **{sp['name']}** — {type_emoji} {sp['type'].title()}")
                else:
                    lines.append(f"❓ **???** — ???")
            if lines:
                sections.append(f"**{rarity.title()}**\n" + "\n".join(lines))

        embed = discord.Embed(
            title="📖 Bestiary",
            description="\n\n".join(sections) if sections else "No species discovered yet!",
            colour=discord.Colour.dark_purple(),
        )
        discovered = len(owned_species - evolved_ids)
        total = len([sid for sid in SPECIES if sid not in evolved_ids])
        embed.set_footer(text=f"Discovered: {discovered}/{total}")
        await lb._send_response(ctx, embed=embed)

    async def _bestiary_detail(self, ctx, query: str):
        lb = self.lb
        query_lower = query.lower()
        species = None
        species_id = None
        for sid, sp in SPECIES.items():
            if sp["name"].lower() == query_lower or sid == query_lower:
                species = sp
                species_id = sid
                break

        if not species:
            return await lb._send_response(ctx, f"❌ No species found matching **{query}**.")

        type_emoji = TYPE_EMOJIS.get(species["type"], "")
        rarity_color = RARITY_TIERS.get(species["rarity"], {}).get("color", 0x95a5a6)

        embed = discord.Embed(
            title=f"{species['emoji']} {species['name']}",
            description=species["description"],
            colour=rarity_color,
        )
        embed.add_field(name="Type", value=f"{type_emoji} {species['type'].title()}", inline=True)
        embed.add_field(name="Rarity", value=species["rarity"].title(), inline=True)

        bs = species["base_stats"]
        embed.add_field(
            name="Base Stats",
            value=f"❤️ HP: {bs['hp']} · ⚔️ ATK: {bs['attack']} · 🛡️ DEF: {bs['defense']} · 💨 SPD: {bs['speed']}",
            inline=False,
        )

        move_lines = []
        for mid in species["moves"][:4]:
            m = get_move(mid)
            if m:
                mt_emoji = TYPE_EMOJIS.get(m["type"], "")
                pow_str = f"Pow:{m['power']}" if m["power"] > 0 else "Status"
                move_lines.append(f"{mt_emoji} **{m['name']}** — {pow_str} · Acc:{m['accuracy']}%")
        embed.add_field(name="Moves", value="\n".join(move_lines) if move_lines else "None", inline=False)

        if species.get("evolution"):
            evo = species["evolution"]
            evo_sp = get_species(evo["into"])
            evo_name = evo_sp["name"] if evo_sp else evo["into"]
            embed.add_field(name="Evolution", value=f"→ **{evo_name}** at Lv.{evo['level']}", inline=False)

        await lb._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # Boss Battles (5D)
    # ------------------------------------------------------------------

    @commands.command(name="bossbattle", aliases=["raidboss", "boss"])
    async def boss_battle_cmd(self, ctx, action: str = None):
        """Fight the weekly raid boss with your active pet."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "pets"):
            return

        p = ctx.clean_prefix
        if action and action.lower() == "help":
            embed = discord.Embed(
                title="🐲 Boss Battle — Help",
                description=(
                    f"Fight a legendary raid boss! Damage persists across challengers.\n\n"
                    f"**Commands:**\n"
                    f"`{p}bossbattle` — View current boss status or attack\n"
                    f"`{p}bossbattle leaderboard` / `{p}bossbattle lb` — Top damage dealers\n"
                    f"`{p}bossbattle help` — This help text\n\n"
                    f"**Admin:**\n"
                    f"`{p}bossbattle spawn` — Spawn a new boss (admin only)\n\n"
                    f"**Rules:**\n"
                    f"• Your active pet attacks the boss once per attempt\n"
                    f"• Damage persists — everyone chips away at the boss HP\n"
                    f"• The killing-blow player wins the boss as a pet!\n"
                    f"• Top 10 damage dealers earn bonus Bucks\n"
                    f"• Each attempt has a {BATTLE_COOLDOWN_SECONDS}s cooldown"
                ),
                colour=discord.Colour.dark_red(),
            )
            return await lb._send_response(ctx, embed=embed)

        if action and action.lower() == "spawn":
            if not lb._is_admin_user(ctx.author.id):
                return await lb._send_response(ctx, "❌ Admin only.")
            return await self._boss_spawn(ctx)

        if action and action.lower() in ("leaderboard", "lb"):
            return await self._boss_leaderboard(ctx)

        if not self._boss_data or self._boss_data.get("defeated"):
            return await lb._send_response(ctx, f"🐲 No active boss right now. An admin can spawn one with `{p}bossbattle spawn`.")

        # Attack the boss
        async with self._lock:
            user_data = self._get_user_data(ctx.author.id)
            active_pet = self._get_active_pet(user_data)

        if not active_pet:
            return await lb._send_response(ctx, "❌ You need an active pet! Use `!pet active <name>`.")

        # Cooldown
        now = time.time()
        cd = user_data.get("boss_cooldown", 0.0)
        if now < cd:
            remaining = int(cd - now)
            return await lb._send_response(ctx, f"❌ Boss cooldown: **{remaining}s** remaining.")

        player_pet = BattlePet(active_pet)
        boss_data = self._boss_data

        # Player attacks boss (3 turns of damage)
        rng = random.Random()
        total_damage = 0
        log_lines = []
        for turn in range(3):
            move_id = rng.choice(player_pet.move_ids)
            move = get_move(move_id)
            if not move or move["power"] == 0:
                move = get_move("tackle")
                if not move:
                    continue
            damage, _ = calculate_damage(
                player_pet.level, move["power"],
                player_pet.effective_attack, boss_data.get("defense", 60),
                move["type"], boss_data.get("type", "fire"),
                rng,
                type_charm=getattr(player_pet, "has_type_charm", False),
            )
            total_damage += damage
            type_emoji = TYPE_EMOJIS.get(move["type"], "")
            log_lines.append(f"{type_emoji} **{move['name']}** dealt **{damage}** damage!")

        # Apply damage
        boss_data["current_hp"] = max(0, boss_data["current_hp"] - total_damage)

        # Track damage dealers
        uid_str = str(ctx.author.id)
        if "damage_dealt" not in boss_data:
            boss_data["damage_dealt"] = {}
        boss_data["damage_dealt"][uid_str] = boss_data["damage_dealt"].get(uid_str, 0) + total_damage

        # Set cooldown
        async with self._lock:
            user_data["boss_cooldown"] = now + BATTLE_COOLDOWN_SECONDS
            self._save_data()
        self._save_boss_data()

        bucks_earned = total_damage * BOSS_REWARD_BUCKS_PER_DMG
        await lb.server_leaderboard.modify_currency(ctx.author.id, bucks_earned)

        boss_name = boss_data.get("name", "Raid Boss")
        boss_emoji = boss_data.get("emoji", "🐲")
        hp_ratio = boss_data["current_hp"] / max(boss_data["max_hp"], 1)
        hp_bar_len = 20
        filled = round(hp_ratio * hp_bar_len)
        hp_bar = "█" * filled + "░" * (hp_bar_len - filled)

        embed = discord.Embed(
            title=f"⚔️ Boss Attack — {boss_emoji} {boss_name}",
            colour=discord.Colour.dark_red(),
        )
        embed.description = "\n".join(log_lines)
        embed.add_field(name="Total Damage", value=f"**{total_damage:,}**", inline=True)
        embed.add_field(name="Bucks Earned", value=f"+**{bucks_earned:,}**", inline=True)
        embed.add_field(name="Boss HP", value=f"{hp_bar} {boss_data['current_hp']:,}/{boss_data['max_hp']:,}", inline=False)

        # Check if boss is defeated
        if boss_data["current_hp"] <= 0:
            boss_data["defeated"] = True
            boss_data["killed_by"] = ctx.author.id
            self._save_boss_data()

            # Award the boss as a pet to the killing-blow player
            boss_species_id = boss_data.get("species_id")
            if boss_species_id and boss_species_id in SPECIES:
                boss_pet = create_pet_instance(ctx.author.id, boss_species_id, is_shiny=False)
                boss_pet["level"] = 25  # Start at a decent level
                from utils.pet_models import compute_all_stats
                boss_pet["stats"] = compute_all_stats(SPECIES[boss_species_id]["base_stats"], 25)
                async with self._lock:
                    user_data = self._get_user_data(ctx.author.id)
                    user_data["pets"].append(boss_pet)
                    self._save_data()

            embed.add_field(
                name="🎉 BOSS DEFEATED!",
                value=f"{ctx.author.mention} dealt the killing blow and received **{boss_name}** as a pet!",
                inline=False,
            )

            # Bonus bucks for top 10
            sorted_dealers = sorted(boss_data.get("damage_dealt", {}).items(), key=lambda x: x[1], reverse=True)[:10]
            if sorted_dealers:
                bonus_lines = []
                for rank, (uid, dmg) in enumerate(sorted_dealers, 1):
                    bonus = max(500, 5000 - (rank - 1) * 500)
                    await lb.server_leaderboard.modify_currency(int(uid), bonus)
                    member = ctx.guild.get_member(int(uid))
                    name = member.display_name if member else f"User#{uid}"
                    bonus_lines.append(f"**{rank}.** {name} — {dmg:,} dmg → +{bonus:,} Bucks")
                embed.add_field(name="🏆 Top Damage Dealers", value="\n".join(bonus_lines), inline=False)

        await lb._send_response(ctx, embed=embed)

    async def _boss_spawn(self, ctx):
        """Admin: spawn a new boss."""
        lb = self.lb
        # Pick a random rare species as the boss
        rare_ids = get_species_by_rarity("rare")
        if not rare_ids:
            return await lb._send_response(ctx, "❌ No rare species available for boss.")

        species_id = random.choice(rare_ids)
        species = get_species(species_id)
        base_hp = species["base_stats"]["hp"]
        boss_hp = base_hp * BOSS_HP_MULTIPLIER * 10  # Massive HP pool

        self._boss_data = {
            "species_id": species_id,
            "name": species["name"],
            "emoji": species["emoji"],
            "type": species["type"],
            "defense": species["base_stats"]["defense"] + 20,  # Tougher than normal
            "max_hp": boss_hp,
            "current_hp": boss_hp,
            "defeated": False,
            "killed_by": None,
            "damage_dealt": {},
            "spawned_at": time.time(),
        }
        self._save_boss_data()

        type_emoji = TYPE_EMOJIS.get(species["type"], "")
        embed = discord.Embed(
            title=f"🐲 RAID BOSS SPAWNED!",
            description=(
                f"{species['emoji']} **{species['name']}** has appeared!\n\n"
                f"Type: {type_emoji} {species['type'].title()}\n"
                f"HP: **{boss_hp:,}**\n\n"
                f"Use `!bossbattle` to attack! The killing blow wins the boss as a pet!"
            ),
            colour=discord.Colour.dark_red(),
        )
        await lb._send_response(ctx, embed=embed)

    async def _boss_leaderboard(self, ctx):
        lb = self.lb
        if not self._boss_data:
            return await lb._send_response(ctx, "🐲 No boss data available.")

        dealers = self._boss_data.get("damage_dealt", {})
        if not dealers:
            return await lb._send_response(ctx, "🐲 No one has attacked the boss yet!")

        sorted_dealers = sorted(dealers.items(), key=lambda x: x[1], reverse=True)[:15]
        medals = ["🥇", "🥈", "🥉"]
        lines = []
        for i, (uid, dmg) in enumerate(sorted_dealers):
            prefix = medals[i] if i < 3 else f"**{i+1}.**"
            member = ctx.guild.get_member(int(uid))
            name = member.display_name if member else f"User#{uid}"
            lines.append(f"{prefix} **{name}** — {dmg:,} damage")

        boss_name = self._boss_data.get("name", "Boss")
        status = "DEFEATED" if self._boss_data.get("defeated") else f"HP: {self._boss_data['current_hp']:,}/{self._boss_data['max_hp']:,}"

        embed = discord.Embed(
            title=f"🐲 {boss_name} — Damage Leaderboard",
            description="\n".join(lines),
            colour=discord.Colour.dark_red(),
        )
        embed.set_footer(text=status)
        await lb._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # Tournaments (5E)
    # ------------------------------------------------------------------

    @commands.command(name="pettournament", aliases=["pettourney", "ptourney"])
    async def tournament_cmd(self, ctx, action: str = None):
        """Pet battle tournament system."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return

        p = ctx.clean_prefix
        if not action or action.lower() == "help":
            embed = discord.Embed(
                title="🏆 Pet Tournament — Help",
                description=(
                    f"Single-elimination pet battle tournaments!\n\n"
                    f"**Commands:**\n"
                    f"`{p}pettournament start` — Create a new tournament (admin)\n"
                    f"`{p}pettournament join` — Join the open tournament\n"
                    f"`{p}pettournament status` — View bracket and progress\n"
                    f"`{p}pettournament help` — This help text\n\n"
                    f"**Rules:**\n"
                    f"• Entry fee: **{TOURNAMENT_ENTRY_FEE:,}** Bucks (goes to prize pool)\n"
                    f"• {TOURNAMENT_MIN_PLAYERS}-{TOURNAMENT_MAX_PLAYERS} players\n"
                    f"• Single elimination — lose and you're out\n"
                    f"• Battles are auto-resolved based on pet stats + type advantage\n"
                    f"• Winner takes the entire prize pool!"
                ),
                colour=discord.Colour.gold(),
            )
            return await lb._send_response(ctx, embed=embed)

        action = action.lower()
        if action == "start":
            if not lb._is_admin_user(ctx.author.id):
                return await lb._send_response(ctx, "❌ Admin only.")
            if self._tournament and not self._tournament.get("finished"):
                return await lb._send_response(ctx, "❌ A tournament is already in progress!")
            self._tournament = {
                "state": "registration",
                "players": [],
                "bracket": [],
                "round": 0,
                "prize_pool": 0,
                "finished": False,
                "champion": None,
            }
            embed = discord.Embed(
                title="🏆 Pet Tournament — Registration Open!",
                description=(
                    f"A new tournament has been announced!\n\n"
                    f"Entry fee: **{TOURNAMENT_ENTRY_FEE:,}** Bucks\n"
                    f"Use `{p}pettournament join` to enter!\n"
                    f"An admin will use `{p}pettournament begin` when ready."
                ),
                colour=discord.Colour.gold(),
            )
            return await lb._send_response(ctx, embed=embed)

        elif action == "join":
            if not self._tournament or self._tournament.get("state") != "registration":
                return await lb._send_response(ctx, "❌ No tournament open for registration.")
            if ctx.author.id in [p["user_id"] for p in self._tournament["players"]]:
                return await lb._send_response(ctx, "❌ You're already registered!")
            if len(self._tournament["players"]) >= TOURNAMENT_MAX_PLAYERS:
                return await lb._send_response(ctx, "❌ Tournament is full!")

            async with self._lock:
                user_data = self._get_user_data(ctx.author.id)
                pet = self._get_active_pet(user_data)
            if not pet:
                return await lb._send_response(ctx, "❌ You need an active pet to enter!")

            res = await lb.server_leaderboard.modify_currency(ctx.author.id, -TOURNAMENT_ENTRY_FEE)
            if not res["success"]:
                return await lb._send_response(ctx, f"❌ You need **{TOURNAMENT_ENTRY_FEE:,}** Bucks for the entry fee!")

            self._tournament["players"].append({
                "user_id": ctx.author.id,
                "pet_data": dict(pet),
                "display_name": ctx.author.display_name,
                "eliminated": False,
            })
            self._tournament["prize_pool"] += TOURNAMENT_ENTRY_FEE

            species = get_species(pet["species_id"])
            embed = discord.Embed(
                title="🏆 Tournament — Registered!",
                description=(
                    f"**{ctx.author.display_name}** entered with {species['emoji']} **{pet['nickname']}** (Lv.{pet['level']})!\n\n"
                    f"Players: **{len(self._tournament['players'])}/{TOURNAMENT_MAX_PLAYERS}**\n"
                    f"Prize pool: **{self._tournament['prize_pool']:,}** Bucks"
                ),
                colour=discord.Colour.gold(),
            )
            return await lb._send_response(ctx, embed=embed)

        elif action == "begin":
            if not lb._is_admin_user(ctx.author.id):
                return await lb._send_response(ctx, "❌ Admin only.")
            if not self._tournament or self._tournament.get("state") != "registration":
                return await lb._send_response(ctx, "❌ No tournament in registration phase.")
            players = self._tournament["players"]
            if len(players) < TOURNAMENT_MIN_PLAYERS:
                return await lb._send_response(ctx, f"❌ Need at least {TOURNAMENT_MIN_PLAYERS} players (have {len(players)}).")

            # Seed by pet level, then shuffle within same level
            players.sort(key=lambda p: p["pet_data"]["level"], reverse=True)
            # Pad to power of 2
            bracket_size = 1
            while bracket_size < len(players):
                bracket_size *= 2
            while len(players) < bracket_size:
                players.append({"user_id": 0, "pet_data": None, "display_name": "BYE", "eliminated": True})

            self._tournament["state"] = "in_progress"
            self._tournament["bracket"] = players
            self._tournament["round"] = 1

            await self._run_tournament_round(ctx)

        elif action == "status":
            if not self._tournament:
                return await lb._send_response(ctx, "❌ No tournament in progress.")
            players = [p for p in self._tournament.get("players", []) if not p.get("eliminated")]
            total = len(self._tournament.get("players", []))
            state = self._tournament.get("state", "unknown")
            champion = self._tournament.get("champion")

            lines = []
            for p in self._tournament.get("players", []):
                status = "❌" if p.get("eliminated") else "✅"
                if champion and p["user_id"] == champion:
                    status = "🏆"
                pet = p.get("pet_data")
                pet_info = f" — Lv.{pet['level']}" if pet else ""
                lines.append(f"{status} **{p['display_name']}**{pet_info}")

            embed = discord.Embed(
                title=f"🏆 Tournament — Round {self._tournament.get('round', '?')}",
                description="\n".join(lines) if lines else "No players",
                colour=discord.Colour.gold(),
            )
            embed.add_field(name="State", value=state.replace("_", " ").title(), inline=True)
            embed.add_field(name="Prize Pool", value=f"**{self._tournament.get('prize_pool', 0):,}** Bucks", inline=True)
            embed.add_field(name="Remaining", value=f"{len(players)}/{total}", inline=True)
            await lb._send_response(ctx, embed=embed)
        else:
            return await lb._send_response(ctx, f"❌ Unknown action. Use `{p}pettournament help`.")

    async def _run_tournament_round(self, ctx):
        """Auto-resolve one round of the tournament bracket."""
        lb = self.lb
        bracket = self._tournament["bracket"]
        active = [p for p in bracket if not p.get("eliminated")]
        rng = random.Random()

        if len(active) <= 1:
            # Tournament over
            if active:
                winner = active[0]
                self._tournament["champion"] = winner["user_id"]
                self._tournament["finished"] = True
                self._tournament["state"] = "finished"
                prize = self._tournament["prize_pool"]
                await lb.server_leaderboard.modify_currency(winner["user_id"], prize)
                embed = discord.Embed(
                    title="🏆 TOURNAMENT CHAMPION!",
                    description=f"**{winner['display_name']}** wins the tournament and **{prize:,}** Bucks!",
                    colour=discord.Colour.gold(),
                )
                return await lb._send_response(ctx, embed=embed)
            return

        # Pair up
        results = []
        for i in range(0, len(active), 2):
            if i + 1 >= len(active):
                results.append(f"✅ **{active[i]['display_name']}** gets a bye!")
                continue

            p1 = active[i]
            p2 = active[i + 1]

            if p1["user_id"] == 0:
                results.append(f"✅ **{p2['display_name']}** gets a bye!")
                continue
            if p2["user_id"] == 0:
                results.append(f"✅ **{p1['display_name']}** gets a bye!")
                continue

            # Simulate battle
            pet1 = BattlePet(p1["pet_data"])
            pet2 = BattlePet(p2["pet_data"])

            for _ in range(50):  # Max 50 turns
                if not pet1.is_alive or not pet2.is_alive:
                    break
                # Both attack
                m1 = get_move(rng.choice(pet1.move_ids))
                m2 = get_move(rng.choice(pet2.move_ids))
                if m1 and m1["power"] > 0:
                    dmg, _ = calculate_damage(pet1.level, m1["power"], pet1.effective_attack, pet2.effective_defense, m1["type"], pet2.pet_type, rng)
                    pet2.take_damage(dmg)
                if pet2.is_alive and m2 and m2["power"] > 0:
                    dmg, _ = calculate_damage(pet2.level, m2["power"], pet2.effective_attack, pet1.effective_defense, m2["type"], pet1.pet_type, rng)
                    pet1.take_damage(dmg)

            if pet1.is_alive and not pet2.is_alive:
                winner, loser = p1, p2
            elif pet2.is_alive and not pet1.is_alive:
                winner, loser = p2, p1
            else:
                # Tiebreak: whoever has more HP
                winner, loser = (p1, p2) if pet1.current_hp >= pet2.current_hp else (p2, p1)

            loser["eliminated"] = True
            sp_w = get_species(winner["pet_data"]["species_id"])
            sp_l = get_species(loser["pet_data"]["species_id"])
            w_emoji = sp_w["emoji"] if sp_w else "🐾"
            l_emoji = sp_l["emoji"] if sp_l else "🐾"
            results.append(f"⚔️ {w_emoji} **{winner['display_name']}** defeats {l_emoji} **{loser['display_name']}**")

        round_num = self._tournament["round"]
        embed = discord.Embed(
            title=f"🏆 Tournament — Round {round_num} Results",
            description="\n".join(results),
            colour=discord.Colour.gold(),
        )
        remaining = len([p for p in bracket if not p.get("eliminated")])
        embed.set_footer(text=f"{remaining} players remain · Prize pool: {self._tournament['prize_pool']:,} Bucks")
        await lb._send_response(ctx, embed=embed)

        self._tournament["round"] += 1

        # Auto-advance if still players
        remaining_players = [p for p in bracket if not p.get("eliminated")]
        if len(remaining_players) > 1:
            await asyncio.sleep(3)
            await self._run_tournament_round(ctx)
        elif len(remaining_players) == 1:
            await asyncio.sleep(2)
            await self._run_tournament_round(ctx)

    # ------------------------------------------------------------------
    # Custom Pet Creator (5G)
    # ------------------------------------------------------------------

    @commands.command(name="petcreate")
    async def pet_create_cmd(self, ctx, *, args: str = None):
        """Admin: Create a custom pet species."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return

        p = ctx.clean_prefix
        if not args or args.strip().lower() == "help":
            embed = discord.Embed(
                title="🎨 Pet Creator — Help",
                description=(
                    f"Create custom pet species! (Admin only)\n\n"
                    f"**Usage:**\n"
                    f"`{p}petcreate <id> <name> <type> <rarity> <hp> <atk> <def> <spd> <move1> <move2> <move3> <move4> [emoji] [description...]`\n\n"
                    f"**Example:**\n"
                    f"`{p}petcreate shadowcat Shadowcat fire rare 70 75 60 55 ember fire_fang flame_burst inferno 🐱‍👤 A mysterious feline of shadow and flame`\n\n"
                    f"**Evolution:**\n"
                    f"`{p}petcreate evolve <base_id> <evolved_id> <level>` — Link evolution chain\n\n"
                    f"**Delete:**\n"
                    f"`{p}petcreate delete <species_id>` — Remove a custom species\n\n"
                    f"**Rules:** Stats 20-100, type must exist, moves must exist, ID must be unique."
                ),
                colour=discord.Colour.dark_purple(),
            )
            return await lb._send_response(ctx, embed=embed)

        if not lb._is_admin_user(ctx.author.id):
            return await lb._send_response(ctx, "❌ Admin only.")

        parts = args.split()

        # Sub-commands
        if parts[0].lower() == "evolve":
            if len(parts) < 4:
                return await lb._send_response(ctx, f"❌ Usage: `{p}petcreate evolve <base_id> <evolved_id> <level>`")
            base_id, evo_id = parts[1].lower(), parts[2].lower()
            try:
                evo_level = int(parts[3])
            except ValueError:
                return await lb._send_response(ctx, "❌ Level must be a number.")
            if base_id not in SPECIES:
                return await lb._send_response(ctx, f"❌ Species `{base_id}` not found.")
            if evo_id not in SPECIES:
                return await lb._send_response(ctx, f"❌ Species `{evo_id}` not found.")
            SPECIES[base_id]["evolution"] = {"into": evo_id, "level": evo_level}
            SPECIES[base_id]["custom"] = True
            self._save_custom_pets()
            return await lb._send_response(ctx, embed=discord.Embed(
                title="🔗 Evolution Linked!",
                description=f"**{SPECIES[base_id]['name']}** → **{SPECIES[evo_id]['name']}** at Lv.{evo_level}",
                colour=discord.Colour.green(),
            ))

        if parts[0].lower() == "delete":
            if len(parts) < 2:
                return await lb._send_response(ctx, f"❌ Usage: `{p}petcreate delete <species_id>`")
            sid = parts[1].lower()
            if sid not in SPECIES or not SPECIES[sid].get("custom"):
                return await lb._send_response(ctx, f"❌ `{sid}` is not a custom species (can only delete custom ones).")
            del SPECIES[sid]
            self._save_custom_pets()
            return await lb._send_response(ctx, f"✅ Custom species `{sid}` deleted.")

        # Main creation
        if len(parts) < 12:
            return await lb._send_response(ctx, f"❌ Not enough arguments. Use `{p}petcreate help`.")

        species_id = parts[0].lower()
        name = parts[1]
        pet_type = parts[2].lower()
        rarity = parts[3].lower()

        try:
            hp, atk, defense, spd = int(parts[4]), int(parts[5]), int(parts[6]), int(parts[7])
        except ValueError:
            return await lb._send_response(ctx, "❌ Stats must be numbers.")

        moves = [parts[8].lower(), parts[9].lower(), parts[10].lower(), parts[11].lower()]

        emoji = parts[12] if len(parts) > 12 and not parts[12].isalpha() else TYPE_EMOJIS.get(pet_type, "❓")
        desc_start = 13 if len(parts) > 12 and not parts[12].isalpha() else 12
        description = " ".join(parts[desc_start:]) if len(parts) > desc_start else "A custom creature."

        # Validation
        if species_id in SPECIES:
            return await lb._send_response(ctx, f"❌ Species ID `{species_id}` already exists.")
        all_types = list(TYPE_CHART.keys())
        if pet_type not in all_types:
            return await lb._send_response(ctx, f"❌ Unknown type `{pet_type}`. Valid: {', '.join(all_types)}")
        if rarity not in RARITY_TIERS:
            return await lb._send_response(ctx, f"❌ Unknown rarity. Valid: {', '.join(RARITY_TIERS.keys())}")
        for stat_val, stat_name in [(hp, "HP"), (atk, "ATK"), (defense, "DEF"), (spd, "SPD")]:
            if not 20 <= stat_val <= 100:
                return await lb._send_response(ctx, f"❌ {stat_name} must be 20-100 (got {stat_val}).")
        for mid in moves:
            if mid not in MOVES:
                return await lb._send_response(ctx, f"❌ Unknown move `{mid}`. Check available moves in the bestiary.")

        SPECIES[species_id] = {
            "name": name,
            "type": pet_type,
            "rarity": rarity,
            "base_stats": {"hp": hp, "attack": atk, "defense": defense, "speed": spd},
            "moves": moves,
            "evolution": None,
            "description": description,
            "emoji": emoji,
            "custom": True,
        }
        self._save_custom_pets()

        type_emoji = TYPE_EMOJIS.get(pet_type, "")
        embed = discord.Embed(
            title="🎨 Custom Pet Created!",
            description=f"{emoji} **{name}** — {type_emoji} {pet_type.title()} ({rarity.title()})",
            colour=RARITY_TIERS[rarity]["color"],
        )
        embed.add_field(name="Stats", value=f"❤️ HP:{hp} ⚔️ ATK:{atk} 🛡️ DEF:{defense} 💨 SPD:{spd}", inline=False)
        embed.add_field(name="Moves", value=", ".join(moves), inline=False)
        embed.add_field(name="Description", value=description, inline=False)
        embed.set_footer(text=f"ID: {species_id} · Now available in eggs of matching rarity")
        await lb._send_response(ctx, embed=embed)

    @commands.command(name="movecreate")
    async def move_create_cmd(self, ctx, *, args: str = None):
        """Admin: Create a custom move."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return

        p = ctx.clean_prefix
        if not args or args.strip().lower() == "help":
            embed = discord.Embed(
                title="🎨 Move Creator — Help",
                description=(
                    f"Create custom moves! (Admin only)\n\n"
                    f"**Usage:**\n"
                    f"`{p}movecreate <id> <name> <type> <power> <accuracy> <category> [effect] [effect_chance] [description...]`\n\n"
                    f"**Example:**\n"
                    f"`{p}movecreate shadow_bolt Shadow Bolt electric 65 90 attack stun 15 A bolt of dark energy`\n\n"
                    f"**Categories:** attack, status\n"
                    f"**Effects:** burn, stun, attack_down, defense_down, defense_up, speed_down\n"
                    f"**Power:** 0 for status moves, 20-100 for attacks"
                ),
                colour=discord.Colour.dark_purple(),
            )
            return await lb._send_response(ctx, embed=embed)

        if not lb._is_admin_user(ctx.author.id):
            return await lb._send_response(ctx, "❌ Admin only.")

        parts = args.split()
        if len(parts) < 6:
            return await lb._send_response(ctx, f"❌ Not enough arguments. Use `{p}movecreate help`.")

        move_id = parts[0].lower()
        name = parts[1] if not parts[1][0].isupper() or len(parts) < 7 else " ".join(parts[1:3]) if parts[2][0].isupper() else parts[1]

        # Simple parse: id name type power accuracy category [effect effect_chance desc...]
        # Re-parse more carefully
        move_id = parts[0].lower()
        move_type = None
        all_types = list(TYPE_CHART.keys())

        # Find the type argument (first arg that's a valid type)
        type_idx = None
        for i in range(1, len(parts)):
            if parts[i].lower() in all_types:
                type_idx = i
                break

        if type_idx is None:
            return await lb._send_response(ctx, f"❌ No valid type found. Valid: {', '.join(all_types)}")

        name = " ".join(parts[1:type_idx])
        move_type = parts[type_idx].lower()

        try:
            power = int(parts[type_idx + 1])
            accuracy = int(parts[type_idx + 2])
        except (ValueError, IndexError):
            return await lb._send_response(ctx, "❌ Power and accuracy must be numbers.")

        category = parts[type_idx + 3].lower() if len(parts) > type_idx + 3 else "attack"
        if category not in ("attack", "status"):
            return await lb._send_response(ctx, "❌ Category must be `attack` or `status`.")

        effect = None
        effect_chance = 0
        desc_parts = []
        idx = type_idx + 4
        valid_effects = {"burn", "stun", "attack_down", "defense_down", "defense_up", "speed_down"}
        if idx < len(parts) and parts[idx].lower() in valid_effects:
            effect = parts[idx].lower()
            idx += 1
            if idx < len(parts):
                try:
                    effect_chance = int(parts[idx])
                    idx += 1
                except ValueError:
                    pass
        desc_parts = parts[idx:]
        description = " ".join(desc_parts) if desc_parts else "A custom move."

        if move_id in MOVES:
            return await lb._send_response(ctx, f"❌ Move `{move_id}` already exists.")
        if not (0 <= power <= 100):
            return await lb._send_response(ctx, "❌ Power must be 0-100.")
        if not (50 <= accuracy <= 100):
            return await lb._send_response(ctx, "❌ Accuracy must be 50-100.")

        MOVES[move_id] = {
            "name": name,
            "type": move_type,
            "power": power,
            "accuracy": accuracy,
            "category": category,
            "effect": effect,
            "effect_chance": effect_chance,
            "description": description,
            "custom": True,
        }
        self._save_custom_pets()

        type_emoji = TYPE_EMOJIS.get(move_type, "")
        embed = discord.Embed(
            title="🎨 Custom Move Created!",
            description=f"{type_emoji} **{name}** (`{move_id}`)",
            colour=discord.Colour.green(),
        )
        pow_str = f"Power: {power}" if power > 0 else "Status"
        embed.add_field(name="Stats", value=f"{pow_str} · Accuracy: {accuracy}% · {category.title()}", inline=False)
        if effect:
            embed.add_field(name="Effect", value=f"{effect.replace('_', ' ').title()} ({effect_chance}% chance)", inline=False)
        await lb._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # Custom Type Creator (5H)
    # ------------------------------------------------------------------

    @commands.command(name="typecreate")
    async def type_create_cmd(self, ctx, *, args: str = None):
        """Admin: Create a custom elemental type."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return

        p = ctx.clean_prefix
        if not args or args.strip().lower() == "help":
            embed = discord.Embed(
                title="🌈 Type Creator — Help",
                description=(
                    f"Create custom elemental types! (Admin only)\n\n"
                    f"**Usage:**\n"
                    f"`{p}typecreate <type_id> <display_name> <emoji> <strong_against> <weak_against>`\n\n"
                    f"**Example:**\n"
                    f"`{p}typecreate shadow Shadow 🌑 electric,wind fire,nature`\n\n"
                    f"Strong/weak are comma-separated type IDs.\n"
                    f"Unlisted matchups default to 1.0x (neutral)."
                ),
                colour=discord.Colour.dark_purple(),
            )
            return await lb._send_response(ctx, embed=embed)

        if not lb._is_admin_user(ctx.author.id):
            return await lb._send_response(ctx, "❌ Admin only.")

        parts = args.split()
        if len(parts) < 5:
            return await lb._send_response(ctx, f"❌ Not enough arguments. Use `{p}typecreate help`.")

        type_id = parts[0].lower()
        display_name = parts[1]
        emoji = parts[2]
        strong_list = [t.strip().lower() for t in parts[3].split(",") if t.strip()]
        weak_list = [t.strip().lower() for t in parts[4].split(",") if t.strip()]

        # Validation
        if type_id in TYPE_CHART:
            return await lb._send_response(ctx, f"❌ Type `{type_id}` already exists.")
        overlap = set(strong_list) & set(weak_list)
        if overlap:
            return await lb._send_response(ctx, f"❌ Can't be both strong and weak against: {', '.join(overlap)}")
        all_types = list(TYPE_CHART.keys())
        for t in strong_list + weak_list:
            if t not in all_types:
                return await lb._send_response(ctx, f"❌ Unknown type `{t}`. Valid: {', '.join(all_types)}")

        # Create type
        TYPE_EMOJIS[type_id] = emoji
        TYPE_CHART[type_id] = {}
        for existing in list(TYPE_CHART.keys()):
            if existing == type_id:
                continue
            TYPE_CHART[type_id][existing] = 1.0
            if type_id not in TYPE_CHART[existing]:
                TYPE_CHART[existing][type_id] = 1.0
        TYPE_CHART[type_id][type_id] = 1.0

        for t in strong_list:
            TYPE_CHART[type_id][t] = 1.5
            TYPE_CHART[t][type_id] = 0.67
        for t in weak_list:
            TYPE_CHART[type_id][t] = 0.67
            TYPE_CHART[t][type_id] = 1.5

        self._save_custom_types()

        embed = discord.Embed(
            title="🌈 Custom Type Created!",
            description=f"{emoji} **{display_name}** (`{type_id}`)",
            colour=discord.Colour.green(),
        )
        if strong_list:
            embed.add_field(name="Strong Against (1.5x)", value=", ".join(f"{TYPE_EMOJIS.get(t, '')} {t}" for t in strong_list), inline=False)
        if weak_list:
            embed.add_field(name="Weak Against (0.67x)", value=", ".join(f"{TYPE_EMOJIS.get(t, '')} {t}" for t in weak_list), inline=False)
        await lb._send_response(ctx, embed=embed)

    @commands.command(name="typedelete")
    async def type_delete_cmd(self, ctx, type_id: str = None):
        """Admin: Delete a custom type."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not type_id or type_id.lower() == "help":
            return await lb._send_response(ctx, f"❌ Usage: `{ctx.clean_prefix}typedelete <type_id>`")
        if not lb._is_admin_user(ctx.author.id):
            return await lb._send_response(ctx, "❌ Admin only.")

        type_id = type_id.lower()
        if type_id in TYPES:
            return await lb._send_response(ctx, "❌ Can't delete built-in types.")
        if type_id not in TYPE_CHART:
            return await lb._send_response(ctx, f"❌ Type `{type_id}` not found.")

        # Check if any species uses this type
        for sid, sp in SPECIES.items():
            if sp["type"] == type_id:
                return await lb._send_response(ctx, f"❌ Can't delete — species `{sid}` uses this type.")

        del TYPE_CHART[type_id]
        TYPE_EMOJIS.pop(type_id, None)
        for t in TYPE_CHART:
            TYPE_CHART[t].pop(type_id, None)
        self._save_custom_types()
        await lb._send_response(ctx, f"✅ Custom type `{type_id}` deleted.")

    @commands.command(name="typelist")
    async def type_list_cmd(self, ctx):
        """View all elemental types and their matchups."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return

        lines = []
        for type_id in sorted(TYPE_CHART.keys()):
            emoji = TYPE_EMOJIS.get(type_id, "❓")
            chart = TYPE_CHART.get(type_id, {})
            strong = [t for t, v in chart.items() if v >= 1.5 and t != type_id]
            weak = [t for t, v in chart.items() if v <= 0.67 and t != type_id]
            custom = " *(custom)*" if type_id not in TYPES else ""
            s_str = ", ".join(f"{TYPE_EMOJIS.get(t, '')}{t}" for t in strong) if strong else "—"
            w_str = ", ".join(f"{TYPE_EMOJIS.get(t, '')}{t}" for t in weak) if weak else "—"
            lines.append(f"{emoji} **{type_id.title()}**{custom}\n  Strong: {s_str} · Weak: {w_str}")

        embed = discord.Embed(
            title="🌈 Type Chart",
            description="\n".join(lines),
            colour=discord.Colour.blue(),
        )
        await lb._send_response(ctx, embed=embed)

    @commands.command(name="typechart")
    async def type_chart_cmd(self, ctx, type_name: str = None):
        """View type effectiveness for a specific type."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return

        if not type_name or type_name.lower() == "help":
            return await lb._send_response(ctx, f"Usage: `{ctx.clean_prefix}typechart <type>` — View matchups for a specific type.")

        type_id = type_name.lower()
        if type_id not in TYPE_CHART:
            return await lb._send_response(ctx, f"❌ Unknown type `{type_id}`.")

        chart = TYPE_CHART[type_id]
        emoji = TYPE_EMOJIS.get(type_id, "❓")

        strong = [(t, v) for t, v in chart.items() if v >= 1.5 and t != type_id]
        weak = [(t, v) for t, v in chart.items() if v <= 0.67 and t != type_id]
        neutral = [(t, v) for t, v in chart.items() if 0.67 < v < 1.5 and t != type_id]

        embed = discord.Embed(
            title=f"{emoji} {type_id.title()} — Type Matchups",
            colour=discord.Colour.blue(),
        )
        if strong:
            embed.add_field(name="⬆️ Strong Against (1.5x)", value="\n".join(f"{TYPE_EMOJIS.get(t, '')} {t.title()}" for t, _ in strong), inline=True)
        if weak:
            embed.add_field(name="⬇️ Weak Against (0.67x)", value="\n".join(f"{TYPE_EMOJIS.get(t, '')} {t.title()}" for t, _ in weak), inline=True)
        if neutral:
            embed.add_field(name="➡️ Neutral (1.0x)", value=", ".join(f"{t.title()}" for t, _ in neutral), inline=False)
        await lb._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # Community Proposals (5G extension)
    # ------------------------------------------------------------------

    @commands.command(name="petpropose")
    async def pet_propose_cmd(self, ctx, *, args: str = None):
        """Propose a new custom pet or move for admin review."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return

        p = ctx.clean_prefix
        if not args or args.strip().lower() == "help":
            embed = discord.Embed(
                title="💡 Pet Proposal — Help",
                description=(
                    f"Propose a custom pet or move for admins to review!\n\n"
                    f"**Propose a Pet:**\n"
                    f"`{p}petpropose pet <id> <name> <type> <rarity> <hp> <atk> <def> <spd> <move1> <move2> <move3> <move4> [emoji] [description...]`\n\n"
                    f"**Propose a Move:**\n"
                    f"`{p}petpropose move <id> <name> <type> <power> <accuracy> <category> [effect] [effect_chance] [description...]`\n\n"
                    f"**Check your proposals:**\n"
                    f"`{p}petpropose status` — View your pending proposals\n\n"
                    f"**Rules:** Same validation as admin create commands. "
                    f"Stats 20-100, type must exist, moves must exist."
                ),
                colour=discord.Colour.purple(),
            )
            return await lb._send_response(ctx, embed=embed)

        parts = args.split()
        subcmd = parts[0].lower()

        if subcmd == "status":
            proposals = self._load_proposals()
            user_proposals = []
            for cat in ("pets", "moves", "types"):
                for prop in proposals.get(cat, []):
                    if prop.get("proposer_id") == ctx.author.id:
                        status_icon = {"pending": "⏳", "approved": "✅", "rejected": "❌"}.get(prop.get("status", "pending"), "⏳")
                        user_proposals.append(f"{status_icon} **#{prop['id']}** [{cat[:-1]}] **{prop['name']}** — {prop.get('status', 'pending')}")
            if not user_proposals:
                return await lb._send_response(ctx, "You have no proposals.")
            embed = discord.Embed(
                title="💡 Your Proposals",
                description="\n".join(user_proposals[-20:]),
                colour=discord.Colour.purple(),
            )
            return await lb._send_response(ctx, embed=embed)

        if subcmd == "pet":
            remaining = parts[1:]
            if len(remaining) < 12:
                return await lb._send_response(ctx, f"❌ Not enough arguments. Use `{p}petpropose help`.")

            species_id = remaining[0].lower()
            name = remaining[1]
            pet_type = remaining[2].lower()
            rarity = remaining[3].lower()

            try:
                hp, atk, defense, spd = int(remaining[4]), int(remaining[5]), int(remaining[6]), int(remaining[7])
            except ValueError:
                return await lb._send_response(ctx, "❌ Stats must be numbers.")

            moves = [remaining[8].lower(), remaining[9].lower(), remaining[10].lower(), remaining[11].lower()]

            emoji = remaining[12] if len(remaining) > 12 and not remaining[12].isalpha() else TYPE_EMOJIS.get(pet_type, "❓")
            desc_start = 13 if len(remaining) > 12 and not remaining[12].isalpha() else 12
            description = " ".join(remaining[desc_start:]) if len(remaining) > desc_start else "A custom creature."

            # Validation (same as petcreate)
            if species_id in SPECIES:
                return await lb._send_response(ctx, f"❌ Species ID `{species_id}` already exists.")
            all_types = list(TYPE_CHART.keys())
            if pet_type not in all_types:
                return await lb._send_response(ctx, f"❌ Unknown type `{pet_type}`. Valid: {', '.join(all_types)}")
            if rarity not in RARITY_TIERS:
                return await lb._send_response(ctx, f"❌ Unknown rarity. Valid: {', '.join(RARITY_TIERS.keys())}")
            for stat_val, stat_name in [(hp, "HP"), (atk, "ATK"), (defense, "DEF"), (spd, "SPD")]:
                if not 20 <= stat_val <= 100:
                    return await lb._send_response(ctx, f"❌ {stat_name} must be 20-100 (got {stat_val}).")
            for mid in moves:
                if mid not in MOVES:
                    return await lb._send_response(ctx, f"❌ Unknown move `{mid}`. Check available moves in the bestiary.")

            proposals = self._load_proposals()
            prop_id = self._next_proposal_id(proposals)
            proposals["pets"].append({
                "id": prop_id,
                "proposer_id": ctx.author.id,
                "proposer_name": str(ctx.author),
                "status": "pending",
                "timestamp": int(time.time()),
                "species_id": species_id,
                "name": name,
                "type": pet_type,
                "rarity": rarity,
                "base_stats": {"hp": hp, "attack": atk, "defense": defense, "speed": spd},
                "moves": moves,
                "emoji": emoji,
                "description": description,
            })
            self._save_proposals(proposals)

            type_emoji = TYPE_EMOJIS.get(pet_type, "")
            embed = discord.Embed(
                title="💡 Pet Proposal Submitted!",
                description=f"{emoji} **{name}** — {type_emoji} {pet_type.title()} ({rarity.title()})",
                colour=discord.Colour.purple(),
            )
            embed.add_field(name="Stats", value=f"❤️ HP:{hp} ⚔️ ATK:{atk} 🛡️ DEF:{defense} 💨 SPD:{spd}", inline=False)
            embed.add_field(name="Moves", value=", ".join(moves), inline=False)
            embed.set_footer(text=f"Proposal #{prop_id} · An admin will review this")
            return await lb._send_response(ctx, embed=embed)

        if subcmd == "move":
            remaining = parts[1:]
            if len(remaining) < 6:
                return await lb._send_response(ctx, f"❌ Not enough arguments. Use `{p}petpropose help`.")

            move_id = remaining[0].lower()
            all_types = list(TYPE_CHART.keys())

            # Find the type argument
            type_idx = None
            for i in range(1, len(remaining)):
                if remaining[i].lower() in all_types:
                    type_idx = i
                    break
            if type_idx is None:
                return await lb._send_response(ctx, f"❌ No valid type found. Valid: {', '.join(all_types)}")

            name = " ".join(remaining[1:type_idx])
            move_type = remaining[type_idx].lower()

            try:
                power = int(remaining[type_idx + 1])
                accuracy = int(remaining[type_idx + 2])
            except (ValueError, IndexError):
                return await lb._send_response(ctx, "❌ Power and accuracy must be numbers.")

            category = remaining[type_idx + 3].lower() if len(remaining) > type_idx + 3 else "attack"
            if category not in ("attack", "status"):
                return await lb._send_response(ctx, "❌ Category must be `attack` or `status`.")

            effect = None
            effect_chance = 0
            desc_parts = []
            idx = type_idx + 4
            valid_effects = {"burn", "stun", "attack_down", "defense_down", "defense_up", "speed_down"}
            if idx < len(remaining) and remaining[idx].lower() in valid_effects:
                effect = remaining[idx].lower()
                idx += 1
                if idx < len(remaining):
                    try:
                        effect_chance = int(remaining[idx])
                        idx += 1
                    except ValueError:
                        pass
            desc_parts = remaining[idx:]
            description = " ".join(desc_parts) if desc_parts else "A custom move."

            if move_id in MOVES:
                return await lb._send_response(ctx, f"❌ Move `{move_id}` already exists.")
            if not (0 <= power <= 100):
                return await lb._send_response(ctx, "❌ Power must be 0-100.")
            if not (50 <= accuracy <= 100):
                return await lb._send_response(ctx, "❌ Accuracy must be 50-100.")

            proposals = self._load_proposals()
            prop_id = self._next_proposal_id(proposals)
            proposals["moves"].append({
                "id": prop_id,
                "proposer_id": ctx.author.id,
                "proposer_name": str(ctx.author),
                "status": "pending",
                "timestamp": int(time.time()),
                "move_id": move_id,
                "name": name,
                "type": move_type,
                "power": power,
                "accuracy": accuracy,
                "category": category,
                "effect": effect,
                "effect_chance": effect_chance,
                "description": description,
            })
            self._save_proposals(proposals)

            type_emoji = TYPE_EMOJIS.get(move_type, "")
            embed = discord.Embed(
                title="💡 Move Proposal Submitted!",
                description=f"{type_emoji} **{name}** (`{move_id}`)",
                colour=discord.Colour.purple(),
            )
            pow_str = f"Power: {power}" if power > 0 else "Status"
            embed.add_field(name="Stats", value=f"{pow_str} · Accuracy: {accuracy}% · {category.title()}", inline=False)
            if effect:
                embed.add_field(name="Effect", value=f"{effect.replace('_', ' ').title()} ({effect_chance}% chance)", inline=False)
            embed.set_footer(text=f"Proposal #{prop_id} · An admin will review this")
            return await lb._send_response(ctx, embed=embed)

        return await lb._send_response(ctx, f"❌ Unknown sub-command `{subcmd}`. Use `{p}petpropose help`.")

    @commands.command(name="typepropose")
    async def type_propose_cmd(self, ctx, *, args: str = None):
        """Propose a new custom elemental type for admin review."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return

        p = ctx.clean_prefix
        if not args or args.strip().lower() == "help":
            embed = discord.Embed(
                title="💡 Type Proposal — Help",
                description=(
                    f"Propose a custom elemental type for admins to review!\n\n"
                    f"**Usage:**\n"
                    f"`{p}typepropose <type_id> <display_name> <emoji> <strong_against> <weak_against>`\n\n"
                    f"**Example:**\n"
                    f"`{p}typepropose shadow Shadow 🌑 electric,wind fire,nature`\n\n"
                    f"Strong/weak are comma-separated type IDs.\n"
                    f"Unlisted matchups default to 1.0x (neutral)."
                ),
                colour=discord.Colour.purple(),
            )
            return await lb._send_response(ctx, embed=embed)

        parts = args.split()
        if len(parts) < 5:
            return await lb._send_response(ctx, f"❌ Not enough arguments. Use `{p}typepropose help`.")

        type_id = parts[0].lower()
        display_name = parts[1]
        emoji = parts[2]
        strong_list = [t.strip().lower() for t in parts[3].split(",") if t.strip()]
        weak_list = [t.strip().lower() for t in parts[4].split(",") if t.strip()]

        # Validation (same as typecreate)
        if type_id in TYPE_CHART:
            return await lb._send_response(ctx, f"❌ Type `{type_id}` already exists.")
        overlap = set(strong_list) & set(weak_list)
        if overlap:
            return await lb._send_response(ctx, f"❌ Can't be both strong and weak against: {', '.join(overlap)}")
        all_types = list(TYPE_CHART.keys())
        for t in strong_list + weak_list:
            if t not in all_types:
                return await lb._send_response(ctx, f"❌ Unknown type `{t}`. Valid: {', '.join(all_types)}")

        proposals = self._load_proposals()
        prop_id = self._next_proposal_id(proposals)
        proposals["types"].append({
            "id": prop_id,
            "proposer_id": ctx.author.id,
            "proposer_name": str(ctx.author),
            "status": "pending",
            "timestamp": int(time.time()),
            "type_id": type_id,
            "display_name": display_name,
            "emoji": emoji,
            "strong_against": strong_list,
            "weak_against": weak_list,
        })
        self._save_proposals(proposals)

        embed = discord.Embed(
            title="💡 Type Proposal Submitted!",
            description=f"{emoji} **{display_name}** (`{type_id}`)",
            colour=discord.Colour.purple(),
        )
        if strong_list:
            embed.add_field(name="Strong Against (1.5x)", value=", ".join(f"{TYPE_EMOJIS.get(t, '')} {t}" for t in strong_list), inline=False)
        if weak_list:
            embed.add_field(name="Weak Against (0.67x)", value=", ".join(f"{TYPE_EMOJIS.get(t, '')} {t}" for t in weak_list), inline=False)
        embed.set_footer(text=f"Proposal #{prop_id} · An admin will review this")
        await lb._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # Admin Proposal Review (5G extension)
    # ------------------------------------------------------------------

    @commands.command(name="petreview")
    async def pet_review_cmd(self, ctx, *, args: str = None):
        """Admin: Review, approve, or reject community proposals."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return

        p = ctx.clean_prefix
        if not args or args.strip().lower() == "help":
            embed = discord.Embed(
                title="📋 Proposal Review — Help",
                description=(
                    f"Review community pet/move/type proposals. (Admin only)\n\n"
                    f"**List pending proposals:**\n"
                    f"`{p}petreview` or `{p}petreview list`\n\n"
                    f"**View details of a proposal:**\n"
                    f"`{p}petreview view <id>`\n\n"
                    f"**Approve a proposal (creates the pet/move/type):**\n"
                    f"`{p}petreview approve <id>`\n\n"
                    f"**Reject a proposal:**\n"
                    f"`{p}petreview reject <id> [reason]`"
                ),
                colour=discord.Colour.gold(),
            )
            return await lb._send_response(ctx, embed=embed)

        if not lb._is_admin_user(ctx.author.id):
            return await lb._send_response(ctx, "❌ Admin only.")

        parts = args.split()
        subcmd = parts[0].lower()

        proposals = self._load_proposals()

        # --- LIST ---
        if subcmd == "list":
            return await self._show_proposal_list(ctx, proposals)

        # --- VIEW ---
        if subcmd == "view":
            if len(parts) < 2:
                return await lb._send_response(ctx, f"❌ Usage: `{p}petreview view <id>`")
            try:
                target_id = int(parts[1])
            except ValueError:
                return await lb._send_response(ctx, "❌ ID must be a number.")
            prop, cat = self._find_proposal(proposals, target_id)
            if not prop:
                return await lb._send_response(ctx, f"❌ Proposal #{target_id} not found.")
            embed = self._build_proposal_detail_embed(prop, cat)
            return await lb._send_response(ctx, embed=embed)

        # --- APPROVE ---
        if subcmd == "approve":
            if len(parts) < 2:
                return await lb._send_response(ctx, f"❌ Usage: `{p}petreview approve <id>`")
            try:
                target_id = int(parts[1])
            except ValueError:
                return await lb._send_response(ctx, "❌ ID must be a number.")
            prop, cat = self._find_proposal(proposals, target_id)
            if not prop:
                return await lb._send_response(ctx, f"❌ Proposal #{target_id} not found.")
            if prop.get("status") != "pending":
                return await lb._send_response(ctx, f"❌ Proposal #{target_id} is already {prop['status']}.")

            # Create the content
            result = self._approve_proposal(prop, cat)
            if result.startswith("❌"):
                return await lb._send_response(ctx, result)

            prop["status"] = "approved"
            prop["reviewed_by"] = ctx.author.id
            self._save_proposals(proposals)

            embed = discord.Embed(
                title="✅ Proposal Approved!",
                description=result,
                colour=discord.Colour.green(),
            )
            embed.set_footer(text=f"Proposal #{target_id} by {prop.get('proposer_name', 'Unknown')}")
            return await lb._send_response(ctx, embed=embed)

        # --- REJECT ---
        if subcmd == "reject":
            if len(parts) < 2:
                return await lb._send_response(ctx, f"❌ Usage: `{p}petreview reject <id> [reason]`")
            try:
                target_id = int(parts[1])
            except ValueError:
                return await lb._send_response(ctx, "❌ ID must be a number.")
            reason = " ".join(parts[2:]) if len(parts) > 2 else "No reason given."
            prop, cat = self._find_proposal(proposals, target_id)
            if not prop:
                return await lb._send_response(ctx, f"❌ Proposal #{target_id} not found.")
            if prop.get("status") != "pending":
                return await lb._send_response(ctx, f"❌ Proposal #{target_id} is already {prop['status']}.")

            prop["status"] = "rejected"
            prop["reviewed_by"] = ctx.author.id
            prop["reject_reason"] = reason
            self._save_proposals(proposals)

            embed = discord.Embed(
                title="❌ Proposal Rejected",
                description=f"**#{target_id}** [{cat[:-1]}] **{prop.get('name', prop.get('display_name', '?'))}**\nReason: {reason}",
                colour=discord.Colour.red(),
            )
            embed.set_footer(text=f"Proposed by {prop.get('proposer_name', 'Unknown')}")
            return await lb._send_response(ctx, embed=embed)

        # Default: show list
        return await self._show_proposal_list(ctx, proposals)

    # --- Proposal helpers ---

    def _find_proposal(self, proposals: dict, prop_id: int) -> tuple:
        """Find a proposal by ID across all categories. Returns (proposal, category) or (None, None)."""
        for cat in ("pets", "moves", "types"):
            for prop in proposals.get(cat, []):
                if prop.get("id") == prop_id:
                    return prop, cat
        return None, None

    async def _show_proposal_list(self, ctx, proposals: dict):
        """Show all pending proposals."""
        lb = self.lb
        lines = []
        for cat in ("pets", "moves", "types"):
            for prop in proposals.get(cat, []):
                if prop.get("status") != "pending":
                    continue
                name = prop.get("name", prop.get("display_name", "?"))
                lines.append(f"**#{prop['id']}** [{cat[:-1]}] **{name}** — by {prop.get('proposer_name', 'Unknown')}")

        if not lines:
            return await lb._send_response(ctx, "No pending proposals.")

        embed = discord.Embed(
            title="📋 Pending Proposals",
            description="\n".join(lines[:25]),
            colour=discord.Colour.gold(),
        )
        if len(lines) > 25:
            embed.set_footer(text=f"Showing 25 of {len(lines)} pending proposals")
        embed.set_footer(text=f"Use {ctx.clean_prefix}petreview view <id> for details")
        return await lb._send_response(ctx, embed=embed)

    def _build_proposal_detail_embed(self, prop: dict, cat: str) -> discord.Embed:
        """Build a detailed embed for a single proposal."""
        status_icon = {"pending": "⏳", "approved": "✅", "rejected": "❌"}.get(prop.get("status", "pending"), "⏳")
        name = prop.get("name", prop.get("display_name", "?"))
        embed = discord.Embed(
            title=f"{status_icon} Proposal #{prop['id']} — {name}",
            colour={"pending": discord.Colour.gold(), "approved": discord.Colour.green(), "rejected": discord.Colour.red()}.get(prop.get("status", "pending"), discord.Colour.gold()),
        )
        embed.add_field(name="Category", value=cat[:-1].title(), inline=True)
        embed.add_field(name="Status", value=prop.get("status", "pending").title(), inline=True)
        embed.add_field(name="Proposed By", value=prop.get("proposer_name", "Unknown"), inline=True)

        if cat == "pets":
            stats = prop.get("base_stats", {})
            emoji = prop.get("emoji", "❓")
            type_emoji = TYPE_EMOJIS.get(prop.get("type", ""), "")
            embed.add_field(name="Species", value=f"{emoji} {name} — {type_emoji} {prop.get('type', '?').title()} ({prop.get('rarity', '?').title()})", inline=False)
            embed.add_field(name="Stats", value=f"❤️ HP:{stats.get('hp', '?')} ⚔️ ATK:{stats.get('attack', '?')} 🛡️ DEF:{stats.get('defense', '?')} 💨 SPD:{stats.get('speed', '?')}", inline=False)
            embed.add_field(name="Moves", value=", ".join(prop.get("moves", [])), inline=False)
            embed.add_field(name="Description", value=prop.get("description", "—"), inline=False)
            embed.add_field(name="ID", value=f"`{prop.get('species_id', '?')}`", inline=True)
        elif cat == "moves":
            type_emoji = TYPE_EMOJIS.get(prop.get("type", ""), "")
            pow_str = f"Power: {prop.get('power', '?')}" if prop.get("power", 0) > 0 else "Status"
            embed.add_field(name="Move", value=f"{type_emoji} {name} (`{prop.get('move_id', '?')}`)", inline=False)
            embed.add_field(name="Stats", value=f"{pow_str} · Accuracy: {prop.get('accuracy', '?')}% · {prop.get('category', '?').title()}", inline=False)
            if prop.get("effect"):
                embed.add_field(name="Effect", value=f"{prop['effect'].replace('_', ' ').title()} ({prop.get('effect_chance', 0)}% chance)", inline=False)
            embed.add_field(name="Description", value=prop.get("description", "—"), inline=False)
        elif cat == "types":
            emoji = prop.get("emoji", "❓")
            embed.add_field(name="Type", value=f"{emoji} {prop.get('display_name', '?')} (`{prop.get('type_id', '?')}`)", inline=False)
            if prop.get("strong_against"):
                embed.add_field(name="Strong Against", value=", ".join(prop["strong_against"]), inline=True)
            if prop.get("weak_against"):
                embed.add_field(name="Weak Against", value=", ".join(prop["weak_against"]), inline=True)

        if prop.get("reject_reason"):
            embed.add_field(name="Rejection Reason", value=prop["reject_reason"], inline=False)

        return embed

    def _approve_proposal(self, prop: dict, cat: str) -> str:
        """Create the pet/move/type from an approved proposal. Returns status message."""
        if cat == "pets":
            sid = prop["species_id"]
            if sid in SPECIES:
                return f"❌ Species ID `{sid}` already exists — may have been created since proposal."
            SPECIES[sid] = {
                "name": prop["name"],
                "type": prop["type"],
                "rarity": prop["rarity"],
                "base_stats": prop["base_stats"],
                "moves": prop["moves"],
                "evolution": None,
                "description": prop.get("description", "A custom creature."),
                "emoji": prop.get("emoji", "❓"),
                "custom": True,
            }
            self._save_custom_pets()
            return f"Pet **{prop['name']}** (`{sid}`) created and available in eggs!"

        if cat == "moves":
            mid = prop["move_id"]
            if mid in MOVES:
                return f"❌ Move `{mid}` already exists — may have been created since proposal."
            MOVES[mid] = {
                "name": prop["name"],
                "type": prop["type"],
                "power": prop["power"],
                "accuracy": prop["accuracy"],
                "category": prop["category"],
                "effect": prop.get("effect"),
                "effect_chance": prop.get("effect_chance", 0),
                "description": prop.get("description", "A custom move."),
                "custom": True,
            }
            self._save_custom_pets()
            return f"Move **{prop['name']}** (`{mid}`) created!"

        if cat == "types":
            tid = prop["type_id"]
            if tid in TYPE_CHART:
                return f"❌ Type `{tid}` already exists — may have been created since proposal."
            TYPE_EMOJIS[tid] = prop.get("emoji", "❓")
            TYPE_CHART[tid] = {}
            for existing in list(TYPE_CHART.keys()):
                if existing == tid:
                    continue
                TYPE_CHART[tid][existing] = 1.0
                if tid not in TYPE_CHART[existing]:
                    TYPE_CHART[existing][tid] = 1.0
            TYPE_CHART[tid][tid] = 1.0
            for t in prop.get("strong_against", []):
                if t in TYPE_CHART:
                    TYPE_CHART[tid][t] = 1.5
                    TYPE_CHART[t][tid] = 0.67
            for t in prop.get("weak_against", []):
                if t in TYPE_CHART:
                    TYPE_CHART[tid][t] = 0.67
                    TYPE_CHART[t][tid] = 1.5
            self._save_custom_types()
            return f"Type **{prop.get('display_name', tid)}** (`{tid}`) created!"

        return "❌ Unknown proposal category."


# ======================================================================
# Views
# ======================================================================

class EvolutionConfirmView(discord.ui.View):
    def __init__(self, user_id: int):
        super().__init__(timeout=30)
        self.user_id = user_id
        self.confirmed = False
        self.message = None
        self.pet_id_cache = None  # Set externally if needed

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.user_id

    @discord.ui.button(label="Evolve!", style=discord.ButtonStyle.success, emoji="✨")
    async def confirm_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.confirmed = True
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(view=self)
        self.stop()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.confirmed = False
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(
            embed=discord.Embed(title="Evolution Cancelled", description="Maybe next time!", colour=discord.Colour.greyple()),
            view=self,
        )
        self.stop()


class ReleaseConfirmView(discord.ui.View):
    def __init__(self, user_id: int):
        super().__init__(timeout=30)
        self.user_id = user_id
        self.confirmed = False
        self.message = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.user_id

    @discord.ui.button(label="Release", style=discord.ButtonStyle.danger)
    async def confirm_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.confirmed = True
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(view=self)
        self.stop()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.confirmed = False
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(
            embed=discord.Embed(title="Cancelled", description="Release cancelled.", colour=discord.Colour.greyple()),
            view=self,
        )
        self.stop()


class PvEBattleView(discord.ui.View):
    """Turn-based PvE battle UI."""

    def __init__(self, cog: Pets, ctx, player_pet: BattlePet, npc_pet: BattlePet, pet_data: dict, wager: int):
        super().__init__(timeout=VIEW_TIMEOUT_MEDIUM)
        self.cog = cog
        self.ctx = ctx
        self.player = player_pet
        self.npc = npc_pet
        self.pet_data = pet_data  # persistent pet dict for saving
        self.wager = wager
        self.turn = 1
        self.battle_log: list[str] = []
        self.message = None
        self.game_over = False
        self._rng = random.Random()
        self._build_buttons()

    def _build_buttons(self):
        self.clear_items()
        for i, (move_id, move) in enumerate(zip(self.player.move_ids, self.player.moves)):
            type_emoji = TYPE_EMOJIS.get(move["type"], "")
            btn = discord.ui.Button(
                label=f"{type_emoji} {move['name']}",
                style=discord.ButtonStyle.primary,
                row=0 if i < 2 else 1,
                custom_id=f"move_{move_id}",
            )
            btn.callback = self._make_move_callback(move_id)
            self.add_item(btn)

        flee_btn = discord.ui.Button(label="🏃 Flee", style=discord.ButtonStyle.danger, row=1)
        flee_btn.callback = self._flee_callback
        self.add_item(flee_btn)

    def _make_move_callback(self, move_id: str):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.ctx.author.id:
                return await interaction.response.send_message("This isn't your battle!", ephemeral=True)
            if self.game_over:
                return await interaction.response.send_message("The battle is over!", ephemeral=True)
            await self._execute_turn(interaction, move_id)
        return callback

    async def _flee_callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.ctx.author.id:
            return await interaction.response.send_message("This isn't your battle!", ephemeral=True)
        if self.game_over:
            return await interaction.response.send_message("The battle is over!", ephemeral=True)

        self.game_over = True
        self.battle_log.append("🏃 You fled from battle!")

        # Lose wager on flee
        if self.wager > 0:
            self.battle_log.append(f"You lost your **{self.wager:,}** Bucks wager.")

        for item in self.children:
            item.disabled = True
        embed = self.build_battle_embed(footer="You fled. No XP earned.")
        await interaction.response.edit_message(embed=embed, view=self)
        self.stop()

    async def _execute_turn(self, interaction: discord.Interaction, player_move_id: str):
        player_move = get_move(player_move_id)
        npc_move_id = self._rng.choice(self.npc.move_ids)
        npc_move = get_move(npc_move_id)

        self.battle_log.clear()

        # Check stun
        player_stunned = self.player.is_stunned
        npc_stunned = self.npc.is_stunned
        self.player.is_stunned = False
        self.npc.is_stunned = False

        # Determine order by speed
        player_first = self.player.effective_speed >= self.npc.effective_speed

        if player_first:
            if not player_stunned:
                self._resolve_attack(self.player, self.npc, player_move)
            else:
                self.battle_log.append(f"⚡ {self.player.name} is stunned and can't move!")
            if self.npc.is_alive and not npc_stunned:
                self._resolve_attack(self.npc, self.player, npc_move)
            elif npc_stunned and self.npc.is_alive:
                self.battle_log.append(f"⚡ {self.npc.name} is stunned and can't move!")
        else:
            if not npc_stunned:
                self._resolve_attack(self.npc, self.player, npc_move)
            else:
                self.battle_log.append(f"⚡ {self.npc.name} is stunned and can't move!")
            if self.player.is_alive and not player_stunned:
                self._resolve_attack(self.player, self.npc, player_move)
            elif player_stunned and self.player.is_alive:
                self.battle_log.append(f"⚡ {self.player.name} is stunned and can't move!")

        # Burn damage
        burn = self.player.process_burn()
        if burn:
            self.battle_log.append(f"🔥 {self.player.name} took {burn} burn damage!")
        burn = self.npc.process_burn()
        if burn:
            self.battle_log.append(f"🔥 {self.npc.name} took {burn} burn damage!")

        self.turn += 1

        # Check win/lose
        if not self.npc.is_alive:
            await self._handle_win(interaction)
            return
        elif not self.player.is_alive:
            await self._handle_loss(interaction)
            return

        # Continue battle
        embed = self.build_battle_embed()
        await interaction.response.edit_message(embed=embed, view=self)

    def _resolve_attack(self, attacker: BattlePet, defender: BattlePet, move: dict):
        move_name = move["name"]
        type_emoji = TYPE_EMOJIS.get(move["type"], "")

        # Status moves
        if move["category"] == "status":
            # Accuracy check
            if self._rng.randint(1, 100) > move["accuracy"]:
                self.battle_log.append(f"{attacker.name} used {type_emoji} **{move_name}** but missed!")
                return
            effect = move.get("effect")
            if effect:
                # Status effects like defense_up apply to self, debuffs to defender
                if effect in ("defense_up",):
                    msg = attacker.apply_status_effect(effect)
                else:
                    msg = defender.apply_status_effect(effect)
                if msg:
                    self.battle_log.append(f"{attacker.name} used {type_emoji} **{move_name}**! {msg}")
                else:
                    self.battle_log.append(f"{attacker.name} used {type_emoji} **{move_name}**!")
            return

        # Attack moves — accuracy check
        if self._rng.randint(1, 100) > move["accuracy"]:
            self.battle_log.append(f"{attacker.name} used {type_emoji} **{move_name}** but missed!")
            return

        damage, type_mult = calculate_damage(
            attacker.level, move["power"],
            attacker.effective_attack, defender.effective_defense,
            move["type"], defender.pet_type,
            self._rng,
            type_charm=getattr(attacker, "has_type_charm", False),
        )
        defender.take_damage(damage)

        effectiveness = ""
        if type_mult >= 1.5:
            effectiveness = " **Super effective!**"
        elif type_mult <= 0.67:
            effectiveness = " *Not very effective...*"

        self.battle_log.append(f"{attacker.name} used {type_emoji} **{move_name}** for **{damage}** damage!{effectiveness}")

        # Check for status effect proc
        effect = move.get("effect")
        effect_chance = move.get("effect_chance", 0)
        if effect and effect_chance > 0 and self._rng.randint(1, 100) <= effect_chance:
            msg = defender.apply_status_effect(effect)
            if msg:
                self.battle_log.append(msg)

    async def _handle_win(self, interaction: discord.Interaction):
        self.game_over = True
        lb = self.cog.lb

        # XP reward — apply well-loved care bonus if applicable
        xp_earned = self._rng.randint(*PVE_WIN_XP_RANGE)
        care_bonus_pct = care_bonus_xp_percent(self.pet_data)
        if care_bonus_pct:
            xp_earned = math.ceil(xp_earned * (1 + care_bonus_pct / 100))
        bucks_earned = PVE_WIN_BUCKS_BASE + (self.npc.level * PVE_WIN_BUCKS_PER_LEVEL)

        self.battle_log.append(f"\n🎉 **{self.player.name} wins!**")
        if care_bonus_pct:
            self.battle_log.append(f"💚 Well-loved bonus: +{care_bonus_pct}% XP!")
        self.battle_log.append(f"+{xp_earned} XP · +{bucks_earned:,} Bucks")

        # Wager payout
        if self.wager > 0:
            winnings = self.wager * 2
            bucks_earned += winnings
            self.battle_log.append(f"Wager won: +{winnings:,} Bucks!")

        # Apply rewards
        async with self.cog._lock:
            xp_result = award_xp(self.pet_data, xp_earned)
            self.pet_data["wins"] += 1
            self.cog._save_data()

        if xp_result["level_ups"] > 0:
            self.battle_log.append(f"⬆️ **{self.player.name} leveled up to Lv.{self.pet_data['level']}!**")
        if xp_result["evolution_ready"]:
            species = get_species(self.pet_data["species_id"])
            if species and species.get("evolution"):
                evo_name = SPECIES[species["evolution"]["into"]]["name"]
                self.battle_log.append(f"✨ **{self.player.name} is ready to evolve into {evo_name}!**")

        # Award bucks
        if bucks_earned > 0:
            await lb.server_leaderboard.modify_currency(self.ctx.author.id, bucks_earned)

        # Audit
        stats = await lb.server_leaderboard.get_user_stats(self.ctx.author.id)
        balance = stats["currency"]
        await lb._record_audited_transaction(
            user_id=self.ctx.author.id,
            user_identity=lb._get_audit_identity(self.ctx.author),
            game_key="pet_battle",
            amount_delta=bucks_earned,
            balance_before=balance - bucks_earned,
            balance_after=balance,
            outcome="pve_win",
        )

        # Update game stats
        await lb.server_leaderboard.record_game_result(self.ctx.author.id, "pets", won=True)

        for item in self.children:
            item.disabled = True
        embed = self.build_battle_embed(footer=f"Victory! +{xp_earned} XP · +{bucks_earned:,} Bucks")
        await interaction.response.edit_message(embed=embed, view=self)
        self.stop()

    async def _handle_loss(self, interaction: discord.Interaction):
        self.game_over = True
        lb = self.cog.lb

        self.battle_log.append(f"\n💀 **{self.player.name} was defeated!**")
        self.battle_log.append(f"+{PVE_LOSS_XP} XP (consolation)")

        if self.wager > 0:
            self.battle_log.append(f"Wager lost: -{self.wager:,} Bucks")

        # Apply consolation XP
        async with self.cog._lock:
            xp_result = award_xp(self.pet_data, PVE_LOSS_XP)
            self.pet_data["losses"] += 1
            self.cog._save_data()

        if xp_result["level_ups"] > 0:
            self.battle_log.append(f"⬆️ **{self.player.name} leveled up to Lv.{self.pet_data['level']}!**")

        # Audit
        stats = await lb.server_leaderboard.get_user_stats(self.ctx.author.id)
        balance = stats["currency"]
        loss_delta = -self.wager if self.wager > 0 else 0
        await lb._record_audited_transaction(
            user_id=self.ctx.author.id,
            user_identity=lb._get_audit_identity(self.ctx.author),
            game_key="pet_battle",
            amount_delta=loss_delta,
            balance_before=balance - loss_delta,
            balance_after=balance,
            outcome="pve_loss",
        )

        await lb.server_leaderboard.record_game_result(self.ctx.author.id, "pets", won=False)

        for item in self.children:
            item.disabled = True
        embed = self.build_battle_embed(footer=f"Defeat! +{PVE_LOSS_XP} XP consolation")
        await interaction.response.edit_message(embed=embed, view=self)
        self.stop()

    def build_battle_embed(self, footer: str | None = None) -> discord.Embed:
        npc_type_emoji = TYPE_EMOJIS.get(self.npc.pet_type, "")
        player_type_emoji = TYPE_EMOJIS.get(self.player.pet_type, "")
        player_shiny = "✨ " if getattr(self.player, "is_shiny", False) else ""

        desc_lines = [
            f"**Wild {self.npc.species['emoji']} {self.npc.name}** (Lv.{self.npc.level}) {npc_type_emoji}",
            f"HP: {self.npc.hp_bar()} {self.npc.current_hp}/{self.npc.max_hp}",
            "",
            f"**Your {player_shiny}{self.player.species['emoji']} {self.player.name}** (Lv.{self.player.level}) {player_type_emoji}",
            f"HP: {self.player.hp_bar()} {self.player.current_hp}/{self.player.max_hp}",
        ]

        if self.battle_log:
            desc_lines.append("")
            desc_lines.extend(self.battle_log[-6:])  # Keep last 6 log lines

        colour = discord.Colour.red() if self.game_over else discord.Colour.orange()
        embed = discord.Embed(
            title=f"⚔️ Pet Battle — Turn {self.turn}",
            description="\n".join(desc_lines),
            colour=colour,
        )
        if self.wager > 0:
            embed.add_field(name="Wager", value=f"**{self.wager:,}** Bucks", inline=True)
        if footer:
            embed.set_footer(text=footer)
        else:
            embed.set_footer(text="Choose a move!")
        return embed

    async def on_timeout(self):
        self.game_over = True
        for item in self.children:
            item.disabled = True
        if self.message:
            embed = self.build_battle_embed(footer="Battle timed out! No rewards.")
            try:
                await self.message.edit(embed=embed, view=self)
            except discord.HTTPException:
                pass


class PvPChallengeView(discord.ui.View):
    """Accept/Decline view for PvP pet battle challenges."""

    def __init__(self, cog: Pets, ctx, opponent: discord.Member,
                 challenger_pet: dict, opponent_pet: dict, wager: int):
        super().__init__(timeout=60)
        self.cog = cog
        self.ctx = ctx
        self.challenger = ctx.author
        self.opponent = opponent
        self.challenger_pet = challenger_pet
        self.opponent_pet = opponent_pet
        self.wager = wager
        self.message = None
        self._accepted = False
        self._responded = False

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.opponent.id:
            return True
        if interaction.user.id == self.challenger.id:
            await interaction.response.send_message("Waiting for your opponent to respond!", ephemeral=True)
            return False
        await interaction.response.send_message("This challenge isn't for you!", ephemeral=True)
        return False

    @discord.ui.button(label="Accept", style=discord.ButtonStyle.success, emoji="⚔️")
    async def accept_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self._responded:
            return
        self._responded = True
        self._accepted = True
        lb = self.cog.lb
        if not lb:
            return

        # Escrow wagers from both players
        if self.wager > 0:
            c_res = await lb.server_leaderboard.modify_currency(self.challenger.id, -self.wager)
            if not c_res["success"]:
                embed = discord.Embed(
                    title="❌ Challenge Failed",
                    description=f"{self.challenger.mention} doesn't have enough Bucks for the wager!",
                    colour=discord.Colour.red(),
                )
                for item in self.children:
                    item.disabled = True
                await interaction.response.edit_message(embed=embed, view=self)
                self.stop()
                return

            o_res = await lb.server_leaderboard.modify_currency(self.opponent.id, -self.wager)
            if not o_res["success"]:
                # Refund challenger
                await lb.server_leaderboard.modify_currency(self.challenger.id, self.wager)
                embed = discord.Embed(
                    title="❌ Challenge Failed",
                    description=f"{self.opponent.mention} doesn't have enough Bucks for the wager!",
                    colour=discord.Colour.red(),
                )
                for item in self.children:
                    item.disabled = True
                await interaction.response.edit_message(embed=embed, view=self)
                self.stop()
                return

        # Set PvP cooldown for challenger
        async with self.cog._lock:
            c_data = self.cog._get_user_data(self.challenger.id)
            c_data["pvp_cooldown"] = time.time() + PVP_COOLDOWN_SECONDS
            self.cog._save_data()

        # Start the battle
        player1 = BattlePet(self.challenger_pet)
        player2 = BattlePet(self.opponent_pet)

        battle_view = PvPBattleView(
            self.cog, self.ctx, self.challenger, self.opponent,
            player1, player2,
            self.challenger_pet, self.opponent_pet,
            self.wager,
        )
        embed = battle_view.build_battle_embed()

        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(
            embed=discord.Embed(
                title="⚔️ Challenge Accepted!",
                description="The battle has begun!",
                colour=discord.Colour.green(),
            ),
            view=self,
        )

        msg = await lb._send_response(self.ctx, embed=embed, view=battle_view)
        if msg:
            battle_view.message = msg
        self.stop()

    @discord.ui.button(label="Decline", style=discord.ButtonStyle.danger, emoji="✋")
    async def decline_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self._responded:
            return
        self._responded = True
        for item in self.children:
            item.disabled = True
        embed = discord.Embed(
            title="✋ Challenge Declined",
            description=f"{self.opponent.mention} declined the challenge.",
            colour=discord.Colour.greyple(),
        )
        await interaction.response.edit_message(embed=embed, view=self)
        self.stop()

    async def on_timeout(self):
        if not self._responded:
            for item in self.children:
                item.disabled = True
            if self.message:
                embed = discord.Embed(
                    title="⏰ Challenge Expired",
                    description=f"{self.opponent.mention} didn't respond in time.",
                    colour=discord.Colour.greyple(),
                )
                try:
                    await self.message.edit(embed=embed, view=self)
                except discord.HTTPException:
                    pass


class PvPBattleView(discord.ui.View):
    """Turn-based PvP battle between two human players."""

    def __init__(self, cog: Pets, ctx, player1_member: discord.Member, player2_member: discord.Member,
                 pet1: BattlePet, pet2: BattlePet, pet1_data: dict, pet2_data: dict, wager: int):
        super().__init__(timeout=PVP_TURN_TIMEOUT + 5)  # small buffer
        self.cog = cog
        self.ctx = ctx
        self.p1_member = player1_member
        self.p2_member = player2_member
        self.p1 = pet1
        self.p2 = pet2
        self.p1_data = pet1_data
        self.p2_data = pet2_data
        self.wager = wager
        self.turn = 1
        self.battle_log: list[str] = []
        self.message = None
        self.game_over = False
        self._rng = random.Random()

        # Turn tracking: who needs to act
        self._current_player_id: int = player1_member.id  # p1 goes first
        self._p1_move: str | None = None
        self._p2_move: str | None = None
        self._p1_afk_count = 0
        self._p2_afk_count = 0
        self._turn_timer_task: asyncio.Task | None = None

        self._build_buttons()
        self._start_turn_timer()

    def _build_buttons(self):
        self.clear_items()
        # Show the current player's pet moves
        current_pet = self.p1 if self._current_player_id == self.p1_member.id else self.p2
        for i, (move_id, move) in enumerate(zip(current_pet.move_ids, current_pet.moves)):
            type_emoji = TYPE_EMOJIS.get(move["type"], "")
            btn = discord.ui.Button(
                label=f"{type_emoji} {move['name']}",
                style=discord.ButtonStyle.primary,
                row=0 if i < 2 else 1,
                custom_id=f"pvp_move_{move_id}_{self.turn}_{self._current_player_id}",
            )
            btn.callback = self._make_move_callback(move_id)
            self.add_item(btn)

    def _make_move_callback(self, move_id: str):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self._current_player_id:
                if interaction.user.id in (self.p1_member.id, self.p2_member.id):
                    return await interaction.response.send_message("It's not your turn!", ephemeral=True)
                return await interaction.response.send_message("This isn't your battle!", ephemeral=True)
            if self.game_over:
                return await interaction.response.send_message("The battle is over!", ephemeral=True)

            self._cancel_turn_timer()

            # Record move for current player
            if self._current_player_id == self.p1_member.id:
                self._p1_move = move_id
                self._p1_afk_count = 0
                # Switch to player 2's turn
                self._current_player_id = self.p2_member.id
                self._build_buttons()
                self._start_turn_timer()
                embed = self.build_battle_embed(
                    footer=f"{self.p2_member.display_name}'s turn — choose a move! ({PVP_TURN_TIMEOUT}s)"
                )
                await interaction.response.edit_message(embed=embed, view=self)
            else:
                self._p2_move = move_id
                self._p2_afk_count = 0
                # Both moves chosen — resolve the turn
                await self._resolve_turn(interaction)
        return callback

    def _start_turn_timer(self):
        self._cancel_turn_timer()
        self._turn_timer_task = asyncio.create_task(self._run_turn_timer())

    def _cancel_turn_timer(self):
        if self._turn_timer_task and not self._turn_timer_task.done():
            self._turn_timer_task.cancel()
        self._turn_timer_task = None

    async def _run_turn_timer(self):
        try:
            await asyncio.sleep(PVP_TURN_TIMEOUT)
            if self.game_over:
                return
            # Auto-select random move for the AFK player
            current_pet = self.p1 if self._current_player_id == self.p1_member.id else self.p2
            random_move = self._rng.choice(current_pet.move_ids)

            if self._current_player_id == self.p1_member.id:
                self._p1_move = random_move
                self._p1_afk_count += 1
                self.battle_log.append(f"⏰ {self.p1_member.display_name} timed out — random move selected!")
                # Check AFK forfeit
                if self._p1_afk_count >= PVP_AFK_FORFEIT_COUNT:
                    await self._handle_forfeit(self.p1_member, self.p2_member)
                    return
                # Move to player 2
                self._current_player_id = self.p2_member.id
                self._build_buttons()
                self._start_turn_timer()
                if self.message:
                    embed = self.build_battle_embed(
                        footer=f"{self.p2_member.display_name}'s turn! ({PVP_TURN_TIMEOUT}s)"
                    )
                    try:
                        await self.message.edit(embed=embed, view=self)
                    except discord.HTTPException:
                        pass
            else:
                self._p2_move = random_move
                self._p2_afk_count += 1
                self.battle_log.append(f"⏰ {self.p2_member.display_name} timed out — random move selected!")
                if self._p2_afk_count >= PVP_AFK_FORFEIT_COUNT:
                    await self._handle_forfeit(self.p2_member, self.p1_member)
                    return
                # Both moves chosen — resolve
                await self._resolve_turn_from_timer()
        except asyncio.CancelledError:
            pass

    async def _handle_forfeit(self, loser: discord.Member, winner: discord.Member):
        """Handle AFK forfeit."""
        self.game_over = True
        self._cancel_turn_timer()
        self.battle_log.append(f"\n🏳️ **{loser.display_name} forfeited due to AFK!**")

        is_p1_winner = winner.id == self.p1_member.id
        winner_pet_data = self.p1_data if is_p1_winner else self.p2_data
        loser_pet_data = self.p2_data if is_p1_winner else self.p1_data

        await self._finalize_battle(winner, loser, winner_pet_data, loser_pet_data, forfeit=True)

    async def _resolve_turn(self, interaction: discord.Interaction):
        """Resolve a turn when both players have chosen (via button click)."""
        self._do_turn_resolution()

        # Check win/loss
        if not self.p2.is_alive:
            await self._handle_pvp_end(interaction, self.p1_member, self.p2_member,
                                        self.p1_data, self.p2_data)
            return
        elif not self.p1.is_alive:
            await self._handle_pvp_end(interaction, self.p2_member, self.p1_member,
                                        self.p2_data, self.p1_data)
            return

        # Next turn
        self.turn += 1
        self._p1_move = None
        self._p2_move = None
        self._current_player_id = self.p1_member.id
        self._build_buttons()
        self._start_turn_timer()

        embed = self.build_battle_embed(
            footer=f"{self.p1_member.display_name}'s turn — choose a move! ({PVP_TURN_TIMEOUT}s)"
        )
        await interaction.response.edit_message(embed=embed, view=self)

    async def _resolve_turn_from_timer(self):
        """Resolve a turn when both players have chosen (from timer)."""
        self._do_turn_resolution()

        if not self.p2.is_alive:
            await self._finalize_battle(self.p1_member, self.p2_member, self.p1_data, self.p2_data)
            return
        elif not self.p1.is_alive:
            await self._finalize_battle(self.p2_member, self.p1_member, self.p2_data, self.p1_data)
            return

        self.turn += 1
        self._p1_move = None
        self._p2_move = None
        self._current_player_id = self.p1_member.id
        self._build_buttons()
        self._start_turn_timer()

        if self.message:
            embed = self.build_battle_embed(
                footer=f"{self.p1_member.display_name}'s turn! ({PVP_TURN_TIMEOUT}s)"
            )
            try:
                await self.message.edit(embed=embed, view=self)
            except discord.HTTPException:
                pass

    def _do_turn_resolution(self):
        """Core turn resolution logic — apply both moves."""
        p1_move = get_move(self._p1_move)
        p2_move = get_move(self._p2_move)

        self.battle_log.clear()

        # Check stun from last turn
        p1_stunned = self.p1.is_stunned
        p2_stunned = self.p2.is_stunned
        self.p1.is_stunned = False
        self.p2.is_stunned = False

        # Speed determines order
        p1_first = self.p1.effective_speed >= self.p2.effective_speed

        if p1_first:
            if not p1_stunned:
                self._resolve_attack(self.p1, self.p2, p1_move)
            else:
                self.battle_log.append(f"⚡ {self.p1.name} is stunned and can't move!")
            if self.p2.is_alive and not p2_stunned:
                self._resolve_attack(self.p2, self.p1, p2_move)
            elif p2_stunned and self.p2.is_alive:
                self.battle_log.append(f"⚡ {self.p2.name} is stunned and can't move!")
        else:
            if not p2_stunned:
                self._resolve_attack(self.p2, self.p1, p2_move)
            else:
                self.battle_log.append(f"⚡ {self.p2.name} is stunned and can't move!")
            if self.p1.is_alive and not p1_stunned:
                self._resolve_attack(self.p1, self.p2, p1_move)
            elif p1_stunned and self.p1.is_alive:
                self.battle_log.append(f"⚡ {self.p1.name} is stunned and can't move!")

        # Burn damage
        burn = self.p1.process_burn()
        if burn:
            self.battle_log.append(f"🔥 {self.p1.name} took {burn} burn damage!")
        burn = self.p2.process_burn()
        if burn:
            self.battle_log.append(f"🔥 {self.p2.name} took {burn} burn damage!")

    def _resolve_attack(self, attacker: BattlePet, defender: BattlePet, move: dict):
        """Same attack resolution as PvE."""
        move_name = move["name"]
        type_emoji = TYPE_EMOJIS.get(move["type"], "")

        if move["category"] == "status":
            if self._rng.randint(1, 100) > move["accuracy"]:
                self.battle_log.append(f"{attacker.name} used {type_emoji} **{move_name}** but missed!")
                return
            effect = move.get("effect")
            if effect:
                if effect in ("defense_up",):
                    msg = attacker.apply_status_effect(effect)
                else:
                    msg = defender.apply_status_effect(effect)
                if msg:
                    self.battle_log.append(f"{attacker.name} used {type_emoji} **{move_name}**! {msg}")
                else:
                    self.battle_log.append(f"{attacker.name} used {type_emoji} **{move_name}**!")
            return

        if self._rng.randint(1, 100) > move["accuracy"]:
            self.battle_log.append(f"{attacker.name} used {type_emoji} **{move_name}** but missed!")
            return

        damage, type_mult = calculate_damage(
            attacker.level, move["power"],
            attacker.effective_attack, defender.effective_defense,
            move["type"], defender.pet_type,
            self._rng,
            type_charm=getattr(attacker, "has_type_charm", False),
        )
        defender.take_damage(damage)

        effectiveness = ""
        if type_mult >= 1.5:
            effectiveness = " **Super effective!**"
        elif type_mult <= 0.67:
            effectiveness = " *Not very effective...*"

        self.battle_log.append(f"{attacker.name} used {type_emoji} **{move_name}** for **{damage}** damage!{effectiveness}")

        effect = move.get("effect")
        effect_chance = move.get("effect_chance", 0)
        if effect and effect_chance > 0 and self._rng.randint(1, 100) <= effect_chance:
            msg = defender.apply_status_effect(effect)
            if msg:
                self.battle_log.append(msg)

    async def _handle_pvp_end(self, interaction: discord.Interaction,
                               winner_member: discord.Member, loser_member: discord.Member,
                               winner_pet_data: dict, loser_pet_data: dict):
        """Handle PvP battle end via button interaction."""
        self.game_over = True
        self._cancel_turn_timer()

        winner_pet_name = winner_pet_data["nickname"]
        loser_pet_name = loser_pet_data["nickname"]
        self.battle_log.append(f"\n🎉 **{winner_pet_name} wins!** {winner_member.mention} is victorious!")

        await self._apply_pvp_rewards(winner_member, loser_member, winner_pet_data, loser_pet_data)

        for item in self.children:
            item.disabled = True
        embed = self.build_battle_embed(footer=f"{winner_member.display_name} wins!")
        await interaction.response.edit_message(embed=embed, view=self)
        self.stop()

    async def _finalize_battle(self, winner_member: discord.Member, loser_member: discord.Member,
                                winner_pet_data: dict, loser_pet_data: dict, forfeit: bool = False):
        """Handle PvP battle end from timer/forfeit (no interaction available)."""
        self.game_over = True
        self._cancel_turn_timer()

        if not forfeit:
            winner_pet_name = winner_pet_data["nickname"]
            self.battle_log.append(f"\n🎉 **{winner_pet_name} wins!** {winner_member.mention} is victorious!")

        await self._apply_pvp_rewards(winner_member, loser_member, winner_pet_data, loser_pet_data)

        for item in self.children:
            item.disabled = True
        if self.message:
            embed = self.build_battle_embed(footer=f"{winner_member.display_name} wins!")
            try:
                await self.message.edit(embed=embed, view=self)
            except discord.HTTPException:
                pass
        self.stop()

    async def _apply_pvp_rewards(self, winner_member: discord.Member, loser_member: discord.Member,
                                  winner_pet_data: dict, loser_pet_data: dict):
        """Award XP, Bucks, and update records for both players."""
        lb = self.cog.lb
        if not lb:
            return

        win_xp = self._rng.randint(*PVP_WIN_XP_RANGE)
        bucks_earned = PVP_BASE_BUCKS

        if self.wager > 0:
            bucks_earned = self.wager * 2  # winner gets both wagers
            self.battle_log.append(f"💰 {winner_member.display_name} wins **{bucks_earned:,}** Bucks!")
        else:
            self.battle_log.append(f"💰 +{bucks_earned:,} Bucks · +{win_xp} XP")

        # Apply winner rewards
        async with self.cog._lock:
            w_xp_result = award_xp(winner_pet_data, win_xp)
            winner_pet_data["pvp_wins"] = winner_pet_data.get("pvp_wins", 0) + 1
            winner_pet_data["wins"] += 1

            l_xp_result = award_xp(loser_pet_data, PVP_LOSS_XP)
            loser_pet_data["pvp_losses"] = loser_pet_data.get("pvp_losses", 0) + 1
            loser_pet_data["losses"] += 1
            self.cog._save_data()

        if w_xp_result["level_ups"] > 0:
            self.battle_log.append(f"⬆️ **{winner_pet_data['nickname']} leveled up to Lv.{winner_pet_data['level']}!**")
        if w_xp_result["evolution_ready"]:
            species = get_species(winner_pet_data["species_id"])
            if species and species.get("evolution"):
                evo_name = SPECIES[species["evolution"]["into"]]["name"]
                self.battle_log.append(f"✨ **{winner_pet_data['nickname']} is ready to evolve into {evo_name}!**")

        if l_xp_result["level_ups"] > 0:
            self.battle_log.append(f"⬆️ **{loser_pet_data['nickname']} leveled up to Lv.{loser_pet_data['level']}!**")

        self.battle_log.append(f"{loser_member.display_name}: +{PVP_LOSS_XP} XP (consolation)")

        # Bucks
        await lb.server_leaderboard.modify_currency(winner_member.id, bucks_earned)

        # Audit for winner
        w_stats = await lb.server_leaderboard.get_user_stats(winner_member.id)
        await lb._record_audited_transaction(
            user_id=winner_member.id,
            user_identity=lb._get_audit_identity(winner_member),
            game_key="pet_battle",
            amount_delta=bucks_earned,
            balance_before=w_stats["currency"] - bucks_earned,
            balance_after=w_stats["currency"],
            outcome="pvp_win",
        )

        # Audit for loser
        loss_delta = -self.wager if self.wager > 0 else 0
        l_stats = await lb.server_leaderboard.get_user_stats(loser_member.id)
        await lb._record_audited_transaction(
            user_id=loser_member.id,
            user_identity=lb._get_audit_identity(loser_member),
            game_key="pet_battle",
            amount_delta=loss_delta,
            balance_before=l_stats["currency"] - loss_delta,
            balance_after=l_stats["currency"],
            outcome="pvp_loss",
        )

        # Game stats
        await lb.server_leaderboard.record_game_result(winner_member.id, "pets", won=True)
        await lb.server_leaderboard.record_game_result(loser_member.id, "pets", won=False)

    def build_battle_embed(self, footer: str | None = None) -> discord.Embed:
        p1_type = TYPE_EMOJIS.get(self.p1.pet_type, "")
        p2_type = TYPE_EMOJIS.get(self.p2.pet_type, "")
        p1_shiny = "✨ " if getattr(self.p1, "is_shiny", False) else ""
        p2_shiny = "✨ " if getattr(self.p2, "is_shiny", False) else ""

        desc_lines = [
            f"**{self.p1_member.display_name}'s {p1_shiny}{self.p1.species['emoji']} {self.p1.name}** (Lv.{self.p1.level}) {p1_type}",
            f"HP: {self.p1.hp_bar()} {self.p1.current_hp}/{self.p1.max_hp}",
            "",
            f"**{self.p2_member.display_name}'s {p2_shiny}{self.p2.species['emoji']} {self.p2.name}** (Lv.{self.p2.level}) {p2_type}",
            f"HP: {self.p2.hp_bar()} {self.p2.current_hp}/{self.p2.max_hp}",
        ]

        if self.battle_log:
            desc_lines.append("")
            desc_lines.extend(self.battle_log[-6:])

        colour = discord.Colour.red() if self.game_over else discord.Colour.dark_orange()
        embed = discord.Embed(
            title=f"⚔️ PvP Battle — Turn {self.turn}",
            description="\n".join(desc_lines),
            colour=colour,
        )
        if self.wager > 0:
            embed.add_field(name="Wager", value=f"**{self.wager:,}** Bucks each", inline=True)
        if footer:
            embed.set_footer(text=footer)
        else:
            current_name = self.p1_member.display_name if self._current_player_id == self.p1_member.id else self.p2_member.display_name
            embed.set_footer(text=f"{current_name}'s turn — choose a move!")
        return embed

    def stop(self):
        self._cancel_turn_timer()
        super().stop()

    async def on_timeout(self):
        # The turn timer handles AFK — this is just a safety net
        if not self.game_over:
            self.game_over = True
            self._cancel_turn_timer()
            for item in self.children:
                item.disabled = True
            if self.message:
                embed = self.build_battle_embed(footer="Battle timed out!")
                try:
                    await self.message.edit(embed=embed, view=self)
                except discord.HTTPException:
                    pass


# ---------------------------------------------------------------------------
# Adopt system helpers & views
# ---------------------------------------------------------------------------

def _build_adopt_overview_embed() -> discord.Embed:
    """Build the adoption center overview embed listing all adoptable animals."""
    embed = discord.Embed(
        title="🐾 Animal Adoption Center",
        description=(
            "Adopt a real animal companion! Unlike eggs, you choose exactly which species you get.\n"
            "Select a species from the dropdown — all animals start fully happy and cared for."
        ),
        colour=discord.Colour.from_rgb(100, 200, 130),
    )
    sections = {"common": [], "uncommon": [], "rare": []}
    for _, sp in SPECIES.items():
        if sp.get("type") == "normal":
            sections[sp["rarity"]].append(f"{sp['emoji']} **{sp['name']}** — {sp['description']}")
    labels = {
        "common":   f"🐾 Common — {ADOPT_PRICES['common']:,} Bucks",
        "uncommon": f"🐾 Uncommon — {ADOPT_PRICES['uncommon']:,} Bucks",
        "rare":     f"🐾 Rare — {ADOPT_PRICES['rare']:,} Bucks",
    }
    for rarity in ("common", "uncommon", "rare"):
        if sections[rarity]:
            embed.add_field(name=labels[rarity], value="\n".join(sections[rarity]), inline=False)
    embed.set_footer(text="Use the dropdown to pick a species · Animals battle with the Normal type (neutral vs all)")
    return embed


class AdoptPickView(discord.ui.View):
    """Species selector dropdown for the adoption center."""

    def __init__(self, cog, ctx):
        super().__init__(timeout=60)
        self.cog = cog
        self.ctx = ctx
        self.message = None
        self._build_select()

    def _build_select(self):
        options = []
        rarity_order = {"common": 0, "uncommon": 1, "rare": 2}
        sorted_species = sorted(
            ((sid, sp) for sid, sp in SPECIES.items() if sp.get("type") == "normal"),
            key=lambda x: (rarity_order.get(x[1]["rarity"], 9), x[1]["name"]),
        )
        for sid, sp in sorted_species:
            price = ADOPT_PRICES[sp["rarity"]]
            options.append(discord.SelectOption(
                label=f"{sp['name']} ({sp['rarity'].title()})",
                value=sid,
                description=f"{price:,} Bucks — {sp['description'][:60]}",
                emoji=sp["emoji"],
            ))
        select = discord.ui.Select(placeholder="Choose a species to adopt…", options=options[:25])
        select.callback = self._on_select
        self.add_item(select)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.ctx.author.id

    async def _on_select(self, interaction: discord.Interaction):
        species_id = interaction.data["values"][0]
        sp = SPECIES[species_id]
        price = ADOPT_PRICES[sp["rarity"]]
        colour = RARITY_TIERS.get(sp["rarity"], {}).get("color", 0x95a5a6)
        stats = sp["base_stats"]

        embed = discord.Embed(
            title=f"{sp['emoji']} Adopt {sp['name']}?",
            description=sp["description"],
            colour=colour,
        )
        embed.add_field(name="Rarity",  value=sp["rarity"].title(), inline=True)
        embed.add_field(name="Type",    value="🐾 Normal",           inline=True)
        embed.add_field(name="Price",   value=f"**{price:,}** Bucks", inline=True)
        embed.add_field(
            name="Base Stats",
            value=f"❤️ {stats['hp']}  ⚔️ {stats['attack']}  🛡️ {stats['defense']}  💨 {stats['speed']}",
            inline=False,
        )
        confirm_view = AdoptConfirmView(self.cog, self.ctx, species_id, price)
        confirm_view.message = self.message
        await interaction.response.edit_message(embed=embed, view=confirm_view)

    async def on_timeout(self):
        if self.message:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass


class AdoptConfirmView(discord.ui.View):
    """Confirm / Cancel / Back view shown after species selection."""

    def __init__(self, cog, ctx, species_id: str, price: int):
        super().__init__(timeout=30)
        self.cog = cog
        self.ctx = ctx
        self.species_id = species_id
        self.price = price
        self.message = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.ctx.author.id

    @discord.ui.button(label="Adopt!", style=discord.ButtonStyle.success, emoji="🐾")
    async def confirm_btn(self, interaction: discord.Interaction, _button: discord.ui.Button):
        lb = self.cog.lb
        if not lb:
            return await interaction.response.send_message("❌ System unavailable.", ephemeral=True)

        # Deduct bucks
        deduct = await lb.server_leaderboard.modify_currency(self.ctx.author.id, -self.price)
        if not deduct["success"]:
            return await interaction.response.edit_message(
                embed=discord.Embed(
                    title="❌ Not enough Bucks!",
                    description=f"You need **{self.price:,}** Bucks to adopt this pet.",
                    colour=discord.Colour.red(),
                ),
                view=None,
            )

        # Check slot availability (re-check inside lock)
        async with self.cog._lock:
            user_data = self.cog._get_user_data(self.ctx.author.id)
            if len(user_data["pets"]) >= user_data["max_slots"]:
                await lb.server_leaderboard.modify_currency(self.ctx.author.id, self.price)  # refund
                return await interaction.response.edit_message(
                    embed=discord.Embed(
                        title="❌ No pet slots!",
                        description=f"You're at max slots ({user_data['max_slots']}). Buy a `pet_slot` expansion.",
                        colour=discord.Colour.red(),
                    ),
                    view=None,
                )
            new_pet = create_pet_instance(self.ctx.author.id, self.species_id)
            user_data["pets"].append(new_pet)
            self.cog._save_data()

        await lb._record_audited_transaction(
            user_id=self.ctx.author.id,
            user_identity=lb._get_audit_identity(self.ctx.author),
            game_key="pet_shop",
            amount_delta=-self.price,
            balance_before=deduct["previous_balance"],
            balance_after=deduct["new_balance"],
            outcome=f"adopt_{self.species_id}",
        )

        sp = SPECIES[self.species_id]
        for item in self.children:
            item.disabled = True
        embed = discord.Embed(
            title=f"🎉 {sp['emoji']} {sp['name']} adopted!",
            description=(
                f"Welcome home, **{new_pet['nickname']}**!\n"
                f"Set them active with `!pet active {new_pet['nickname']}`, then use `!pet care` to check on them."
            ),
            colour=discord.Colour.green(),
        )
        embed.add_field(name="Balance", value=f"**{deduct['new_balance']:,}** Bucks", inline=True)
        embed.set_footer(text="All care stats start at 100% · Use !pet toy to play a mini-game with them!")
        await interaction.response.edit_message(embed=embed, view=self)
        self.stop()

    @discord.ui.button(label="Back", style=discord.ButtonStyle.primary, emoji="◀️")
    async def back_btn(self, interaction: discord.Interaction, _button: discord.ui.Button):
        browse_view = AdoptPickView(self.cog, self.ctx)
        browse_view.message = self.message
        await interaction.response.edit_message(embed=_build_adopt_overview_embed(), view=browse_view)
        self.stop()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary, emoji="✖️")
    async def cancel_btn(self, interaction: discord.Interaction, _button: discord.ui.Button):
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(
            embed=discord.Embed(title="Adoption Cancelled", description="Come back anytime!", colour=discord.Colour.greyple()),
            view=self,
        )
        self.stop()

    async def on_timeout(self):
        if self.message:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass


# ---------------------------------------------------------------------------
# Toy fetch mini-game view
# ---------------------------------------------------------------------------

_FETCH_SPOTS = [
    {"emoji": "🌳", "label": "Behind Tree"},
    {"emoji": "🏠", "label": "Under Porch"},
    {"emoji": "🌿", "label": "In the Bushes"},
    {"emoji": "🏺", "label": "By the Pot"},
]


class FetchMiniGameView(discord.ui.View):
    """3-round fetch mini-game: find where the ball landed."""

    TOTAL_ROUNDS = 3
    ROUND_TIMEOUT = 25  # seconds per round

    def __init__(self, cog, ctx, pet_data: dict, toy_id: str):
        super().__init__(timeout=self.ROUND_TIMEOUT)
        self.cog = cog
        self.ctx = ctx
        self.pet_data = pet_data
        self.toy_id = toy_id
        self.round_num = 1
        self.score = 0
        self.message = None
        self._rng = random.Random()
        self._answered = False
        self._setup_round()

    def _setup_round(self):
        self.clear_items()
        self._answered = False
        spots = list(_FETCH_SPOTS)
        self._rng.shuffle(spots)
        self._correct_idx = self._rng.randrange(len(spots))
        for i, spot in enumerate(spots):
            btn = discord.ui.Button(
                emoji=spot["emoji"],
                label=spot["label"],
                style=discord.ButtonStyle.primary,
            )
            btn.callback = self._make_callback(i == self._correct_idx, spot)
            self.add_item(btn)

    def _make_callback(self, is_correct: bool, spot: dict):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.ctx.author.id:
                return await interaction.response.send_message("❌ This isn't your game!", ephemeral=True)
            if self._answered:
                return await interaction.response.defer()

            self._answered = True
            for item in self.children:
                item.disabled = True

            sp = get_species(self.pet_data["species_id"])
            pet_emoji = sp["emoji"] if sp else "🐾"
            pet_name = self.pet_data["nickname"]

            if is_correct:
                self.score += 1
                flavor = self._rng.choice([
                    f"{pet_emoji} **{pet_name}** dove straight for the right spot — ball found! 🎾",
                    f"{pet_emoji} **{pet_name}** sniffed it out instantly! 🎾",
                    f"{pet_emoji} **{pet_name}** leapt right to it! Perfect! 🎾",
                ])
                colour = discord.Colour.green()
            else:
                flavor = self._rng.choice([
                    f"Nope! The ball was at **{spot['label']}** — {pet_emoji} **{pet_name}** looked confused.",
                    f"{pet_emoji} **{pet_name}** searched everywhere but the right place! 🐾",
                ])
                colour = discord.Colour.orange()

            if self.round_num >= self.TOTAL_ROUNDS:
                await interaction.response.edit_message(view=self)
                await self._finish(flavor, colour)
                self.stop()
            else:
                self.round_num += 1
                self._setup_round()
                embed = discord.Embed(
                    title=f"🎾 Fetch! Round {self.round_num}/{self.TOTAL_ROUNDS}",
                    description=f"{flavor}\n\n**Score so far: {self.score}/{self.round_num - 1}**\nWhere did the ball go this time?",
                    colour=colour,
                )
                await interaction.response.edit_message(embed=embed, view=self)

        return callback

    async def _finish(self, final_flavor: str, final_colour):
        toy_info = TOY_DATA[self.toy_id]
        happiness_boost = self.score * toy_info["happiness_per_hit"]
        xp_gain = self.score * toy_info["xp_per_hit"]

        new_happiness = apply_toy_boost(self.pet_data, happiness_boost) if happiness_boost > 0 else get_care_stats(self.pet_data)["happiness"]

        async with self.cog._lock:
            xp_result = award_xp(self.pet_data, xp_gain) if xp_gain > 0 else {"level_ups": 0, "evolution_ready": False}
            self.cog._save_data()

        score_emoji = "🏆" if self.score == self.TOTAL_ROUNDS else ("🎾" if self.score > 0 else "😓")
        embed = discord.Embed(
            title=f"{score_emoji} Fetch Results — {self.score}/{self.TOTAL_ROUNDS} Hits!",
            description=final_flavor,
            colour=discord.Colour.green() if self.score == self.TOTAL_ROUNDS else final_colour,
        )
        if happiness_boost > 0:
            embed.add_field(name="Happiness", value=f"😄 +**{happiness_boost}%** → **{new_happiness}%**", inline=True)
        else:
            embed.add_field(name="Happiness", value="😄 No change (0 hits)", inline=True)
        embed.add_field(name="XP Gained", value=f"+**{xp_gain}**", inline=True)
        if xp_result["level_ups"] > 0:
            embed.add_field(name="Level Up!", value=f"⬆️ Now Lv.**{self.pet_data['level']}**!", inline=True)
        if self.score == 0:
            embed.add_field(name="Tip", value="0 hits — try again in 6h! Buy a better toy for higher rewards.", inline=False)
        embed.set_footer(text=f"Next toy session available in {CARE_TOY_COOLDOWN_SECONDS // 3600}h")

        if self.message:
            await self.message.edit(embed=embed, view=None)

    async def on_timeout(self):
        """Award partial score on timeout."""
        if not self._answered and self.message:
            toy_info = TOY_DATA[self.toy_id]
            happiness_boost = self.score * toy_info["happiness_per_hit"]
            xp_gain = self.score * toy_info["xp_per_hit"]
            if happiness_boost > 0:
                apply_toy_boost(self.pet_data, happiness_boost)
            async with self.cog._lock:
                if xp_gain > 0:
                    award_xp(self.pet_data, xp_gain)
                self.cog._save_data()
            sp = get_species(self.pet_data["species_id"])
            pet_emoji = sp["emoji"] if sp else "🐾"
            embed = discord.Embed(
                title="⏱️ Timed out!",
                description=f"{pet_emoji} **{self.pet_data['nickname']}** got distracted waiting…",
                colour=discord.Colour.greyple(),
            )
            embed.add_field(name="Partial Rewards", value=f"😄 +{happiness_boost}% happiness · +{xp_gain} XP", inline=False)
            try:
                await self.message.edit(embed=embed, view=None)
            except discord.HTTPException:
                pass


async def setup(bot):
    await bot.add_cog(Pets(bot))
