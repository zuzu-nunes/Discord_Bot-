# utils/constants.py
# Centralized constants shared across multiple cogs or representing
# configuration-like values that someone might want to tweak.

# ---------------------------------------------------------------------------
# Discord UI View timeouts (seconds)
# ---------------------------------------------------------------------------
# Standard timeout for simple interactive game views (blackjack, craps, etc.)
VIEW_TIMEOUT_SHORT = 60.0
# Extended timeout for multi-step views (help menus, dispatch, RPG, etc.)
VIEW_TIMEOUT_MEDIUM = 120.0
# Long timeout for views that may take a while (queue browsing, mines, etc.)
VIEW_TIMEOUT_LONG = 300.0

# ---------------------------------------------------------------------------
# Progress bar display
# ---------------------------------------------------------------------------
# Default width (in characters) for ASCII progress bars used across cogs.
DEFAULT_PROGRESS_BAR_LENGTH = 20

# ---------------------------------------------------------------------------
# Lottery defaults
# ---------------------------------------------------------------------------
LOTTERY_INITIAL_POT = 1000
LOTTERY_DAILY_INJECTION = 500000  # Bucks injected into the pot every draw

# Quick Pick width. The number space is 10**DIGITS, and an exact match is the
# jackpot — so this single number decides how much it costs to BUY the jackpot
# outright by covering every combination.
#
# It was 5 (100,000 combinations). Because Quick Picks inside one purchase are
# drawn WITHOUT replacement, a single 100,000-ticket order was the whole space
# and therefore a guaranteed win — and the 10x `lotto_boost` bought that
# coverage for a tenth of the price, ~1M Bucks against a 21M pot. At 7 digits
# full coverage is 10,000,000 tickets (a billion Bucks), and the per-draw cap
# below makes it unreachable regardless. Widen, never narrow.
LOTTERY_DIGITS = 7
LOTTERY_NUMBER_SPACE = 10 ** LOTTERY_DIGITS

# Hard ceiling on how many tickets ONE player can hold in a single draw, across
# every purchase and both buy paths (`!buyticket` and the Activity), counted
# AFTER the 10x boost multiplier. This is the actual defence: no matter how
# rich you are, you cannot buy your way to a certain jackpot — 1,000 tickets is
# 0.01% of the number space. The old `LOTTERY_MAX_TICKETS_PER_PURCHASE = 100`
# that lived here was never referenced by anything.
LOTTERY_MAX_TICKETS_PER_DRAW = 1000

# NOTE: the legacy `LOTTERY_WIN_ROLL_RANGE = 30` (a 1-in-N jackpot gate) was
# removed. The draw has used a real digit match since the 2026-06 overhaul,
# but the display code kept multiplying by 1/30 — telling a single-ticket
# holder they had a 3.333% shot at odds that are actually 1 in the number space.
# Odds live in `cogs.lottery.jackpot_chance` / `LOTTERY_NUMBER_SPACE` now.

# Consolation prizes: a real number is drawn every night and each ticket wins a
# house-funded prize based on how many TRAILING digits match (suffix match).
# depth → total-return multiplier of the ticket price. Depths 1-4 are unchanged
# from the 5-digit era on purpose — they carry almost all of the consolation EV
# (25.65 Bucks per 100-Buck ticket), so keeping them fixed keeps the everyday
# feel of the game identical. Depths 5-6 continue the progression and exist
# only because the number is wider now; depth 7 is the exact match, i.e. the
# jackpot, and is never in this table.
LOTTERY_CONSOLATION_PRIZES = {1: 2, 2: 5, 3: 25, 4: 100, 5: 500, 6: 2500}

# Must-be-won: the next draw is forced to pay out the jackpot after this many
# consecutive nights with no jackpot winner. If there's no exact match the pot
# rolls DOWN to the deepest partial-match tier that has holders (or, if nobody
# matched even one digit, splits among everyone who played). Triggering purely
# on the rollover count keeps the cadence predictable regardless of how fast
# ticket sales grow the pot.
#
# At a 10,000,000 number space an organic jackpot is a ~1-in-10M shot, so this
# is not a safety net — it IS how the pot pays out, and this number is the real
# payout frequency. Lowered 14 → 10 for that reason.
LOTTERY_MUST_WIN_ROLLOVERS = 10

