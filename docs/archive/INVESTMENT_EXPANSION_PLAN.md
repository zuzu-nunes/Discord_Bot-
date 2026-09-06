# Investment Expansion Plan

> **Status:** Planning  
> **Created:** 2026-04-03  
> **Scope:** Enhanced interest rates, cryptocurrency, metals/commodities, new investment types

---

## 1. Overview

Expand the economy system with more engaging interest mechanics and new asset classes (crypto, metals, commodities) while keeping the real-world data link that makes the system unique. The guiding principle: **real data, game-paced returns**.

---

## 2. Interest Rate Overhaul: "Real Rate, Fun Pace"

### Current Problem

| Path | Daily Rate | 100k Balance | 1M Balance |
|------|-----------|-------------|------------|
| Real T-bill (~4.2% annual) | 0.0115% | 11 Bucks/day | 115 Bucks/day |
| Fallback (3% daily constant) | 3.0% | 3,000 Bucks/day | 10,000 (cap) |

The real rate path is ~300x weaker than the fallback. Real rates are cool but produce meaningless payouts.

### Proposed: Annual Rate as Weekly Rate

Take the real annual T-bill rate and treat it as a **weekly** rate instead. This is a ~52x multiplier:

| Real Annual Rate | Weekly (new) | Daily | 100k Balance | 500k Balance | 1M Balance |
|-----------------|-------------|-------|-------------|-------------|------------|
| 3.0% | 3.0%/week | 0.429%/day | 429/day | 2,143/day | 4,286/day |
| 4.2% | 4.2%/week | 0.600%/day | 600/day | 3,000/day | 6,000/day |
| 5.0% | 5.0%/week | 0.714%/day | 714/day | 3,571/day | 7,143/day |

**Why this works:**
- Returns are meaningful but don't trivialize gambling earnings
- The 10,000/day cap still governs large balances (~1.4M–2.3M depending on rate)
- Rate still fluctuates with real-world T-bill — players notice when rates change
- No new API needed — same yfinance T-bill fetch

### Implementation

Change `get_effective_daily_interest_rate()` in `cogs/economy.py`:

```python
# OLD: annual_pct / 100.0 / 365.0  (annual → daily)
# NEW: annual_pct / 100.0 / 7.0    (treat annual as weekly → daily)
```

Update `BANK_INTEREST_RATE` fallback to match the new scale (e.g., `0.006` = 0.6%/day ≈ 4.2% weekly equivalent).

Update all help text, `!currency`, and `!deposit help` to say "weekly" instead of "annual".

### Alternative Considered: Flat Multiplier

Could just multiply the real annual rate by 50x. Same math, less intuitive framing. The "yearly rate as weekly" story is easier for players to grasp and more fun to communicate.

---

## 3. Cryptocurrency Trading

### API: CoinGecko (Free, No Key Required)

**Endpoint:** `https://api.coingecko.com/api/v3/simple/price`

```
GET /api/v3/simple/price?ids=bitcoin,ethereum,dogecoin&vs_currencies=usd
→ {"bitcoin":{"usd":68432.00},"ethereum":{"usd":3521.00},"dogecoin":{"usd":0.1523}}
```

**Rate limits:** 10-30 calls/minute on free tier (generous for a Discord bot).

**Supported coins (initial set):**

| Coin | CoinGecko ID | Display |
|------|-------------|---------|
| Bitcoin | bitcoin | BTC |
| Ethereum | ethereum | ETH |
| Dogecoin | dogecoin | DOGE |
| Solana | solana | SOL |
| Cardano | cardano | ADA |
| Litecoin | litecoin | LTC |
| Polkadot | polkadot | DOT |
| Chainlink | chainlink | LINK |

Can expand later — CoinGecko has thousands of coins.

### Commands

| Command | Description |
|---------|-------------|
| `!crypto buy <coin> <amount_bucks>` | Buy crypto with bank balance (fractional shares OK) |
| `!crypto sell <position_id>` | Sell crypto position at current price |
| `!crypto check [coin]` | Check price of a coin, or view portfolio |
| `!crypto list` | Show available coins and current prices |
| `!crypto help` | Full help text |

### Data Structure

```python
# In EconomyLedger, under account:
"crypto": [
    {
        "position_id": "C-XXXXXXXX",
        "coin_id": "bitcoin",         # CoinGecko ID
        "symbol": "BTC",              # Display ticker
        "units": 0.00145,             # Fractional units owned
        "buy_price_usd": 68432.00,    # USD price at purchase
        "buy_cost_bucks": 5000,       # Bucks spent
        "buy_time": 1712160000.0
    }
]
```

### Bucks-to-USD Conversion

Crypto prices are in USD, economy is in Bucks. Need a conversion rate:

