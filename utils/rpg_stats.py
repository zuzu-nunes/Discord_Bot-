"""
RPG stat definitions, perk catalog, and pure modifier helpers.

Import from any cog or utility to apply stat/perk effects without
touching Discord or doing any I/O:

    from utils.rpg_stats import get_effective_stat, apply_quest_reward_modifiers
"""

# ---------------------------------------------------------------------------
# Stat definitions
# ---------------------------------------------------------------------------

COMBAT_STATS = ("strength", "agility", "intelligence", "luck")
ALL_STATS = ("strength", "agility", "intelligence", "luck", "degenerate")

STAT_DEFAULTS: dict[str, int] = {
    "strength": 5,
    "agility": 5,
    "intelligence": 5,
    "luck": 5,
    "degenerate": 0,  # Starts at 0 — earned through dark choices and manual allocation
}

STAT_EMOJIS: dict[str, str] = {
    "strength": "⚔️",
    "agility": "🏃",
    "intelligence": "🧠",
    "luck": "🍀",
    "degenerate": "😈",
}

STAT_DESCRIPTIONS: dict[str, str] = {
    "strength": "Unlocks melee and brute-force quest choices.",
    "agility": "Unlocks stealth, evasion, and speed quest choices.",
    "intelligence": "Unlocks puzzle, magic, and persuasion quest choices.",
    "luck": "Unlocks fortune-based choices. Improves loot and crit odds.",
    "degenerate": "Unlocks evil, chaotic, and morally dubious quest choices. Higher risk, higher reward.",
}

# Points awarded per level-up
STAT_POINT_PER_LEVEL: int = 2
# A perk point is awarded every N levels (levels 3, 6, 9, ...)
PERK_EVERY_N_LEVELS: int = 3


# ---------------------------------------------------------------------------
# Perk catalog
# ---------------------------------------------------------------------------

PERK_CATALOG: dict[str, dict] = {
    # — Gold & Economy —
    "treasure_hunter": {
        "name": "💰 Treasure Hunter",
        "description": "+15% gold from quest rewards.",
        "min_level": 2,
        "effect": {"type": "quest_gold_multiplier", "value": 1.15},
    },
    "scavenger": {
        "name": "🗑️ Scavenger",
        "description": "Trophy items from quests sell for 2× their base value.",
        "min_level": 3,
        "effect": {"type": "trophy_sell_multiplier", "value": 2.0},
    },
    "shakedown": {
        "name": "🔪 Shakedown",
        "description": "Evil/degenerate quest endings grant +20% bonus gold.",
        "min_level": 3,
        "effect": {"type": "evil_gold_bonus", "value": 1.20},
    },
    # — XP & Progression —
    "quick_learner": {
        "name": "📚 Quick Learner",
        "description": "+20% XP from all quests.",
        "min_level": 2,
        "effect": {"type": "xp_multiplier", "value": 1.20},
    },
    "obsessive": {
        "name": "🕯️ Obsessive",
        "description": "Choosing a Degenerate-gated path permanently raises your Degenerate stat by 1.",
        "min_level": 4,
        "effect": {"type": "degen_on_evil_choice", "value": 1},
    },
    # — Survival —
    "iron_will": {
        "name": "🛡️ Iron Will",
        "description": "Quest punishment gold loss reduced by 25%.",
        "min_level": 3,
        "effect": {"type": "punishment_reduction", "value": 0.75},
    },
    "second_chance": {
        "name": "🔄 Second Chance",
        "description": "Once per quest, the first failed stat check is auto-bypassed.",
        "min_level": 5,
        "effect": {"type": "retry_once", "value": 1},
    },
    # — Stat Bonuses —
    "brute": {
        "name": "💪 Brute",
        "description": "+3 effective Strength for stat-gated quest choices.",
        "min_level": 3,
        "effect": {"type": "stat_bonus", "stat": "strength", "value": 3},
    },
    "street_smart": {
        "name": "🗺️ Street Smart",
        "description": "+3 effective Agility for stat-gated quest choices.",
        "min_level": 3,
        "effect": {"type": "stat_bonus", "stat": "agility", "value": 3},
    },
    "scholar": {
        "name": "🔬 Scholar",
        "description": "+3 effective Intelligence for stat-gated quest choices.",
        "min_level": 3,
        "effect": {"type": "stat_bonus", "stat": "intelligence", "value": 3},
    },
    "lucky_draw": {
        "name": "🎲 Lucky Draw",
        "description": "+3 effective Luck for stat-gated quest choices.",
        "min_level": 2,
        "effect": {"type": "stat_bonus", "stat": "luck", "value": 3},
    },
    "dark_pact": {
        "name": "😈 Dark Pact",
        "description": "+4 effective Degenerate for evil choice gates.",
        "min_level": 4,
        "effect": {"type": "stat_bonus", "stat": "degenerate", "value": 4},
    },
    # — Advanced —
    "chaos_affinity": {
        "name": "🌀 Chaos Affinity",
        "description": "Your Degenerate stat counts as 1.5× when checking evil gates.",
        "min_level": 6,
        "effect": {"type": "degen_multiplier", "value": 1.5},
    },
    "silver_tongue": {
        "name": "🗣️ Silver Tongue",
        "description": "+3 effective Intelligence. Persuasion is your weapon.",
        "min_level": 4,
        "effect": {"type": "stat_bonus", "stat": "intelligence", "value": 3},
    },
    "adrenaline": {
        "name": "⚡ Adrenaline",
        "description": "After choosing a Degenerate-gated path, gain +5% gold on that quest's reward.",
        "min_level": 5,
        "effect": {"type": "degen_path_bonus", "value": 1.05},
    },
    "cursed_luck": {
        "name": "🎰 Cursed Luck",
        "description": "+5 effective Luck, but −2 effective Strength.",
        "min_level": 5,
        "effect": {"type": "luck_curse", "luck_bonus": 5, "strength_penalty": 2},
    },
}


