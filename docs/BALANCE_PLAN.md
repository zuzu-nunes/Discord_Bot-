# Casino Balance & Abuse-Prevention Plan

Audit results and proposed hardening for the casino / money-making surface. Implementation is **gated on confirmation** from Alex's friend before any code changes land.

## Verified facts (from audit on 2026-04-11)

- **Only scratch cards enforce a max bet.** Tier caps live in `utils/ServerLeaderboard.py:225–313`, validated at `cogs/casino.py:3445`. Every other game — blackjack, video poker, mines, hangman, coinflip, craps, keno, baccarat, roulette, horse race, hold'em, Xtreme Hold'em — accepts any wager up to the player's full balance.
- **Mines and blackjack refund on view timeout** (`cogs/casino_views/skill_views.py:88`, `:316` — `outcome="timeout_refund"`). Hangman already credits a loss on timeout.
- **Coinflip pays fair 2.0x** (`GAMBLE_WIN_PAYOUT = 2.0` in `utils/ServerLeaderboard.py:39`). Farm cooldown only *reduces* payout to 1.25x — doesn't cap bet size.
- **Trivia streak jackpots**: 5-streak = +1000, 10-streak = +5000 Bucks. Only gate is the 15s per-question cooldown.
- Rapid spam penalty exists (`RAPID_SPAM_PENALTY_MULTIPLIER = 0.25`, 600s duration) but is a payout shaver, not a bet-size cap.

## Proposed changes — checklist

### High priority

- [ ] **#1 — Global max bet** — **❌ REJECTED 2026-04-11** by ECONOMY_GODS review. Player-unfriendly. Alternative direction is Phase 2 (reset + sweep).
  - Original spec preserved below in case it's ever reconsidered.
  - Would have added `MAX_BET_LUCK = 50_000_000` / `MAX_BET_SKILL = 10_000_000` in `utils/constants.py` and gated every game command through a `_check_bet_limit` helper.

- [x] **#2 — Settle mines/blackjack on view timeout instead of refunding** — implemented 2026-04-11
  - **Blackjack** already auto-stands and plays the dealer out on timeout (`cogs/casino_views/complex_games.py:607`). No change needed.
  - **Mines** auto-cashes out when ≥1 tile is revealed (existing behavior, fine). The no-reveal branch was refunding — flipped to a loss with `outcome="loss_timeout_no_reveal"`.

- [ ] **#3 — Xtreme Hold'em per-hand total-return cap** — **❌ REJECTED 2026-04-11** by ECONOMY_GODS review. Same reasoning as #1 — capping big wins is player-unfriendly. Addressed via Phase 2 sweep instead (verify side bet math is textbook-correct rather than clamping the output).

### Medium priority

- [x] **#4 — Trivia streak anti-farm** — implemented 2026-04-11 (see "Trivia streak design" below)

- [x] **#5 — Tighten `!gamble` farm loop** — implemented 2026-04-11
  - `cogs/casino.py:157` — `GAMBLE_FARM_WINDOW_SECONDS` 900 → 300 (5-minute rolling window).
  - `cogs/casino.py:159` — `GAMBLE_FARM_PAYOUT` 1.25 → 1.10 (harder bite during cooldown).
  - `GAMBLE_FARM_COOLDOWN_SECONDS` kept at 900 (15-minute penalty duration unchanged).
  - Note: constants live in `cogs/casino.py`, not `utils/ServerLeaderboard.py` as the original plan entry said.
  - Applies only to `!gamble` (fair 50/50 2x flip) since that's the only 0%-house-edge game. Other games are unaffected.

- [ ] **#6 — Blackjack rules audit** — **❌ REJECTED 2026-04-11** by ECONOMY_GODS review. Rolled into the Phase 2 sweep (item S9 covers skill-game rule verification).