**Proposed: 1 USD = 1 Buck** (simplest, prices are intuitive — "Bitcoin costs 68,432 Bucks")

This means crypto is expensive but that's fine — fractional purchases allow any buy-in amount. The `!crypto buy BTC 500` command buys 500 Bucks worth of BTC.

### Price Caching

Same pattern as stocks — cache for 5 minutes per coin. Use `aiohttp` (already a dependency) since CoinGecko is a REST API (no yfinance wrapper needed).

### Transaction Types

New tx_types for EconomyLedger: `crypto_buy`, `crypto_sell`  
Enriched fields on sell: `cost_basis`, `pnl` (same pattern as stocks)

---

## 4. Metals & Commodities

### API: yfinance (Already Used)

yfinance supports futures tickers for metals and commodities. No new dependency needed.

**Supported assets:**

| Asset | Ticker | Category |
|-------|--------|----------|
| Gold | GC=F | Metal |
| Silver | SI=F | Metal |
| Platinum | PL=F | Metal |
| Copper | HG=F | Metal |
| Crude Oil (WTI) | CL=F | Energy |
| Natural Gas | NG=F | Energy |
| Corn | ZC=F | Agriculture |
| Wheat | ZW=F | Agriculture |

### Commands

| Command | Description |
|---------|-------------|
| `!commodity buy <asset> <amount_bucks>` | Buy commodity with bank balance |
| `!commodity sell <position_id>` | Sell position at current price |
| `!commodity check [asset]` | Check price or view holdings |
| `!commodity list` | Show available commodities and prices |
| `!commodity help` | Full help text |

**Aliases:** `!comm`, `!metal` (for discoverability)

### Data Structure

```python
"commodities": [
    {
        "position_id": "M-XXXXXXXX",
        "ticker": "GC=F",
        "display_name": "Gold",
        "category": "metal",           # metal, energy, agriculture
        "units": 0.025,                # Fractional units
        "buy_price_usd": 2345.60,
        "buy_cost_bucks": 5000,
        "buy_time": 1712160000.0
    }
]
```

### Same Patterns as Crypto

- 1 USD = 1 Buck conversion
- Fractional purchases
- 5-minute price cache (reuse existing `_stock_cache` or parallel `_commodity_cache`)
- Portfolio snapshots include commodity positions
- Transaction types: `commodity_buy`, `commodity_sell`

---

## 5. Index Funds / ETFs (Bonus Asset Class)

Stocks already support buying ETFs (SPY, QQQ, etc.), but there's no guided experience. Add a curated "index fund" shortcut:

| Command | Description |
|---------|-------------|
| `!index buy <fund> <shares>` | Buy shares of a curated index fund |
| `!index sell <position_id>` | Sell index fund position |
| `!index list` | Show available index funds with descriptions |
| `!index help` | Full help text |

**Curated funds:**

| Name | Ticker | Description |
|------|--------|-------------|
| S&P 500 | SPY | Top 500 US companies |
| Nasdaq 100 | QQQ | Top 100 tech-heavy companies |
| Dow Jones | DIA | 30 blue-chip companies |
| Russell 2000 | IWM | Small-cap companies |
| Total Market | VTI | Entire US stock market |
| International | VXUS | Non-US stocks |

**Implementation:** Index funds use the existing stock infrastructure (`_fetch_stock_price` via yfinance) but stored separately as `"index_funds"` in the account. This lets `!gains` break them out distinctly and prevents them from counting against the 25-position stock limit.

---

## 6. Unified Gains & Portfolio View

### Updated `!gains` Command

Add sections for new asset classes:

```
Investment Gains Summary
========================
Interest:   +1,200 (today)  |  +8,400 (7d)  |  +33,600 (31d)
Bonds:      2 active (+3,200 unrealized)  |  +12,000 realized
Stocks:     3 positions (+5,400 unrealized)  |  +8,200 realized
Crypto:     2 positions (-1,200 unrealized)  |  +3,500 realized
Commodities: 1 position (+800 unrealized)   |  +0 realized
Index Funds: 1 position (+2,100 unrealized) |  +0 realized
─────────────────────────────────
Total P&L:  +64,000 (all time realized + unrealized)
```

### Updated `!bank` Command

Show total portfolio value across all asset classes.

### Portfolio Snapshots

Extend the existing snapshot system to include crypto, commodities, and index fund positions. Same 6-hour interval, same 31-day retention.

---

## 7. Audit Integration

All new asset operations must:

1. **EconomyLedger transactions** — record `crypto_buy`, `crypto_sell`, `commodity_buy`, `commodity_sell`, `index_buy`, `index_sell` with enriched fields
2. **GamblingAudit** — only for wallet-touching operations (currently only deposit/withdraw touch wallet; investments use bank balance, so no gambling audit needed)
3. **`!banktx`** — shows all transaction types including new ones
4. **`!bankaudit <tx_id>`** — works for all transaction types with appropriate detail display

