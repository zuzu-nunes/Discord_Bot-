# utils/overwatch_constants.py
# Centralized constants for the Overwatch cog.

import json
import logging
import os

_logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Embed colours
# ---------------------------------------------------------------------------
OW_COLOR_PRIMARY = 0xFA9C1E   # Overwatch orange
OW_COLOR_TANK    = 0x5A8FE1   # Blue
OW_COLOR_DAMAGE  = 0xE6443D   # Red
OW_COLOR_SUPPORT = 0x13A549   # Green
OW_COLOR_INFO    = 0x2F3D4E   # Dark slate (maps, modes)
OW_COLOR_PLAYER  = 0xF99E1A   # Gold (player profiles)
OW_COLOR_ERROR   = 0xFF0000   # Red (errors)
OW_COLOR_META    = 0x9B59B6   # Purple (meta commands)

ROLE_COLOR = {
    "tank":    OW_COLOR_TANK,
    "damage":  OW_COLOR_DAMAGE,
    "support": OW_COLOR_SUPPORT,
}

# ---------------------------------------------------------------------------
# Custom emoji support
# ---------------------------------------------------------------------------
# Server admins can configure custom Discord emojis (e.g. actual OW rank icons)
# by creating data/ow_emojis.json with this structure:
#
# {
#     "roles": {
#         "tank":    "<:OWTank:1234567890>",
#         "damage":  "<:OWDamage:1234567890>",
#         "support": "<:OWSupport:1234567890>"
#     },
#     "divisions": {
#         "bronze":      "<:OWBronze:1234567890>",
#         "silver":      "<:OWSilver:1234567890>",
#         "gold":        "<:OWGold:1234567890>",
#         "platinum":    "<:OWPlatinum:1234567890>",
#         "diamond":     "<:OWDiamond:1234567890>",
#         "master":      "<:OWMaster:1234567890>",
#         "grandmaster": "<:OWGM:1234567890>",
#         "ultimate":    "<:OWUltimate:1234567890>"
#     }
# }
#
# To find the emoji ID: type \:emoji_name: in Discord, send it, and copy the result.
# Download OW rank/role emojis from: https://emoji.gg (search "overwatch")
# or https://discadia.com/emojis/?q=overwatch

OW_EMOJI_CONFIG_FILE = os.path.join("data", "ow_emojis.json")

# Unicode fallback emojis — used when custom emojis are not configured
_ROLE_EMOJI_FALLBACK = {
    "tank":    "\U0001f6e1\ufe0f",    # 🛡️
    "damage":  "\u2694\ufe0f",         # ⚔️
    "support": "\u2764\ufe0f",         # ❤️
}

_DIVISION_EMOJI_FALLBACK = {
    "bronze":       "\U0001f7e4",      # 🟤
    "silver":       "\u26aa",          # ⚪
    "gold":         "\U0001f7e1",      # 🟡
    "platinum":     "\U0001f535",      # 🔵
    "diamond":      "\U0001f48e",      # 💎
    "master":       "\U0001f7e3",      # 🟣
    "grandmaster":  "\u2b50",          # ⭐
    "ultimate":     "\U0001f451",      # 👑
}


