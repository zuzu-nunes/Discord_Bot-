# Casino Expansion Plan

**Created:** 2026-04-05
**Status:** In progress — no game code written yet, agents burned context on research only

> Repo sync note (2026-04-05): `threecardpoker` and `caribbeanstud` were removed from the shipped help/registry/stat surfaces because their commands are not implemented yet. Re-add them only when their sections below are actually completed.

---

## Resume Prompt

> Pick up from `docs/CASINO_EXPANSION_PLAN.md`. All research is done — constants, line numbers, and game structures are documented below. Implement each checklist section in order. Work directly — don't re-read code that's already summarized here. Commit after each logical group (expansions, then new games, then meta features, then help sync). Run `python -m pytest -q` after each commit. For new games, follow the "Adding a New Game" checklist in CLAUDE.md.

---

## Critical Bugs (fix FIRST)

### [x] Xtreme Hold'em reliability audit

**Fixed 2026-04-05:** normalized folded-player showdown resolution, guaranteed `_active_xtreme_players` cleanup in `finally`, blocked actions during settlement, deferred table spin resolution until after the showdown embed, and hardened timeout handling to mark the game closed before resolution begins.

Players report the game ending prematurely (before everyone has acted) and then blocking new games from starting because `_active_xtreme_players` never gets cleaned up.

**Root causes to investigate and fix:**

1. **`on_timeout` race condition** (`casino.py:6222`): The view timeout (180s) can fire while a spin animation is running (`asyncio.sleep` in `_spin_wheel`/`_spin_bonus_wheel`). The timeout folds everyone and calls `_run_showdown`, which can collide with an in-progress phase advance. Fix: set `_game_over = True` immediately in `on_timeout` before doing anything else.

2. **Active player cleanup on error**: `_active_xtreme_players.discard()` only runs at the end of `_run_showdown` (line ~6006). If `_run_showdown` throws an exception, players are stuck forever. Fix: wrap showdown in try/finally, always clean up players.

3. **Phase advance during spin**: Bonus Spin animations (`_advance_phase` at line ~5682) run spin wheels with `asyncio.sleep` delays while the view is still accepting button clicks. A player could click a button during the animation, potentially advancing the phase again. Fix: set a `_spinning` flag during animations and reject actions while spinning.

4. **Defer wheel spins to end of showdown**: Currently spins trigger mid-phase (at flop reveal). Move all spin/wheel animations to AFTER the showdown embed is displayed, so they don't block gameplay. Process order should be: showdown results embed -> spin payouts -> wheel payouts -> transaction IDs.

5. **Single-player `XtremeHoldemView`**: Same timeout/cleanup issues exist. The `on_timeout` at line ~6827 should also be reviewed. Check that `_active_xtreme_players` is cleaned up in all exit paths (fold, showdown, timeout, error).

**Testing:** After fixes, verify with `python -m pytest -q`. Add a test for the cleanup-on-error path if feasible.

### [x] Hangman word list expansion

**Fixed 2026-04-05:** rebuilt the Hangman word banks with normalization and de-duplication guardrails, removed stale/problematic entries, and expanded the curated pool to 410 easy words, 364 medium words, and 555 hard words.

**Current state:** `utils/words.py` has ~150 total words across 3 difficulty tiers (easy ~38, medium ~44, hard ~68). This is very limited — repeat words are common.

**Improvement plan:**
- Expand each list to 200+ words (600+ total)
- Easy: common 4-5 letter words
- Medium: 6-7 letter words
- Hard: 8+ letter words, less common vocabulary
- Source: standard English word frequency lists, curated for appropriateness
- No external API dependency — keep it as a static list

---

## Existing Game Expansions

### [x] Blackjack: Insurance, Surrender, Perfect Pairs

**Files:** `cogs/casino.py` (BlackjackView at line 540-978, command at 2570-2636), `utils/ServerLeaderboard.py`

**Insurance:**
- Trigger: dealer's face-up card (`dealer_hand[0]`) is an Ace
- Cost: half the original bet
- If dealer has natural 21 (2 cards, score 21): insurance pays 2:1
- If not: insurance lost, play continues normally
- Add `self._insurance_bet = 0` to BlackjackView.__init__
- Add Insurance button (row 1), only enabled on initial deal when dealer shows Ace
- Settle insurance in `_end_game()` and `_end_split_game_final()`

**Surrender:**
- Available on first 2 cards only (no split, no double, no hit yet)
- Player forfeits half bet, hand ends immediately
- Add Surrender button (row 1), disabled after any action
- Outcome: refund `bet // 2`, audit as "surrender"

**Perfect Pairs side bet:**
- Optional second parameter: `!blackjack <bet> [pairs_bet]`
- Evaluated immediately at deal time on player's first 2 cards
- Perfect Pair (same rank + same suit): 25:1
- Colored Pair (same rank + same color, different suit): 12:1
- Mixed Pair (same rank, different color): 5:1
- Settled independently of hand outcome
- Add `pairs_bet` param to BlackjackView and command