# ---------------------------------------------------------------------------
# Banking & Economy system
# ---------------------------------------------------------------------------
BANK_INTEREST_RATE = 0.006         # 0.6% daily fallback (≈ 4.2% weekly equivalent)
BANK_INTEREST_CAP = 100_000        # Max interest payout per user per day
BANK_INTEREST_HOUR = 8             # Hour (local host time) when interest is paid
BANK_INTEREST_MINUTE = 0
BANK_MIN_DEPOSIT = 1               # Minimum deposit amount (lowered from 100, 2026-06-06)
BANK_WITHDRAWAL_COOLDOWN = 300     # 5 minute cooldown between withdrawals

# Bond configuration
# Yields adjusted 2026-04-11 per BALANCE_PLAN S23 — previous rates (5/10/20)
# allowed unbounded compounding against arbitrary principal, making bonds the
# primary remaining farm vector after the RPG multiplier kill. New rates keep
# daily yields close to 2% across all three types so the longer-term lock-up
# is still rewarded on total return (2% / 6% / 15%), but the compounding
# slope is ~half what it was.
BOND_TYPES = {
    "short":  {"duration_days": 1, "yield_rate": 0.02, "display": "Short-Term (1 day, 2%)"},
    "medium": {"duration_days": 3, "yield_rate": 0.06, "display": "Medium-Term (3 days, 6%)"},
    "long":   {"duration_days": 7, "yield_rate": 0.15, "display": "Long-Term (7 days, 15%)"},
}
BOND_EARLY_WITHDRAWAL_PENALTY = 0.50   # Forfeit 50% of earned interest on early cash-out
BOND_MAX_ACTIVE_PER_USER = 5           # Max active bonds per player

# Stock configuration
STOCK_MAX_POSITIONS_PER_USER = 25      # Max active stock positions per player
STOCK_PRICE_CACHE_SECONDS = 300        # Cache stock prices for 5 min to reduce API calls
STOCK_SNAPSHOT_INTERVAL_HOURS = 6      # How often to snapshot portfolio values for gain tracking

# Cryptocurrency configuration (CoinGecko API — free, no key)
CRYPTO_COINS: dict[str, dict[str, str]] = {
    "bitcoin":   {"symbol": "BTC",  "name": "Bitcoin"},
    "ethereum":  {"symbol": "ETH",  "name": "Ethereum"},
    "dogecoin":  {"symbol": "DOGE", "name": "Dogecoin"},
    "solana":    {"symbol": "SOL",  "name": "Solana"},
    "cardano":   {"symbol": "ADA",  "name": "Cardano"},
    "litecoin":  {"symbol": "LTC",  "name": "Litecoin"},
    "polkadot":  {"symbol": "DOT",  "name": "Polkadot"},
    "chainlink": {"symbol": "LINK", "name": "Chainlink"},
}
CRYPTO_MAX_POSITIONS_PER_USER = 15
CRYPTO_PRICE_CACHE_SECONDS = 300        # Cache crypto prices for 5 min

# Commodity / metals configuration (yfinance futures tickers)
COMMODITY_ASSETS: dict[str, dict[str, str]] = {
    # Metals
    "gold":       {"ticker": "GC=F", "name": "Gold",         "category": "metal"},
    "silver":     {"ticker": "SI=F", "name": "Silver",       "category": "metal"},
    "platinum":   {"ticker": "PL=F", "name": "Platinum",     "category": "metal"},
    "palladium":  {"ticker": "PA=F", "name": "Palladium",    "category": "metal"},
    "copper":     {"ticker": "HG=F", "name": "Copper",       "category": "metal"},
    # Energy
    "oil":        {"ticker": "CL=F", "name": "Crude Oil",    "category": "energy"},
    "natgas":     {"ticker": "NG=F", "name": "Natural Gas",  "category": "energy"},
    "gasoline":   {"ticker": "RB=F", "name": "Gasoline",     "category": "energy"},
    "heatoil":    {"ticker": "HO=F", "name": "Heating Oil",  "category": "energy"},
    # Agriculture
    "corn":       {"ticker": "ZC=F", "name": "Corn",         "category": "agriculture"},
    "wheat":      {"ticker": "ZW=F", "name": "Wheat",        "category": "agriculture"},
    "soybeans":   {"ticker": "ZS=F", "name": "Soybeans",     "category": "agriculture"},
    "coffee":     {"ticker": "KC=F", "name": "Coffee",       "category": "agriculture"},
    "sugar":      {"ticker": "SB=F", "name": "Sugar",        "category": "agriculture"},
    "cocoa":      {"ticker": "CC=F", "name": "Cocoa",        "category": "agriculture"},
    "cotton":     {"ticker": "CT=F", "name": "Cotton",       "category": "agriculture"},
    "lumber":     {"ticker": "LBS=F", "name": "Lumber",      "category": "agriculture"},
    "oats":       {"ticker": "ZO=F", "name": "Oats",         "category": "agriculture"},
    "rice":       {"ticker": "ZR=F", "name": "Rice",         "category": "agriculture"},
    # Livestock
    "cattle":     {"ticker": "LE=F", "name": "Live Cattle",  "category": "livestock"},
    "hogs":       {"ticker": "HE=F", "name": "Lean Hogs",    "category": "livestock"},
}
COMMODITY_MAX_POSITIONS_PER_USER = 15

