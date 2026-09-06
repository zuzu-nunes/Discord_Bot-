# Overwatch Cog Master Plan

> Comprehensive design for `cogs/overwatch.py` — a dedicated Overwatch information cog powered by the [OverFast API](https://overfast-api.tekrop.fr).

---

## Table of Contents

1. [API Overview](#1-api-overview)
2. [Architecture & Infrastructure](#2-architecture--infrastructure)
3. [Command Reference](#3-command-reference)
4. [Embed Design Standards](#4-embed-design-standards)
5. [Counter-Pick System](#5-counter-pick-system)
6. [Caching Strategy](#6-caching-strategy)
7. [Error Handling](#7-error-handling)
8. [Implementation Phases](#8-implementation-phases)
9. [File Layout](#9-file-layout)
10. [Open Questions](#10-open-questions)

---

## 1. API Overview

**Base URL:** `https://overfast-api.tekrop.fr`
**Auth:** None required (public API)
**Rate Limits:** 30 req/s per IP, max 10 simultaneous connections. Returns 429 on exceed, 503 when Blizzard upstream is throttled.

### Available Endpoints

| Endpoint | Description | Cache TTL | Key Params |
|---|---|---|---|
| `GET /heroes` | List all 50 heroes (name, role, portrait) | 1 day | `role`, `locale` |
| `GET /heroes/{key}` | Full hero details (abilities, lore, hitpoints) | 1 day | `locale` |
| `GET /heroes/stats` | Hero pick rates & win rates | 1 hour | `platform`\*, `gamemode`\*, `region`\* |
| `GET /roles` | List 3 roles with icons & descriptions | 1 day | `locale` |
| `GET /gamemodes` | List all 14 game modes with screenshots | 1 day | — |
| `GET /maps` | List all 55 maps with screenshots & locations | 1 day | `gamemode` |
| `GET /players?name=X` | Search players by name | 10 min | `name`\*, `limit`, `offset` |
| `GET /players/{id}/summary` | Player profile, rank, endorsement | 10 min | — |
| `GET /players/{id}/stats/summary` | Aggregated stats (KDA, winrate, time) | 10 min | `gamemode`, `platform` |
| `GET /players/{id}/stats/career` | Raw career stats per hero | 10 min | `gamemode`\*, `platform`, `hero` |
| `GET /players/{id}/stats` | Career stats with human labels | 10 min | `gamemode`\*, `platform`, `hero` |
| `GET /players/{id}` | Combined summary + all stats | 10 min | `gamemode`, `platform` |

\* = required parameter

### Key Enums

- **Platforms:** `pc`, `console`
- **Gamemodes (player):** `quickplay`, `competitive`
- **Regions:** `europe`, `americas`, `asia`
- **Divisions:** `bronze`, `silver`, `gold`, `platinum`, `diamond`, `master`, `grandmaster`, `ultimate` (tiers 1-5 within each, lower = better)
- **Roles:** `damage`, `support`, `tank`

---

## 2. Architecture & Infrastructure

### Cog Structure

```
cogs/overwatch.py          — Command handlers (thin facade, like casino.py)
utils/overwatch_api.py     — API client, caching, rate-limit handling
utils/overwatch_embeds.py  — All embed builders (keeps cog file clean)
data/ow_counters.json      — Counter-pick dataset (community-sourced, manually curated)
```

### API Client (`utils/overwatch_api.py`)

Single `OverwatchAPI` class instantiated once and stored on the bot:

```python
class OverwatchAPI:
    BASE_URL = "https://overfast-api.tekrop.fr"

    def __init__(self, session: aiohttp.ClientSession):
        self.session = session
        self._cache: dict[str, tuple[float, Any]] = {}  # key -> (expires_at, data)

    async def get_heroes(self, role=None) -> list[dict]: ...
    async def get_hero(self, key: str) -> dict: ...
    async def get_hero_stats(self, platform, gamemode, region, **filters) -> list[dict]: ...
    async def get_gamemodes(self) -> list[dict]: ...
    async def get_maps(self, gamemode=None) -> list[dict]: ...
    async def get_roles(self) -> list[dict]: ...
    async def search_players(self, name: str, limit=20) -> dict: ...
    async def get_player_summary(self, player_id: str) -> dict: ...
    async def get_player_stats_summary(self, player_id: str, **params) -> dict: ...
    async def get_player_career(self, player_id: str, gamemode: str, **params) -> dict: ...
```

- Uses `aiohttp.ClientSession` (shared with bot or created in `cog_load`)
- In-memory TTL cache respecting the API's own cache durations
- Raises custom exceptions: `OverwatchAPIError`, `PlayerNotFoundError`, `RateLimitError`, `BlizzardUnavailableError`
- All methods return parsed JSON dicts

### Cog Registration

```python
class Overwatch(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.api = OverwatchAPI(aiohttp.ClientSession())
        self.lb = property: bot.get_cog('Leaderboard')  # for channel enforcement

    async def cog_unload(self):
        await self.api.session.close()
```

- Respects channel enforcement via `self.lb._ensure_allowed_channel(ctx)`
- All commands are **prefix-only** (`@commands.command()`) per the slash command limit
- No economy integration needed — this is a pure information cog

---

## 3. Command Reference

### 3A. Hero Information Commands

#### `!hero <name>`
> Quick hero card — the go-to command for a fast overview.

Shows a single rich embed with:
- **Hero portrait** as thumbnail (from `portrait` URL)
- **Role** with role icon
- **HP breakdown** (health / armor / shields / total)
- **Location** and **Age**
- **All abilities** listed as embed fields (name + short description)
- **Footer:** "Use !herodetails <name> for full stats & counters"

#### `!herodetails <name>` / `!hd <name>`
> The comprehensive hero profile — the crown jewel command.

Multi-section embed (or paginated if needed) combining static hero data + live stats:

**Section 1 — Identity & Stats**
- Portrait, role, HP breakdown, location, age
- Current **pick rate** and **win rate** (PC competitive, Americas — sensible defaults)
- Bar graph visualization of pick/win rates

**Section 2 — Abilities**
- Each ability as a field with icon emoji, name, and full description

**Section 3 — Counter Intelligence** (from `data/ow_counters.json`)
- **Countered by** — heroes that counter this hero (with brief reason)
- **Counters** — heroes this hero is strong against (with brief reason)
- **Synergies** — heroes that pair well

**Section 4 — Lore**
- Story summary from the API
- Link to media (YouTube origin story, etc.) if available

#### `!abilities <name>` / `!abs <name>`
> Deep dive on a single hero's ability kit.

One embed field per ability with:
- Ability icon (as thumbnail cycling isn't possible, use the hero portrait)
- Full description text
- Video link as a hyperlink: `[Watch Demo](mp4_url)`

#### `!herolist` / `!heroes`
> Browse all heroes, filterable by role.

Usage: `!herolist [tank|damage|support]`

Paginated embed (10 heroes per page) using reaction navigation:
- Each entry: `{portrait_emoji} **{name}** — {role}`
- Sorted alphabetically within role groups
- Footer shows page count and filter applied

#### `!roles`
> Display the three OW2 roles.

Clean embed with one field per role:
- Role icon, name, description (from API)

### 3B. Meta & Statistics Commands

#### `!owmeta` / `!meta`
> Current competitive meta snapshot.

Fetches `/heroes/stats` for PC competitive (Americas by default).

**Embed layout — one per role (tank/damage/support):**
- Top 5 heroes by **pick rate** with bar visualization
- Top 5 heroes by **win rate** with bar visualization
- Color-coded: green for >55% WR, yellow 50-55%, red <50%

Optional flags:
- `!owmeta console` — console stats
- `!owmeta eu` / `!owmeta asia` — region override
- `!owmeta quickplay` — quickplay instead of competitive
- `!owmeta diamond` / `!owmeta gm` — filter by competitive division

#### `!pickrate [hero]` / `!pr [hero]`
> Pick rate for a specific hero or top 10 overall.

- Without argument: top 10 most-picked heroes across all roles
- With hero name: that hero's pick rate with rank position and a comparison bar

#### `!winrate [hero]` / `!wr [hero]`
> Win rate for a specific hero or top 10 overall.

- Same format as `!pickrate` but for win rates
- Includes a visual bar and color coding

#### `!owcompare <hero1> <hero2>` / `!owvs <hero1> <hero2>`
> Side-by-side hero comparison.

Two-column embed comparing:
- Role, HP, pick rate, win rate
- Key ability names
- Counter relationship (if one counters the other, highlight it)
- Who has the statistical edge in the current meta

### 3C. Map & Game Mode Commands

#### `!owmodes` / `!gamemodes`
> List all Overwatch game modes.

Paginated embed (5 modes per page):
- Mode icon, name, description
- Screenshot as the embed image (rotate per page)

#### `!owmap <name>` / `!map <name>`
> Detailed map information.

- Map screenshot as embed image
- Location with country flag emoji (from `country_code`)
- Supported game modes listed
- If counter data supports it: "Best heroes on this map" from stats filtered by map

#### `!maplist` / `!maps`
> Browse all maps, filterable by game mode.

Usage: `!maplist [escort|control|push|clash|flashpoint|hybrid]`

Paginated embed (8 maps per page):
- Each entry: `{flag} **{name}** — {location} ({modes})`

### 3D. Player Lookup Commands

#### `!owprofile <battletag>` / `!owp <battletag>`
> Player profile card.

Searches for the player, then shows:
- **Avatar** as thumbnail, **namecard** as embed image
- **Title** and **endorsement level** (with frame icon)
- **Competitive ranks** for each role (tank/damage/support/open) with division + tier icons
- **Season number**
- **Privacy notice** if profile is private

BattleTag format: `Username-1234` or just `Username` (searches, picks first public result)

#### `!owstats <battletag> [competitive|quickplay]`
> Player statistics summary.

- Overall: games played, won, lost, winrate, KDA, time played
- Per-role breakdown (tank/damage/support): same stats
- Top 3 most-played heroes with time and winrate
- Defaults to competitive; specify `quickplay` for QP stats

#### `!owherostats <battletag> <hero> [competitive|quickplay]`
> Detailed per-hero stats for a player.

Fetches career stats for a specific hero:
- Combat: eliminations, deaths, damage, healing, KDA
- Best: kill streak, most damage in a game, etc.
- Average: per-10-minute stats
- Hero-specific: unique stats (e.g., Ana's nano assists, Reinhardt's charge kills)
- Game: win/loss/time played

#### `!owtop <battletag> [competitive|quickplay]`
> Player's top heroes ranked by time played.

Paginated list of all heroes played with:
- Time played, games, winrate, KDA
- Sorted by time played descending
- 10 heroes per page

### 3E. Counter-Pick Commands

#### `!counter <hero>` / `!counters <hero>`
> Who counters this hero and who they counter.

Rich embed from `data/ow_counters.json`:
- **Hard Counters** (strong matchups against this hero) with brief explanations
- **Soft Counters** with brief explanations
- **This hero counters** — who they're strong against
- **Synergies** — who pairs well with them
- Color-coded by role

#### `!owswap <hero>` / `!swap <hero>`
> "I'm struggling against X, who should I swap to?"

Quick recommendation embed:
- Top 3 counter picks with brief reasoning
- Their current win rates from the meta
- Quick-link: "Use `!herodetails <name>` for more info"

### 3F. Fun / Social Commands

#### `!owrandom [role]`
> Random hero picker for when you can't decide.

- Picks a random hero (optionally filtered by role)
- Shows their portrait, role, and a fun "Your mission: play {hero}!" message
- Could include their current win rate as encouragement/warning

#### `!owquiz`
> Overwatch trivia mini-game (ability/hero identification).

- Shows an ability description, asks "Which hero has this ability?"
- 15-second timeout, uses reactions for multiple choice (4 options)
- Awards a small amount of Bucks via the economy system
- Tracks correct/incorrect in a session

#### `!owrotation`
> What's currently relevant in OW2 — a "daily digest" style embed.

- Highest win rate hero per role today
- Most picked hero per role
- A "sleeper pick" — high win rate but low pick rate hero
- Changes every hour (from the 1-hour cached stats)

---

## 4. Embed Design Standards

### Color Scheme

```python
OW_COLOR_PRIMARY  = 0xFA9C1E  # Overwatch orange
OW_COLOR_TANK     = 0x5A8FE1  # Blue
OW_COLOR_DAMAGE   = 0xE6443D  # Red
OW_COLOR_SUPPORT  = 0x13A549  # Green
OW_COLOR_INFO     = 0x2F3D4E  # Dark slate (maps, modes)
OW_COLOR_PLAYER   = 0xF99E1A  # Gold (player profiles)
OW_COLOR_ERROR    = 0xFF0000  # Red (errors)
```

### Role Emojis (Unicode fallbacks)

```python
ROLE_EMOJI = {
    "tank":    "\U0001f6e1\ufe0f",   # shield
    "damage":  "\u2694\ufe0f",        # crossed swords
    "support": "\u2764\ufe0f",        # heart
}
```

### Bar Graph Helper

For pick rate / win rate visualizations:

```python
def stat_bar(value: float, max_val: float = 100.0, length: int = 10) -> str:
    filled = round((value / max_val) * length)
    return "\u2588" * filled + "\u2591" * (length - filled) + f" {value:.1f}%"

# Example output: "██████░░░░ 58.3%"
```

### Division Display

```python
DIVISION_EMOJI = {
    "bronze":       "<bronze_icon_or_text>",
    "silver":       "...",
    "gold":         "...",
    "platinum":     "...",
    "diamond":      "...",
    "master":       "...",
    "grandmaster":  "...",
    "ultimate":     "...",
}
```

We can use the `rank_icon` and `tier_icon` URLs from the API directly in embed fields as linked images, or define custom server emojis for cleaner display.

### Pagination Pattern

Reuse the pagination pattern from the existing `HelpView`:

```python
class OWPaginatedView(discord.ui.View):
    def __init__(self, pages: list[discord.Embed], author_id: int):
        ...
    @discord.ui.button(label="<", style=discord.ButtonStyle.secondary)
    async def prev_page(self, interaction, button): ...
    @discord.ui.button(label=">", style=discord.ButtonStyle.secondary)
    async def next_page(self, interaction, button): ...
```

### Embed Sizing Guidelines

- **Title:** max 256 chars — use hero name + subtitle
- **Description:** max 4096 chars — use for lore/summaries
- **Fields:** max 25 per embed, name max 256, value max 1024
- **Footer:** attribution: "Data from OverFast API | Updated {time}"
- If content exceeds one embed, paginate rather than truncate

---

## 5. Counter-Pick System

### The Problem

The OverFast API does **not** provide counter-pick relationships. Sites like [counterpick.gg](https://counterpickgg.com/) derive this from match data analysis. We need a supplementary data source.

### Approach: Curated JSON Dataset

Create and maintain `data/ow_counters.json` with community-sourced counter data:

```json
{
    "_meta": {
        "last_updated": "2026-04-06",
        "patch": "Season 15",
        "source": "Community consensus + high-rank play data"
    },
    "ana": {
        "countered_by": {
            "hard": [
                {"hero": "genji", "reason": "Deflect blocks Sleep Dart and Nade; high mobility closes distance"},
                {"hero": "sombra", "reason": "Hack disables all abilities; EMP removes Nano"}
            ],
            "soft": [
                {"hero": "tracer", "reason": "Hard to hit, can blink Sleep Dart"},
                {"hero": "dva", "reason": "Matrix eats Nade and Sleep Dart"}
            ]
        },
        "counters": {
            "hard": [
                {"hero": "roadhog", "reason": "Anti-nade denies all self-healing; Sleep cancels Whole Hog"}
            ],
            "soft": [
                {"hero": "reinhardt", "reason": "Sleep Dart interrupts charge; Nade hits grouped teams behind shield"}
            ]
        },
        "synergies": [
            {"hero": "reinhardt", "reason": "Nano Rein is devastating; Nade heals through shield brawl"},
            {"hero": "genji", "reason": "Nano Blade is one of the strongest ult combos"}
        ]
    }
}
```

### Maintenance Strategy

- Initial dataset: populate all 50 heroes from community tier lists and high-rank consensus
- The dataset lives in `data/` (gitignored) — ship a template in `data/templates/ow_counters_template.json`
- Add an `!owcounterhelp` command explaining data freshness
- Future: could supplement with derived data (compare win rates when both heroes are in a match) if Blizzard ever exposes that

### Enrichment with Live Stats

When showing counters, also pull live win rates:
- "Genji counters Ana — Genji WR: 52.3% | Pick Rate: 8.1%"
- This blends static knowledge with dynamic meta data

---

## 6. Caching Strategy

### In-Memory TTL Cache

```python
class TTLCache:
    def __init__(self):
        self._store: dict[str, tuple[float, Any]] = {}

    def get(self, key: str) -> Any | None:
        if key in self._store:
            expires, data = self._store[key]
            if time.time() < expires:
                return data
            del self._store[key]
        return None

    def set(self, key: str, data: Any, ttl_seconds: float):
        self._store[key] = (time.time() + ttl_seconds, data)
```

### TTL Values (match API cache)

| Data Type | TTL | Rationale |
|---|---|---|
| Heroes list | 24 hours | Changes only on patches |
| Hero details | 24 hours | Changes only on patches |
| Roles | 24 hours | Almost never changes |
| Game modes | 24 hours | Rarely changes |
| Maps | 24 hours | Rarely changes |
| Hero stats (pick/win rates) | 1 hour | Updated hourly by API |
| Player data | 10 minutes | Updated frequently |
| Player search | 5 minutes | Short-lived relevance |

### Cache Key Format

```python
f"heroes:{role}"
f"hero:{key}"
f"hero_stats:{platform}:{gamemode}:{region}:{role}:{division}"
f"maps:{gamemode}"
f"player_search:{name}"
f"player_summary:{player_id}"
f"player_stats:{player_id}:{gamemode}:{platform}"
```

### Preloading

On `cog_load`, preload static data in background tasks:
- Heroes list (all + per role)
- Game modes
- Maps
- Roles

This ensures the first user command is instant for static data.

---

## 7. Error Handling

### API Errors → User-Friendly Embeds

```python
async def _handle_api_call(self, ctx, coro):
    """Wraps API calls with standard error handling."""
    try:
        return await coro
    except PlayerNotFoundError:
        await ctx.send(embed=error_embed("Player Not Found",
            "Could not find that player. Check the BattleTag spelling.\n"
            "Format: `Username-1234`"))
    except RateLimitError:
        await ctx.send(embed=error_embed("Rate Limited",
            "Too many requests. Please try again in a few seconds."))
    except BlizzardUnavailableError:
        await ctx.send(embed=error_embed("Blizzard Unavailable",
            "Overwatch servers are not responding. Try again later."))
    except OverwatchAPIError as e:
        await ctx.send(embed=error_embed("API Error", str(e)))
    return None
```

### Private Profile Handling

Many player profiles are private. Always check:
```python
if stats is None:
    embed.add_field(name="Private Profile",
        value="This player's career profile is set to private.\n"
              "They can change this in Overwatch settings.")
```

### Hero Name Fuzzy Matching

Players will type hero names casually. Implement fuzzy matching:

```python
HERO_ALIASES = {
    "dva": "dva", "d.va": "dva", "d va": "dva",
    "soldier": "soldier-76", "soldier76": "soldier-76", "s76": "soldier-76",
    "ball": "wrecking-ball", "hammond": "wrecking-ball", "hamster": "wrecking-ball",
    "widow": "widowmaker", "wm": "widowmaker",
    "hog": "roadhog", "jq": "junker-queen", "junkrat": "junkrat",
    "brig": "brigitte", "bap": "baptiste", "zen": "zenyatta",
    "rein": "reinhardt", "sig": "sigma", "sym": "symmetra",
    "torb": "torbjorn", "tracer": "tracer", "soj": "sojourn",
    "doom": "doomfist", "ram": "ramattra", "ow": "orisa",
    "cass": "cassidy", "mccree": "cassidy",
    "lw": "lifeweaver", "kiriko": "kiriko", "kiri": "kiriko",
    "mercy": "mercy", "moira": "moira", "lucio": "lucio",
    "pharah": "pharah", "echo": "echo", "mei": "mei",
    "reaper": "reaper", "genji": "genji", "hanzo": "hanzo",
    "ashe": "ashe", "bastion": "bastion", "junk": "junkrat",
    "winston": "winston", "zarya": "zarya", "ana": "ana",
    "sombra": "sombra",
    # Add all 50 heroes + common abbreviations
}

def resolve_hero(name: str) -> str | None:
    """Resolve a user-typed hero name to an API key."""
    clean = name.lower().strip().replace(" ", "-")
    if clean in HERO_ALIASES:
        return HERO_ALIASES[clean]
    # Fallback: check if it's a substring of any hero key
    for key in ALL_HERO_KEYS:
        if clean in key or key in clean:
            return key
    return None
```

---

## 8. Implementation Phases

### Phase 1 — Foundation (API Client + Core Hero Commands)
**Priority: HIGH | Estimated commands: 5**

- [x] Create `utils/overwatch_api.py` — API client with caching + error handling
- [x] Create `utils/overwatch_embeds.py` — embed builder functions
- [x] Create `cogs/overwatch.py` — cog skeleton with channel enforcement
- [x] Implement hero name resolution (aliases + fuzzy match)
- [x] `!hero <name>` — quick hero card
- [x] `!herolist [role]` — paginated hero browser
- [x] `!roles` — role overview
- [x] `!abilities <name>` — ability deep dive
- [x] Add to `HelpView` in leaderboard.py and `!cmdhelp`
- [x] Write tests for API client (mock responses) and hero resolution

### Phase 2 — Meta & Statistics
**Priority: HIGH | Estimated commands: 4**

- [x] `!owmeta [flags]` — competitive meta snapshot with role breakdowns
- [x] `!pickrate [hero]` — pick rate display
- [x] `!winrate [hero]` — win rate display
- [x] `!owcompare <hero1> <hero2>` — side-by-side comparison
- [x] Tests for stat formatting and embed construction

### Phase 3 — Maps & Game Modes
**Priority: MEDIUM | Estimated commands: 3**

- [x] `!owmodes` — game mode browser
- [x] `!owmap <name>` — single map details
- [x] `!maplist [mode]` — paginated map browser
- [x] Map name fuzzy matching (similar to hero names)

### Phase 4 — Player Profiles
**Priority: HIGH | Estimated commands: 4**

- [x] `!owprofile <battletag>` — player profile card with ranks
- [x] `!owstats <battletag>` — stats summary
- [x] `!owherostats <battletag> <hero>` — per-hero career stats
- [x] `!owtop <battletag>` — top heroes by playtime
- [x] Handle private profiles, player search flow, BattleTag resolution
- [x] Tests for player data formatting

### Phase 5 — Counter-Pick System
**Priority: HIGH | Estimated commands: 3**

- [x] Create `data/templates/ow_counters_template.json` with initial dataset (25+ heroes)
- [x] `!herodetails <name>` — the comprehensive hero profile (combines hero data + stats + counters)
- [x] `!herodetailsfull <name>` / `!hdf` — full profile PLUS counter embed
- [x] `!counter <hero>` — standalone counter lookup
- [x] `!owswap <hero>` — quick "who should I swap to" recommendations
- [x] Enrich counter data with live win rates

### Phase 6 — Fun & Social
**Priority: LOW | Estimated commands: 3**

- [x] `!owrandom [role]` — random hero picker
- [x] `!owquiz` — ability identification mini-game (economy integration for Bucks rewards)
- [x] `!owrotation` — daily meta digest / sleeper picks
- [x] Quiz needs economy hooks: `self.lb.modify_balance()`

### Phase 7 — Polish & Enhancements
**Priority: LOW**

- [x] Custom emoji support — configurable via `data/ow_emojis.json`, template provided, `!owemoji` admin command
- [x] `!owhelp` — dedicated OW help page with all commands (6 pages with button navigation)
- [x] Response time optimization (parallel API calls where possible)
- [x] Help subcommands on all major commands (`!owmeta help`, `!pickrate help`, etc.)
- [x] Division filtering on meta/pickrate/winrate commands
- [x] Smart caching with timestamps — player data cached 10min, footer shows "Cached Xm ago"
- [x] Add OW commands to the main `!help` system

---

## 9. File Layout

```
cogs/
  overwatch.py                          # Command handlers (thin facade)
utils/
  overwatch_api.py                      # OverwatchAPI client class + TTLCache (with age tracking)
  overwatch_embeds.py                   # All embed builder functions
  overwatch_constants.py                # Colors, emojis, aliases, hero keys, custom emoji loader
data/
  templates/
    ow_counters_template.json           # Counter-pick dataset template (committed)
    ow_emojis_template.json             # Custom emoji config template (committed)
  ow_counters.json                      # Live counter-pick data (gitignored, copied from template)
  ow_emojis.json                        # Custom emoji config (gitignored, copied from template)
tests/
  test_overwatch.py                     # API client tests, embed tests, hero resolution tests
docs/
  OW_COG_MASTER_PLAN.md                 # This document
```

### Import Chain

```
cogs/overwatch.py
  -> utils/overwatch_api.py        (API calls)
  -> utils/overwatch_embeds.py     (embed construction)
  -> utils/overwatch_constants.py  (colors, aliases, custom emoji loader)
  -> cogs/leaderboard.py           (channel enforcement via self.lb, economy for quiz)
```

No circular imports — follows the same pattern as `cogs/casino.py` -> `utils/casino_logic/`.

---

## 10. Custom Emoji Setup Guide

The cog uses Unicode fallback emojis by default. For a richer display with actual Overwatch
rank/role icons, upload custom emojis to your server and configure them.

### Where to Get Emojis

**Rank Icons (Best Source: emoji.gg pack)**
- Pack page: https://emoji.gg/pack/33083-overwatch-ranks
- Direct CDN download links (PNG, Discord-ready):
  - Bronze: `https://cdn3.emoji.gg/emojis/8395-overwatch-bronze-rank.png`
  - Silver: `https://cdn3.emoji.gg/emojis/87316-overwatch-silver-rank.png`
  - Gold: `https://cdn3.emoji.gg/emojis/12271-overwatch-gold-rank.png`
  - Platinum: `https://cdn3.emoji.gg/emojis/57799-overwatch-platinum-rank.png`
  - Diamond: `https://cdn3.emoji.gg/emojis/89098-overwatch-diamond-rank.png`
  - Master: `https://cdn3.emoji.gg/emojis/8230-overwatch-master-rank.png`
  - Grandmaster: `https://cdn3.emoji.gg/emojis/98447-overwatch-gm-rank.png`
  - Champion: `https://cdn3.emoji.gg/emojis/49576-overwatch-champion-rank.png`

**Role Icons**
- Generic gaming roles (emoji.gg): Tank, DPS, Healer — search https://emoji.gg/emojis/overwatch
- Official OW2 role icons: https://overwatch.fandom.com/wiki/Category:Role_icons

**Complete Hero Emoji Set**
- GitHub repo: https://github.com/caleb-yun/overwatch-emoji (ranks + hero portraits)
- Overwatch Wiki rank badges: https://overwatch.fandom.com/wiki/Category:Competitive_rank_badges

### Setup Steps

1. Download emoji images from the sources above
2. Upload them to your Discord server (Server Settings > Emoji > Upload Emoji)
3. In Discord, type `\:emoji_name:` and send to get the `<:name:id>` string
4. Copy `data/templates/ow_emojis_template.json` to `data/ow_emojis.json`
5. Paste the `<:name:id>` strings into the corresponding fields
6. Run `!owemoji reload` to apply without restarting the bot
7. Run `!owemoji` to verify the current mappings

---

## 11. Open Questions

1. **Default region:** Should we default to `americas` or make it configurable per-server via `!owconfig region eu`?
2. **Counter data maintenance:** Who updates `ow_counters.json` when patches shift the meta? Could automate partially by flagging heroes whose win rates shifted significantly.
3. **Economy integration depth:** Beyond the quiz, should OW commands cost Bucks (like a "lookup fee") or remain free information commands?
4. **BattleTag linking:** Should users be able to `!owlink Username-1234` to save their BattleTag so they can just type `!owstats` without arguments?
5. **Stadium mode:** The API has a `stadium` gamemode and `stadium_powers` on heroes — is this relevant to your community? Should we add `!stadium <hero>` commands?

---

*Last updated: 2026-04-06*