def _load_custom_emojis() -> tuple[dict[str, str], dict[str, str]]:
    """Load custom emoji overrides from data/ow_emojis.json.

    Returns (role_emojis, division_emojis) dicts with fallbacks applied.
    """
    roles = dict(_ROLE_EMOJI_FALLBACK)
    divisions = dict(_DIVISION_EMOJI_FALLBACK)

    if not os.path.exists(OW_EMOJI_CONFIG_FILE):
        return roles, divisions

    try:
        with open(OW_EMOJI_CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        # Merge custom emojis over fallbacks
        custom_roles = data.get("roles", {})
        for k, v in custom_roles.items():
            if k in roles and isinstance(v, str) and v.strip():
                roles[k] = v
        custom_divs = data.get("divisions", {})
        for k, v in custom_divs.items():
            if k in divisions and isinstance(v, str) and v.strip():
                divisions[k] = v
        _logger.info("Overwatch custom emojis loaded from %s", OW_EMOJI_CONFIG_FILE)
    except (json.JSONDecodeError, OSError) as e:
        _logger.warning("Failed to load OW emoji config: %s — using fallbacks", e)

    return roles, divisions


# Load once at import time; cog restart reloads
ROLE_EMOJI, DIVISION_EMOJI = _load_custom_emojis()

DIVISION_DISPLAY = {
    "bronze":       "Bronze",
    "silver":       "Silver",
    "gold":         "Gold",
    "platinum":     "Platinum",
    "diamond":      "Diamond",
    "master":       "Master",
    "grandmaster":  "Grandmaster",
    "ultimate":     "Ultimate",
}

# ---------------------------------------------------------------------------
# Hero aliases — maps casual names to API hero keys
# ---------------------------------------------------------------------------
HERO_ALIASES: dict[str, str] = {
    # -- Direct keys (all 50) --
    "ana": "ana", "anran": "anran", "ashe": "ashe", "baptiste": "baptiste",
    "bastion": "bastion", "brigitte": "brigitte", "cassidy": "cassidy",
    "domina": "domina", "doomfist": "doomfist", "dva": "dva", "echo": "echo",
    "emre": "emre", "freja": "freja", "genji": "genji", "hanzo": "hanzo",
    "hazard": "hazard", "illari": "illari", "jetpack-cat": "jetpack-cat",
    "junker-queen": "junker-queen", "junkrat": "junkrat", "juno": "juno",
    "kiriko": "kiriko", "lifeweaver": "lifeweaver", "lucio": "lucio",
    "mauga": "mauga", "mei": "mei", "mercy": "mercy", "mizuki": "mizuki",
    "moira": "moira", "orisa": "orisa", "pharah": "pharah",
    "ramattra": "ramattra", "reaper": "reaper", "reinhardt": "reinhardt",
    "roadhog": "roadhog", "sigma": "sigma", "sojourn": "sojourn",
    "soldier-76": "soldier-76", "sombra": "sombra", "symmetra": "symmetra",
    "torbjorn": "torbjorn", "tracer": "tracer", "vendetta": "vendetta",
    "venture": "venture", "widowmaker": "widowmaker", "winston": "winston",
    "wrecking-ball": "wrecking-ball", "wuyang": "wuyang", "zarya": "zarya",
    "zenyatta": "zenyatta",
    # -- Common nicknames / abbreviations --
    "d.va": "dva", "d-va": "dva",
    "soldier": "soldier-76", "soldier76": "soldier-76", "s76": "soldier-76",
    "ball": "wrecking-ball", "hammond": "wrecking-ball", "hamster": "wrecking-ball",
    "wb": "wrecking-ball",
    "widow": "widowmaker", "wm": "widowmaker",
    "hog": "roadhog", "pig": "roadhog",
    "jq": "junker-queen", "queen": "junker-queen",
    "junk": "junkrat", "rat": "junkrat",
    "brig": "brigitte",
    "bap": "baptiste",
    "zen": "zenyatta",
    "rein": "reinhardt",
    "sig": "sigma",
    "sym": "symmetra",
    "torb": "torbjorn",
    "doom": "doomfist",
    "ram": "ramattra",
    "cass": "cassidy", "mccree": "cassidy", "cole": "cassidy",
    "lw": "lifeweaver", "life": "lifeweaver",
    "kiri": "kiriko",
    "soj": "sojourn",
    "jpc": "jetpack-cat", "cat": "jetpack-cat",
    "ow": "orisa",      # might be ambiguous — can remove
    "ven": "venture",
}

# Set of all valid hero keys for validation
ALL_HERO_KEYS: frozenset[str] = frozenset({
    "ana", "anran", "ashe", "baptiste", "bastion", "brigitte", "cassidy",
    "domina", "doomfist", "dva", "echo", "emre", "freja", "genji", "hanzo",
    "hazard", "illari", "jetpack-cat", "junker-queen", "junkrat", "juno",
    "kiriko", "lifeweaver", "lucio", "mauga", "mei", "mercy", "mizuki",
    "moira", "orisa", "pharah", "ramattra", "reaper", "reinhardt",
    "roadhog", "sigma", "sojourn", "soldier-76", "sombra", "symmetra",
    "torbjorn", "tracer", "vendetta", "venture", "widowmaker", "winston",
    "wrecking-ball", "wuyang", "zarya", "zenyatta",
})

# ---------------------------------------------------------------------------
# Map name aliases (common shortcuts)
# ---------------------------------------------------------------------------
MAP_ALIASES: dict[str, str] = {
    "kings": "kings-row", "kings row": "kings-row", "kingsrow": "kings-row",
    "numbani": "numbani", "hanamura": "hanamura",
    "hollywood": "hollywood", "dorado": "dorado",
    "nepal": "nepal", "ilios": "ilios", "oasis": "oasis",
    "route66": "route-66", "route 66": "route-66",
    "eichenwalde": "eichenwalde",
    "junkertown": "junkertown",
    "rialto": "rialto",
    "busan": "busan",
    "havana": "havana",
    "blizzard world": "blizzard-world", "blizzworld": "blizzard-world",
    "lijiang": "lijiang-tower", "lijiang tower": "lijiang-tower",
    "volskaya": "volskaya-industries",
    "watchpoint": "watchpoint-gibraltar", "gibraltar": "watchpoint-gibraltar",
    "colosseo": "colosseo",
    "circuit": "circuit-royal", "circuit royal": "circuit-royal",
    "midtown": "midtown",
    "paraiso": "paraiso",
    "esperanca": "esperanca",
    "antarctic": "antarctic-peninsula",
    "new queen": "new-queen-street",
    "suravasa": "suravasa",
    "samoa": "samoa",
    "hanaoka": "hanaoka",
    "runasapi": "runasapi",
    "throne": "throne-of-anubis",
}

# ---------------------------------------------------------------------------
# Stat bar helper
# ---------------------------------------------------------------------------
def stat_bar(value: float, max_val: float = 100.0, length: int = 10) -> str:
    """Build an ASCII bar graph segment: '██████░░░░ 58.3%'."""
    filled = round((value / max_val) * length) if max_val else 0
    filled = max(0, min(length, filled))
    return "\u2588" * filled + "\u2591" * (length - filled) + f" {value:.1f}%"


def winrate_color(wr: float) -> int:
    """Return an embed colour based on win rate bracket."""
    if wr >= 55:
        return 0x2ECC71  # green
    if wr >= 50:
        return 0xF1C40F  # yellow
    return 0xE74C3C      # red


def format_time_played(seconds: int) -> str:
    """Convert seconds into a human-readable duration string."""
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    hours = seconds // 3600
    mins = (seconds % 3600) // 60
    if mins:
        return f"{hours}h {mins}m"
    return f"{hours}h"


def resolve_hero(name: str) -> str | None:
    """Resolve a user-typed hero name to a valid API key, or None."""
    clean = name.lower().strip().replace(" ", "-")
    # Direct alias match
    if clean in HERO_ALIASES:
        return HERO_ALIASES[clean]
    # Direct key match
    if clean in ALL_HERO_KEYS:
        return clean
    # Substring fallback — find a key that contains the input
    matches = [k for k in ALL_HERO_KEYS if clean in k]
    if len(matches) == 1:
        return matches[0]
    # Try prefix match
    prefix_matches = [k for k in ALL_HERO_KEYS if k.startswith(clean)]
    if len(prefix_matches) == 1:
        return prefix_matches[0]
    return None


def resolve_map(name: str) -> str | None:
    """Resolve a user-typed map name to an API key, or None."""
    clean = name.lower().strip()
    if clean in MAP_ALIASES:
        return MAP_ALIASES[clean]
    # Normalize to dashed form
    dashed = clean.replace(" ", "-")
    # Direct match
    if dashed in MAP_ALIASES:
        return MAP_ALIASES[dashed]
    return dashed  # best guess — let the API validate


# Country code to flag emoji
def country_flag(code: str | None) -> str:
    """Convert a 2-letter ISO country code to a flag emoji, or empty string."""
    if not code or len(code) != 2:
        return ""
    return "".join(chr(0x1F1E6 + ord(c) - ord('a')) for c in code.lower())


# Default query params (sensible defaults for commands)
DEFAULT_PLATFORM = "pc"
DEFAULT_GAMEMODE = "competitive"
DEFAULT_REGION = "americas"

# Division shorthand aliases for the !owmeta command
DIVISION_ALIASES: dict[str, str] = {
    "bronze": "bronze", "b": "bronze",
    "silver": "silver", "s": "silver",
    "gold": "gold", "g": "gold",
    "platinum": "platinum", "plat": "platinum", "p": "platinum",
    "diamond": "diamond", "dia": "diamond", "d": "diamond",
    "master": "master", "masters": "master", "m": "master",
    "grandmaster": "grandmaster", "gm": "grandmaster",
    "ultimate": "ultimate", "ult": "ultimate", "u": "ultimate",
}

# Region aliases
REGION_ALIASES: dict[str, str] = {
    "na": "americas", "americas": "americas", "us": "americas", "am": "americas",
    "eu": "europe", "europe": "europe",
    "asia": "asia", "kr": "asia", "apac": "asia",
}

# Platform aliases
PLATFORM_ALIASES: dict[str, str] = {
    "pc": "pc", "computer": "pc",
    "console": "console", "xbox": "console", "ps": "console",
    "playstation": "console", "switch": "console",
}