# Index fund configuration (curated ETFs via yfinance)
INDEX_FUNDS: dict[str, dict[str, str]] = {
    "spy":  {"ticker": "SPY",  "name": "S&P 500"},
    "qqq":  {"ticker": "QQQ",  "name": "Nasdaq 100"},
    "dia":  {"ticker": "DIA",  "name": "Dow Jones"},
    "iwm":  {"ticker": "IWM",  "name": "Russell 2000"},
    "vti":  {"ticker": "VTI",  "name": "Total US Market"},
    "vxus": {"ticker": "VXUS", "name": "International"},
}
INDEX_MAX_POSITIONS_PER_USER = 10

# ---------------------------------------------------------------------------
# Update & Reboot
# ---------------------------------------------------------------------------
UPDATE_REBOOT_EXIT_CODE = 42           # Exit code that signals Docker to restart after update

# ---------------------------------------------------------------------------
# Channel & Admin configuration (defaults — config.json overrides at runtime)
# ---------------------------------------------------------------------------
DEFAULT_ALLOWED_TEXT_CHANNEL_IDS: list[int] = [
    # Add the numeric IDs of the text channels the bot may respond in.
    # Leave empty to allow every channel. Runtime edits: `!config addchannel <id>`
    # / `!config removechannel <id>` (persisted to data/config.json).
]

# High Roller Club — gambling-only channels with 500K minimum bet
DEFAULT_HIGH_ROLLER_CHANNEL_IDS: list[int] = [
    # Optional: channel IDs where only high-stakes bets are allowed.
]
HIGH_ROLLER_MIN_BET = 500_000

DEFAULT_ADMIN_USER_IDS: list[int] = [
    # Add your own Discord user ID here (Settings > Advanced > Developer Mode,
    # then right-click your name > Copy User ID). Or run `!config addadmin <id>`.
]

# ---------------------------------------------------------------------------
# Economy reset
# ---------------------------------------------------------------------------
# Only users in this set can run `!reseteconomy`, the nuclear option that
# zeros out every balance, bank deposit, investment, audit row, per-game
# stat, pet, and in-memory cooldown. See docs/BALANCE_PLAN.md Phase 2 for
# the full wipe / preserve spec. This is deliberately narrower than the
# normal admin list and changing membership requires the same reverence
# as merging a database migration.
ECONOMY_GODS = frozenset({
    123456789012345678,  # <-- REPLACE with your Discord user ID
})

# ---------------------------------------------------------------------------
# Wavelength (Discord Activity) voice integration
# ---------------------------------------------------------------------------
# Category that hosts the temporary team voice channels created for team-mode
# Wavelength matches. Channels are created on round start and removed when the
# table empties (occupants are moved back where they came from first).
WAVELENGTH_VOICE_CATEGORY_ID = 0  # <-- set to a voice-category ID in your server (0 = disabled)
# Seconds the Psychic gets to write a clue before the round is skipped.
WAVELENGTH_CLUE_SECONDS = 120
# Seconds the guessers get to lock in once the clue is out, before the round is
# force-resolved (anyone who didn't guess scores 0) so a staller can't freeze it.
WAVELENGTH_GUESS_SECONDS = 180
# Seconds a Codenames spymaster gets to give a clue before their turn is skipped
# (so a player "thinking" forever can't stall the whole table).
CODENAMES_CLUE_SECONDS = 180
