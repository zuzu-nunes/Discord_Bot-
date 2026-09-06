# Economy System — Bank, Bonds, Stocks, Crypto, Commodities & Index Funds

Reference for the banking and investment features in `cogs/economy.py`
backed by `utils/EconomyLedger.py`. All data lives in `data/economy.json`.

## Data Model

```
economy.json → { schema_version: 1, data: { accounts: {}, transactions: [], portfolio_snapshots: {} } }

accounts[user_id] = {
  bank_balance:        int,
  last_interest_time:  float (unix),
  last_withdrawal_time: float (unix),
  bonds:        [ { bond_id, type, amount, purchase_time, maturity_time, yield_rate, status } ],
  stocks:       [ { position_id, ticker, shares, buy_price, buy_time } ],
  crypto:       [ { position_id, coin_id, symbol, units, buy_price_usd, buy_cost_bucks, buy_time } ],
  commodities:  [ { position_id, ticker, display_name, category, units, buy_price_usd, buy_cost_bucks, buy_time } ],
  index_funds:  [ { position_id, ticker, fund_name, shares, buy_price, buy_time } ]
}

transactions[] = { tx_id, user_id, tx_type, amount, details, timestamp, timestamp_unix,
                   # Enriched fields (present on newer transactions):
                   cost_basis?, pnl?,              # *_sell transactions
                   principal?, interest_earned?,    # bond_maturity / bond_early_cash
                   penalty? }                      # bond_early_cash

portfolio_snapshots[user_id][date_str] = {
  total_value: int, cost_basis: int,
  positions: [ { ticker, shares/units, value, cost, type, price_unavailable? } ],
  timestamp: float
}
```

Transaction types: `deposit`, `withdrawal`, `interest`, `bond_purchase`,
`bond_maturity`, `bond_early_cash`, `stock_buy`, `stock_sell`,
`crypto_buy`, `crypto_sell`, `commodity_buy`, `commodity_sell`,
`index_buy`, `index_sell`.

## Bank Accounts

| Constant | Value | Notes |
|----------|-------|-------|
| `BANK_INTEREST_RATE` | 0.006 (0.6%) | Daily fallback when T-bill unavailable |
| `BANK_INTEREST_CAP` | 10,000 | Max Bucks earned per interest tick |
| `BANK_MIN_DEPOSIT` | 1 | Lowered from 100 (2026-06-06) |
| `BANK_WITHDRAWAL_COOLDOWN` | 300s | 5-minute cooldown between withdrawals |

**Interest** is paid once daily at 08:00 local host time by the `interest_task`
background loop. The rate is the US Treasury 13-week bill (^IRX via yfinance),
treated as a **weekly** rate for game-paced returns (`rate / 100 / 7`). This
gives a ~52x boost over a literal annual conversion while still tracking
real-world rate movements. The ^IRX value is cached for 24 hours. If the fetch
fails, the fallback constant is used as a **daily** rate.

Formula: `interest = min(int(bank_balance * daily_rate), BANK_INTEREST_CAP)`

Commands: `!deposit`/`!dep`, `!withdraw`/`!wd`, `!bank`/`!bankbalance`.

## Bonds

| Type | Duration | Yield |
|------|----------|-------|
| Short | 1 day | 5% |
| Medium | 3 days | 10% |
| Long | 7 days | 20% |

- Max 5 active bonds per user.
- Purchased from bank balance (not wallet).
- `bond_maturity_task` runs every hour, auto-matures bonds past their
  `maturity_time`, and credits `amount + int(amount * yield_rate)` to bank.
- Early cash-out (`!cashbond <id>`) applies a **50% penalty** on the
  pro-rated interest earned so far.

Commands: `!bond <type> <amount>`, `!bonds`/`!mybonds`, `!cashbond`/`!cb`.

## Stocks

| Constant | Value |
|----------|-------|
| Max positions | 25 per user |
| Price cache TTL | 5 minutes |
| Fetch timeout | 15 seconds |
| Snapshot interval | 6 hours |

- Prices come from yfinance (`Ticker.fast_info.last_price`).
- Buy/sell operates on bank balance (not wallet).
- P&L = `int(shares * current_price) - int(shares * buy_price)`.

