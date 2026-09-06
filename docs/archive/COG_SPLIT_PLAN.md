# Cog Split Plan

**Created:** 2026-04-05  
**Scope:** behavior-preserving modularization of the largest cogs, with `cogs/casino.py` as the first target.

---

## Why split now?

Current large-cog sizes make changes riskier than they need to be:

- `cogs/casino.py` — **7,123 lines**
- `cogs/leaderboard.py` — **4,338 lines**
- `cogs/music.py` — materially smaller, but still worth revisiting later
- `cogs/poker.py` — self-contained enough to defer for now

The main problem is not just file length. The larger cogs currently mix:

- pure game logic
- Discord UI view classes
- command handlers
- shared state / active-player guards
- help text and static data
- audit / payout orchestration

That makes small changes harder to review and increases the chance of regressions.

---

## Non-negotiable contracts to preserve

Any split must keep these behaviors exactly intact:

1. **Extension entrypoints stay stable**
   - `cogs.casino.setup`
   - `cogs.leaderboard.setup`
   - the `Casino` and `Leaderboard` cog class names

2. **Cross-cog contracts stay stable**
   - `self.lb`
   - `Leaderboard._ensure_allowed_channel()`
   - `Leaderboard._check_game_enabled()`
   - `Leaderboard._check_not_in_debt()`
   - `Leaderboard._record_audited_transaction()`
   - `Leaderboard._send_response()`
   - `Leaderboard._get_audit_identity()`

3. **Data mutation boundaries stay stable**
   - economy/social mutations only through `utils/ServerLeaderboard.py`
   - game enable/disable only through `utils/GameMgmt.py`
   - gambling logging only through `utils/GamblingAudit.py`

4. **Discord behavior stays stable**
   - command names and aliases
   - button labels and `custom_id`s
   - embed copy unless intentionally changed
   - timeouts and active-player guard behavior

5. **Tests and imports must continue to work**
   - many tests import helpers directly from `cogs.casino`
   - top-level re-exports should remain available during and after the split

---

## What should be split out of `cogs/casino.py` first?

### Phase 1 — Pure helpers and models (lowest risk)

These can move first with almost no runtime risk:

#### `utils/casino_logic/cards.py`
- `format_hand`
- `calculate_bj_score`
- `calculate_baccarat_score`
- card rank/value helpers

#### `utils/casino_logic/poker_hands.py`
- `evaluate_holdem_hand`
- `evaluate_three_card_hand`
- `evaluate_deuces_wild_hand`
- `evaluate_bonus_poker_hand`
- `evaluate_video_poker_hand`
- `evaluate_paigow_low`
- `set_paigow_house_way`

#### `utils/casino_logic/side_bets.py`
- `evaluate_hole_card_bonus`
- `flop_qualifies_for_spin`
- `hole_cards_are_pair`
- future helper-only payout utilities

#### `cogs/casino_models.py`
- `TablePlayerState`

### Why this first?

Because these are mostly deterministic functions and lightweight state containers. They are the easiest to test in isolation and the safest to re-export from `cogs.casino` afterward.

---

## What should be split second?

### Phase 2 — Discord view classes by game family

The next safest extraction is UI views, because they are already grouped around game lifecycles.

#### `cogs/casino_views/blackjack.py`
- `BlackjackView`

#### `cogs/casino_views/quick_games.py`
- `HighLowView`
- `CoinFlipView`
- `PickDoorView`
- `BaccaratBetView`

#### `cogs/casino_views/skill_games.py`
- `HorseRaceView`
- `MinesView`
- `HangmanView`
- `ScratchCardView`

#### `cogs/casino_views/poker_variants.py`
- `VideoPokerView`
- `PaiGowView`

#### `cogs/casino_views/xtreme_holdem.py`
- `XtremeHoldemJoinModal`
- `XtremeHoldemLobbyView`
- `XtremeHoldemTableView`
- `XtremeHoldemView` (legacy single-player path, if retained)

### Why this second?

These classes are large, but they are still easier to extract than command handlers because they already encapsulate their own lifecycle and state.

---

## What should be split last?

### Phase 3 — Command handlers by game family

Keep the `Casino` cog class in `cogs/casino.py`, but turn it into a thin facade that dispatches to helper modules.

Suggested modules:

#### `cogs/casino_games/cards.py`
- `blackjack`
- `baccarat`
- `war`
- `highlow`
- `videopoker`

