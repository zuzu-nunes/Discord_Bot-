"""Tests for utils/EconomyLedger.py — banking, bonds, stocks, and transaction log."""

import time

import pytest

from utils.EconomyLedger import EconomyLedger


@pytest.fixture
def ledger(tmp_path):
    """Create a fresh EconomyLedger backed by a temp file."""
    data_file = str(tmp_path / "economy.json")
    return EconomyLedger(data_file=data_file)


# ---------------------------------------------------------------------------
# Deposit / Withdraw
# ---------------------------------------------------------------------------

class TestDepositWithdraw:
    async def test_deposit_increases_balance(self, ledger):
        result = await ledger.deposit(1, 500)
        assert result["success"] is True
        assert result["bank_balance"] == 500

    async def test_multiple_deposits_accumulate(self, ledger):
        await ledger.deposit(1, 500)
        result = await ledger.deposit(1, 300)
        assert result["bank_balance"] == 800

    async def test_withdraw_decreases_balance(self, ledger):
        await ledger.deposit(1, 1000)
        result = await ledger.withdraw(1, 400)
        assert result["success"] is True
        assert result["bank_balance"] == 600

    async def test_withdraw_insufficient_funds(self, ledger):
        await ledger.deposit(1, 100)
        result = await ledger.withdraw(1, 500)
        assert result["success"] is False
        assert "Insufficient" in result["reason"]

    async def test_withdraw_exact_balance(self, ledger):
        await ledger.deposit(1, 1000)
        result = await ledger.withdraw(1, 1000)
        assert result["success"] is True
        assert result["bank_balance"] == 0

    async def test_deposit_creates_transaction(self, ledger):
        result = await ledger.deposit(1, 500)
        assert "tx_id" in result
        tx = ledger.find_transaction(result["tx_id"])
        assert tx is not None
        assert tx["tx_type"] == "deposit"
        assert tx["amount"] == 500

    async def test_withdrawal_cooldown(self, ledger):
        await ledger.deposit(1, 1000)
        cd = ledger.check_withdrawal_cooldown(1, 300)
        assert cd["on_cooldown"] is False

        await ledger.set_withdrawal_time(1)
        cd = ledger.check_withdrawal_cooldown(1, 300)
        assert cd["on_cooldown"] is True
        assert cd["remaining"] > 0


# ---------------------------------------------------------------------------
# Interest
# ---------------------------------------------------------------------------

class TestInterest:
    async def test_interest_paid_on_balance(self, ledger):
        await ledger.deposit(1, 10000)
        result = await ledger.pay_interest(1, 0.03, 10000)
        assert result["paid"] == 300  # 3% of 10000
        assert result["new_balance"] == 10300

    async def test_interest_capped(self, ledger):
        await ledger.deposit(1, 1_000_000)
        result = await ledger.pay_interest(1, 0.03, 10000)
        assert result["paid"] == 10000  # capped

    async def test_interest_zero_balance(self, ledger):
        result = await ledger.pay_interest(1, 0.03, 10000)
        assert result["paid"] == 0

    async def test_get_all_depositors(self, ledger):
        await ledger.deposit(1, 100)
        await ledger.deposit(2, 200)
        depositors = ledger.get_all_depositors()
        assert set(depositors) == {1, 2}


# ---------------------------------------------------------------------------
# Bonds
# ---------------------------------------------------------------------------