---

## 8. Implementation Phases

### Phase A: Interest Rate Overhaul
Smallest change, biggest feel-good impact. Ship first.

### Phase B: Cryptocurrency
New asset class, new API, new commands. Most requested feature type.

### Phase C: Metals & Commodities  
Uses existing yfinance — lower risk. Follows same patterns as crypto.

### Phase D: Index Funds
Lightest lift — wraps existing stock infra with curation layer.

### Phase E: Gains & Polish
Unified portfolio view, help text updates, documentation.

---

## 9. Master Checklist

### Phase A: Interest Rate Overhaul
- [x] Change `get_effective_daily_interest_rate()` to divide by 7 instead of 365
- [x] Update `BANK_INTEREST_RATE` fallback constant to ~0.006 (0.6%/day)
- [x] Update `!deposit help` text — "weekly" framing
- [x] Update `!currency` / `!rates` display — show weekly rate, daily rate
- [x] Update `_economy_embed` in HelpView
- [x] Update `!cmdhelp` output
- [x] Update `docs/ECONOMY_GUIDE.md`
- [x] Write/update tests for new rate calculation
- [x] Verify interest cap still works correctly at new scale

### Phase B: Cryptocurrency
- [x] Add `aiohttp`-based CoinGecko price fetcher with caching in `cogs/economy.py`
- [x] Define `CRYPTO_COINS` mapping (coin_id → symbol/display name) in `utils/constants.py`
- [x] Add `CRYPTO_MAX_POSITIONS_PER_USER` constant
- [x] Add `CRYPTO_PRICE_CACHE_SECONDS` constant
- [x] Add crypto data structure to `EconomyLedger` (account schema, CRUD methods)
- [x] Add `crypto_buy`, `crypto_sell` transaction types to EconomyLedger
- [x] Add enriched fields (cost_basis, pnl) to crypto sell transactions
- [x] Implement `!crypto buy` command (with volatility warning embed)
- [x] Implement `!crypto sell` command
- [x] Implement `!crypto check` command (portfolio + single coin)
- [x] Implement `!crypto list` command
- [x] Implement `!crypto help` subcommand
- [x] Show help text on syntax errors for all crypto subcommands
- [x] Display coin as `SYMBOL (Full Name)` in all embeds (e.g., `BTC (Bitcoin)`)
- [x] Add crypto to `!bank` summary display
- [x] Add crypto to `!gains` breakdown
- [x] Add crypto to `!banktx` / `!bankaudit` display
- [x] Add crypto positions to portfolio snapshot system
- [x] Gate with `_ensure_allowed_channel` and `_check_game_enabled(ctx, "investments")`
- [x] Update `_economy_embed` in HelpView
- [x] Update `!cmdhelp` output
- [x] Update `docs/ECONOMY_GUIDE.md`
- [ ] Write tests for CoinGecko price fetcher (mock responses) — *deferred: requires mocking aiohttp*
- [x] Write tests for crypto buy/sell logic
- [x] Write tests for crypto transaction recording
- [x] Write tests for crypto in gains calculation

### Phase C: Metals & Commodities
- [x] Define `COMMODITY_ASSETS` mapping (key → ticker/display name/category) in `utils/constants.py`
- [x] Add `COMMODITY_MAX_POSITIONS_PER_USER` constant
- [x] Add commodity data structure to `EconomyLedger`
- [x] Add `commodity_buy`, `commodity_sell` transaction types
- [x] Add enriched fields to commodity sell transactions
- [x] Implement `!commodity buy` command
- [x] Implement `!commodity sell` command
- [x] Implement `!commodity check` command
- [x] Implement `!commodity list` command
- [x] Implement `!commodity help` subcommand
- [x] Show help text on syntax errors for all commodity subcommands
- [x] Display asset as `TICKER (Full Name)` in all embeds (e.g., `GC=F (Gold)`)
- [x] Add aliases: `!comm`, `!metal`
- [ ] Implement futures expiry system — *deferred: perpetual positions for now*
- [x] Add commodities to `!bank` summary
- [x] Add commodities to `!gains` breakdown
- [x] Add commodities to `!banktx` / `!bankaudit` display
- [x] Add commodity positions to portfolio snapshot system
- [x] Gate with `_ensure_allowed_channel` and `_check_game_enabled(ctx, "investments")`
- [x] Update `_economy_embed` in HelpView
- [x] Update `!cmdhelp` output
- [x] Update `docs/ECONOMY_GUIDE.md`
- [x] Write tests for commodity buy/sell logic
- [ ] Write tests for commodity expiry logic — *deferred with expiry system*
- [x] Write tests for commodity transaction recording
- [x] Write tests for commodity in gains calculation