#### `cogs/casino_games/chance.py`
- `gamble`
- `roulette`
- `craps`
- `slots`
- `coinflip`
- `sicbo`
- `wheel`

#### `cogs/casino_games/activities.py`
- `numguess`
- `pickdoor`
- `race`
- `keno`
- `mines`
- `plinko`
- `hangman`
- `scratch`

#### `cogs/casino_games/advanced.py`
- `xtremeholdem`
- `paigow`

### Recommended pattern

The `Casino` class should keep the decorators and command signatures, but call into extracted functions/mixins rather than hosting every implementation inline.

That preserves:
- extension loading
- command identity
- autocomplete/help behavior
- test imports

---

## `cogs/leaderboard.py` split recommendation

`Leaderboard` should follow the same pattern, but **after casino** because it is the policy hub used by multiple cogs.

### Phase 1

#### `cogs/leaderboard_data.py`
- `SHOP_ITEMS`
- `CREW_ITEM_IDS`
- `DISPATCH_MISSIONS`
- `DISPATCH_COMPLICATIONS`

#### `cogs/leaderboard_views.py`
- `HelpView`
- `RatesView`
- `LeaderboardView`
- `DispatchQuestView`

### Phase 2

#### `cogs/leaderboard_audit.py`
- audit-summary rendering helpers
- transaction formatting helpers
- gambling stat summarization helpers

#### `cogs/leaderboard_policy.py`
- channel enforcement helpers
- game gating helpers
- debt/penalty checks
- shared response helpers

### Important caution

Do **not** rename or move the externally used helper methods on `Leaderboard` until there is a stable shim layer. Other cogs already depend on them.

---

## Suggested migration order

### Commit 1 — extract pure casino logic
- create helper modules
- import them back into `cogs/casino.py`
- re-export symbols from `cogs.casino`
- no command behavior changes

### Commit 2 — extract `TablePlayerState` and Xtreme/Pai Gow helper logic
- move the state holder and pure table-game helpers
- keep command/view behavior unchanged

### Commit 3 — extract one view module only
- start with `BlackjackView` or `MinesView`
- prove the view-extraction pattern works cleanly

### Commit 4+ — extract remaining views in small batches
- one family at a time
- keep top-level imports stable

### Final phase — thin command facade
- convert the monolithic command methods into wrappers over family modules
- only after helpers and views are already externalized

---

## Risks to watch during the split

1. **Circular imports**
   - especially between `Casino`, view classes, and helper modules
   - solve this with one-way dependencies and local imports only where necessary

2. **Test breakage from import paths**
   - preserve top-level re-exports from `cogs.casino`
   - do not make tests chase internal module moves immediately

3. **Discord UI callback assumptions**
   - extracted views must still reference the same cog helpers and state
   - preserve `custom_id`s and callback semantics exactly

4. **Shared RNG/state assumptions**
   - `self._rng`
   - active-player guard sets like `_active_xtreme_players`, `_active_mines_players`, `_active_hangman_players`
   - progressive jackpot fields

5. **Help/registration drift during partial moves**
   - keep command names, aliases, and help output synchronized after every phase

---

## Lowest-risk first implementation worth doing

If work starts immediately, the best first code refactor is:

1. move pure poker/card evaluators out of `cogs/casino.py`
2. move `TablePlayerState` out of `cogs/casino.py`
3. re-export them from `cogs/casino.py`
4. run the full suite

That gives real size reduction with minimal behavior risk.

---

## Recommended end-state layout

```text
cogs/
  casino.py                  # thin public cog facade + setup()
  leaderboard.py             # thin public cog facade + setup()
  casino_models.py
  leaderboard_data.py
utils/
  casino_logic/
    cards.py
    poker_hands.py
    side_bets.py
  casino_views/
    blackjack.py
    quick_games.py
    skill_games.py
    poker_variants.py
    xtreme_holdem.py
  casino_games/
    cards.py
    chance.py
    activities.py
    advanced.py
  leaderboard_views/
    help.py
    rates.py
    leaderboard.py
    dispatch.py
  leaderboard_services/
    audit.py
    policy.py
```

---

## Recommendation

Proceed incrementally.

Do **not** attempt a one-shot rewrite of `cogs/casino.py` or `cogs/leaderboard.py`.
The safest path is:

- helpers first
- views second
- commands last
- public facades preserved the whole time

That approach keeps behavior stable, reduces review risk, and lets the test suite catch regressions in small, understandable batches.