# ---------------------------------------------------------------------------
# Pure helper functions — no I/O, no Discord, no async
# ---------------------------------------------------------------------------

def get_effective_stat(user_rpg: dict, stat: str, perks: list[str] | None = None) -> int:
    """Return the effective stat value after applying all active perk bonuses.

    Args:
        user_rpg: The user's rpg sub-dict from ServerLeaderboard.
        stat: One of ALL_STATS.
        perks: Perk IDs owned by the user. Falls back to user_rpg["perks"] if None.
    """
    if perks is None:
        perks = user_rpg.get("perks", [])
    base = user_rpg.get(stat, STAT_DEFAULTS.get(stat, 0))
    bonus = 0

    for perk_id in perks:
        pdata = PERK_CATALOG.get(perk_id)
        if not pdata:
            continue
        effect = pdata["effect"]
        if effect["type"] == "stat_bonus" and effect.get("stat") == stat:
            bonus += effect["value"]
        elif effect["type"] == "luck_curse":
            if stat == "luck":
                bonus += effect["luck_bonus"]
            elif stat == "strength":
                bonus -= effect["strength_penalty"]

    result = base + bonus

    # Degenerate multiplier is applied last (multiplicative)
    if stat == "degenerate" and "chaos_affinity" in perks:
        result = int(result * PERK_CATALOG["chaos_affinity"]["effect"]["value"])

    return max(0, result)


def apply_quest_reward_modifiers(
    base_reward: int,
    is_evil_path: bool,
    is_punishment: bool,
    perks: list[str],
) -> int:
    """Apply perk modifiers to a quest gold reward or punishment delta.

    base_reward should be the absolute value of the delta (always positive here).
    Returns the modified absolute value; the caller reapplies sign.
    """
    if base_reward == 0:
        return 0

    if is_punishment:
        result = base_reward
        if "iron_will" in perks:
            result = int(result * PERK_CATALOG["iron_will"]["effect"]["value"])
        return result

    multiplier = 1.0
    if "treasure_hunter" in perks:
        multiplier *= PERK_CATALOG["treasure_hunter"]["effect"]["value"]
    if is_evil_path and "shakedown" in perks:
        multiplier *= PERK_CATALOG["shakedown"]["effect"]["value"]
    if is_evil_path and "adrenaline" in perks:
        multiplier *= PERK_CATALOG["adrenaline"]["effect"]["value"]

    return int(base_reward * multiplier)


def apply_xp_modifiers(base_xp: int, perks: list[str]) -> int:
    """Apply XP multiplier perks to a base XP value."""
    if "quick_learner" in perks:
        base_xp = int(base_xp * PERK_CATALOG["quick_learner"]["effect"]["value"])
    return base_xp


def apply_trophy_sell_modifiers(base_value: int, perks: list[str]) -> int:
    """Apply trophy sell-value perk modifiers."""
    if "scavenger" in perks:
        base_value = int(base_value * PERK_CATALOG["scavenger"]["effect"]["value"])
    return base_value


def get_available_perks(level: int, owned_perks: list[str]) -> list[str]:
    """Return perk IDs that are eligible at this level and not yet owned."""
    return [
        pid for pid, pdata in PERK_CATALOG.items()
        if pdata["min_level"] <= level and pid not in owned_perks
    ]