- [x] **#2b — Remove timeout refunds from coinflip / high-low / pick-door** — implemented 2026-04-11
  - Coinflip, high-low, and pick-door `on_timeout` now record a loss with outcome `loss_timeout` (high-low preserves the first card in the outcome string for audit). Dead `build_game_timeout_embed` import removed from `quick_games.py`.
  - High-low was the actual exploit — player saw their first card before deciding whether to click, so walk-away was +EV. Coinflip and pick-door had no info-asymmetry but were flipped for consistency.
  - Horse race left alone (no mid-game info reveal — odds and horses are static from the start).
  - Coverage: `tests/test_casino_extended.py::TestTimeoutFlippedToLoss` (3 tests, verifying no `modify_currency` is called on timeout and an audit row with `amount_delta=-bet` is recorded).

### Low priority

- [ ] **#7 — Scratch daily tier cap** — **❌ REJECTED 2026-04-11** by ECONOMY_GODS review. Cosmetic, not an exploit.
- [x] **#8 — Reduce `VIDEOPOKER_MAX_DOUBLES` from 3 → 1** — implemented 2026-04-11
  - `utils/ServerLeaderboard.py:101` — constant changed to 1.
  - Help text copy updated to read "(1 chance per hand)" instead of "Up to 1 consecutive doubles!".
  - Side effect: bounds the positive-EV cherry-pick leak to one round per hand (player only sees one dealer card they can react to) and caps max win on any hand at 2x the base payout.
- [x] **#8b — Preserve main-hand result across double-or-nothing screens** — implemented 2026-04-11
  - New `_main_hand_snapshot` dict on `VideoPokerView` populated in `_end_game` before entering the double phase.
  - New `_add_main_hand_header` helper prepends the snapshot as a "🃏 Main Hand" embed field. Called from `_build_double_embed` and `_finalize_double` so the original hand, hand name, and initial winnings stay visible through every screen of the double-or-nothing flow.
  - Bonus cleanup: title now drops the `(#1/1)` round counter when `VIDEOPOKER_MAX_DOUBLES == 1`.
  - Coverage: `tests/test_casino_extended.py::TestVideoPokerDoubleOrNothing` (5 tests).

## Out of scope / leave alone

