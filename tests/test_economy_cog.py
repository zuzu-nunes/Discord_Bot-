"""Tests for cogs/economy.py — interest rate logic, price fetchers, and cog helpers."""

import time
from unittest.mock import AsyncMock, patch, MagicMock

import pytest

from cogs.economy import (
    get_effective_daily_interest_rate,
    _INTEREST_RATE_CACHE,
    _crypto_cache,
    _fetch_crypto_price,
    _fetch_crypto_prices_bulk,
)
from utils.constants import BANK_INTEREST_RATE


# ---------------------------------------------------------------------------
# Interest rate calculation
# ---------------------------------------------------------------------------

class TestInterestRateCalculation:
    """Verify that the weekly-rate conversion works correctly."""

    def setup_method(self):
        _INTEREST_RATE_CACHE.clear()

    def test_fallback_when_no_cache(self):
        """With no cached rate, should return the constant fallback."""
        rate = get_effective_daily_interest_rate()
        assert rate == BANK_INTEREST_RATE

    def test_real_rate_converted_weekly_to_daily(self):
        """Cached T-bill rate should be treated as weekly, divided by 7."""
        # Simulate a 4.2% annual T-bill rate cached
        _INTEREST_RATE_CACHE["rate"] = (4.2, time.time())
        rate = get_effective_daily_interest_rate()
        expected = 4.2 / 100.0 / 7.0  # 0.006 = 0.6%/day
        assert abs(rate - expected) < 1e-10

    def test_rate_gives_meaningful_interest(self):
        """At 4.2% weekly, 100k balance should earn ~600/day."""
        _INTEREST_RATE_CACHE["rate"] = (4.2, time.time())
        rate = get_effective_daily_interest_rate()
        interest = int(100_000 * rate)
        assert 590 <= interest <= 610

    def test_rate_hits_cap_at_large_balance(self):
        """At 4.2% weekly, a very large balance should exceed the 100k cap."""
        from utils.constants import BANK_INTEREST_CAP
        _INTEREST_RATE_CACHE["rate"] = (4.2, time.time())
        rate = get_effective_daily_interest_rate()
        raw_interest = int(20_000_000 * rate)
        capped = min(raw_interest, BANK_INTEREST_CAP)
        assert capped == BANK_INTEREST_CAP
        assert raw_interest > BANK_INTEREST_CAP

    def test_different_real_rates(self):
        """Verify calculation with different T-bill rates."""
        for annual_pct, expected_daily in [
            (3.0, 3.0 / 100.0 / 7.0),
            (5.0, 5.0 / 100.0 / 7.0),
            (1.5, 1.5 / 100.0 / 7.0),
        ]:
            _INTEREST_RATE_CACHE["rate"] = (annual_pct, time.time())
            assert abs(get_effective_daily_interest_rate() - expected_daily) < 1e-10


# ---------------------------------------------------------------------------
# CoinGecko price fetcher
# ---------------------------------------------------------------------------