**Constants to add (`ServerLeaderboard.py`):**
```python
BLACKJACK_INSURANCE_PAYOUT = 2
BLACKJACK_PERFECT_PAIR_PAYOUT = 25
BLACKJACK_COLORED_PAIR_PAYOUT = 12
BLACKJACK_MIXED_PAIR_PAYOUT = 5
```

### [x] Roulette: La Partage

**Files:** `cogs/casino.py` (roulette command at line 2355-2566)

- When result is green (0/00) AND bet is even-money (red/black/even/odd/high/low): return half bet
- Even-money bet types to check: `{"red", "black", "even", "odd", "high", "low"}`
- Insert check after payout_mult is determined (~line 2512)
- Refund: `partage_refund = bet // 2`
- Audit outcome: `"loss_la_partage"`, amount_delta: `-(bet - partage_refund)`
- Update help text (~line 2367) to mention La Partage rule

### [x] Slots: Multi-line and Free Spins

**Files:** `cogs/casino.py` (slots at line 2739-2827), `utils/ServerLeaderboard.py`

**Multi-line:**
- Add `lines` param (1 or 3, default 1)
- 3 lines: generate 3x3 grid, evaluate top/middle/bottom rows independently
- Cost: `bet * lines`
- Display: 3-row grid in embed
- Each line's matches contribute to total payout
- Progressive jackpot only triggers on single-line mode (triple 7s)

**Free Spins:**
- Scatter symbol: `"⭐"` (already in SLOTS_SYMBOLS)
- Trigger: 3 scatters anywhere in grid (multi-line) or all 3 reels are `⭐` (single-line)
- Award: 3 free spins at same bet, no progressive contribution
- Display each free spin result, accumulate winnings

**Constants to add:**
```python
SLOTS_SCATTER_SYMBOL = "⭐"
SLOTS_FREE_SPIN_COUNT = 3
SLOTS_MULTILINE_MAX = 3
```

### [x] Video Poker: Double-or-Nothing

**Files:** `cogs/casino.py` (VideoPokerView at line 1475-1683)

- After a win, offer Double or Collect buttons instead of immediately ending
- Double: deal 5 cards from fresh deck, flip dealer's card, player picks 1 of remaining 4
- Higher rank wins (double payout), lower loses all, tie keeps current
- Max 3 consecutive doubles
- Collect: finalize current payout through normal audit/currency flow
- Add `_double_phase`, `_double_payout`, `_double_count` to view state

**Constants to add:**
```python
VIDEOPOKER_MAX_DOUBLES = 3
```

### [x] Horse Racing: Stats/Form and Daily Featured

**Files:** `cogs/casino.py` (race command at 3611-3725, `_pick_race_horses` at 3452)

**Horse form:**
- `self._horse_form: dict[str, int]` on Casino cog, maps horse name -> form (-2 to +2)
- After each race: winner +1 (cap +2), last place -1 (cap -2)
- Weight modifier: `adjusted_weight = max(1, base_weight + form * 2)`
- Display form icons: 🔥(+2) ⬆️(+1) ➡️(0) ⬇️(-1) 🧊(-2)

**Daily featured:**
- `self._daily_featured_horse` rotates each calendar day
- If featured horse is in race AND player bets on it AND wins: 1.5x bonus
- Show in selection embed: "⭐ Today's Featured: {name}"

### [x] Mines: Rush Mode

**Files:** `cogs/casino.py` (mines command at 3922-3988, MinesView at 1685-1897)

- Add `mode` param: `!mines <bet> <mines> rush <tiles>`
- Instant resolution — no view needed
- Randomly select `tiles` positions; if any is a mine, lose; if all safe, pay multiplier
- Use existing `mines_multiplier()` function (line 177)
- Validate: tiles must be 1 to (MINES_GRID_SIZE - mines)

### [x] Scratch Cards: Tiered Scratchers

**Files:** `cogs/casino.py` (scratch at 4535-4603, ScratchCardView at 5034-5219)

- Add `tier` param: `!scratch <bet> [tier]` — bronze (default), silver, gold, diamond
- Each tier: different min bet, win chance, paytable multiplier, wild count
- Silver/Gold: wild symbols that match anything for 3-of-a-kind
- Diamond: all-9-match bonus (10x normal payout)
- Pass tier to ScratchCardView, adjust grid generation and payout logic

**Constants to add (see tier table in `ServerLeaderboard.py`):**
```python
SCRATCH_TIERS = {
    "bronze":  {"min_bet": 1,   "win_chance": 0.30, "mult": 1.0, "wilds": 0},
    "silver":  {"min_bet": 50,  "win_chance": 0.25, "mult": 1.5, "wilds": 1},
    "gold":    {"min_bet": 200, "win_chance": 0.20, "mult": 2.0, "wilds": 2},
    "diamond": {"min_bet": 500, "win_chance": 0.15, "mult": 3.0, "wilds": 0, "all_match_bonus": 10},
}
```

---

## New Games

### [x] Three Card Poker (`threecardpoker` / `tcp` / `3cp`)

**Rules:** 3-card poker vs dealer. Two bets: Ante (vs dealer) and Pair Plus (side bet on hand strength). Player sees cards, chooses Play (1x ante) or Fold. Dealer needs Queen-high+ to qualify.