class TestBonds:
    async def test_purchase_bond_deducts_from_bank(self, ledger):
        await ledger.deposit(1, 5000)
        result = await ledger.purchase_bond(1, "short", 1000, 1, 0.05)
        assert result["success"] is True
        assert result["bank_balance"] == 4000
        assert result["bond_id"].startswith("B-")

    async def test_purchase_bond_insufficient_funds(self, ledger):
        await ledger.deposit(1, 100)
        result = await ledger.purchase_bond(1, "short", 500, 1, 0.05)
        assert result["success"] is False

    async def test_mature_bond_returns_principal_plus_interest(self, ledger):
        await ledger.deposit(1, 5000)
        buy_result = await ledger.purchase_bond(1, "short", 1000, 1, 0.10)
        bond_id = buy_result["bond_id"]

        # Manually set maturity to the past
        async with ledger._lock:
            acct = ledger._get_account(1)
            for b in acct["bonds"]:
                if b["bond_id"] == bond_id:
                    b["maturity_time"] = time.time() - 1
            await ledger._save()

        result = await ledger.mature_bond(1, bond_id)
        assert result["success"] is True
        assert result["payout"] == 1100  # 1000 + 10%
        assert result["interest_earned"] == 100

    async def test_mature_bond_not_yet_mature(self, ledger):
        await ledger.deposit(1, 5000)
        buy_result = await ledger.purchase_bond(1, "short", 1000, 1, 0.05)
        result = await ledger.mature_bond(1, buy_result["bond_id"])
        assert result["success"] is False
        assert "not yet matured" in result["reason"]

    async def test_early_cash_bond_with_penalty(self, ledger):
        await ledger.deposit(1, 5000)
        buy_result = await ledger.purchase_bond(1, "long", 1000, 7, 0.20)
        bond_id = buy_result["bond_id"]

        # Simulate being halfway through
        async with ledger._lock:
            acct = ledger._get_account(1)
            for b in acct["bonds"]:
                if b["bond_id"] == bond_id:
                    b["purchase_time"] = time.time() - (3.5 * 86400)
            await ledger._save()

        result = await ledger.early_cash_bond(1, bond_id, 0.50)
        assert result["success"] is True
        assert result["penalty"] > 0
        assert result["payout"] > 1000  # principal returned plus some interest

    async def test_get_active_bonds(self, ledger):
        await ledger.deposit(1, 10000)
        await ledger.purchase_bond(1, "short", 1000, 1, 0.05)
        await ledger.purchase_bond(1, "medium", 2000, 3, 0.10)
        assert len(ledger.get_active_bonds(1)) == 2

    async def test_get_active_bonds_empty(self, ledger):
        assert ledger.get_active_bonds(99) == []


# ---------------------------------------------------------------------------
# Stocks
# ---------------------------------------------------------------------------

class TestStocks:
    async def test_buy_stock(self, ledger):
        await ledger.deposit(1, 10000)
        result = await ledger.buy_stock(1, "AAPL", 5, 150.00)
        assert result["success"] is True
        assert result["total_cost"] == 750
        assert result["bank_balance"] == 9250

    async def test_buy_stock_insufficient_funds(self, ledger):
        await ledger.deposit(1, 100)
        result = await ledger.buy_stock(1, "AAPL", 5, 150.00)
        assert result["success"] is False

    async def test_sell_stock_profit(self, ledger):
        await ledger.deposit(1, 10000)
        buy = await ledger.buy_stock(1, "AAPL", 10, 100.00)
        result = await ledger.sell_stock(1, buy["position_id"], 120.00)
        assert result["success"] is True
        assert result["proceeds"] == 1200
        assert result["cost_basis"] == 1000
        assert result["pnl"] == 200

    async def test_sell_stock_loss(self, ledger):
        await ledger.deposit(1, 10000)
        buy = await ledger.buy_stock(1, "AAPL", 10, 100.00)
        result = await ledger.sell_stock(1, buy["position_id"], 80.00)
        assert result["pnl"] == -200

    async def test_sell_nonexistent_position(self, ledger):
        result = await ledger.sell_stock(1, "S-NONEXIST", 100.0)
        assert result["success"] is False

    async def test_get_stock_positions(self, ledger):
        await ledger.deposit(1, 50000)
        await ledger.buy_stock(1, "AAPL", 5, 150.0)
        await ledger.buy_stock(1, "TSLA", 3, 200.0)
        positions = ledger.get_stock_positions(1)
        assert len(positions) == 2
        tickers = {p["ticker"] for p in positions}
        assert tickers == {"AAPL", "TSLA"}


# ---------------------------------------------------------------------------
# Transaction log
# ---------------------------------------------------------------------------

class TestTransactionLog:
    async def test_transactions_are_recorded(self, ledger):
        await ledger.deposit(1, 500)
        await ledger.withdraw(1, 200)
        txs = ledger.get_user_transactions(1)
        assert len(txs) == 2
        assert txs[0]["tx_type"] == "deposit"
        assert txs[1]["tx_type"] == "withdrawal"

    async def test_find_transaction_by_id(self, ledger):
        result = await ledger.deposit(1, 500)
        tx = ledger.find_transaction(result["tx_id"])
        assert tx is not None
        assert tx["user_id"] == 1

    async def test_find_nonexistent_transaction(self, ledger):
        assert ledger.find_transaction("NOPE") is None


# ---------------------------------------------------------------------------
# Economy stats
# ---------------------------------------------------------------------------