Commands: `!stock buy <ticker> <shares>`, `!stock sell <position_id>`,
`!stock check [ticker]`.

## Cryptocurrency

| Constant | Value |
|----------|-------|
| Max positions | 15 per user |
| Price cache TTL | 5 minutes |
| API | CoinGecko free (no key) |

Available coins: Bitcoin (BTC), Ethereum (ETH), Dogecoin (DOGE), Solana (SOL),
Cardano (ADA), Litecoin (LTC), Polkadot (DOT), Chainlink (LINK).

- Prices from CoinGecko `simple/price` endpoint.
- 1 USD = 1 Buck conversion. Fractional purchases allowed.
- Buy/sell uses bank balance. Volatility warning shown on purchase.
- Lookup by coin ID (`bitcoin`) or symbol (`btc`).

Commands: `!crypto buy <coin> <amount>`, `!crypto sell <position_id>`,
`!crypto check [coin]`, `!crypto list`.

## Commodities & Metals

| Constant | Value |
|----------|-------|
| Max positions | 15 per user |
| Price source | yfinance futures tickers |

Available assets: Gold (GC=F), Silver (SI=F), Platinum (PL=F), Copper (HG=F),
Crude Oil (CL=F), Natural Gas (NG=F), Corn (ZC=F), Wheat (ZW=F).

- 1 USD = 1 Buck conversion. Fractional purchases allowed.
- Buy/sell uses bank balance.

Commands: `!commodity buy <asset> <amount>`, `!commodity sell <position_id>`,
`!commodity check [asset]`, `!commodity list`.
Aliases: `!comm`, `!metal`.

## Index Funds

| Constant | Value |
|----------|-------|
| Max positions | 10 per user |
| Price source | yfinance |

Available funds: SPY (S&P 500), QQQ (Nasdaq 100), DIA (Dow Jones),
IWM (Russell 2000), VTI (Total US Market), VXUS (International).

- Stored separately from stocks (don't count against 25-position stock cap).
- Buy/sell uses bank balance. Whole shares only.
- Lookup by fund key (`spy`) or ticker (`SPY`).

Commands: `!index buy <fund> <shares>`, `!index sell <position_id>`,
`!index check`, `!index list`.

## Portfolio & Gains

| Command | Shows |
|---------|-------|
| `!bank` | Wallet, bank balance, interest rate, all asset summaries |
| `!portfolio` / `!bank portfolio` | Unified portfolio with live P&L per position |
| `!gains` / `!earnings` / `!pnl` | Investment gains across all asset classes |
| `!banktx` | Last 15 transactions |
| `!bankaudit <tx_id>` | Single transaction detail |
| `!bankstats` (admin) | Aggregate economy totals |

### `!gains` sections

1. **Bank Interest** — earned today, 7d, 31d
2. **Bonds** — active progress + realized gains
3. **Stocks** — unrealized P&L, daily change, realized gains
4. **Crypto** — unrealized P&L, realized gains
5. **Commodities** — unrealized P&L, realized gains
6. **Index Funds** — unrealized P&L, realized gains

Footer: grand total of all gains (31d, incl. unrealized).

## Background Tasks

| Task | Interval | Purpose |
|------|----------|---------|
| `interest_task` | 24h (waits until 08:00) | Pay daily interest to all depositors |
| `bond_maturity_task` | 1h | Auto-mature bonds past maturity_time |
| `stock_snapshot_task` | 6h + on startup | Snapshot all investment values (stocks, crypto, commodities, index funds) |
| Transaction purge | On-demand, max 1/hour | Delete transactions older than 31 days |

## Game Key

All investment commands (crypto, commodities, index funds) are gated by the
`"investments"` game key in `KNOWN_GAMES`. Stocks and banking use the existing
`"bank"` key.

## Gaps / Known Limitations

- **Bond maturity notifications** — bonds mature silently; users discover
  maturity only when they run `!bonds` or `!bank`.
- **Old transactions lack enriched fields** — transactions recorded before the
  enrichment change will contribute 0 to realized gain sums. These rotate out
  within 31 days (TX_RETENTION_DAYS).
- **Commodity expiry** — real futures contracts expire but bot commodities are
  currently perpetual positions. Expiry system may be added later.