**Hand rankings (3-card):** Straight Flush > Three of a Kind > Straight > Flush > Pair > High Card

**Paytables:**
- Ante Bonus: SF 40:1, 3oaK 30:1, Straight 6:1, Flush 3:1, Pair 1:1
- Pair Plus: SF 40:1, 3oaK 30:1, Straight 6:1, Flush 4:1, Pair 1:1

**Implementation:** Add `evaluate_three_card_hand(cards)` function, `ThreeCardPokerView` class with Play/Fold buttons, register in GameMgmt + ServerLeaderboard.

### [x] Caribbean Stud Poker (`caribbeanstud` / `csp` / `caribbean`)

**Rules:** 5-card poker vs dealer. Dealer shows 1 card. Player chooses Raise (2x ante) or Fold. Dealer needs AK-high+ to qualify. Raise pays based on hand strength (Royal 100:1 down to pair 1:1).

**Progressive jackpot:** Separate pool (`self._caribbean_progressive`). Royal = 100% pool, SF = 10%, 4oaK = 500 fixed, FH = 100, Flush = 50.

**Implementation:** Use existing `evaluate_holdem_hand` for 5-card eval. Add dealer qualification check. `CaribbeanStudView` with Raise/Fold buttons. Progressive seed 5000, 5% contribution rate.

### [x] Let It Ride (`letitride` / `lir`)

**Rules:** Player places 3 equal bets. Dealt 3 cards + 2 community. After seeing 3 cards, can pull back bet 1 or let it ride. After 4th card revealed, can pull back bet 2 or let it ride. 5th card revealed, all remaining bets pay based on final 5-card hand.

**Paytable:** Royal 1000:1, SF 200:1, 4oaK 50:1, FH 11:1, Flush 8:1, Straight 5:1, 3oaK 3:1, Two Pair 2:1, 10s+ 1:1

**Implementation:** `LetItRideView` with Pull Back / Let It Ride buttons for each phase. Use `evaluate_holdem_hand` for final hand. Two-phase reveal.

---

## Meta Features

### [ ] VIP Tables

- High-roller variants of existing games with higher min bets but better payouts
- Implementation: add `vip` parameter to select games (blackjack, roulette, slots)
- VIP blackjack: min 500, natural 21 pays 2x instead of 1.5x
- VIP roulette: min 200, straight-up pays 38:1 instead of 35:1
- VIP slots: min 100, jackpot multiplier 30x instead of 20x

### [x] Daily Challenge

- Rotating featured game each day with bonus multiplier
- `self._daily_challenge_game` and `self._daily_challenge_date` on Casino cog
- Featured game gets 1.25x payout boost for the day
- Show in `!casino` help or a new `!daily` command
- Announce on first play of the day

### [x] Combo Bonus

- Track distinct games played per user per day (in-memory dict)
- After playing 3+ different games: small flat bonus (e.g., 100 Bucks)
- After 5+ different games: larger bonus (e.g., 500 Bucks)
- Reset daily
- Show progress: `!combo` command

---

## Help & Registration Sync (do LAST)

### [ ] For each new game, complete the "Adding a New Game" checklist (CLAUDE.md):
1. Add key + display name to `KNOWN_GAMES` in `utils/GameMgmt.py`
2. Add default state to `DEFAULT_STATES`
3. Update `data/game_states.json` (NOT committed — gitignored)
4. Gate command with `_check_game_enabled`
5. Add to `_build_default_game_stats()` in `utils/ServerLeaderboard.py`
6. Add to `game_display_names` in rank command (line ~3166) and mystats (line ~3280)
7. Add to `game_emojis` in `_render_audit_summary` (line ~1815 in `cogs/leaderboard.py`)
8. Update `_casino_embed` / `_casino_embed_2` in `HelpView`
9. Update `!cmdhelp` output

### [ ] Fix missing `game_emojis` entries (already missing pre-expansion):
- `"scratch": "🎫"`
- `"xtremeholdem": "♠️"`
- `"paigow": "🀄"`
- `"sicbo": "🎲"`
- `"wheel": "🎡"`
- `"baccarat": "🃏"`

### [ ] Update all modified game help texts:
- Blackjack: mention insurance, surrender, perfect pairs
- Roulette: mention La Partage
- Slots: mention multi-line, free spins
- Video Poker: mention double-or-nothing
- Horse Racing: mention form system, daily featured
- Mines: mention rush mode
- Scratch Cards: mention tiers

---

## Implementation Order

1. **Critical bugs** — Xtreme Hold'em reliability + hangman words
2. **Existing game expansions** — Blackjack, Roulette, Slots, Video Poker, Horse Racing, Mines, Scratch
3. **New games** — Three Card Poker, Caribbean Stud, Let It Ride
4. **Meta features** — VIP tables, Daily Challenge, Combo Bonus
5. **Help & registration sync** — all games registered, help pages updated, emojis added
6. **Tests & commits** — `python -m pytest -q` after each group, commit with descriptive messages