class TestEconomyStats:
    async def test_stats_reflect_state(self, ledger):
        await ledger.deposit(1, 5000)
        await ledger.deposit(2, 3000)
        await ledger.purchase_bond(1, "short", 1000, 1, 0.05)
        await ledger.buy_stock(2, "AAPL", 5, 100.0)

        stats = ledger.get_economy_stats()
        assert stats["depositor_count"] == 2
        # user1: 5000-1000=4000, user2: 3000-500=2500
        assert stats["total_bank_balances"] == 4000 + 2500
        assert stats["total_bonds_locked"] == 1000
        assert stats["total_stock_cost_basis"] == 500

    async def test_stats_include_new_asset_classes(self, ledger):
        await ledger.deposit(1, 100000)
        await ledger.buy_crypto(1, "bitcoin", "BTC", 0.01, 60000.0, 600)
        await ledger.buy_commodity(1, "GC=F", "Gold", "metal", 0.5, 2000.0, 1000)
        await ledger.buy_index_fund(1, "SPY", "S&P 500", 2, 500.0)

        stats = ledger.get_economy_stats()
        assert stats["total_crypto_cost_basis"] == 600
        assert stats["total_commodity_cost_basis"] == 1000
        assert stats["total_index_cost_basis"] == 1000


# ---------------------------------------------------------------------------
# Cryptocurrency
# ---------------------------------------------------------------------------

class TestCrypto:
    async def test_buy_crypto(self, ledger):
        await ledger.deposit(1, 10000)
        result = await ledger.buy_crypto(1, "bitcoin", "BTC", 0.001, 60000.0, 60)
        assert result["success"] is True
        assert result["total_cost"] == 60
        assert result["bank_balance"] == 9940

    async def test_buy_crypto_insufficient_funds(self, ledger):
        await ledger.deposit(1, 50)
        result = await ledger.buy_crypto(1, "bitcoin", "BTC", 0.001, 60000.0, 60)
        assert result["success"] is False

    async def test_sell_crypto_profit(self, ledger):
        await ledger.deposit(1, 10000)
        buy = await ledger.buy_crypto(1, "bitcoin", "BTC", 0.01, 50000.0, 500)
        # Price went up to 60000
        result = await ledger.sell_crypto(1, buy["position_id"], 60000.0)
        assert result["success"] is True
        assert result["proceeds"] == 600  # 0.01 * 60000
        assert result["cost_basis"] == 500
        assert result["pnl"] == 100

    async def test_sell_crypto_loss(self, ledger):
        await ledger.deposit(1, 10000)
        buy = await ledger.buy_crypto(1, "bitcoin", "BTC", 0.01, 50000.0, 500)
        result = await ledger.sell_crypto(1, buy["position_id"], 40000.0)
        assert result["pnl"] == -100

    async def test_sell_nonexistent_crypto(self, ledger):
        result = await ledger.sell_crypto(1, "C-NONEXIST", 50000.0)
        assert result["success"] is False

    async def test_get_crypto_positions(self, ledger):
        await ledger.deposit(1, 50000)
        await ledger.buy_crypto(1, "bitcoin", "BTC", 0.01, 60000.0, 600)
        await ledger.buy_crypto(1, "ethereum", "ETH", 0.5, 3000.0, 1500)
        positions = ledger.get_crypto_positions(1)
        assert len(positions) == 2
        symbols = {p["symbol"] for p in positions}
        assert symbols == {"BTC", "ETH"}

    async def test_crypto_creates_transactions(self, ledger):
        await ledger.deposit(1, 10000)
        buy = await ledger.buy_crypto(1, "bitcoin", "BTC", 0.01, 60000.0, 600)
        await ledger.sell_crypto(1, buy["position_id"], 65000.0)
        txs = ledger.get_user_transactions(1)
        types = [tx["tx_type"] for tx in txs]
        assert "crypto_buy" in types
        assert "crypto_sell" in types


# ---------------------------------------------------------------------------
# Commodities
# ---------------------------------------------------------------------------