class TestCryptoPriceFetcher:

    def setup_method(self):
        _crypto_cache.clear()

    async def test_returns_cached_price(self):
        """If a price is cached and fresh, return it without API call."""
        _crypto_cache["bitcoin"] = (65000.0, time.time())
        price = await _fetch_crypto_price("bitcoin")
        assert price == 65000.0

    async def test_cache_expired_triggers_fetch(self):
        """Expired cache should trigger a new fetch."""
        _crypto_cache["bitcoin"] = (65000.0, time.time() - 600)  # 10 min old

        mock_response = AsyncMock()
        mock_response.status = 200
        mock_response.json = AsyncMock(return_value={"bitcoin": {"usd": 68000.0}})
        mock_response.__aenter__ = AsyncMock(return_value=mock_response)
        mock_response.__aexit__ = AsyncMock(return_value=False)

        mock_session = AsyncMock()
        mock_session.get = MagicMock(return_value=mock_response)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)

        with patch("cogs.economy.aiohttp.ClientSession", return_value=mock_session):
            price = await _fetch_crypto_price("bitcoin")

        assert price == 68000.0
        assert _crypto_cache["bitcoin"][0] == 68000.0

    async def test_api_failure_returns_none(self):
        """If the API fails entirely, return None."""
        mock_session = AsyncMock()
        mock_session.__aenter__ = AsyncMock(side_effect=Exception("Connection error"))
        mock_session.__aexit__ = AsyncMock(return_value=False)

        with patch("cogs.economy.aiohttp.ClientSession", return_value=mock_session):
            price = await _fetch_crypto_price("bitcoin")

        assert price is None

    async def test_bulk_fetch_uses_cache(self):
        """Bulk fetch should return cached prices without API call for fresh entries."""
        _crypto_cache["bitcoin"] = (65000.0, time.time())
        _crypto_cache["ethereum"] = (3500.0, time.time())

        result = await _fetch_crypto_prices_bulk(["bitcoin", "ethereum"])
        assert result["bitcoin"] == 65000.0
        assert result["ethereum"] == 3500.0

    async def test_bulk_fetch_mixed_cache(self):
        """Bulk fetch with some cached, some needing fetch."""
        _crypto_cache["bitcoin"] = (65000.0, time.time())

        mock_response = AsyncMock()
        mock_response.status = 200
        mock_response.json = AsyncMock(return_value={"ethereum": {"usd": 3500.0}})
        mock_response.__aenter__ = AsyncMock(return_value=mock_response)
        mock_response.__aexit__ = AsyncMock(return_value=False)

        mock_session = AsyncMock()
        mock_session.get = MagicMock(return_value=mock_response)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)

        with patch("cogs.economy.aiohttp.ClientSession", return_value=mock_session):
            result = await _fetch_crypto_prices_bulk(["bitcoin", "ethereum"])

        assert result["bitcoin"] == 65000.0
        assert result["ethereum"] == 3500.0


# ---------------------------------------------------------------------------
# Ledger backfill — ensure old accounts get new fields
# ---------------------------------------------------------------------------

class TestAccountBackfill:

    async def test_old_account_gets_new_fields(self, tmp_path):
        """Accounts created before crypto/commodities/index_funds should get backfilled."""
        import json
        data_file = str(tmp_path / "economy.json")

        # Write a legacy account without the new fields
        old_data = {
            "schema_version": 1,
            "data": {
                "accounts": {
                    "123": {
                        "bank_balance": 5000,
                        "last_interest_time": 0.0,
                        "last_withdrawal_time": 0.0,
                        "bonds": [],
                        "stocks": [],
                    }
                },
                "transactions": [],
                "portfolio_snapshots": {},
            },
        }
        with open(data_file, "w") as f:
            json.dump(old_data, f)

        from utils.EconomyLedger import EconomyLedger
        ledger = EconomyLedger(data_file=data_file)

        # Accessing the account should backfill
        balance = ledger.get_bank_balance(123)
        assert balance == 5000

        # New fields should be available
        assert ledger.get_crypto_positions(123) == []
        assert ledger.get_commodity_positions(123) == []
        assert ledger.get_index_fund_positions(123) == []

        # Can buy crypto on old account
        result = await ledger.buy_crypto(123, "bitcoin", "BTC", 0.01, 60000.0, 600)
        assert result["success"] is True
        assert len(ledger.get_crypto_positions(123)) == 1


# ---------------------------------------------------------------------------
# Constants validation
# ---------------------------------------------------------------------------

class TestConstants:

    def test_crypto_coins_have_required_fields(self):
        from utils.constants import CRYPTO_COINS
        for coin_id, info in CRYPTO_COINS.items():
            assert "symbol" in info, f"{coin_id} missing symbol"
            assert "name" in info, f"{coin_id} missing name"
            assert len(info["symbol"]) <= 5, f"{coin_id} symbol too long"

    def test_commodity_assets_have_required_fields(self):
        from utils.constants import COMMODITY_ASSETS
        for key, info in COMMODITY_ASSETS.items():
            assert "ticker" in info, f"{key} missing ticker"
            assert "name" in info, f"{key} missing name"
            assert "category" in info, f"{key} missing category"
            assert info["category"] in ("metal", "energy", "agriculture", "livestock"), f"{key} bad category"

    def test_index_funds_have_required_fields(self):
        from utils.constants import INDEX_FUNDS
        for key, info in INDEX_FUNDS.items():
            assert "ticker" in info, f"{key} missing ticker"
            assert "name" in info, f"{key} missing name"

    def test_stock_cap_increased(self):
        from utils.constants import STOCK_MAX_POSITIONS_PER_USER
        assert STOCK_MAX_POSITIONS_PER_USER == 25

    def test_fallback_rate_updated(self):
        assert BANK_INTEREST_RATE == 0.006