def perk_point_earned_at(level: int) -> bool:
    """Return True if reaching this level earns a perk point."""
    return level >= PERK_EVERY_N_LEVELS and (level % PERK_EVERY_N_LEVELS == 0)


# ---------------------------------------------------------------------------
# Scalar modifier functions — for wiring stats into other game systems
# ---------------------------------------------------------------------------

_BASE_COMBAT_STAT = 5   # default value for STR/AGI/INT/LCK


def luck_bonus_multiplier(luck: int) -> float:
    """Win payout multiplier from Luck.  +0.5% per point above base, capped at +15%.

    luck=5  → 1.00  (no bonus)
    luck=10 → 1.025
    luck=20 → 1.075
    luck=35 → 1.15  (cap)
    """
    return min(1.0 + max(0, luck - _BASE_COMBAT_STAT) * 0.005, 1.15)


def degen_gambling_bonus(degenerate: int) -> float:
    """Extra gambling win multiplier from Degenerate.  +1% per 3 degen points, capped at +10%.

    degen=0  → 1.00
    degen=3  → 1.01
    degen=15 → 1.05
    degen=30 → 1.10 (cap)
    """
    return min(1.0 + (degenerate // 3) * 0.01, 1.10)


def int_trivia_bonus_multiplier(intelligence: int) -> float:
    """Trivia reward multiplier from Intelligence.  +5% per 5 INT above base.

    int=5  → 1.00
    int=10 → 1.05
    int=20 → 1.15
    """
    return 1.0 + (max(0, intelligence - _BASE_COMBAT_STAT) // 5) * 0.05


def luck_lottery_payout_multiplier(luck: int) -> float:
    """Lottery winner payout multiplier from Luck.  Same curve as luck_bonus_multiplier."""
    return luck_bonus_multiplier(luck)


# ---------------------------------------------------------------------------
# Gambling XP configuration
# ---------------------------------------------------------------------------

GAMBLING_XP_TABLE: dict[str, int] = {
    "slots": 3,
    "roulette": 4,
    "coinflip": 3,
    "highlow": 5,
    "blackjack": 8,
    "baccarat": 6,
    "threecardpoker": 10,
    "videopoker": 10,
    "paigow": 8,
    "scratchcard": 5,
    "mines": 8,
    "hangman": 6,
    "horserace": 7,
    "doors": 5,
    "gamble": 5,
    "holdem": 15,
    "xtreme_holdem": 15,
}

GAMBLING_XP_HOURLY_CAP: int = 30

# Games eligible for gambling XP — excludes trivia, quests, lottery, etc.
_GAMBLING_XP_SOURCES: frozenset = frozenset(GAMBLING_XP_TABLE.keys())

# Games that trigger loss-streak / broke-gambler degen logic
_DEGEN_TRACKING_GAMES: frozenset = frozenset(GAMBLING_XP_TABLE.keys())


async def fetch_user_modifiers(server_lb, user_id: int) -> dict:
    """Async convenience helper: fetch RPG stats and return pre-computed modifier dict.

    Args:
        server_lb: A ``ServerLeaderboard`` instance
                   (``bot.get_cog('Leaderboard').server_leaderboard``).
        user_id: Discord user ID.

    Returns a dict with keys:
        luck, agility, intelligence, strength, degenerate  — effective stat values
        perks, rpg                                         — raw data
        luck_mult         — win payout multiplier from luck
        degen_mult        — win payout multiplier from degenerate
        int_trivia_mult   — trivia reward multiplier from intelligence
        luck_lottery_mult — lottery payout multiplier from luck
    """
    rpg = await server_lb.get_rpg_stats(user_id)
    perks = rpg.get("perks", [])
    luck = get_effective_stat(rpg, "luck", perks)
    degen = get_effective_stat(rpg, "degenerate", perks)
    intelligence = get_effective_stat(rpg, "intelligence", perks)
    strength = get_effective_stat(rpg, "strength", perks)
    agility = get_effective_stat(rpg, "agility", perks)
    return {
        "luck": luck,
        "agility": agility,
        "intelligence": intelligence,
        "strength": strength,
        "degenerate": degen,
        "perks": perks,
        "rpg": rpg,
        "luck_mult": luck_bonus_multiplier(luck),
        "degen_mult": degen_gambling_bonus(degen),
        "int_trivia_mult": int_trivia_bonus_multiplier(intelligence),
        "luck_lottery_mult": luck_lottery_payout_multiplier(luck),
    }