class TestCommodities:
    async def test_buy_commodity(self, ledger):
        await ledger.deposit(1, 10000)
        result = await ledger.buy_commodity(
            1, "GC=F", "Gold", "metal", 0.5, 2000.0, 1000
        )
        assert result["success"] is True
        assert result["total_cost"] == 1000
        assert result["bank_balance"] == 9000

    async def test_buy_commodity_insufficient_funds(self, ledger):
        await ledger.deposit(1, 100)
        result = await ledger.buy_commodity(
            1, "GC=F", "Gold", "metal", 0.5, 2000.0, 1000
        )
        assert result["success"] is False

    async def test_sell_commodity_profit(self, ledger):
        await ledger.deposit(1, 10000)
        buy = await ledger.buy_commodity(
            1, "GC=F", "Gold", "metal", 1.0, 2000.0, 2000
        )
        result = await ledger.sell_commodity(1, buy["position_id"], 2500.0)
        assert result["success"] is True
        assert result["proceeds"] == 2500
        assert result["pnl"] == 500

    async def test_sell_commodity_loss(self, ledger):
        await ledger.deposit(1, 10000)
        buy = await ledger.buy_commodity(
            1, "GC=F", "Gold", "metal", 1.0, 2000.0, 2000
        )
        result = await ledger.sell_commodity(1, buy["position_id"], 1800.0)
        assert result["pnl"] == -200

    async def test_sell_nonexistent_commodity(self, ledger):
        result = await ledger.sell_commodity(1, "M-NONEXIST", 2000.0)
        assert result["success"] is False

    async def test_get_commodity_positions(self, ledger):
        await ledger.deposit(1, 50000)
        await ledger.buy_commodity(1, "GC=F", "Gold", "metal", 1.0, 2000.0, 2000)
        await ledger.buy_commodity(1, "SI=F", "Silver", "metal", 10.0, 25.0, 250)
        positions = ledger.get_commodity_positions(1)
        assert len(positions) == 2

    async def test_commodity_creates_transactions(self, ledger):
        await ledger.deposit(1, 10000)
        buy = await ledger.buy_commodity(
            1, "GC=F", "Gold", "metal", 1.0, 2000.0, 2000
        )
        await ledger.sell_commodity(1, buy["position_id"], 2100.0)
        txs = ledger.get_user_transactions(1)
        types = [tx["tx_type"] for tx in txs]
        assert "commodity_buy" in types
        assert "commodity_sell" in types


# ---------------------------------------------------------------------------
# Index Funds
# ---------------------------------------------------------------------------

class TestIndexFunds:
    async def test_buy_index_fund(self, ledger):
        await ledger.deposit(1, 50000)
        result = await ledger.buy_index_fund(1, "SPY", "S&P 500", 5, 500.0)
        assert result["success"] is True
        assert result["total_cost"] == 2500
        assert result["bank_balance"] == 47500

    async def test_buy_index_fund_insufficient_funds(self, ledger):
        await ledger.deposit(1, 100)
        result = await ledger.buy_index_fund(1, "SPY", "S&P 500", 5, 500.0)
        assert result["success"] is False

    async def test_sell_index_fund_profit(self, ledger):
        await ledger.deposit(1, 50000)
        buy = await ledger.buy_index_fund(1, "SPY", "S&P 500", 10, 500.0)
        result = await ledger.sell_index_fund(1, buy["position_id"], 550.0)
        assert result["success"] is True
        assert result["proceeds"] == 5500
        assert result["cost_basis"] == 5000
        assert result["pnl"] == 500

    async def test_sell_index_fund_loss(self, ledger):
        await ledger.deposit(1, 50000)
        buy = await ledger.buy_index_fund(1, "SPY", "S&P 500", 10, 500.0)
        result = await ledger.sell_index_fund(1, buy["position_id"], 450.0)
        assert result["pnl"] == -500

    async def test_sell_nonexistent_index_fund(self, ledger):
        result = await ledger.sell_index_fund(1, "I-NONEXIST", 500.0)
        assert result["success"] is False

    async def test_get_index_fund_positions(self, ledger):
        await ledger.deposit(1, 100000)
        await ledger.buy_index_fund(1, "SPY", "S&P 500", 5, 500.0)
        await ledger.buy_index_fund(1, "QQQ", "Nasdaq 100", 3, 400.0)
        positions = ledger.get_index_fund_positions(1)
        assert len(positions) == 2
        tickers = {p["ticker"] for p in positions}
        assert tickers == {"SPY", "QQQ"}

    async def test_index_fund_creates_transactions(self, ledger):
        await ledger.deposit(1, 50000)
        buy = await ledger.buy_index_fund(1, "SPY", "S&P 500", 5, 500.0)
        await ledger.sell_index_fund(1, buy["position_id"], 520.0)
        txs = ledger.get_user_transactions(1)
        types = [tx["tx_type"] for tx in txs]
        assert "index_buy" in types
        assert "index_sell" in types


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