### Phase D: Index Funds
- [x] Define `INDEX_FUNDS` mapping (key → ticker/full name/description) in `utils/constants.py`
- [x] Add `INDEX_MAX_POSITIONS_PER_USER` constant
- [x] Add index fund data structure to `EconomyLedger` (separate from stocks)
- [x] Add `index_buy`, `index_sell` transaction types
- [x] Implement `!index buy` command
- [x] Implement `!index sell` command
- [x] Implement `!index list` command
- [x] Implement `!index help` subcommand
- [x] Show help text on syntax errors for all index subcommands
- [x] Display fund as `TICKER (Full Name)` in all embeds (e.g., `SPY (S&P 500)`)
- [x] Add index funds to `!bank` summary
- [x] Add index funds to `!gains` breakdown
- [x] Add index funds to `!banktx` / `!bankaudit` display
- [x] Add index fund positions to portfolio snapshot system
- [x] Gate with `_ensure_allowed_channel` and `_check_game_enabled(ctx, "investments")`
- [x] Update `_economy_embed` in HelpView
- [x] Update `!cmdhelp` output
- [x] Update `docs/ECONOMY_GUIDE.md`
- [x] Write tests for index fund buy/sell logic

### Phase E: Polish & Documentation
- [x] Create shared `_build_portfolio_embed()` helper method used by both `!portfolio` and `!bank portfolio`
- [x] Implement `!portfolio` as a top-level command
- [x] Implement `!bank portfolio` as a subcommand (calls same helper)
- [x] Update `!bank` embed to show total portfolio value across all classes
- [x] Bump `STOCK_MAX_POSITIONS_PER_USER` from 10 → 25
- [ ] Add `TICKER (Full Name)` display format to existing stock buy/sell/check embeds — *deferred: needs yfinance name lookup or static mapping*
- [x] Add `"investments"` game key to `KNOWN_GAMES` in `utils/GameMgmt.py` (single toggle for crypto, commodities, index funds)
- [x] Review all new commands have `help` keyword support
- [x] Review all new commands show help on syntax error
- [x] Verify all new transaction types render correctly in `!banktx` and `!bankaudit`
- [x] Final `docs/ECONOMY_GUIDE.md` update with all new features
- [x] Not needed — Economy Guide covers everything without being too long
- [x] No new cog files — all commands in existing economy.py
- [ ] Update `docs/OPEN_ISSUES.md` — add deferred items
- [x] Full test suite pass (`python -m pytest -q`) — 428 tests passing

---

## 10. Design Decisions (Resolved)

1. **Game key:** All investment types (crypto, commodities, index funds) share a single `"investments"` key in `KNOWN_GAMES`. One toggle for all.

2. **Position limits:** Each asset class has its own limit. Stock cap bumped from 10 → **25**. Crypto, commodities, and index funds each get their own configurable limit.

3. **Crypto volatility:** Show a purchase warning embed on buy (e.g., "Crypto is highly volatile — prices can swing dramatically"). No max position size limit.

4. **Commodity expiry:** Implement futures expiry if feasible (auto-sell at market price on expiry date, notify user). If implementation is too complex, fall back to perpetual positions.

5. **Portfolio command:** Both `!portfolio` (top-level) and `!bank portfolio` (subcommand) work. They share a single helper method to build the portfolio embed, ensuring consistent output.

6. **Display names:** All asset purchase/sale confirmations, portfolio views, and transaction logs show the full name alongside the ticker in the format `TICKER (Full Name)` — e.g., `AAPL (Apple Inc.)`, `BTC (Bitcoin)`, `GC=F (Gold)`. Applies to existing stocks too (fetch display name from yfinance or a static mapping).

---

## Resume Prompt

> **To resume work on this plan, use the following prompt:**
>
> I'm continuing work on the Investment Expansion Plan (`docs/INVESTMENT_EXPANSION_PLAN.md`). The plan adds enhanced interest rates (real T-bill annual rate treated as weekly), cryptocurrency trading (CoinGecko API), metals/commodities (yfinance futures tickers), and index funds to the Discord bot's economy system.
>
> Key files:
> - `docs/INVESTMENT_EXPANSION_PLAN.md` — this plan (checklist, phases, design decisions)
> - `utils/constants.py` — banking/economy constants
> - `utils/EconomyLedger.py` — core banking data layer
> - `cogs/economy.py` — Discord commands, price fetching, interest logic
> - `docs/ECONOMY_GUIDE.md` — economy documentation
>
> Check the checklist in the plan to see what's done and what's next. Each phase (A-E) is independent and should be implemented in order. All new commands need: `_ensure_allowed_channel` gating, `help` keyword support, help-on-syntax-error, audit integration via EconomyLedger transactions, and tests.
