# Pet System Master Plan

**Created:** 2026-04-08
**Status:** Design only — no code written yet

> Collectible battle pets with leveling, type advantages, PvE/PvP battles, and shop integration. Inspired by Pokémon, Palworld, and pocket-monster RPGs adapted for Discord turn-based play.

---

## Resume Prompt

> Pick up from `docs/PET_SYSTEM_PLAN.md`. All design is documented below. Implement each stage in order. Follow the "Adding a New Game" checklist in CLAUDE.md for registry/audit/help integration. New commands must be prefix-only (`@commands.command()`) — Discord slash limit is full. Use `self.lb` for cross-cog access to Leaderboard. Run `python -m pytest -q` after each commit.

---

## Table of Contents

1. [Architecture Overview](#1-architecture-overview)
2. [Data Model](#2-data-model)
3. [Type System & Affinities](#3-type-system--affinities)
4. [Pet Roster](#4-pet-roster)
5. [Stage 1 — Core Pet System](#stage-1--core-pet-system)
6. [Stage 2 — Battle Engine (PvE)](#stage-2--battle-engine-pve)
7. [Stage 3 — PvP Battles](#stage-3--pvp-battles)
8. [Stage 4 — Evolution & Progression](#stage-4--evolution--progression)
9. [Stage 5 — Rabbit Holes (Optional/Future)](#stage-5--rabbit-holes-optionalfuture)
10. [Command Reference](#10-command-reference)
11. [Shop Integration](#11-shop-integration)
12. [Help Page Updates](#12-help-page-updates)
13. [File Layout](#13-file-layout)
14. [Open Questions — Resolved](#14-open-questions--resolved)

---

## 1. Architecture Overview

```
cogs/pets.py               — Command handlers and battle UI views
utils/pet_data.py          — Pet species definitions, move pools, type chart
utils/pet_models.py        — Pet instance model, stat calculations, leveling math
data/pet_inventory.json    — Per-user pet collections (runtime data, gitignored)
```

**Cross-cog pattern:** `cogs/pets.py` follows the same facade pattern as casino/trivia/rpg. Economy operations go through `self.lb` (Leaderboard cog). Pet data persistence uses its own JSON file with `asyncio.Lock`, similar to lottery.

**Key design constraints:**
- All commands prefix-only (slash limit reached)
- No external API dependencies — all pet data is local/static
- Turn-based battles use Discord button views (like Xtreme Hold'em)
- Economy integration: pets cost Bucks, battles can wager Bucks
- Pet data is separate from `ServerLeaderboard` JSON to avoid bloating the main data file

---

## 2. Data Model

### Pet Species Definition (static, in `utils/pet_data.py`)

```python
{
    "species_id": "flamepup",
    "name": "Flamepup",
    "type": "fire",
    "rarity": "common",           # common | uncommon | rare | epic | legendary
    "base_stats": {
        "hp": 45,
        "attack": 55,
        "defense": 40,
        "speed": 50,
    },
    "moves": ["tackle", "ember", "growl", "fire_fang"],
    "evolution": {                 # null if no evolution
        "into": "blazehound",
        "level": 16,
    },
    "description": "A scrappy pup with a fiery temper.",
    "emoji": "🐕‍🦺🔥",
}
```

### Pet Instance (per-user, in `data/pet_inventory.json`)

```python
{
    "pet_id": "uuid-string",       # Unique instance ID
    "owner_id": 234567890123456789,
    "species_id": "flamepup",
    "nickname": "Sparky",          # User-assigned, defaults to species name
    "level": 12,
    "xp": 340,
    "xp_to_next": 500,
    "stats": {                     # Computed from base + level scaling
        "hp": 62,
        "attack": 71,
        "defense": 55,
        "speed": 67,
    },
    "wins": 14,
    "losses": 6,
    "is_active": true,             # Currently selected battle pet
    "acquired_at": 1712600000.0,
    "is_shiny": false,             # Stage 5 feature
}
```

### User Pet Data (top-level per user in `data/pet_inventory.json`)

```python
{
    "234567890123456789": {
        "pets": [ /* pet instances */ ],
        "active_pet_id": "uuid-string",
        "max_slots": 6,            # Expandable via shop
        "battle_cooldown": 0.0,    # Timestamp of last battle
        "daily_pve_count": 0,      # Reset daily, caps free PvE battles
        "daily_pve_date": "2026-04-08",
    }
}
```

### Leveling Formula

```
XP to next level = floor(base_xp * (1.15 ^ level))
base_xp = 100

Level 1 → 2:    100 XP
Level 5 → 6:    201 XP
Level 10 → 11:  405 XP
Level 20 → 21:  1,637 XP
Level 50 (cap): max level, no more XP needed
```

**Stat scaling:** `stat_at_level = base_stat + floor(base_stat * 0.03 * level)`

XP rewards:
- PvE win: 30–60 XP (scaled by opponent level)
- PvE loss: 10 XP (consolation)
- PvP win: 50–80 XP
- PvP loss: 15 XP

---

## 3. Type System & Affinities

Seven types with a rock-paper-scissors-style advantage chart:

| Type | Strong Against | Weak Against | Color |
|------|---------------|-------------|-------|
| 🔥 Fire | Nature, Ice | Water, Earth | Red |
| 💧 Water | Fire, Earth | Nature, Electric | Blue |
| 🌿 Nature | Water, Earth | Fire, Ice | Green |
| ⚡ Electric | Water, Wind | Earth | Yellow |
| 🪨 Earth | Fire, Electric | Water, Nature | Brown |
| ❄️ Ice | Nature, Wind | Fire, Earth | Cyan |
| 💨 Wind | Nature, Ice | Electric, Earth | White |

**Damage multiplier:**
- Super effective: 1.5x
- Not very effective: 0.67x
- Neutral: 1.0x

---

## 4. Pet Roster

### Starter Tier (Common — available in shop from day one)

| ID | Name | Type | Evolves Into | Evo Level |
|----|------|------|-------------|-----------|
| flamepup | Flamepup | Fire | Blazehound | 16 |
| bubblefish | Bubblefish | Water | Torrentfin | 16 |
| sproutling | Sproutling | Nature | Thornvine | 16 |
| zapkit | Zapkit | Electric | Boltlynx | 16 |
| pebblit | Pebblit | Earth | Bouldron | 16 |
| frostkit | Frostkit | Ice | Glaciax | 16 |
| breezling | Breezling | Wind | Galeclaw | 16 |

### Uncommon Tier (shop or PvE drops)

| ID | Name | Type | Evolves Into | Evo Level |
|----|------|------|-------------|-----------|
| emberfox | Emberfox | Fire | Infernovis | 24 |
| coralshark | Coralshark | Water | Abyssharke | 24 |
| mossgolem | Mossgolem | Nature | Eldergrove | 24 |
| sparkhare | Sparkhare | Electric | Thunderjack | 24 |
| ironmole | Ironmole | Earth | Steelbore | 24 |
| sleetowl | Sleetowl | Ice | Blizzowl | 24 |
| dusthawk | Dusthawk | Wind | Stormraptor | 24 |

### Rare Tier (low chance PvE drops, expensive shop)

| ID | Name | Type | Evolves Into | Evo Level |
|----|------|------|-------------|-----------|
| magmawyrm | Magmawyrm | Fire | — | — |
| leviapod | Leviapod | Water | — | — |
| jungletitan | Jungletitan | Nature | — | — |
| voltdrake | Voltdrake | Electric | — | — |
| quartzion | Quartzion | Earth | — | — |
| permafraust | Permafraust | Ice | — | — |
| cyclonix | Cyclonix | Wind | — | — |

### Epic / Legendary Tier (Stage 5 — boss drops, events, extremely rare)

Reserved for future content. 2–3 dual-type legendaries per element, acquired through special boss battles or limited events.

---

## Stage 1 — Core Pet System

> **Goal:** Players can buy pets, view them, name them, and set an active pet. No battles yet.

### Checklist

- [ ] Create `utils/pet_data.py` with species definitions, type chart, move data
- [ ] Create `utils/pet_models.py` with `PetInstance` class, stat calculation, leveling math
- [ ] Create `cogs/pets.py` cog with basic structure and `self.lb` cross-cog access
- [ ] Create `data/pet_inventory.json` data file (gitignored)
- [ ] Implement persistence layer (load/save with `asyncio.Lock`)
- [ ] Add `pets` game key to `KNOWN_GAMES` in `utils/GameMgmt.py` + default state
- [ ] Add to `_build_default_game_stats()` in `ServerLeaderboard.py`
- [ ] Add to `game_display_names` in rank command and `game_emojis` in `_render_audit_summary`

### Commands (Stage 1)

- [ ] `!pet` / `!pets` — View your pet collection (embed with stats, active indicator)
- [ ] `!pet info <name|id>` — Detailed view of a specific pet
- [ ] `!pet active <name|id>` — Set your active battle pet
- [ ] `!pet nickname <name|id> <new_name>` — Rename a pet (16 char limit)
- [ ] `!pet release <name|id>` — Release a pet (with confirmation)
- [ ] `!pet help` — Help embed for all pet commands
- [ ] `!bestiary` / `!pokedex` — Browse all discoverable species (shows silhouettes for unowned)

### Shop Items (Stage 1)

Add to existing shop in `cogs/leaderboard.py`:

| Item ID | Name | Price | Description |
|---------|------|-------|-------------|
| pet_egg_common | Common Pet Egg | 10,000 | Hatches a random common pet |
| pet_egg_uncommon | Uncommon Pet Egg | 50,000 | Hatches a random uncommon pet |
| pet_egg_rare | Rare Pet Egg | 200,000 | Hatches a random rare pet (guaranteed) |
| pet_slot | Pet Slot Expansion | 15,000 | +1 pet storage slot (max 12) |

Eggs use the existing `!buy` / `!use` flow. Using an egg rolls a random species from the appropriate rarity pool and adds it to the player's collection.

### Data & Audit

- Pet purchases audit as `game_key="pet_shop"` with outcome `"egg_hatch_{species_id}"`
- Add `"pet_shop"` to `_NON_GAMBLING_KEYS` in `GamblingAudit.py`

---

## Stage 2 — Battle Engine (PvE)

> **Goal:** Players can battle NPC trainers with their active pet. Turn-based combat with type advantages, moves, and XP rewards.

### Checklist

- [ ] Design move data structure in `utils/pet_data.py`
- [ ] Implement damage formula in `utils/pet_models.py`
- [ ] Build `PvEBattleView` in `cogs/pets.py` (Discord button UI)
- [ ] Implement NPC opponent scaling (matches player pet level ± 2)
- [ ] Implement turn resolution (speed determines first move)
- [ ] Implement XP award and level-up detection
- [ ] Implement daily PvE battle limit (10 free per day, more with item)
- [ ] Add Bucks rewards for PvE wins

### Move System

Each pet knows 4 moves (from their species move pool). Moves have:

```python
{
    "move_id": "ember",
    "name": "Ember",
    "type": "fire",
    "power": 40,           # 0 for status moves
    "accuracy": 100,       # Percentage
    "category": "attack",  # attack | defend | status
    "effect": null,        # Optional: "burn", "speed_down", "defense_up", etc.
    "effect_chance": 0,    # Percentage chance to proc effect
    "description": "Launches a small fireball.",
}
```

### Damage Formula

```
damage = floor(((2 * level / 5 + 2) * power * (atk / def)) / 50 + 2) * type_mult * random(0.85, 1.0)
```

Where:
- `atk` = attacker's attack stat
- `def` = defender's defense stat
- `type_mult` = type chart multiplier (1.5 / 1.0 / 0.67)
- Random variance prevents battles from being 100% deterministic

### Battle UI (Discord View)

```
┌──────────────────────────────────────────┐
│  ⚔️ Wild Emberfox (Lv.14)               │
│  HP: ████████████░░░░ 68/90   🔥 Fire    │
│                                          │
│  Your Flamepup "Sparky" (Lv.12)         │
│  HP: ████████████████ 62/62   🔥 Fire    │
│                                          │
│  Turn 1 — Sparky is faster!             │
├──────────────��───────────────────────────┤
│  [🔥 Ember]  [💥 Tackle]                │
│  [🛡️ Growl]  [🔥 Fire Fang]            │
│  [🏃 Flee]                               │
└──────────────────────────────────────────┘
```

Buttons per move (4 move buttons + flee). Each turn updates the embed with HP bars and battle log. Battle ends when one pet reaches 0 HP or player flees.

### PvE Rewards

| Outcome | Bucks | XP | Condition |
|---------|-------|----|-----------|
| Win | 200–500 (scaled by level) | 30–60 | — |
| Loss | 0 | 10 | Consolation |
| Flee | 0 | 0 | No penalty |

Daily free PvE battles: 10 per day. Shop item `pet_energy` (500 Bucks) grants +5 extra battles.

### Wager Battles

`!petbattle [wager]` — optional Bucks wager on PvE. Win = 2x wager. Lose = lose wager. Capped at 50,000 to avoid abuse. Audited as `game_key="pet_battle"`.

---

## Stage 3 — PvP Battles

> **Goal:** Player vs player pet battles with lobby system, wagers, and leaderboard rankings.

### Checklist

- [ ] Build `PvPLobbyView` (similar to Xtreme Hold'em lobby pattern)
- [ ] Build `PvPBattleView` extending the PvE battle view for two humans
- [ ] Implement turn timer (30 seconds per turn, auto-selects random move on timeout)
- [ ] Implement wager escrow (both players lock in wager before battle starts)
- [ ] Implement PvP matchmaking fairness (warn on level gaps > 10)
- [ ] Track PvP win/loss in pet instance and user stats
- [ ] Implement `!petrank` leaderboard for PvP records

### PvP Flow

1. `!petfight @opponent [wager]` — Sends a challenge
2. Opponent clicks Accept/Decline button
3. Both players' active pets are shown, wager is escrowed
4. Turn-based battle (same engine as PvE, but both sides are human-controlled)
5. Winner gets wager + XP; loser gets consolation XP
6. Results posted with audit trail

### PvP-Specific Rules

- Both players must have an active pet
- Level gap warning (but not blocked) if > 10 levels apart
- No items/healing during PvP (pure skill + type advantage)
- 5-minute cooldown between PvP challenges to prevent spam
- AFK protection: 30s turn timer, 2 consecutive timeouts = auto-forfeit

### PvP Rewards

| Outcome | Bucks | XP |
|---------|-------|----|
| Win | Wager (or 100 base if no wager) | 50–80 |
| Loss | -Wager (or 0 if no wager) | 15 |

---

## Stage 4 — Evolution & Progression

> **Goal:** Pets evolve at milestone levels, unlocking new forms with better stats and expanded move pools.

### Checklist

- [ ] Implement evolution check on level-up
- [ ] Build evolution animation/embed (dramatic reveal)
- [ ] Add evolved species to `pet_data.py` (14 evolution targets from Stages 1 roster)
- [ ] Implement evolution cancellation (`!pet evolve cancel` — hold B to cancel 😄)
- [ ] Evolved pets keep nickname, wins/losses, and XP surplus
- [ ] Add evolution entries to bestiary

### Evolution Mechanics

- When a pet reaches its evolution level, the next time it gains XP a special evolution embed triggers
- Player can confirm or cancel the evolution (some players may want to keep the base form)
- Evolved form gets:
  - New species name and emoji
  - +20% to all base stats
  - Access to 2 additional moves (total pool of 6, still picks 4)
  - New description/lore text
- Evolution is permanent (no de-evolution)

### Move Relearning

After evolution, the pet gains access to new moves. Player can swap moves:

`!pet moves <name|id>` — View available move pool
`!pet swap <name|id> <old_move> <new_move>` — Swap a move slot

---

## Stage 5 — Rabbit Holes (Optional/Future)

These are independent features that can be added in any order after Stages 1–4.

### 5A. Shiny Variants

- 1/200 chance on egg hatch to be "shiny" (alternate color emoji, sparkle indicator)
- Shiny pets have identical stats — purely cosmetic bragging rights
- Shiny indicator on all embeds: ✨ prefix on name
- Bestiary tracks shiny ownership separately

### 5B. Breeding / Fusion

- `!pet breed <pet1> <pet2>` — Combine two max-level pets to produce an egg
- Offspring species is random from parents' type pools
- Inherits a small stat bonus from parents (+2–5% to one random stat)
- Breeding consumes both parents (they "retire")
- Cooldown: 1 breed per 24 hours
- Cost: 10,000 Bucks (stud fee)

### 5C. Pet Equipment / Accessories

New shop items that boost pet stats:

| Item | Stat Boost | Price | Slot |
|------|-----------|-------|------|
| Iron Collar | +5 Defense | 3,000 | Accessory |
| Swift Boots | +5 Speed | 3,000 | Accessory |
| Power Fang | +5 Attack | 3,000 | Accessory |
| Vitality Gem | +10 HP | 5,000 | Accessory |
| Type Charm | +10% type damage | 8,000 | Charm |

- 1 accessory slot + 1 charm slot per pet
- `!pet equip <pet> <item>` / `!pet unequip <pet> <slot>`
- Items are consumed on equip (not reusable between pets)

### 5D. Boss Battles (Raid-Style)

- Weekly boss pet appears (legendary tier, Lv.50, massive HP pool)
- Multiple players attack in sequence — damage persists across challengers
- When boss HP reaches 0, the killing-blow player gets the legendary pet
- Top 10 damage dealers get bonus Bucks
- Boss has 3 phases with different move sets
- New command: `!bossbattle` / `!raidboss`

### 5E. Tournaments

- Admin-triggered tournament brackets (`!pettournament start`)
- 8 or 16 player single-elimination
- Auto-seeded by pet level
- Entry fee (goes to prize pool)
- Winner takes pot + exclusive "Champion" badge on pet profile
- Bracket displayed as an embed that updates each round

### 5F. Pet Social Score Integration

- Walking your pet: `!pet walk` — Once per day, +1 social score (shares daily generosity cooldown? or separate?)
- Feeding your pet: `!pet feed` (100 Bucks) — small XP boost + cute embed
- Pet happiness meter (cosmetic, affects battle flavor text)

### 5G. Custom Pet Creator (Admin/User)

Allow admins (and optionally users) to design and register entirely new pet species at runtime, stored in a JSON data file rather than hardcoded in `pet_data.py`.

**Admin command:** `!petcreate` — Interactive wizard or single-command creation

```
!petcreate <species_id> <name> <type> <rarity> <hp> <atk> <def> <spd> <move1> <move2> <move3> <move4> [emoji] [description]
```

**Required fields:**
- `species_id` — Unique lowercase ID (e.g., `shadowcat`)
- `name` — Display name (e.g., "Shadowcat")
- `type` — One of the 7 valid types (fire/water/nature/electric/earth/ice/wind)
- `rarity` — common/uncommon/rare/epic/legendary
- `hp, atk, def, spd` — Base stats (validated: 20-100 range each)
- `move1-4` — Must be valid move IDs from the existing move pool
- `emoji` — Optional display emoji (defaults to type emoji)
- `description` — Optional flavor text

**Optional evolution chain:** `!petcreate evolve <base_id> <evolved_id> <level>` — Links two custom species as an evolution chain.

**Optional custom moves:** `!movecreate <move_id> <name> <type> <power> <accuracy> <category> [effect] [effect_chance] [description]` — Admins can add new moves to the global pool.

**Storage:** `data/custom_pets.json` — Loaded at startup, merged with static `SPECIES` dict. Custom species participate in all systems (eggs, battles, bestiary) once registered.

**User submission variant (optional):**
- Users submit pet designs via `!petsubmit` (same fields, goes into a review queue)
- Admins approve/reject via `!petreview <submission_id> approve|reject`
- Approved designs become available in the game
- Cost to submit: 50,000 Bucks (non-refundable, encourages thoughtful submissions)

**Checklist:**
- [ ] Create `data/custom_pets.json` data file (gitignored)
- [ ] Load custom pets at cog startup, merge into `SPECIES` dict
- [ ] Implement `!petcreate` admin command with validation
- [ ] Implement `!movecreate` admin command with validation
- [ ] Implement `!petdelete` admin command (removes custom species, refunds owners?)
- [ ] Implement `!petsubmit` user command (optional)
- [ ] Implement `!petreview` admin command (optional)
- [ ] Add custom pets to egg pools based on their rarity
- [ ] Bestiary integration — custom pets show alongside static ones

**Validation rules:**
- Stats must be in 20-100 range to prevent broken pets
- All moves must exist in the move pool
- Species ID must be unique (no overwriting built-in species)
- Type must be one of the valid types (built-in or custom — see 5H)
- Max 4 moves per species (6 if evolution source)

### 5H. Custom Type Creator (Admin)

Allow admins to register entirely new elemental types at runtime, expanding the type chart dynamically. Stored in `data/custom_types.json` alongside custom pets/moves.

**Admin command:** `!typecreate` — Define a new type and its matchups

```
!typecreate <type_id> <display_name> <emoji> <strong_against> <weak_against>
```

**Example:**
```
!typecreate shadow Shadow 🌑 electric,wind fire,nature
```

This creates a "Shadow" type that deals 1.5x to Electric/Wind and 0.67x to Fire/Nature. All unlisted matchups default to 1.0x (neutral).

**Required fields:**
- `type_id` — Unique lowercase ID (e.g., `shadow`, `cosmic`, `toxic`)
- `display_name` — Human-readable name (e.g., "Shadow")
- `emoji` — Display emoji (e.g., 🌑, ☠️, 🌌)
- `strong_against` — Comma-separated list of types this type deals 1.5x damage to
- `weak_against` — Comma-separated list of types this type deals 0.67x damage to

**Additional commands:**
- `!typeedit <type_id> <field> <value>` — Modify an existing custom type's matchups, name, or emoji
- `!typedelete <type_id>` — Remove a custom type (fails if any pets currently use it)
- `!typelist` — View all types (built-in + custom) with their matchup summaries
- `!typechart [type]` — Display the full type effectiveness chart, or a single type's matchups

**Storage:** `data/custom_types.json` — Loaded at startup, merged into `TYPE_CHART`, `TYPE_EMOJIS`, and `TYPES` tuple.

```json
{
    "shadow": {
        "display_name": "Shadow",
        "emoji": "🌑",
        "strong_against": ["electric", "wind"],
        "weak_against": ["fire", "nature"]
    }
}
```

**How matchups integrate:**
- When a custom type is added, its row is inserted into the `TYPE_CHART` dict (attacker perspective)
- Existing types also gain a column entry for the new type:
  - Types listed in `strong_against` take 1.5x from this type, and deal 0.67x back
  - Types listed in `weak_against` take 0.67x from this type, and deal 1.5x back
  - All others are neutral (1.0x) in both directions
- Admins can fine-tune individual matchups with `!typeedit` if the symmetric defaults don't fit

**Checklist:**
- [ ] Create `data/custom_types.json` data file (gitignored)
- [ ] Load custom types at cog startup, merge into `TYPE_CHART`, `TYPE_EMOJIS`, `TYPES`
- [ ] Implement `!typecreate` admin command with validation
- [ ] Implement `!typeedit` admin command
- [ ] Implement `!typedelete` admin command (block if pets use the type)
- [ ] Implement `!typelist` and `!typechart` commands (available to all users)
- [ ] Update `get_type_multiplier()` to dynamically check custom types
- [ ] Validate that `!petcreate` accepts custom types alongside built-in ones
- [ ] Update bestiary type filter to include custom types

**Validation rules:**
- Type ID must be unique (no overwriting built-in types like fire, water, etc.)
- `strong_against` and `weak_against` must reference existing types (built-in or custom)
- A type cannot be strong and weak against the same type simultaneously
- Emoji is required (used across all battle/bestiary/info displays)
- Deleting a type is blocked if any pet species (built-in or custom) uses it

### 5I. Dual-Type Legendaries

- 3–4 legendary pets with two types (e.g., Fire/Wind "Phoenixstorm")
- Dual typing: strong against union of both types' strengths, weak against union of weaknesses
- Only obtainable through boss raids or special events
- Cannot evolve (already final form)

---

## 10. Command Reference

All prefix-only (`@commands.command()`).

| Command | Aliases | Description | Stage |
|---------|---------|-------------|-------|
| `!pet` | `!pets` | View your pet collection | 1 |
| `!pet info <pet>` | — | Detailed pet stats | 1 |
| `!pet active <pet>` | — | Set active battle pet | 1 |
| `!pet nickname <pet> <name>` | — | Rename a pet | 1 |
| `!pet release <pet>` | — | Release a pet permanently | 1 |
| `!pet help` | — | Command help | 1 |
| `!bestiary` | `!pokedex` | Browse all species | 1 |
| `!petbattle [wager]` | `!pb` | PvE battle with active pet | 2 |
| `!petfight @user [wager]` | `!pf` | PvP challenge | 3 |
| `!petrank` | `!petleaderboard` | PvP leaderboard | 3 |
| `!pet moves <pet>` | — | View move pool | 4 |
| `!pet swap <pet> <old> <new>` | — | Swap a move | 4 |
| `!petcreate <args>` | — | Create custom pet species (Admin) | 5G |
| `!movecreate <args>` | — | Create custom move (Admin) | 5G |
| `!petsubmit <args>` | — | Submit pet design for review | 5G |
| `!petreview <id> <action>` | — | Approve/reject submissions (Admin) | 5G |
| `!typecreate <args>` | — | Create custom type with matchups (Admin) | 5H |
| `!typeedit <type> <field> <val>` | — | Edit custom type (Admin) | 5H |
| `!typedelete <type>` | — | Remove custom type (Admin) | 5H |
| `!typelist` | — | View all types with matchups | 5H |
| `!typechart [type]` | — | Full type effectiveness chart | 5H |

---

## 11. Shop Integration

Add to existing shop in `cogs/leaderboard.py` (`SHOP_ITEMS` or equivalent):

**Stage 1 items:**
- `pet_egg_common` — Common Pet Egg (10,000 Bucks)
- `pet_egg_uncommon` — Uncommon Pet Egg (50,000 Bucks)
- `pet_egg_rare` — Rare Pet Egg (200,000 Bucks)
- `pet_slot` — Pet Slot Expansion (15,000 Bucks)

**Stage 2 items:**
- `pet_energy` — Battle Energy x5 (2,500 Bucks)
- `pet_potion` — Healing Potion — full heal between battles (1,000 Bucks)

**Stage 5C items:**
- Equipment items as listed in 5C section

All items use existing `!buy` / `!use` flow. Egg usage triggers the hatch sequence (random species selection with rarity-appropriate animation embed).

---

## 12. Help Page Updates

Add `_pet_embed` method to `HelpView` in `cogs/leaderboard.py`:

```
🐾 Pet Commands
├── Collection: !pet, !pet info, !pet active, !pet nickname, !pet release
├── Bestiary: !bestiary / !pokedex
├── Battle (PvE): !petbattle [wager]
├── Battle (PvP): !petfight @user [wager]
├── Rankings: !petrank
└── Moves: !pet moves, !pet swap
```

Add "Pets" button to `HelpView` alongside existing category buttons. Add `!cmdhelp pets` support.

---

## 13. File Layout

```
cogs/
  pets.py                    — Cog: commands, views, battle UI
utils/
  pet_data.py                — Species defs, type chart, moves, evolution chains
  pet_models.py              — PetInstance class, stat math, damage formula, leveling
data/
  pet_inventory.json         — Runtime pet data (gitignored)
docs/
  PET_SYSTEM_PLAN.md         — This file
```

---

## 14. Open Questions — Resolved

1. **Level cap:** ✅ 50 confirmed. Stored as `MAX_LEVEL` constant in `utils/pet_models.py` — easily configurable and scalable.
2. **Pet limit default:** ✅ 6 baseline, expandable to 12 via shop. Confirmed as-is.
3. **PvP level scaling:** ✅ Normalize levels for now (auto-scale to lower pet's level). **Note for future:** May revisit to allow level advantage as a rewarded progression mechanic if normalized PvP feels too flat.
4. **Wager caps:** ✅ PvE: 50K max (`PVE_WAGER_CAP` in `utils/pet_models.py`). PvP: no cap (wager between two consenting players).
5. **Social score tie-in:** ✅ PvP wins stay purely Bucks + XP, no social score.
6. **Battle cooldown:** ✅ 60 seconds between PvE battles (`BATTLE_COOLDOWN_SECONDS`). PvP has its own 5-min cooldown (`PVP_COOLDOWN_SECONDS`).
7. **Generosity score:** ✅ `!pet walk` gets its **own** daily reward: **100 Bucks** (not social score), with a full audit/transaction ID footer. Independent from the tip/donate generosity cooldown.
8. **Dual-type starters:** ✅ Reserved for legendaries only. **Note for future:** May open dual-typing to common/uncommon tiers if the type system feels too limited after legendaries are introduced.