class TestPersistence:
    async def test_data_survives_reload(self, tmp_path):
        data_file = str(tmp_path / "economy.json")
        ledger1 = EconomyLedger(data_file=data_file)
        await ledger1.deposit(1, 5000)
        await ledger1.purchase_bond(1, "short", 1000, 1, 0.05)

        # Reload from disk
        ledger2 = EconomyLedger(data_file=data_file)
        assert ledger2.get_bank_balance(1) == 4000
        assert len(ledger2.get_active_bonds(1)) == 1

    async def test_new_asset_classes_persist(self, tmp_path):
        data_file = str(tmp_path / "economy.json")
        ledger1 = EconomyLedger(data_file=data_file)
        await ledger1.deposit(1, 100000)
        await ledger1.buy_crypto(1, "bitcoin", "BTC", 0.01, 60000.0, 600)
        await ledger1.buy_commodity(1, "GC=F", "Gold", "metal", 1.0, 2000.0, 2000)
        await ledger1.buy_index_fund(1, "SPY", "S&P 500", 5, 500.0)

        ledger2 = EconomyLedger(data_file=data_file)
        assert len(ledger2.get_crypto_positions(1)) == 1
        assert len(ledger2.get_commodity_positions(1)) == 1
        assert len(ledger2.get_index_fund_positions(1)) == 1


# ---------------------------------------------------------------------------
# Change-feed cursor (seq)
# ---------------------------------------------------------------------------

class TestSequenceCursor:
    """`seq` is the cursor the Minecraft change feed hands out.

    It is the one piece of ledger state a remote system holds a copy of, so it has
    to be monotonic across restarts. It was originally left out of the save
    snapshot, which reset it to 0 on every boot: new transactions then reused
    numbers a Minecraft server had already polled past, and its next request for
    "everything after N" silently skipped them.
    """

    async def test_seq_survives_reload(self, tmp_path):
        data_file = str(tmp_path / "economy.json")
        ledger1 = EconomyLedger(data_file=data_file)
        await ledger1.deposit(1, 5000)
        await ledger1.deposit(1, 1000)
        top = ledger1.latest_seq()
        assert top >= 2, "each transaction should advance the cursor"

        ledger2 = EconomyLedger(data_file=data_file)
        assert ledger2.latest_seq() == top

    async def test_seq_keeps_climbing_after_reload(self, tmp_path):
        # The regression itself: numbers must never be handed out twice, or a
        # client polling "since N" cannot see the reissued ones.
        data_file = str(tmp_path / "economy.json")
        ledger1 = EconomyLedger(data_file=data_file)
        await ledger1.deposit(1, 5000)
        await ledger1.deposit(1, 1000)
        seen = {tx["seq"] for tx in ledger1.get_transactions_since_seq(0)}

        ledger2 = EconomyLedger(data_file=data_file)
        await ledger2.deposit(1, 250)
        fresh = [tx for tx in ledger2.get_transactions_since_seq(0) if tx["seq"] not in seen]
        assert fresh, "the post-reload transaction must have a new sequence number"
        assert min(t["seq"] for t in fresh) > max(seen)

    async def test_seq_recovered_from_transactions_when_absent(self, tmp_path):
        """Repairs a file written before `seq` was persisted."""
        import json

        data_file = str(tmp_path / "economy.json")
        ledger1 = EconomyLedger(data_file=data_file)
        await ledger1.deposit(1, 5000)
        await ledger1.deposit(1, 1000)
        top = ledger1.latest_seq()

        # Strip the stored cursor, leaving only the per-transaction values, exactly
        # as the unpersisted-seq version left every file it wrote.
        with open(data_file, encoding="utf-8") as fh:
            raw = json.load(fh)
        raw["data"].pop("seq", None)
        with open(data_file, "w", encoding="utf-8") as fh:
            json.dump(raw, fh)

        ledger2 = EconomyLedger(data_file=data_file)
        assert ledger2.latest_seq() == top, "cursor should be rebuilt from the high-water mark"

        await ledger2.deposit(1, 250)
        assert ledger2.latest_seq() == top + 1

    async def test_clear_all_does_not_rewind_the_cursor(self, tmp_path):
        # A wipe removes the transactions but must not move the cursor backwards:
        # a client holding position N would otherwise ignore everything after it.
        data_file = str(tmp_path / "economy.json")
        ledger = EconomyLedger(data_file=data_file)
        await ledger.deposit(1, 5000)
        await ledger.deposit(1, 1000)
        top = ledger.latest_seq()

        await ledger.clear_all()
        assert ledger.latest_seq() >= top
        assert EconomyLedger(data_file=data_file).latest_seq() >= top

        await ledger.deposit(2, 100)
        assert ledger.latest_seq() > top