- Scratch cards (already properly capped, tested, tuned).
- Slots / roulette / craps / keno (textbook house edges; covered by #1).
- Daily / work / quests / voice time / social score (reasonable rates, already cooldown-gated).

## Phase 2 — Sweep and economy reset (2026-04-11 direction change)

On 2026-04-11 the ECONOMY_GODS review rejected the bet-cap approach (#1, #3, #6, #7). New direction:

1. **Far-and-wide exploit/farming sweep** (items S1–S18 below). Defense has to come from making sure no farming vector exists, since blast radius can't be capped.
2. **Full economy reset** via a new guarded `!reseteconomy` command, executed *after* the sweep fixes land so reset state can't be rebuilt via some overlooked vector.

### Economy reset — command spec

**Status 2026-04-11: IMPLEMENTED.** Sweep was declared complete, the command shipped. Spec below is preserved as documentation for what the command actually does.

- **Command**: `!reseteconomy` — prefix-only (Discord hybrid slash cap is full per CLAUDE.md).
- **Guard**: new `ECONOMY_GODS = frozenset({123456789012345678})` constant in `utils/constants.py`. Command returns an error embed if `ctx.author.id not in ECONOMY_GODS`.
- **Double confirmation flow**:
  1. **First embed** — clearly lists everything that will be wiped, with a "⚠️ Continue" button and a "Cancel" button. 60s timeout.
  2. **Second embed** (only on "Continue") — "⚠️⚠️ FINAL CONFIRMATION — this is irreversible and there is no backup. Proceed?" with a "☠️ Reset" button and a "Cancel" button. 30s timeout.
  3. On final confirm, execute the wipe and post a results embed (counts of wallets zeroed, audit rows cleared, etc.).
- **What gets zeroed** (confirmed 2026-04-11):
  - All player currency balances (wallets)
  - All bank deposits / investments / bonds / stocks (whatever is implemented)
  - All per-game stats (wins, losses, total bets, big-win counters)
  - Gambling audit log (cleared to empty)
  - **Pet ownership** — pets are bought with Bucks, so they're part of the economy surface and must not survive a reset
  - In-memory transient state: trivia streaks, trivia streak cooldowns, rapid-spam penalties, gamble farm cooldowns, hot-streak tracker, any per-cog cooldown dicts — cleared on restart naturally but should also be cleared inline so the reset is effective immediately without a bot restart
  - Lottery pot + ticket holders (if non-empty)
- **Preserved** (do NOT wipe — not part of the economy):
  - **Social score** (preserved 2026-04-11) — reputation/activity signal, not a currency
  - RPG levels, XP, stat points, perks, quest progress
  - Music queues and history
  - Enforcement audit, rename-token state, nickname violations
  - Game enable/disable settings
  - Allowed-channel / admin config
- **No warning** — no announcement, no pre-notification. ECONOMY_GODS decision.
- **Logging**: write a row to `data/economy_reset_log.json` with executor user id, timestamp, and before/after counts (wallet count, total Bucks wiped, audit rows cleared) — for post-hoc verification.
- **Idempotency**: running again on an already-empty economy should complete cleanly with "nothing to reset" counts.

### Sweep investigation checklist

A background agent is auditing the areas below. Concrete fixes will be appended as sub-items as findings come in. Each item should land as its own PR with pytest coverage before the next begins.

**Non-gambling earners**
- [x] **S1 — Daily / work / quest earning rate audit** — audited 2026-04-11, **no findings**
  - Combined realistic per-hour ceiling: **~235–380 Bucks/hr** for mixed play, up to ~600/hr if player does nothing but hard trivia. At sustained ~400/hr, reaching 1B Bucks takes **~285 years of continuous play** — not a billionaire vector.
  - Per-source breakdown: daily 5–11/hr, random quest 27–67/hr, dispatch 150–300/hr, voice 60/hr passive, trivia hard grind capped by human speed, combo/hot-streak bonuses <30/hr amortized.
  - Agent verified no undocumented currency sources, no unbounded scaling, all sources audit-logged.
  - Minor note: CYOA quests are "one-time per quest ID" — if an admin resets CYOA progress, the user can re-farm. Not exposed to normal players.
- [x] **S2 — Voice-time Bucks farming** — resolved. Earning rate verified at 60/hr passive (S1), max 525K/year per user — not a farming vector at any scale. Audit telemetry was the only real gap, fixed under S11.
- [x] **S3 — Lottery economics** — audited 2026-04-11, donate pay-to-win guard implemented in S25. Whale-capture intentionally left uncapped per ECONOMY_GODS realism call. 500K/day subsidy confirmed intentional.
  - Mechanics (cited from `cogs/lottery.py`):
    - Ticket cost: **100 Bucks** flat (`lottery.py:105`)
    - Winner draw: random sample from tickets + **1-in-30 roll gate** at `lottery.py:379` — even a matching ticket only collects if `randint(1,30) == 1`
    - `LOTTERY_INITIAL_POT = 1000`, `LOTTERY_DAILY_INJECTION = 500_000` (`constants.py:24-25`)
    - Pot grows by injection + ticket purchases + rollover on non-winning days
    - Payout: winner takes pot; on multi-winner, `pot // N` split + luck multiplier applied per-winner (`lottery.py:439-452`)
    - Donations (`!donate`) add to the same pot (`leaderboard.py:4302`) and are audited as `lottery_donate` (non-gambling)
  - **Aggregate math (correction to agent's report, which incorrectly computed a 99% house edge)**:
    - House injects **500K Bucks/day = 182.5M/year** into the pot
    - Over a 30-day round, house outflow to players averages ~15M per win
    - The lottery is **net positive for players in aggregate** — it's a free-money faucet, not a sink
  - **Farming vector found (medium severity)**: a whale who can cover 30-day waiting periods by buying dominant ticket shares captures a disproportionate slice of the subsidy. Rough calc: 150M spent over 30 days (5M/day × 30 days whale-only) returns ~165M on the eventual win day ≈ **+10% monthly ROI ≈ +120% annual**. Requires patience and large upfront, but real.
  - **Exploit surface**:
    - **Buy + donate pump**: user donates to their own active lottery pot, then wins with tickets they also own. Doesn't guarantee a profit (still 1/30 roll + competing tickets), but inflates the pot they're competing for. No exploit guarantee, but pay-to-win dynamic.
    - **Zero-ticket draw**: handled gracefully — pot rolls over.
    - **Refund**: no refund path — tickets are irreversible once purchased.
    - **Auto-draw timing**: predictable 8PM Eastern daily, observable ticket counts via `!lottery` — no guaranteed profit angle, just optimal-time buying.
  - **Cosmetic**: `lottery.py:452` uses `max(this_payout, int(this_payout * luck_mult))`. Since `luck_mult >= 1.0`, the `max()` is functionally equivalent to a direct assignment. Reads oddly but does no harm.
  - **Design decisions needed before any fix** (see final report below).
- [x] **S4 — Pet system audit** — agent-verified clean. Pet care actions (walk/feed/groom/play) award 50-100 Bucks each and are individually audited. PvE battles are audited as `pet_battle`. No idle earning path, no dupe/reuse bugs found. Pet ownership is wiped on reset per the confirmed wipe list, so residual concerns are moot.
- [x] **S5 — Bank interest / investments** — covered by S22 (bank interest kept as-is with 100K/day cap), S23 (bond yields reduced), and S24 (stocks deferred as real-market-data-only).
- [x] **S6 — Shop buy/sell loops** — covered by S19 (RPG equipment buy/sell/rebuy exploit fixed) and S21 (main `SHOP_ITEMS` verified clean — no sell path exists).
- [x] **S7 — Admin refund / gift paths** — agent-verified clean. `cogs/leaderboard.py:4647-4743` admin refund system includes guards against refund chains, already-invalidated entries, and double-refund via replay attacks (two-phase locking).

**Gambling games (deeper pass)**
- [x] **S8 — RPG stat multipliers on gambling winnings** — implemented 2026-04-11
  - **Finding**: `cogs/leaderboard.py:2007` `_get_winnings_multiplier` was stacking `luck_bonus_multiplier` (+15% cap) × `degen_gambling_bonus` (+10% cap) = up to **+26.5% profit** on every gambling win. This flipped near-breakeven skill games (blackjack ~-0.5% edge, video poker 9/6 JoB -0.5%, hangman, mines) into player-positive EV territory (~+8-10% player edge per hand) for maxed-out players. Almost certainly the primary farming vector for the billionaires.
  - **Fix**: `_get_winnings_multiplier` now returns the raw penalty multiplier directly from `server_leaderboard.get_winnings_multiplier()` with no RPG stat multiplication. Stats are still earned from gambling via `_maybe_award_gambling_xp` (rate-capped at 30 XP/hour) and still affect daily claim, lottery payouts, RPG quest gating, and the character sheet — just not gambling payouts.
  - **Coverage**: `tests/test_casino_extended.py::TestWinningsMultiplierNoRpgBonus` (4 tests) — max-stat user still returns 1.0x, penalties pass through unchanged, `get_rpg_stats` is not called at all on the hot path.
- [x] **S9 — Skill-game rule correctness** — audited 2026-04-11
  - **Video poker** (all variants: 9/6 Jacks or Better, Deuces Wild, Bonus Poker): paytables and hand evaluators verified correct against textbook. **Clean.**
  - **Baccarat**: score calculation (face=0, ace=1, mod 10), drawing rules (player stands 6-7, banker third-card tableau), banker 5% commission, tie 8:1, push on tie — all **verified correct**.
  - **Pai gow poker**: house way algorithm, high-rank-above-low enforcement, 5% commission on wins, push on tie, ties-to-dealer rule — all **verified correct**.
  - **Blackjack**: mostly correct, three deviations found:
    1. **FIXED — split aces auto-resolve**: previously the Hit button worked freely on split aces, a ~0.15% player-favorable deviation from the textbook "1 card only on split aces" rule. Fix in `cogs/casino_views/complex_games.py` split_button: after dealing the 1 card to each split ace, the handler now sets `_playing_split=True`, records the hand-1 outcome as pending, and immediately calls `_dealer_turn` — skipping the Hit/Stand buttons entirely for split-aces hands. Coverage: `tests/test_casino_extended.py::TestBlackjackDoubleAndSplit::test_split_aces_auto_resolves_one_card_each` (plus a negative test that non-ace splits still wait for user input).
    2. **Left as-is — no resplitting allowed** (`complex_games.py:70`): blocks split after first split. Textbook allows re-splitting up to 3-4 hands. This **favors the house** (~0.03% in the player's disfavor). Player-grief, not a farming vector. Left alone per scope.
    3. **Left as-is — no double-after-split** (`complex_games.py:52`): blocks double-down on a split hand. Most casino variants allow it. This **favors the house** (~0.15% in the player's disfavor). Player-grief, not a farming vector. Left alone per scope.
  - Insurance (2:1 only on dealer BJ), surrender (late, half-bet), natural 21 payout (3:2), dealer stand on 17+, push semantics — all **verified correct**.
- [x] **S10 — Daily challenge 1.25x boost** — implemented 2026-04-11
  - **Finding**: `cogs/casino.py:302` `_CHALLENGE_ELIGIBLE` had blackjack, video poker, mines, hangman, highlow, and pickdoor in the featured-game pool. Each of these has a base house edge thin enough (or a skill component large enough) that a 25% profit bonus on winning hands flips the expected value to player-positive on that game's featured day. Calendar-based farming: wait for blackjack day, grind for 24 hours, repeat in ~3 weeks.
  - **Fix**: removed the six skill-exploitable games from `_CHALLENGE_ELIGIBLE`. Remaining pool is 13 pure-luck games with enough house edge (or sufficient noise) that the 1.25x bonus keeps them -EV on average: roulette, slots, craps, coinflip, war, numguess, horserace, keno, plinko, scratch, baccarat, sicbo, wheel.
  - **Note**: coinflip is mathematically fair (2.0x on 50/50) so the 1.25x boost technically makes it +EV on its featured day. However the `GAMBLE_FARM_WINDOW` anti-farm cooldown (tightened in #5) already throttles coinflip farming to ~1.10x post-penalty, which negates the challenge boost. Left in the pool under that cover.
  - **Coverage**: `tests/test_casino_extended.py::TestDailyChallengeEligiblePool` (3 tests) — regression-guards the forbidden-game set, a minimum pool size, and the boost constant.
- [x] **S11a — Push/tie mechanics** — resolved via S9 (skill-game rule audit). Blackjack push returns bet exactly, baccarat tie returns non-tie bets as push and pays 8:1 on a tie bet, pai gow pushes on mixed outcomes, video poker pays 1x on qualifying low hands as a push. All verified correct. Under rapid-spam conditions the spam penalty still applies the <1.0 multiplier so no positive-EV loop exists. *(Renumbered from S11 to S11a to avoid collision with the voice-time audit item below that also landed as S11.)*

**Cross-cog feedback loops**
- [x] **S12 — Gambling → XP → level-up → stat point → luck → winnings loop** — resolved by S8 (the winnings loop was only profitable because the RPG multiplier fed back into gambling; with that removed, the loop is neutral). The XP side is additionally rate-capped at 30/hour in `utils/rpg_stats.py:321`.
- [x] **S12b — Dispatch cooldown race** — **investigated 2026-04-11, no race present.** The sweep agent suspected the read-modify-write of `dispatch_cooldowns` was unprotected, but the authoritative check-and-set at `cogs/leaderboard.py:1762` is inside `async with ServerLeaderboard._lock:`, which serializes all currency and per-user entry writes. The read at line 3909 is purely for UI (which soldiers to display as available) — the real gate is the re-check at selection time. Two parallel selections of the same soldier serialize through the lock.
  - Added a clarifying code comment in the select handler so this isn't re-investigated.
  - Coverage: `tests/test_casino_extended.py::TestDispatchCooldownAtomicity` (1 test) — directly exercises two parallel coroutines racing on the same cooldown key and asserts exactly one write succeeds, the other is blocked.
- [x] **S13 — Quest reward → bet → win → quest → ...** — resolved. The only way this loop is net positive is if gambling has player-positive EV, which S8 closed by removing the RPG multiplier. Quest rewards alone max at ~67 Bucks/hr (S1), so the "quest → bet" arm is rate-limited regardless.

**Audit telemetry** (S11 = voice-time, S11b = social score)
- [x] **S11 — Voice-time audit telemetry** — implemented 2026-04-11
  - **Finding**: `utils/ServerLeaderboard.py:931` `register_voice_seconds` awarded 1 Buck/minute of voice time directly to `entry["currency"]` with no audit entry, so there was no trail for passive voice earnings. Not a farming exploit at 525K/year max per user, but a real telemetry gap flagged by the sweep agent.
  - **Fix**: `register_voice_seconds` now returns `currency_before` / `currency_after` / `currency_awarded` / `minutes_earned` so the caller can write a matching audit row. `_flush_voice_time` in `cogs/leaderboard.py` logs a `voice_time` audit entry with `outcome=voice_earn_{N}m` on every flush that actually awarded Bucks.
  - **Gamestats compatibility**: added `voice_time` to `GamblingAudit._NON_GAMBLING_KEYS`, and updated `_summarize_audit_entries` to skip all keys in that set. So voice_time audits don't clutter the per-game breakdown or the win-rate denominator. Existing non-gambling keys (bank, shop, pet_shop, etc.) are now also cleanly excluded as a side effect.
  - **Audit command compatibility**: `!audit <id>` does not filter by game key, so voice_time entries are fully lookup-able by ID — direct trail preserved.
  - **Coverage**: `tests/test_casino_extended.py::TestVoiceTimeAuditAndGamestatsFilter` (4 tests).
- [ ] **S11b — Social score telemetry** — DEFERRED. `register_heard_message` awards social score but never currency, so there's no currency gap to audit. Social score is a reputation signal, not a currency, and penalty-side effects (< 1.0 multiplier on low-score users) already flow through the penalty audit system. Leaving as-is.

**Structural / engineering**
- [x] **S14 — Concurrent request exploits** — resolved via architecture. `ServerLeaderboard._lock` serializes every per-user entry write (currency, bank, inventory, cooldowns, game stats). `!daily` goes through `claim_daily` under that lock, dispatch cooldowns verified under that lock in S12b, all `modify_currency` calls take the lock. No action needed.
- [x] **S15 — Balance write race conditions** — same resolution as S14. Two parallel gambling commands settle via serialized `modify_currency` calls, each reading the fresh post-previous-write balance. No lost-update races.
- [x] **S16 — Refund-on-error paths** — agent-verified 2026-04-11. Existing error handlers correctly match the ECONOMY_GODS policy: refund when the bot is at fault (interaction timeout, message edit failure, API crash), loss when the user is at fault (walk-away after seeing first card). The S2/S2b fixes flipping coinflip/high-low/pick-door/mines timeouts to losses are the user-initiated cases; the legitimate bot-error refund paths are untouched. `safe_edit_interaction_message` failure after settlement doesn't leak currency because audit and `record_game_result` are written before the edit attempt.
- [x] **S17 — Audit log gaps** — agent-verified 2026-04-11. The only real gaps were `_apply_daily_challenge_bonus` and `_apply_combo_bonus` (both fixed under S26). All gambling game commands call `_record_audited_transaction` alongside `modify_currency`. Stock/crypto/commodity operations use a separate `EconomyLedger` by design — intentional separation, not a gap.
- [x] **S18 — Passive/scheduled income** — agent-verified 2026-04-11. Full catalog of scheduled currency mutations: voice time loop (S11 audited), interest task (EconomyLedger audit trail), bond maturity task (EconomyLedger audit trail), stock snapshot task (read-only, no mutation), lottery draw task (audited per winner and loser), enforcement/music loops (no currency mutation). All scheduled currency mutations have trails.

**Manual verification pass (2026-04-11)**
- [x] **S19 — RPG equipment buy/sell loop** — **EXPLOIT FIXED**
  - **Finding**: `cogs/rpg.py:1134` `sell_item` removed equipment from inventory without reverting the permanent stat boost from `modify_rpg_stat` at line 1088. Loop: buy sword (500 Bucks, +2 STR permanent) → sell (200 Bucks refund, inventory empty, stat remains) → buy again (allowed because inventory is empty, +2 STR stacks). Net cost: 300 Bucks per +2 stat, infinite stacking. Tome of Wisdom grinding in particular fed the uncapped `int_trivia_bonus_multiplier` (+5% per 5 INT with no hard cap) into arbitrarily-boosted trivia rewards.
  - **Fix**: `sell_item` now rejects any item with `type == "equipment"` with a clear error message. The RPG shop UI already described equipment as "permanent stat boost, 1 per type" — this enforces that description.
  - **Coverage**: `tests/test_rpg.py::TestRpgShopEquipmentNotSellable` (3 tests) — equipment set sanity check, sell rejection path (asserts inventory + balance + `modify_inventory` untouched), usable-item sell still works.
- [x] **S20 — Hot Streak bonus** — **verified clean**. Flat 250 Bucks every 20 wins within 10 minutes + 10-minute cooldown after firing. Max rate ~1500/hour. Flat bonus (not a multiplier) means bet size doesn't scale it. Not a farming vector. Minor note: `hot_streak_bonus` isn't in `_NON_GAMBLING_KEYS` so it appears in gamestats as "other" — cosmetic only.
- [x] **S21 — Main `SHOP_ITEMS`** — **verified clean**. No `!shop sell` path exists — all items (VIP, rename tokens, crew, pet eggs, pet equipment, timeouts, anon msg) are purchase-only. No buy-sell arbitrage possible.
- [x] **S22 — Bank interest** — **verified, kept as-is.** `BANK_INTEREST_CAP = 100_000`/day hard cap bounds interest income regardless of deposit size. Max passive earnings ~36.5M/year per user. ECONOMY_GODS confirmed 2026-04-11: the current cap is intentional and should stay. `utils/constants.py:32-37`.

- [x] **S25 — Lottery donate pay-to-win guard** — implemented 2026-04-11
  - **Finding**: `cogs/leaderboard.py:4247` `!donate` command adds Bucks to the current lottery pot with no check on whether the donor holds tickets in that draw. A user could buy tickets, donate aggressively, then compete for a pot they inflated themselves. No guaranteed profit (still 1/30 roll + competing tickets) but a pay-to-win dynamic.
  - **Fix**: `!donate` now rejects with a clear error when the donor holds any ticket in the current draw. The error points at `!tip` as the peer-to-peer alternative.
  - **Whale-capture** (uncapped principal on bonds / lottery ticket whales): intentionally **left unchanged** per ECONOMY_GODS call — realistic economies don't cap investment.

- [x] **S26 — Daily challenge bonus & combo bonus audit gaps** — implemented 2026-04-11
  - **Finding**: `cogs/casino.py:338` `_apply_daily_challenge_bonus` and `cogs/casino.py:370` `_apply_combo_bonus` both called `modify_currency` to credit bonus Bucks but never called `_record_audited_transaction`. The bonuses were real currency but invisible to the audit log, gamestats, and any replay forensics.
  - **Fix**: both now write audit rows with `game_key="daily_challenge_bonus"` and `"combo_bonus"`. Both keys added to `_NON_GAMBLING_KEYS` in `utils/GamblingAudit.py` so they're excluded from house profit calculation and from the gamestats per-game breakdown (they're bonuses, not game rounds). Audit failures are logged but never break the bonus path.
  - Not a farming exploit — purely a telemetry gap. Included in this sweep for completeness.
- [x] **S23 — Bond yields reduced** — implemented 2026-04-11
  - **Finding**: `cogs/economy.py:708` `bond_cmd` accepts any positive principal up to bank balance with no per-bond cap. At the previous yields (5% / 10% / 20% for short / medium / long), short bonds compounded at ~5% daily against unlimited capital — the second-biggest farming vector after the RPG multiplier.
  - **Decision**: ECONOMY_GODS opposed capping investment principal on realism grounds — real economies don't cap investment size — so the fix has to come from the yield rates themselves. Drops are gentler than the initial proposal and preserve the scaling-up pattern for longer lock-ups.
  - **Fix**: `utils/constants.py:40` `BOND_TYPES` yields dropped from `5 / 10 / 20` to `2 / 6 / 15`. Daily-equivalent rates are now all close to 2% per day (short 2.00%, medium 1.96%, long 2.01%), so longer lock-ups still give the best total return but the compounding slope is roughly half what it was. Display strings updated to match.
  - **Tradeoff accepted**: bonds are still a positive-EV product by design and a patient compounding player can still grow indefinitely. Reducing the yield without capping principal buys time; a future decision could add a per-user daily bond yield cap analogous to `BANK_INTEREST_CAP` if farming persists post-reset.
  - **Coverage**: `tests/test_casino_extended.py::TestBondYieldsReduced` (3 tests) — pins the three new yield values, asserts longer lock-ups still reward commitment, and adds a 2.5% daily-rate soft ceiling check any future bond tier must pass.
- [x] **S24 — Stock / crypto / commodity trading** — **DEFERRED AS INTENDED.** ECONOMY_GODS decision 2026-04-11: investment caps are off the table on realism grounds. Market prices are pulled from `yfinance` / CoinGecko, so players can only profit by timing real-world moves — no in-game farming vector. Left as-is.

## Resume prompt

> Resume work on `docs/BALANCE_PLAN.md` Phase 2. The bet-cap direction (#1/#3/#6/#7) is rejected and marked as such. The current task is the sweep checklist S1–S18 plus the eventual `!reseteconomy` command.
>
> **Do NOT implement `!reseteconomy` until every S-item is either checked off or explicitly deferred.** The reset is only effective if there are no remaining farming vectors.
>
> When picking up a sweep item: investigate the area, document findings in this doc as sub-items under the relevant S-item, propose a minimal fix, implement with pytest coverage, tick the box. Do not bundle unrelated S-items.
>
> For the eventual reset command: verify the "what gets zeroed" / "preserved" lists with Alex before writing code. The confirmation flow must be two-step (not one-step) and the guard must check the `ECONOMY_GODS` constant in `utils/constants.py`, not an inline literal.
>
> Git policy: commit liberally, never push to remote, never touch `main.py`.

## Trivia streak design (#4) — confirmed

### Root cause

`cogs/trivia.py:399-405` — the 5-streak bonus fires **every** time `current_streak >= 5`, not only at exactly 5. So a full 10-streak currently pays the 5-bonus five times (at streaks 5, 6, 7, 8, 9) plus the 10-bonus once. That's `5 × 1000 + 5000 = 10,000` Bucks per 10-streak, not the 5000 the numbers imply. This is a real bug, not just a farming target — casual hot-roll players are getting double the intended payout.

### Fix

1. **5-streak bonus fires exactly once**, at `current_streak == 5` (not `>= 5`).
2. **10-streak bonus fires at `current_streak == 10`**, then resets the streak counter to 0.
3. **After the 10-bonus pays out, the user enters a 10-minute streak cooldown.**
   - New constant: `TRIVIA_STREAK_COOLDOWN_SECONDS = 600` in `utils/ServerLeaderboard.py`.
   - New per-cog dict `_trivia_streak_cooldowns: dict[int, float]` mapping user_id → cooldown-end timestamp. Initialized alongside `_trivia_streaks` in `Trivia.__init__`.
4. **During cooldown**: the user can still answer questions and earn base rewards; their streak counter still increments and is displayed in the embed; but no streak bonus pays out when they hit 5 or 10. The embed shows remaining cooldown time, e.g. `🔥 Streak: 5/10 — on cooldown, no bonus (7:42 left)`.
5. **Cooldown expiring mid-streak re-enables bonuses immediately** (option A from the discussion). If the user is at streak 7 when the 10-min cooldown ends, the next 10-bonus becomes payable at exactly 10.
6. **If the user hits 10 while still on cooldown**, the streak still resets to 0 (round is "complete"), but no bonus pays and the cooldown is **not** refreshed — it continues counting down from its original end time.

### Post-fix earning rate estimate

Max farm rate after fix: one full 10-streak cycle ≈ 10 questions × 15s + 10 min cooldown ≈ 12.5 min, earning `(10 × base reward) + 1000 + 5000 ≈ 8000-9500` Bucks. Upper bound ~45K Bucks/hour, down from ~288K/hour today. The bug fix alone accounts for most of the reduction.

### Test changes

`tests/test_trivia.py::TestStreakTracking` — update to assert the new semantics: bonus fires only at exactly 5 and exactly 10, streak resets to 0 on 10, cooldown dict is set on 10-bonus payout, cooldown blocks bonus but not streak increment.
