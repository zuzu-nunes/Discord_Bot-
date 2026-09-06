"""Economy cog — banking, bonds, stock trading, crypto, commodities, and index fund commands."""

import asyncio
import logging
import time

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils.EconomyLedger import EconomyLedger
from utils.minecraft_links import MinecraftLinks, normalize_uuid
from utils.constants import (
    BANK_INTEREST_RATE,
    BANK_INTEREST_CAP,
    BANK_INTEREST_HOUR,
    BANK_INTEREST_MINUTE,
    BANK_MIN_DEPOSIT,
    BANK_WITHDRAWAL_COOLDOWN,
    BOND_TYPES,
    BOND_EARLY_WITHDRAWAL_PENALTY,
    BOND_MAX_ACTIVE_PER_USER,
    STOCK_MAX_POSITIONS_PER_USER,
    STOCK_PRICE_CACHE_SECONDS,
    STOCK_SNAPSHOT_INTERVAL_HOURS,
    CRYPTO_COINS,
    CRYPTO_MAX_POSITIONS_PER_USER,
    CRYPTO_PRICE_CACHE_SECONDS,
    COMMODITY_ASSETS,
    COMMODITY_MAX_POSITIONS_PER_USER,
    INDEX_FUNDS,
    INDEX_MAX_POSITIONS_PER_USER,
)

logger = logging.getLogger(__name__)

# Stock price cache: {ticker: (price, fetch_time)}
_stock_cache: dict[str, tuple[float, float]] = {}

# Crypto price cache: {coin_id: (price_usd, fetch_time)}
_crypto_cache: dict[str, tuple[float, float]] = {}

# Real interest rate cache: (rate_percent, fetch_time)
# Uses 13-week US Treasury bill rate (^IRX) as the "savings rate" proxy.
_INTEREST_RATE_CACHE: dict[str, tuple[float, float]] = {}
_INTEREST_RATE_CACHE_SECONDS = 86400  # Cache for 24 hours
_TREASURY_TICKER = "^IRX"  # 13-week T-bill rate


async def fetch_real_interest_rate() -> float | None:
    """Fetch the current 13-week US Treasury bill rate via yfinance.

    Returns the annualized rate as a percentage (e.g., 3.6 for 3.6%), or
    None if unavailable. Cached for 24 hours.
    """
    now = time.time()
    cached = _INTEREST_RATE_CACHE.get("rate")
    if cached and (now - cached[1]) < _INTEREST_RATE_CACHE_SECONDS:
        return cached[0]

    def _fetch():
        import yfinance as yf
        t = yf.Ticker(_TREASURY_TICKER)
        return t.fast_info.last_price

    try:
        rate = await asyncio.wait_for(asyncio.to_thread(_fetch), timeout=15.0)
        if rate is not None and rate > 0:
            _INTEREST_RATE_CACHE["rate"] = (rate, now)
            logger.info("Fetched real T-bill rate: %.2f%%", rate)
            return rate
        return None
    except Exception:
        logger.warning("Failed to fetch T-bill rate", exc_info=True)
        return None


def get_effective_daily_interest_rate() -> float:
    """Return the current daily interest rate.

    If a real rate is cached, treat the annualized T-bill rate as a *weekly*
    rate for game-paced returns (e.g., 4.2% annual → 4.2%/week → 0.6%/day).
    This gives a ~52x boost over literal annual conversion while still
    tracking real-world rate movements. Falls back to BANK_INTEREST_RATE.
    """
    cached = _INTEREST_RATE_CACHE.get("rate")
    if cached:
        annual_pct = cached[0]
        return annual_pct / 100.0 / 7.0
    return BANK_INTEREST_RATE


async def _fetch_stock_price(ticker: str) -> float | None:
    """Fetch a stock price via yfinance, with caching."""
    now = time.time()
    cached = _stock_cache.get(ticker.upper())
    if cached and (now - cached[1]) < STOCK_PRICE_CACHE_SECONDS:
        return cached[0]

    def _fetch():
        import yfinance as yf
        t = yf.Ticker(ticker)
        info = t.fast_info
        return info.last_price

    try:
        price = await asyncio.wait_for(asyncio.to_thread(_fetch), timeout=15.0)
        if price is not None and price > 0:
            _stock_cache[ticker.upper()] = (price, now)
            return price
        return None
    except Exception:
        logger.warning("Failed to fetch stock price for %s", ticker, exc_info=True)
        return None


async def _fetch_crypto_price(coin_id: str) -> float | None:
    """Fetch a crypto price in USD via CoinGecko free API, with caching."""
    now = time.time()
    cached = _crypto_cache.get(coin_id)
    if cached and (now - cached[1]) < CRYPTO_PRICE_CACHE_SECONDS:
        return cached[0]

    url = "https://api.coingecko.com/api/v3/simple/price"
    params = {"ids": coin_id, "vs_currencies": "usd"}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
            async with session.get(url, params=params) as resp:
                if resp.status != 200:
                    logger.warning("CoinGecko returned status %d for %s", resp.status, coin_id)
                    return None
                data = await resp.json()
        price = data.get(coin_id, {}).get("usd")
        if price is not None and price > 0:
            _crypto_cache[coin_id] = (price, now)
            return price
        return None
    except Exception:
        logger.warning("Failed to fetch crypto price for %s", coin_id, exc_info=True)
        return None


async def _fetch_crypto_prices_bulk(coin_ids: list[str]) -> dict[str, float]:
    """Fetch multiple crypto prices in a single API call."""
    now = time.time()
    result = {}
    to_fetch = []
    for cid in coin_ids:
        cached = _crypto_cache.get(cid)
        if cached and (now - cached[1]) < CRYPTO_PRICE_CACHE_SECONDS:
            result[cid] = cached[0]
        else:
            to_fetch.append(cid)

    if to_fetch:
        url = "https://api.coingecko.com/api/v3/simple/price"
        params = {"ids": ",".join(to_fetch), "vs_currencies": "usd"}
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
                async with session.get(url, params=params) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        for cid in to_fetch:
                            price = data.get(cid, {}).get("usd")
                            if price is not None and price > 0:
                                _crypto_cache[cid] = (price, now)
                                result[cid] = price
        except Exception:
            logger.warning("Failed bulk crypto price fetch", exc_info=True)

    return result


class Economy(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.ledger = EconomyLedger()
        # Minecraft account links. Owned here because linking is a banking
        # action and this cog already owns the ledger the bridge writes to;
        # the Open MCEconomic API reaches it through this cog.
        self.mc_links = MinecraftLinks()
        self.interest_task.start()
        self.bond_maturity_task.start()
        self.stock_snapshot_task.start()

    def cog_unload(self):
        self.interest_task.cancel()
        self.bond_maturity_task.cancel()
        self.stock_snapshot_task.cancel()

    @property
    def lb(self):
        return self.bot.get_cog("Leaderboard")

    @commands.Cog.listener()
    async def on_ready(self):
        if self.bot.get_cog("Leaderboard") is None:
            logger.error("Economy cog requires Leaderboard cog but it is not loaded.")

    # ------------------------------------------------------------------
    # Interest task — pays daily at configured hour
    # ------------------------------------------------------------------

    @tasks.loop(hours=24)
    async def interest_task(self):
        # Refresh real interest rate before paying
        await fetch_real_interest_rate()
        daily_rate = get_effective_daily_interest_rate()

        depositors = self.ledger.get_all_depositors()
        if not depositors:
            return
        paid_count = 0
        for uid in depositors:
            result = await self.ledger.pay_interest(uid, daily_rate, BANK_INTEREST_CAP)
            if result["paid"] > 0:
                paid_count += 1
        logger.info(
            "Interest paid to %d/%d depositors at %.4f%% daily rate",
            paid_count, len(depositors), daily_rate * 100,
        )

    @interest_task.before_loop
    async def before_interest_task(self):
        await self.bot.wait_until_ready()
        # Pre-fetch the interest rate so !rates shows real data immediately
        try:
            await fetch_real_interest_rate()
        except Exception:
            logger.warning("Startup interest rate fetch failed", exc_info=True)
        # Wait until the configured interest hour
        import datetime, zoneinfo
        now = datetime.datetime.now()
        target = now.replace(hour=BANK_INTEREST_HOUR, minute=BANK_INTEREST_MINUTE, second=0, microsecond=0)
        if target <= now:
            target += datetime.timedelta(days=1)
        wait_seconds = (target - now).total_seconds()
        logger.info("Interest task will fire in %.0f seconds", wait_seconds)
        await asyncio.sleep(wait_seconds)

    # ------------------------------------------------------------------
    # Bond maturity check — runs every hour
    # ------------------------------------------------------------------

    @tasks.loop(hours=1)
    async def bond_maturity_task(self):
        matured_pairs = self.ledger.get_all_users_with_active_bonds()
        for uid, bonds in matured_pairs:
            for bond in bonds:
                await self.ledger.mature_bond(uid, bond["bond_id"])
                logger.info("Auto-matured bond %s for user %d", bond["bond_id"], uid)

    @bond_maturity_task.before_loop
    async def before_bond_maturity_task(self):
        await self.bot.wait_until_ready()

    # ------------------------------------------------------------------
    # Stock portfolio snapshot — records daily values for gain tracking
    # ------------------------------------------------------------------

    @tasks.loop(hours=STOCK_SNAPSHOT_INTERVAL_HOURS)
    async def stock_snapshot_task(self):
        from datetime import datetime, timezone
        date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        # Collect all users with any investment positions
        user_set = set(self.ledger.get_all_users_with_stocks())
        user_set.update(self.ledger.get_all_users_with_crypto())
        user_set.update(self.ledger.get_all_users_with_commodities())
        user_set.update(self.ledger.get_all_users_with_index_funds())
        if not user_set:
            return

        snapped = 0
        for uid in user_set:
            total_value = 0
            total_cost = 0
            pos_details = []

            # Stocks
            for pos in self.ledger.get_stock_positions(uid):
                price = await _fetch_stock_price(pos["ticker"])
                cost = int(pos["shares"] * pos["buy_price"])
                total_cost += cost
                if price is not None:
                    val = int(pos["shares"] * price)
                    total_value += val
                    pos_details.append({
                        "ticker": pos["ticker"],
                        "shares": pos["shares"],
                        "value": val,
                        "cost": cost,
                        "type": "stock",
                    })
                else:
                    total_value += cost
                    pos_details.append({
                        "ticker": pos["ticker"],
                        "shares": pos["shares"],
                        "value": cost,
                        "cost": cost,
                        "price_unavailable": True,
                        "type": "stock",
                    })

            # Crypto
            crypto_positions = self.ledger.get_crypto_positions(uid)
            if crypto_positions:
                coin_ids = list({p["coin_id"] for p in crypto_positions})
                crypto_prices = await _fetch_crypto_prices_bulk(coin_ids)
                for pos in crypto_positions:
                    cost = pos["buy_cost_bucks"]
                    total_cost += cost
                    price = crypto_prices.get(pos["coin_id"])
                    if price:
                        val = int(pos["units"] * price)
                        total_value += val
                    else:
                        val = cost
                        total_value += cost
                    pos_details.append({
                        "ticker": pos["symbol"],
                        "units": pos["units"],
                        "value": val,
                        "cost": cost,
                        "type": "crypto",
                        "price_unavailable": price is None,
                    })

            # Commodities
            for pos in self.ledger.get_commodity_positions(uid):
                cost = pos["buy_cost_bucks"]
                total_cost += cost
                price = await _fetch_stock_price(pos["ticker"])
                if price:
                    val = int(pos["units"] * price)
                    total_value += val
                else:
                    val = cost
                    total_value += cost
                pos_details.append({
                    "ticker": pos["ticker"],
                    "units": pos["units"],
                    "value": val,
                    "cost": cost,
                    "type": "commodity",
                    "price_unavailable": price is None,
                })

            # Index Funds
            for pos in self.ledger.get_index_fund_positions(uid):
                cost = int(pos["shares"] * pos["buy_price"])
                total_cost += cost
                price = await _fetch_stock_price(pos["ticker"])
                if price:
                    val = int(pos["shares"] * price)
                    total_value += val
                else:
                    val = cost
                    total_value += cost
                pos_details.append({
                    "ticker": pos["ticker"],
                    "shares": pos["shares"],
                    "value": val,
                    "cost": cost,
                    "type": "index",
                    "price_unavailable": price is None,
                })

            if not pos_details:
                continue
            await self.ledger.record_portfolio_snapshot(
                uid, date_str, total_value, total_cost, pos_details,
            )
            snapped += 1
        logger.info("Portfolio snapshot for %d users on %s", snapped, date_str)

    @stock_snapshot_task.before_loop
    async def before_stock_snapshot_task(self):
        await self.bot.wait_until_ready()
        # Take an immediate snapshot on startup to catch up after downtime
        # (the task loop fires *after* the first interval otherwise)
        try:
            await self.stock_snapshot_task.coro(self)
        except Exception:
            logger.warning("Startup snapshot failed", exc_info=True)

    # ------------------------------------------------------------------
    # Core bank logic (ctx-free) — shared by the !deposit / !withdraw commands
    # and the Discord Activity API (cogs/activity_api.py).
    # ------------------------------------------------------------------

    async def deposit_funds(self, user_id: int, amount: int, identity: dict) -> dict:
        """Move Bucks from a user's wallet into their bank.

        Returns ``{success, reason?, wallet_balance, bank_balance, tx_id,
        audit_id}``. Pure of any Discord ``ctx`` so it can be called from the
        Activity API as well as the ``!deposit`` command.
        """
        lb = self.lb
        if not lb:
            return {"success": False, "reason": "Economy is unavailable."}
        amount = int(amount)
        if amount < BANK_MIN_DEPOSIT:
            return {"success": False, "reason": f"Minimum deposit is {BANK_MIN_DEPOSIT:,} Bucks."}

        deduct = await lb.server_leaderboard.modify_currency(user_id, -amount)
        if not deduct["success"]:
            return {"success": False, "reason": "You don't have enough Bucks in your wallet."}

        result = await self.ledger.deposit(user_id, amount)
        audit = await lb._record_audited_transaction(
            user_id=user_id,
            user_identity=identity,
            game_key="bank_deposit",
            amount_delta=-amount,
            balance_before=deduct["previous_balance"],
            balance_after=deduct["new_balance"],
            outcome="deposit",
        )
        return {
            "success": True,
            "user_id": user_id,
            "amount": amount,
            "wallet_balance": deduct["new_balance"],
            "bank_balance": result["bank_balance"],
            "tx_id": result.get("tx_id"),
            "audit_id": audit.get("audit_id"),
        }

    async def withdraw_funds(self, user_id: int, amount: int, identity: dict) -> dict:
        """Move Bucks from a user's bank back to their wallet.

        Returns ``{success, reason?, on_cooldown?, remaining?, wallet_balance,
        bank_balance, tx_id, audit_id}``. ctx-free; shared by ``!withdraw`` and
        the Activity API.
        """
        lb = self.lb
        if not lb:
            return {"success": False, "reason": "Economy is unavailable."}
        amount = int(amount)
        if amount <= 0:
            return {"success": False, "reason": "Amount must be positive."}

        cd = self.ledger.check_withdrawal_cooldown(user_id, BANK_WITHDRAWAL_COOLDOWN)
        if cd["on_cooldown"]:
            return {
                "success": False,
                "on_cooldown": True,
                "remaining": cd["remaining"],
                "reason": f"Withdrawal on cooldown. Try again in {cd['remaining']}s.",
            }

        result = await self.ledger.withdraw(user_id, amount)
        if not result["success"]:
            return {
                "success": False,
                "reason": result["reason"],
                "bank_balance": result["bank_balance"],
            }

        add_result = await lb.server_leaderboard.modify_currency(user_id, amount)
        await self.ledger.set_withdrawal_time(user_id)
        audit = await lb._record_audited_transaction(
            user_id=user_id,
            user_identity=identity,
            game_key="bank_withdrawal",
            amount_delta=amount,
            balance_before=add_result["previous_balance"],
            balance_after=add_result["new_balance"],
            outcome="withdrawal",
        )
        return {
            "success": True,
            "user_id": user_id,
            "amount": amount,
            "wallet_balance": add_result["new_balance"],
            "bank_balance": result["bank_balance"],
            "tx_id": result.get("tx_id"),
            "audit_id": audit.get("audit_id"),
        }

    async def buy_stock_shares(self, user_id: int, ticker: str, shares: int) -> dict:
        """Buy shares at the live price using bank balance. ctx-free; shared by
        ``!stock buy`` and the Activity API."""
        try:
            shares = int(shares)
        except (TypeError, ValueError):
            return {"success": False, "reason": "Shares must be a whole number."}
        if shares <= 0:
            return {"success": False, "reason": "Must buy at least 1 share."}
        if len(self.ledger.get_stock_positions(user_id)) >= STOCK_MAX_POSITIONS_PER_USER:
            return {"success": False, "reason": "Position limit reached. Sell one first."}

        ticker = str(ticker).strip().upper()
        price = await _fetch_stock_price(ticker)
        if price is None:
            return {"success": False, "reason": f"Could not fetch price for {ticker}."}
        result = await self.ledger.buy_stock(user_id, ticker, shares, price)
        if not result["success"]:
            return {"success": False, "reason": result["reason"]}
        return {
            "success": True,
            "ticker": ticker,
            "shares": shares,
            "price": price,
            "total_cost": int(shares * price),
            "position_id": result["position_id"],
            "bank_balance": result["bank_balance"],
        }

    async def sell_stock_position(self, user_id: int, position_id: str) -> dict:
        """Sell a stock position at the live price. ctx-free; shared by
        ``!stock sell`` and the Activity API."""
        position_id = str(position_id).strip().upper()
        pos = next(
            (p for p in self.ledger.get_stock_positions(user_id) if p["position_id"] == position_id),
            None,
        )
        if pos is None:
            return {"success": False, "reason": f"No position found with ID {position_id}."}
        price = await _fetch_stock_price(pos["ticker"])
        if price is None:
            return {"success": False, "reason": f"Could not fetch current price for {pos['ticker']}."}
        result = await self.ledger.sell_stock(user_id, position_id, price)
        if not result["success"]:
            return {"success": False, "reason": result["reason"]}
        return {
            "success": True,
            "ticker": pos["ticker"],
            "shares": pos["shares"],
            "price": price,
            "proceeds": result["proceeds"],
            "cost_basis": result["cost_basis"],
            "pnl": result["pnl"],
            "bank_balance": result["bank_balance"],
        }

    async def buy_bond(self, user_id: int, bond_type: str, amount: int) -> dict:
        """Purchase a bond with bank balance. ctx-free; shared by ``!bond`` and
        the Activity API."""
        bond_type = str(bond_type).strip().lower()
        if bond_type not in BOND_TYPES:
            return {"success": False, "reason": "Invalid bond type."}
        try:
            amount = int(amount)
        except (TypeError, ValueError):
            return {"success": False, "reason": "Amount must be a number."}
        if amount <= 0:
            return {"success": False, "reason": "Amount must be positive."}
        if len(self.ledger.get_active_bonds(user_id)) >= BOND_MAX_ACTIVE_PER_USER:
            return {"success": False, "reason": "Active bond limit reached."}

        bt = BOND_TYPES[bond_type]
        result = await self.ledger.purchase_bond(
            user_id, bond_type, amount, bt["duration_days"], bt["yield_rate"]
        )
        if not result["success"]:
            return {"success": False, "reason": result["reason"]}
        return {
            "success": True,
            "bond_type": bond_type,
            "amount": amount,
            "expected_return": amount + int(amount * bt["yield_rate"]),
            "duration_days": bt["duration_days"],
            "bond_id": result["bond_id"],
            "bank_balance": result["bank_balance"],
        }

    async def buy_commodity_asset(self, user_id: int, asset: str, amount: int) -> dict:
        """Buy `amount` Bucks worth of a commodity at the live price (bank-funded).
        ctx-free; shared by ``!commodity buy`` and the Activity API."""
        asset = str(asset).strip().lower()
        info = COMMODITY_ASSETS.get(asset)
        if info is None:
            return {"success": False, "reason": "Unknown commodity asset."}
        try:
            amount = int(amount)
        except (TypeError, ValueError):
            return {"success": False, "reason": "Amount must be a number."}
        if amount <= 0:
            return {"success": False, "reason": "Amount must be positive."}
        if len(self.ledger.get_commodity_positions(user_id)) >= COMMODITY_MAX_POSITIONS_PER_USER:
            return {"success": False, "reason": "Commodity position limit reached. Sell one first."}

        price = await _fetch_stock_price(info["ticker"])
        if price is None:
            return {"success": False, "reason": f"Could not fetch price for {info['name']}."}
        units = amount / price
        result = await self.ledger.buy_commodity(
            user_id, info["ticker"], info["name"], info["category"], units, price, amount
        )
        if not result["success"]:
            return {"success": False, "reason": result["reason"]}
        return {
            "success": True, "asset": asset, "ticker": info["ticker"], "name": info["name"],
            "units": units, "price": price, "total_cost": amount,
            "position_id": result["position_id"], "bank_balance": result["bank_balance"],
        }

    async def sell_commodity_position(self, user_id: int, position_id: str) -> dict:
        """Sell a commodity position at the live price. ctx-free; shared by
        ``!commodity sell`` and the Activity API."""
        position_id = str(position_id).strip().upper()
        pos = next(
            (p for p in self.ledger.get_commodity_positions(user_id) if p["position_id"] == position_id),
            None,
        )
        if pos is None:
            return {"success": False, "reason": f"No commodity position with ID {position_id}."}
        price = await _fetch_stock_price(pos["ticker"])
        if price is None:
            return {"success": False, "reason": f"Could not fetch current price for {pos['ticker']}."}
        result = await self.ledger.sell_commodity(user_id, position_id, price)
        if not result["success"]:
            return {"success": False, "reason": result["reason"]}
        return {
            "success": True, "ticker": pos["ticker"], "name": pos.get("display_name"),
            "units": pos["units"], "price": price, "proceeds": result["proceeds"],
            "cost_basis": result["cost_basis"], "pnl": result["pnl"],
            "bank_balance": result["bank_balance"],
        }

    # ------------------------------------------------------------------
    # !deposit
    # ------------------------------------------------------------------

    @commands.hybrid_command(name="deposit", aliases=["dep"])
    @app_commands.describe(amount="Amount to deposit into your bank account")
    async def deposit(self, ctx, amount: str):
        """Deposit Bucks from your wallet into the bank to earn interest."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "bank"):
            return

        if amount.strip().lower() == "help":
            return await self._send_help(ctx, "deposit")

        try:
            amount_int = int(amount)
        except ValueError:
            return await lb._send_response(ctx, "❌ Please provide a valid number.")

        result = await self.deposit_funds(
            ctx.author.id, amount_int, lb._get_audit_identity(ctx.author)
        )
        if not result["success"]:
            return await lb._send_response(ctx, f"❌ {result['reason']}")

        daily_rate = get_effective_daily_interest_rate()
        weekly_rate_display = daily_rate * 7 * 100

        embed = discord.Embed(title="🏦 Deposit Successful", colour=discord.Colour.green())
        embed.description = (
            f"Deposited **{result['amount']:,}** Bucks into your bank account.\n\n"
            f"💼 **Wallet:** {result['wallet_balance']:,}\n"
            f"🏦 **Bank:** {result['bank_balance']:,}\n\n"
            f"*Earning **{weekly_rate_display:.2f}%** weekly interest "
            f"({daily_rate*100:.4f}%/day, cap {BANK_INTEREST_CAP:,}/day) — rate based on US T-bill*"
        )
        embed.set_footer(text=f"Bank TX: {result['tx_id']} | Audit: {result['audit_id']}")
        await lb._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # !withdraw
    # ------------------------------------------------------------------

    @commands.hybrid_command(name="withdraw", aliases=["wd"])
    @app_commands.describe(amount="Amount to withdraw from your bank account")
    async def withdraw(self, ctx, amount: str):
        """Withdraw Bucks from your bank back to your wallet."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "bank"):
            return

        if amount.strip().lower() == "help":
            return await self._send_help(ctx, "withdraw")

        try:
            amount_int = int(amount)
        except ValueError:
            return await lb._send_response(ctx, "❌ Please provide a valid number.")

        result = await self.withdraw_funds(
            ctx.author.id, amount_int, lb._get_audit_identity(ctx.author)
        )
        if not result["success"]:
            if result.get("on_cooldown"):
                return await lb._send_response(
                    ctx, f"⏳ Withdrawal on cooldown. Try again in **{result['remaining']}s**."
                )
            bank_bal = result.get("bank_balance")
            suffix = f" Bank balance: **{bank_bal:,}**" if bank_bal is not None else ""
            return await lb._send_response(ctx, f"❌ {result['reason']}.{suffix}")

        embed = discord.Embed(title="🏦 Withdrawal Successful", colour=discord.Colour.green())
        embed.description = (
            f"Withdrew **{result['amount']:,}** Bucks from your bank.\n\n"
            f"💼 **Wallet:** {result['wallet_balance']:,}\n"
            f"🏦 **Bank:** {result['bank_balance']:,}"
        )
        embed.set_footer(text=f"Bank TX: {result['tx_id']} | Audit: {result['audit_id']}")
        await lb._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # !withdrawall
    # ------------------------------------------------------------------

    @commands.command(name="mclink")
    async def mclink(self, ctx, *, uuid: str = None):
        """Link your Minecraft account so your bank balance works in game.

        Takes the account's UUID. A username is deliberately not accepted: names
        change and are re-issued, so resolving one here would silently bind the
        wrong account later.
        """
        lb = self.lb
        if lb and not await lb._ensure_allowed_channel(ctx):
            return
        p = getattr(self.bot, "command_prefix", "!") or "!"

        # "help" is a plausible thing to type at a command whose argument is an opaque
        # 32-hex-digit string. Intercept it before UUID validation, or it reads as a
        # malformed UUID and the player gets an error instead of the explanation.
        if uuid and uuid.strip().lower() in {"help", "?", "--help", "-h"}:
            return await self._send_help(ctx, "mclink")

        if not uuid:
            current = self.mc_links.record_for(ctx.author.id)
            if current:
                await ctx.send(
                    f"Your Discord account is linked to Minecraft UUID "
                    f"`{current['uuid']}`"
                    + (f" ({current['name']})" if current.get("name") else "")
                    + f".\nUse `{p}mcunlink` to remove it."
                )
            else:
                await ctx.send(
                    f"You have no Minecraft account linked.\n"
                    f"Use `{p}mclink <uuid>` — or `{p}mclink help` to find yours."
                )
            return

        normalized = normalize_uuid(uuid.strip())
        if not normalized:
            await ctx.send(
                "That doesn't look like a Minecraft UUID. It should look like "
                "`11111111-1111-4111-8111-111111111111`."
            )
            return

        result = await self.mc_links.link(ctx.author.id, normalized)
        if not result.get("success"):
            await ctx.send(result.get("reason", "That link could not be made."))
            return
        await ctx.send(
            f"Linked to Minecraft UUID `{normalized}`. Your bank balance is now "
            f"reachable from an in-game ATM."
        )

    @commands.command(name="mcunlink")
    async def mcunlink(self, ctx):
        """Unlink your Minecraft account. Your balance is untouched."""
        lb = self.lb
        if lb and not await lb._ensure_allowed_channel(ctx):
            return
        removed = await self.mc_links.unlink(ctx.author.id)
        if removed:
            await ctx.send(
                "Minecraft account unlinked. Your bank balance is unchanged, but "
                "in-game ATMs can no longer reach it."
            )
        else:
            await ctx.send("You had no Minecraft account linked.")

    @commands.command(name="withdrawall", aliases=["wda", "wdall"])
    async def withdrawall(self, ctx):
        """Withdraw your entire bank balance to your wallet."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "bank"):
            return

        # Cooldown check
        cd = self.ledger.check_withdrawal_cooldown(ctx.author.id, BANK_WITHDRAWAL_COOLDOWN)
        if cd["on_cooldown"]:
            return await lb._send_response(
                ctx, f"⏳ Withdrawal on cooldown. Try again in **{cd['remaining']}s**."
            )

        # Check bank balance
        bank_bal = self.ledger.get_bank_balance(ctx.author.id)
        if bank_bal <= 0:
            return await lb._send_response(ctx, "❌ Your bank account is empty!")

        # Remove from bank
        result = await self.ledger.withdraw(ctx.author.id, bank_bal)
        if not result["success"]:
            return await lb._send_response(
                ctx, f"❌ {result['reason']}. Bank balance: **{result['bank_balance']:,}**"
            )

        # Add to wallet
        add_result = await lb.server_leaderboard.modify_currency(ctx.author.id, bank_bal)
        await self.ledger.set_withdrawal_time(ctx.author.id)

        # Log to GamblingAudit
        audit_result = await lb._record_audited_transaction(
            user_id=ctx.author.id,
            user_identity=lb._get_audit_identity(ctx.author),
            game_key="bank_withdrawal",
            amount_delta=bank_bal,
            balance_before=add_result["previous_balance"],
            balance_after=add_result["new_balance"],
            outcome="withdrawal_all",
        )

        embed = discord.Embed(title="🏦 Full Withdrawal", colour=discord.Colour.green())
        embed.description = (
            f"Withdrew **{bank_bal:,}** Bucks (entire balance) from your bank.\n\n"
            f"💼 **Wallet:** {add_result['new_balance']:,}\n"
            f"🏦 **Bank:** 0"
        )
        embed.set_footer(text=f"Bank TX: {result['tx_id']} | Audit: {audit_result['audit_id']}")
        await lb._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # !bank
    # ------------------------------------------------------------------

    @commands.hybrid_command(name="bank", aliases=["bankbalance"])
    @app_commands.describe(subcommand="Optional: 'portfolio' to see full investment portfolio")
    async def bank_view(self, ctx, subcommand: str | None = None):
        """View your bank account and investments. Use '!bank portfolio' for full view."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "bank"):
            return

        # !bank portfolio → delegate to shared portfolio helper
        if subcommand and subcommand.strip().lower() == "portfolio":
            return await self._build_and_send_portfolio(ctx)

        uid = ctx.author.id
        balance = self.ledger.get_bank_balance(uid)
        bonds = self.ledger.get_active_bonds(uid)
        stocks = self.ledger.get_stock_positions(uid)
        crypto = self.ledger.get_crypto_positions(uid)
        commodities = self.ledger.get_commodity_positions(uid)
        index_funds = self.ledger.get_index_fund_positions(uid)
        wallet_stats = await lb.server_leaderboard.get_user_stats(uid)

        embed = discord.Embed(
            title=f"🏦 {ctx.author.display_name}'s Bank",
            colour=discord.Colour.gold(),
        )
        daily_rate = get_effective_daily_interest_rate()
        weekly_rate = daily_rate * 7 * 100

        embed.add_field(
            name="Balances",
            value=(
                f"💼 **Wallet:** {wallet_stats['currency']:,}\n"
                f"🏦 **Bank:** {balance:,}\n"
                f"📈 **Interest Rate:** {weekly_rate:.2f}% weekly ({daily_rate*100:.4f}%/day, cap {BANK_INTEREST_CAP:,})\n"
                f"*Rate tracks the US 13-week Treasury bill*"
            ),
            inline=False,
        )

        if bonds:
            bond_lines = []
            now = time.time()
            for b in bonds:
                remaining = max(0, int((b["maturity_time"] - now) / 3600))
                btype = BOND_TYPES.get(b["type"], {})
                bond_lines.append(
                    f"`{b['bond_id']}` {btype.get('display', b['type'])} — "
                    f"**{b['amount']:,}** Bucks · {remaining}h left"
                )
            embed.add_field(
                name=f"Active Bonds ({len(bonds)}/{BOND_MAX_ACTIVE_PER_USER})",
                value="\n".join(bond_lines),
                inline=False,
            )

        if stocks:
            stock_lines = []
            for s in stocks[:5]:
                cost = int(s["shares"] * s["buy_price"])
                stock_lines.append(
                    f"`{s['position_id']}` **{s['ticker']}** — "
                    f"{s['shares']} shares @ ${s['buy_price']:.2f} (cost: {cost:,})"
                )
            more = f"\n*...and {len(stocks) - 5} more*" if len(stocks) > 5 else ""
            embed.add_field(
                name=f"Stocks ({len(stocks)}/{STOCK_MAX_POSITIONS_PER_USER})",
                value="\n".join(stock_lines) + more,
                inline=False,
            )

        if crypto:
            crypto_lines = []
            for c in crypto[:5]:
                coin_info = CRYPTO_COINS.get(c["coin_id"], {"name": c["coin_id"]})
                crypto_lines.append(
                    f"`{c['position_id']}` **{c['symbol']}** ({coin_info.get('name', c['symbol'])}) — "
                    f"{c['units']:.8g} units (cost: {c['buy_cost_bucks']:,})"
                )
            more = f"\n*...and {len(crypto) - 5} more*" if len(crypto) > 5 else ""
            embed.add_field(
                name=f"Crypto ({len(crypto)}/{CRYPTO_MAX_POSITIONS_PER_USER})",
                value="\n".join(crypto_lines) + more,
                inline=False,
            )

        if commodities:
            comm_lines = []
            for c in commodities[:5]:
                comm_lines.append(
                    f"`{c['position_id']}` **{c['ticker']}** ({c['display_name']}) — "
                    f"{c['units']:.8g} units (cost: {c['buy_cost_bucks']:,})"
                )
            more = f"\n*...and {len(commodities) - 5} more*" if len(commodities) > 5 else ""
            embed.add_field(
                name=f"Commodities ({len(commodities)}/{COMMODITY_MAX_POSITIONS_PER_USER})",
                value="\n".join(comm_lines) + more,
                inline=False,
            )

        if index_funds:
            idx_lines = []
            for f in index_funds[:5]:
                cost = int(f["shares"] * f["buy_price"])
                idx_lines.append(
                    f"`{f['position_id']}` **{f['ticker']}** ({f['fund_name']}) — "
                    f"{f['shares']} shares (cost: {cost:,})"
                )
            more = f"\n*...and {len(index_funds) - 5} more*" if len(index_funds) > 5 else ""
            embed.add_field(
                name=f"Index Funds ({len(index_funds)}/{INDEX_MAX_POSITIONS_PER_USER})",
                value="\n".join(idx_lines) + more,
                inline=False,
            )

        p = getattr(self.bot, "command_prefix", "!") or "!"
        embed.set_footer(
            text=f"{p}portfolio · {p}gains · {p}crypto · {p}commodity · {p}index · {p}banktx"
        )
        await lb._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # !bond
    # ------------------------------------------------------------------

    @commands.hybrid_command(name="bond")
    @app_commands.describe(
        bond_type="Bond type: short, medium, or long",
        amount="Amount to invest in the bond",
    )
    async def bond_cmd(self, ctx, bond_type: str | None = None, amount: str | None = None):
        """Purchase a bond or view bond types. Use '!bond help' for details."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._ensure_not_high_roller_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "bank"):
            return

        if bond_type is None or bond_type.strip().lower() == "help":
            return await self._send_help(ctx, "bond")

        bond_type = bond_type.strip().lower()
        if bond_type not in BOND_TYPES:
            valid = ", ".join(f"`{k}`" for k in BOND_TYPES)
            return await lb._send_response(ctx, f"❌ Invalid bond type. Choose from: {valid}")

        if amount is None:
            return await lb._send_response(ctx, "❌ Please specify an amount.")

        try:
            amount_int = int(amount)
        except ValueError:
            return await lb._send_response(ctx, "❌ Please provide a valid number.")

        if amount_int <= 0:
            return await lb._send_response(ctx, "❌ Amount must be positive.")

        result = await self.buy_bond(ctx.author.id, bond_type, amount_int)
        if not result["success"]:
            return await lb._send_response(ctx, f"❌ {result['reason']}")

        bt = BOND_TYPES[bond_type]
        embed = discord.Embed(title="📜 Bond Purchased!", colour=discord.Colour.green())
        embed.description = (
            f"**{bt['display']}**\n\n"
            f"💰 Invested: **{result['amount']:,}** Bucks\n"
            f"📈 Expected Return: **{result['expected_return']:,}** Bucks\n"
            f"⏰ Matures in: **{result['duration_days']}** day(s)\n"
            f"🏦 Bank Balance: **{result['bank_balance']:,}**"
        )
        embed.set_footer(text=f"Bond ID: {result['bond_id']}")
        await lb._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # !bonds
    # ------------------------------------------------------------------

    @commands.hybrid_command(name="bonds", aliases=["mybonds"])
    async def bonds_view(self, ctx):
        """View your active bonds and their maturity status."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._ensure_not_high_roller_channel(ctx):
            return

        bonds = self.ledger.get_active_bonds(ctx.author.id)
        if not bonds:
            return await lb._send_response(ctx, "ℹ️ You have no active bonds. Use `!bond` to purchase one.")

        embed = discord.Embed(
            title=f"📜 {ctx.author.display_name}'s Bonds",
            colour=discord.Colour.gold(),
        )
        now = time.time()
        for b in bonds:
            remaining_h = max(0, (b["maturity_time"] - now) / 3600)
            bt = BOND_TYPES.get(b["type"], {})
            expected = b["amount"] + int(b["amount"] * b["yield_rate"])
            status = "Matured!" if remaining_h == 0 else f"{remaining_h:.1f}h remaining"
            embed.add_field(
                name=f"{bt.get('display', b['type'])} — `{b['bond_id']}`",
                value=(
                    f"Invested: **{b['amount']:,}** · Return: **{expected:,}**\n"
                    f"Status: {status}"
                ),
                inline=False,
            )
        embed.set_footer(text=f"{len(bonds)}/{BOND_MAX_ACTIVE_PER_USER} bond slots used")
        await lb._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # !cashbond
    # ------------------------------------------------------------------

    @commands.hybrid_command(name="cashbond", aliases=["cb"])
    @app_commands.describe(bond_id="The bond ID to cash out (e.g. B-1A2B3C4D)")
    async def cash_bond(self, ctx, bond_id: str):
        """Cash out a bond early (with penalty) or at maturity."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._ensure_not_high_roller_channel(ctx):
            return

        bond_id = bond_id.strip().upper()
        bonds = self.ledger.get_active_bonds(ctx.author.id)
        bond = next((b for b in bonds if b["bond_id"] == bond_id), None)
        if bond is None:
            return await lb._send_response(ctx, f"❌ No active bond found with ID `{bond_id}`.")

        now = time.time()
        if now >= bond["maturity_time"]:
            result = await self.ledger.mature_bond(ctx.author.id, bond_id)
            embed = discord.Embed(title="📜 Bond Matured!", colour=discord.Colour.gold())
            embed.description = (
                f"Bond `{bond_id}` has matured!\n\n"
                f"💰 Principal: **{bond['amount']:,}**\n"
                f"📈 Interest: **{result['interest_earned']:,}**\n"
                f"💵 Total Payout: **{result['payout']:,}**\n"
                f"🏦 Bank Balance: **{result['bank_balance']:,}**"
            )
        else:
            result = await self.ledger.early_cash_bond(
                ctx.author.id, bond_id, BOND_EARLY_WITHDRAWAL_PENALTY,
            )
            embed = discord.Embed(title="📜 Bond Cashed Early", colour=discord.Colour.orange())
            embed.description = (
                f"Bond `{bond_id}` cashed out early.\n\n"
                f"💰 Principal: **{bond['amount']:,}**\n"
                f"📈 Interest Earned: **{result['interest_earned']:,}**\n"
                f"⚠️ Early Penalty: **-{result['penalty']:,}**\n"
                f"💵 Total Payout: **{result['payout']:,}**\n"
                f"🏦 Bank Balance: **{result['bank_balance']:,}**"
            )
        await lb._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # !stock
    # ------------------------------------------------------------------

    @commands.hybrid_command(name="stock", aliases=["stocks"])
    @app_commands.describe(action="buy, sell, or check", arg1="Ticker or position ID", arg2="Shares or amount")
    async def stock_cmd(self, ctx, action: str | None = None, arg1: str | None = None, arg2: str | None = None):
        """Buy, sell, or check stock prices. Use '!stock help' for details."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._ensure_not_high_roller_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "bank"):
            return

        if action is None or action.strip().lower() == "help":
            return await self._send_help(ctx, "stock")

        action = action.strip().lower()

        if action == "buy":
            await self._stock_buy(ctx, arg1, arg2)
        elif action == "sell":
            await self._stock_sell(ctx, arg1)
        elif action in ("check", "price", "quote"):
            await self._stock_check(ctx, arg1)
        elif action in ("list", "examples"):
            await self._stock_list(ctx)
        else:
            return await lb._send_response(ctx, "❌ Unknown action. Use `buy`, `sell`, or `check`.")

    async def _stock_buy(self, ctx, ticker: str | None, shares_str: str | None):
        lb = self.lb
        if not ticker:
            return await lb._send_response(ctx, "❌ Usage: `!stock buy <ticker> <shares>`")
        if not shares_str:
            return await lb._send_response(ctx, "❌ Please specify number of shares.")
        try:
            shares = int(shares_str)
        except ValueError:
            return await lb._send_response(ctx, "❌ Shares must be a whole number.")

        result = await self.buy_stock_shares(ctx.author.id, ticker, shares)
        if not result["success"]:
            return await lb._send_response(ctx, f"❌ {result['reason']}")

        embed = discord.Embed(title="📈 Stock Purchased!", colour=discord.Colour.green())
        embed.description = (
            f"Bought **{result['shares']}** shares of **{result['ticker']}** @ **${result['price']:.2f}**\n\n"
            f"💰 Total Cost: **{result['total_cost']:,}** Bucks\n"
            f"🏦 Bank Balance: **{result['bank_balance']:,}**"
        )
        embed.set_footer(text=f"Position ID: {result['position_id']}")
        await lb._send_response(ctx, embed=embed)

    async def _stock_sell(self, ctx, position_id: str | None):
        lb = self.lb
        if not position_id:
            return await lb._send_response(ctx, "❌ Usage: `!stock sell <position_id>`")

        result = await self.sell_stock_position(ctx.author.id, position_id)
        if not result["success"]:
            return await lb._send_response(ctx, f"❌ {result['reason']}")

        pnl_emoji = "📈" if result["pnl"] >= 0 else "📉"
        colour = discord.Colour.green() if result["pnl"] >= 0 else discord.Colour.red()
        embed = discord.Embed(title=f"{pnl_emoji} Stock Sold!", colour=colour)
        embed.description = (
            f"Sold **{result['shares']}** shares of **{result['ticker']}** @ **${result['price']:.2f}**\n\n"
            f"💰 Proceeds: **{result['proceeds']:,}** Bucks\n"
            f"📊 Cost Basis: **{result['cost_basis']:,}**\n"
            f"{pnl_emoji} P&L: **{result['pnl']:+,}** Bucks\n"
            f"🏦 Bank Balance: **{result['bank_balance']:,}**"
        )
        await lb._send_response(ctx, embed=embed)

    async def _stock_check(self, ctx, ticker: str | None):
        lb = self.lb
        if not ticker:
            # Show portfolio
            positions = self.ledger.get_stock_positions(ctx.author.id)
            if not positions:
                return await lb._send_response(ctx, "ℹ️ You have no stock positions. Use `!stock buy <ticker> <shares>`.")

            embed = discord.Embed(
                title=f"📊 {ctx.author.display_name}'s Portfolio",
                colour=discord.Colour.gold(),
            )
            for pos in positions:
                price = await _fetch_stock_price(pos["ticker"])
                cost = int(pos["shares"] * pos["buy_price"])
                if price:
                    current_val = int(pos["shares"] * price)
                    pnl = current_val - cost
                    pnl_str = f"**{pnl:+,}** {'📈' if pnl >= 0 else '📉'}"
                    val_str = f"Current: **{current_val:,}** · P&L: {pnl_str}"
                else:
                    val_str = "Price unavailable"
                embed.add_field(
                    name=f"{pos['ticker']} — `{pos['position_id']}`",
                    value=f"{pos['shares']} shares @ ${pos['buy_price']:.2f} (cost: {cost:,})\n{val_str}",
                    inline=False,
                )
            await lb._send_response(ctx, embed=embed)
        else:
            ticker = ticker.upper()
            price = await _fetch_stock_price(ticker)
            if price is None:
                return await lb._send_response(ctx, f"❌ Could not fetch price for `{ticker}`.")
            embed = discord.Embed(
                title=f"💹 {ticker}",
                description=f"Current Price: **${price:.2f}**",
                colour=discord.Colour.blurple(),
            )
            await lb._send_response(ctx, embed=embed)

    async def _stock_list(self, ctx):
        """Show popular stock tickers as examples."""
        lb = self.lb
        p = getattr(self.bot, "command_prefix", "!") or "!"
        popular = [
            ("AAPL", "Apple"),
            ("MSFT", "Microsoft"),
            ("GOOGL", "Alphabet (Google)"),
            ("AMZN", "Amazon"),
            ("TSLA", "Tesla"),
            ("NVDA", "NVIDIA"),
            ("META", "Meta (Facebook)"),
            ("NFLX", "Netflix"),
            ("DIS", "Disney"),
            ("AMD", "AMD"),
        ]
        lines = []
        for ticker, name in popular:
            price = await _fetch_stock_price(ticker)
            price_str = f"**${price:.2f}**" if price else "*unavailable*"
            lines.append(f"`{ticker}` {name} — {price_str}")

        embed = discord.Embed(
            title="📈 Popular Stocks",
            description="\n".join(lines),
            colour=discord.Colour.blurple(),
        )
        embed.add_field(
            name="Not limited to this list!",
            value=(
                f"Any valid ticker works — try `{p}stock check <ticker>` to look up a price.\n"
                f"Find tickers at [finance.yahoo.com](https://finance.yahoo.com/)"
            ),
            inline=False,
        )
        embed.set_footer(text=f"Buy: {p}stock buy <ticker> <shares>")
        await lb._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # !gains
    # ------------------------------------------------------------------

    @commands.hybrid_command(name="gains", aliases=["earnings", "pnl"])
    async def gains_view(self, ctx):
        """View your investment gains: interest, bonds, and stocks."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._ensure_not_high_roller_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "bank"):
            return

        from datetime import datetime, timezone, timedelta

        uid = ctx.author.id
        now = time.time()
        now_dt = datetime.now(timezone.utc)
        today_start = now_dt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        week_start = (now_dt - timedelta(days=7)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        month_start = now - (31 * 86400)

        embed = discord.Embed(
            title=f"{ctx.author.display_name}'s Investment Gains",
            colour=discord.Colour.gold(),
        )

        # --- Section 1: Bank Interest ---
        interest_today = self.ledger.sum_transaction_amounts(uid, "interest", today_start)
        interest_week = self.ledger.sum_transaction_amounts(uid, "interest", week_start)
        interest_month = self.ledger.sum_transaction_amounts(uid, "interest", month_start)
        daily_rate = get_effective_daily_interest_rate()
        weekly_rate = daily_rate * 7 * 100
        embed.add_field(
            name="Bank Interest",
            value=(
                f"Today: **{interest_today:+,}** Bucks\n"
                f"Last 7 Days: **{interest_week:+,}** Bucks\n"
                f"Last 31 Days: **{interest_month:+,}** Bucks\n"
                f"*Rate: {weekly_rate:.2f}% weekly*"
            ),
            inline=False,
        )

        # --- Section 2: Bonds ---
        bonds = self.ledger.get_active_bonds(uid)
        bond_lines = []
        for b in bonds:
            total_dur = b["maturity_time"] - b["purchase_time"]
            elapsed_frac = min((now - b["purchase_time"]) / total_dur, 1.0) if total_dur > 0 else 1.0
            pct = int(elapsed_frac * 100)
            expected_gain = int(b["amount"] * b["yield_rate"])
            remaining_h = max(0, (b["maturity_time"] - now) / 3600)
            bond_lines.append(
                f"`{b['bond_id']}` **{b['amount']:,}** @ {b['yield_rate']*100:.0f}% "
                f"— {pct}% mature ({remaining_h:.1f}h left, +{expected_gain:,} at maturity)"
            )

        # Realized bond gains
        realized_bond = self.ledger.sum_transaction_amounts(
            uid, ["bond_maturity", "bond_early_cash"], month_start, field="interest_earned",
        )

        bond_value = "\n".join(bond_lines) if bond_lines else "*No active bonds.*"
        bond_value += f"\n\nRealized bond gains (31d): **{realized_bond:+,}** Bucks"
        embed.add_field(name="Bonds", value=bond_value, inline=False)

        # --- Section 3: Stocks ---
        positions = self.ledger.get_stock_positions(uid)
        total_unrealized = 0
        total_cost = 0
        stock_lines = []
        any_price_failed = False

        for pos in positions:
            price = await _fetch_stock_price(pos["ticker"])
            cost = int(pos["shares"] * pos["buy_price"])
            total_cost += cost
            if price is not None:
                current_val = int(pos["shares"] * price)
                pnl = current_val - cost
                total_unrealized += pnl
                pnl_pct = (pnl / cost * 100) if cost else 0
                emoji = "+" if pnl >= 0 else ""
                stock_lines.append(
                    f"**{pos['ticker']}** {pos['shares']}x — **{emoji}{pnl:,}** ({pnl_pct:+.1f}%)"
                )
            else:
                any_price_failed = True
                stock_lines.append(f"**{pos['ticker']}** {pos['shares']}x — *price unavailable*")

        # Portfolio snapshot comparison for daily gain
        snapshots = self.ledger.get_portfolio_snapshots(uid)
        yesterday_str = (now_dt - timedelta(days=1)).strftime("%Y-%m-%d")
        yesterday_snap = snapshots.get(yesterday_str)
        daily_gain_line = ""
        snapshot_warning = ""
        if positions:
            current_total = total_cost + total_unrealized
            if yesterday_snap:
                daily_change = current_total - yesterday_snap["total_value"]
                daily_gain_line = f"Daily Change: **{daily_change:+,}** Bucks (vs yesterday snapshot)\n"
                if any(p.get("price_unavailable") for p in yesterday_snap.get("positions", [])):
                    snapshot_warning = "*Yesterday's snapshot had incomplete price data.*\n"
            elif snapshots:
                # Find most recent snapshot
                latest_date = max(snapshots.keys())
                latest_snap = snapshots[latest_date]
                daily_change = current_total - latest_snap["total_value"]
                daily_gain_line = f"Change since {latest_date}: **{daily_change:+,}** Bucks\n"
                snapshot_warning = "*No snapshot from yesterday — bot may have been offline.*\n"
            else:
                snapshot_warning = "*No historical snapshots yet — daily tracking starts after first snapshot cycle.*\n"

        # Realized stock P&L
        realized_stock = self.ledger.sum_transaction_amounts(
            uid, "stock_sell", month_start, field="pnl",
        )

        if positions:
            unrealized_pct = (total_unrealized / total_cost * 100) if total_cost else 0
            stock_value = (
                f"Portfolio: **{total_cost + total_unrealized:,}** Bucks "
                f"(cost: {total_cost:,})\n"
                f"Unrealized P&L: **{total_unrealized:+,}** ({unrealized_pct:+.1f}%)\n"
                f"{daily_gain_line}"
                f"{snapshot_warning}"
                f"\n" + "\n".join(stock_lines)
            )
        else:
            stock_value = "*No stock positions.*"

        if any_price_failed:
            stock_value += "\n*Some prices unavailable — totals may be incomplete.*"

        stock_value += f"\n\nRealized stock gains (31d): **{realized_stock:+,}** Bucks"
        embed.add_field(name="Stocks", value=stock_value, inline=False)

        # --- Section 4: Crypto ---
        crypto_positions = self.ledger.get_crypto_positions(uid)
        crypto_unrealized = 0
        if crypto_positions:
            coin_ids = list({p["coin_id"] for p in crypto_positions})
            crypto_prices = await _fetch_crypto_prices_bulk(coin_ids)
            crypto_lines = []
            for pos in crypto_positions:
                price = crypto_prices.get(pos["coin_id"])
                cost = pos["buy_cost_bucks"]
                coin_info = CRYPTO_COINS.get(pos["coin_id"], {"name": pos["symbol"]})
                if price:
                    current_val = int(pos["units"] * price)
                    pnl = current_val - cost
                    crypto_unrealized += pnl
                    crypto_lines.append(
                        f"**{pos['symbol']}** ({coin_info.get('name', pos['symbol'])}) — **{pnl:+,}** {'📈' if pnl >= 0 else '📉'}"
                    )
                else:
                    crypto_lines.append(f"**{pos['symbol']}** — *price unavailable*")
            crypto_text = "\n".join(crypto_lines)
        else:
            crypto_text = "*No crypto positions.*"

        realized_crypto = self.ledger.sum_transaction_amounts(
            uid, "crypto_sell", month_start, field="pnl",
        )
        crypto_text += f"\n\nRealized crypto gains (31d): **{realized_crypto:+,}** Bucks"
        embed.add_field(name="Crypto", value=crypto_text, inline=False)

        # --- Section 5: Commodities ---
        comm_positions = self.ledger.get_commodity_positions(uid)
        comm_unrealized = 0
        if comm_positions:
            comm_lines = []
            for pos in comm_positions:
                price = await _fetch_stock_price(pos["ticker"])
                cost = pos["buy_cost_bucks"]
                if price:
                    current_val = int(pos["units"] * price)
                    pnl = current_val - cost
                    comm_unrealized += pnl
                    comm_lines.append(
                        f"**{pos['ticker']}** ({pos['display_name']}) — **{pnl:+,}** {'📈' if pnl >= 0 else '📉'}"
                    )
                else:
                    comm_lines.append(f"**{pos['ticker']}** ({pos['display_name']}) — *price unavailable*")
            comm_text = "\n".join(comm_lines)
        else:
            comm_text = "*No commodity positions.*"

        realized_comm = self.ledger.sum_transaction_amounts(
            uid, "commodity_sell", month_start, field="pnl",
        )
        comm_text += f"\n\nRealized commodity gains (31d): **{realized_comm:+,}** Bucks"
        embed.add_field(name="Commodities", value=comm_text, inline=False)

        # --- Section 6: Index Funds ---
        idx_positions = self.ledger.get_index_fund_positions(uid)
        idx_unrealized = 0
        if idx_positions:
            idx_lines = []
            for pos in idx_positions:
                price = await _fetch_stock_price(pos["ticker"])
                cost = int(pos["shares"] * pos["buy_price"])
                if price:
                    current_val = int(pos["shares"] * price)
                    pnl = current_val - cost
                    idx_unrealized += pnl
                    idx_lines.append(
                        f"**{pos['ticker']}** ({pos['fund_name']}) — **{pnl:+,}** {'📈' if pnl >= 0 else '📉'}"
                    )
                else:
                    idx_lines.append(f"**{pos['ticker']}** ({pos['fund_name']}) — *price unavailable*")
            idx_text = "\n".join(idx_lines)
        else:
            idx_text = "*No index fund positions.*"

        realized_idx = self.ledger.sum_transaction_amounts(
            uid, "index_sell", month_start, field="pnl",
        )
        idx_text += f"\n\nRealized index gains (31d): **{realized_idx:+,}** Bucks"
        embed.add_field(name="Index Funds", value=idx_text, inline=False)

        # --- Grand total ---
        all_unrealized = total_unrealized + crypto_unrealized + comm_unrealized + idx_unrealized
        all_realized = realized_bond + realized_stock + realized_crypto + realized_comm + realized_idx
        total_gains = interest_month + all_realized + all_unrealized
        embed.set_footer(
            text=f"Total gains (31d, incl. unrealized): {total_gains:+,} Bucks"
        )

        await lb._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # !banktx / !bankaudit
    # ------------------------------------------------------------------

    @commands.hybrid_command(name="banktx", aliases=["bankhistory", "btx"])
    async def bank_transactions(self, ctx):
        """View your recent bank/economy transactions."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return

        txs = self.ledger.get_user_transactions(ctx.author.id, limit=15)
        if not txs:
            return await lb._send_response(ctx, "ℹ️ No economy transactions found.")

        lines = []
        for tx in reversed(txs):
            ts = tx.get("timestamp", "?")[:16]
            amount = tx.get("amount", 0)
            sign = "+" if amount >= 0 else ""
            lines.append(f"`{tx['tx_id']}` {ts} · **{sign}{amount:,}** · {tx.get('tx_type', '?')}")

        embed = discord.Embed(
            title=f"🏦 {ctx.author.display_name}'s Bank Transactions",
            description="\n".join(lines),
            colour=discord.Colour.blurple(),
        )
        embed.set_footer(text=f"Showing last {len(txs)} transactions")
        await lb._send_response(ctx, embed=embed)

    @commands.hybrid_command(name="bankaudit", aliases=["baud"])
    @app_commands.describe(tx_id="Economy transaction ID to look up")
    async def bank_audit(self, ctx, tx_id: str):
        """Look up a specific economy transaction by ID."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return

        tx = self.ledger.find_transaction(tx_id)
        if tx is None:
            return await lb._send_response(ctx, f"❌ No economy transaction found with ID `{tx_id}`.")

        embed = discord.Embed(title=f"🔍 Economy TX: {tx['tx_id']}", colour=discord.Colour.blurple())
        embed.add_field(name="Type", value=tx.get("tx_type", "?"), inline=True)
        embed.add_field(name="Amount", value=f"{tx.get('amount', 0):+,}", inline=True)
        embed.add_field(name="User", value=f"<@{tx['user_id']}>", inline=True)
        embed.add_field(name="Details", value=tx.get("details", "—"), inline=False)
        embed.add_field(name="Timestamp", value=tx.get("timestamp", "?"), inline=False)
        await lb._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # !bankstats (admin)
    # ------------------------------------------------------------------

    @commands.hybrid_command(name="bankstats")
    async def bank_stats(self, ctx):
        """View economy-wide banking statistics. (Admin Only)"""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not lb._is_admin_user(ctx.author.id):
            return await lb._send_response(ctx, "❌ Admin only.")

        stats = self.ledger.get_economy_stats()
        embed = discord.Embed(title="🏦 Economy Statistics", colour=discord.Colour.gold())
        embed.add_field(name="Total Bank Balances", value=f"**{stats['total_bank_balances']:,}**", inline=True)
        embed.add_field(name="Depositors", value=f"**{stats['depositor_count']}**", inline=True)
        embed.add_field(name="Bonds Locked", value=f"**{stats['total_bonds_locked']:,}**", inline=True)
        embed.add_field(name="Stock Cost Basis", value=f"**{stats['total_stock_cost_basis']:,}**", inline=True)
        embed.add_field(name="Crypto Cost Basis", value=f"**{stats['total_crypto_cost_basis']:,}**", inline=True)
        embed.add_field(name="Commodity Cost Basis", value=f"**{stats['total_commodity_cost_basis']:,}**", inline=True)
        embed.add_field(name="Index Fund Cost Basis", value=f"**{stats['total_index_cost_basis']:,}**", inline=True)
        embed.add_field(name="Transactions Logged", value=f"**{stats['transaction_count']}**", inline=True)
        await lb._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # Help
    # ------------------------------------------------------------------

    async def _send_help(self, ctx, topic: str):
        lb = self.lb
        p = getattr(self.bot, "command_prefix", "!") or "!"

        if topic == "deposit":
            daily_rate = get_effective_daily_interest_rate()
            weekly_rate = daily_rate * 7 * 100
            embed = discord.Embed(title="🏦 Deposit — Help", colour=discord.Colour.blurple())
            embed.description = (
                f"**Usage:** `{p}deposit <amount>` (alias: `{p}dep`)\n\n"
                f"Move Bucks from your wallet into the bank.\n"
                f"Bank balance earns interest based on the US 13-week Treasury bill rate:\n"
                f"Current rate: **{weekly_rate:.2f}%** weekly ({daily_rate*100:.4f}%/day, "
                f"max **{BANK_INTEREST_CAP:,}**/day).\n"
                f"Minimum deposit: **{BANK_MIN_DEPOSIT:,}** Bucks.\n\n"
                f"*Gambling commands use wallet balance only — bank funds are safe.*"
            )
        elif topic == "mclink":
            embed = discord.Embed(title="⛏️ Minecraft Link — Help",
                                  colour=discord.Colour.blurple())
            embed.description = (
                f"**Usage:** `{p}mclink <uuid>`\n\n"
                f"Links a Minecraft account to your Discord account so your **bank "
                f"balance** is reachable from an in-game ATM.\n\n"
                f"**Finding your UUID**\n"
                f"Look yourself up at <https://namemc.com> and copy the dashed form, "
                f"e.g. `11111111-1111-4111-8111-111111111111`.\n\n"
                f"**Why a UUID and not a username?**\n"
                f"Minecraft names can be changed and re-issued to someone else. A UUID "
                f"never changes, so linking by name could quietly bind the wrong account "
                f"later.\n\n"
                f"**Other commands**\n"
                f"`{p}mclink` — show your current link\n"
                f"`{p}mcunlink` — remove it (your balance is untouched)\n\n"
                f"*Only your bank balance crosses over. Your Discord wallet and your "
                f"in-game wallet stay separate — move money between them at an ATM.*"
            )
        elif topic == "withdraw":
            embed = discord.Embed(title="🏦 Withdraw — Help", colour=discord.Colour.blurple())
            embed.description = (
                f"**Usage:** `{p}withdraw <amount>` (alias: `{p}wd`)\n\n"
                f"Move Bucks from the bank back to your wallet.\n"
                f"Cooldown: **{BANK_WITHDRAWAL_COOLDOWN // 60} minutes** between withdrawals."
            )
        elif topic == "bond":
            bond_lines = [f"**`{k}`** — {v['display']}" for k, v in BOND_TYPES.items()]
            embed = discord.Embed(title="📜 Bonds — Help", colour=discord.Colour.blurple())
            embed.description = (
                f"**Usage:** `{p}bond <type> <amount>`\n\n"
                f"Lock Bucks from your bank balance for a fixed period to earn guaranteed returns.\n\n"
                f"**Bond Types:**\n" + "\n".join(bond_lines) + "\n\n"
                f"**Early Cash-Out:** `{p}cashbond <bond_id>` — forfeit "
                f"**{int(BOND_EARLY_WITHDRAWAL_PENALTY*100)}%** of earned interest.\n"
                f"**Max Active Bonds:** {BOND_MAX_ACTIVE_PER_USER}\n\n"
                f"*Bonds use bank balance, not wallet.*"
            )
        elif topic == "stock":
            embed = discord.Embed(title="📈 Stock Trading — Help", colour=discord.Colour.blurple())
            embed.description = (
                f"**Buy:** `{p}stock buy <ticker> <shares>`\n"
                f"**Sell:** `{p}stock sell <position_id>`\n"
                f"**Check Price:** `{p}stock check <ticker>`\n"
                f"**Portfolio:** `{p}stock check` (no ticker)\n"
                f"**Examples:** `{p}stock list`\n\n"
                f"Stocks are bought/sold using your **bank balance**.\n"
                f"Prices are pulled from real markets via Yahoo Finance.\n"
                f"Max positions: **{STOCK_MAX_POSITIONS_PER_USER}**\n\n"
                f"**Examples:**\n"
                f"`{p}stock buy AAPL 10` — Buy 10 shares of Apple\n"
                f"`{p}stock buy TSLA 5` — Buy 5 shares of Tesla\n"
                f"`{p}stock check MSFT` — Check Microsoft's price\n\n"
                f"Any valid stock ticker works — use `{p}stock list` for popular picks.\n\n"
                f"*Stock values change with the real market — you can profit or lose!*"
            )
        elif topic == "gains":
            embed = discord.Embed(title="📊 Investment Gains — Help", colour=discord.Colour.blurple())
            embed.description = (
                f"**Usage:** `{p}gains` (aliases: `{p}earnings`, `{p}pnl`)\n\n"
                f"Shows a summary of all your investment gains:\n"
                f"**Interest** — earned today, last 7 days, and last 31 days\n"
                f"**Bonds** — active bond progress + realized bond gains\n"
                f"**Stocks** — unrealized P&L per position, daily change "
                f"(from snapshots), and realized gains from sales\n"
                f"**Crypto** — unrealized P&L per coin, realized gains\n"
                f"**Commodities** — unrealized P&L, realized gains\n"
                f"**Index Funds** — unrealized P&L, realized gains\n\n"
                f"Portfolio snapshots are taken every {STOCK_SNAPSHOT_INTERVAL_HOURS}h. "
                f"If the bot was offline, a warning will indicate incomplete data."
            )
        elif topic == "crypto":
            coins_list = "\n".join(
                f"**`{cid}`** (or `{info['symbol'].lower()}`) — {info['name']}"
                for cid, info in CRYPTO_COINS.items()
            )
            embed = discord.Embed(title="🪙 Cryptocurrency — Help", colour=discord.Colour.blurple())
            embed.description = (
                f"**Buy:** `{p}crypto buy <coin> <amount_bucks>`\n"
                f"**Sell:** `{p}crypto sell <position_id>`\n"
                f"**Check Price:** `{p}crypto check <coin>`\n"
                f"**Portfolio:** `{p}crypto check` (no coin)\n"
                f"**Live Prices:** `{p}crypto list`\n\n"
                f"Crypto is bought/sold using your **bank balance**.\n"
                f"Prices via CoinGecko (1 USD = 1 Buck).\n"
                f"Max positions: **{CRYPTO_MAX_POSITIONS_PER_USER}**\n\n"
                f"**Available Coins — type the `name` or `symbol`:**\n{coins_list}\n\n"
                f"**Examples:**\n"
                f"`{p}crypto buy bitcoin 1000` — Spend 1,000 Bucks on Bitcoin\n"
                f"`{p}crypto buy eth 500` — Spend 500 Bucks on Ethereum\n"
                f"`{p}crypto check doge` — Check Dogecoin's price\n\n"
                f"⚠️ *Crypto is highly volatile — prices can swing dramatically!*"
            )
        elif topic == "commodity":
            # Group by category for clarity
            by_cat: dict[str, list[str]] = {}
            for key, info in COMMODITY_ASSETS.items():
                cat = info["category"].title()
                by_cat.setdefault(cat, []).append(f"`{key}` — {info['name']}")
            assets_section = "\n".join(
                f"**{cat}:** {' · '.join(items)}" for cat, items in by_cat.items()
            )
            embed = discord.Embed(title="🏗️ Commodities — Help", colour=discord.Colour.blurple())
            embed.description = (
                f"**Buy:** `{p}commodity buy <asset> <amount_bucks>`\n"
                f"**Sell:** `{p}commodity sell <position_id>`\n"
                f"**Check Price:** `{p}commodity check <asset>`\n"
                f"**Portfolio:** `{p}commodity check` (no asset)\n"
                f"**Live Prices:** `{p}commodity list`\n\n"
                f"Commodities are bought/sold using your **bank balance**.\n"
                f"Prices via Yahoo Finance futures (1 USD = 1 Buck).\n"
                f"Max positions: **{COMMODITY_MAX_POSITIONS_PER_USER}**\n\n"
                f"**Available Assets — type the keyword in backticks:**\n{assets_section}\n\n"
                f"**Examples:**\n"
                f"`{p}commodity buy gold 2000` — Spend 2,000 Bucks on Gold\n"
                f"`{p}commodity buy oil 500` — Spend 500 Bucks on Crude Oil\n"
                f"`{p}comm check silver` — Check Silver's price\n"
                f"`{p}metal buy platinum 1000` — Aliases work too!\n\n"
                f"Aliases: `{p}comm`, `{p}metal`"
            )
        elif topic == "index":
            funds_list = "\n".join(
                f"**`{key}`** (or `{info['ticker'].lower()}`) — {info['name']}"
                for key, info in INDEX_FUNDS.items()
            )
            embed = discord.Embed(title="📊 Index Funds — Help", colour=discord.Colour.blurple())
            embed.description = (
                f"**Buy:** `{p}index buy <fund> <shares>`\n"
                f"**Sell:** `{p}index sell <position_id>`\n"
                f"**Live Prices:** `{p}index list`\n"
                f"**Portfolio:** `{p}index check`\n\n"
                f"Index funds are bought/sold using your **bank balance**.\n"
                f"Prices from real markets via Yahoo Finance.\n"
                f"Max positions: **{INDEX_MAX_POSITIONS_PER_USER}**\n\n"
                f"**Available Funds — type the `key` or `ticker`:**\n{funds_list}\n\n"
                f"**Examples:**\n"
                f"`{p}index buy spy 10` — Buy 10 shares of S&P 500\n"
                f"`{p}index buy qqq 5` — Buy 5 shares of Nasdaq 100\n"
                f"`{p}index list` — See all funds with live prices"
            )
        else:
            return

        await lb._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # !crypto
    # ------------------------------------------------------------------

    @commands.hybrid_command(name="crypto")
    @app_commands.describe(action="buy, sell, check, or list", arg1="Coin or position ID", arg2="Amount in Bucks")
    async def crypto_cmd(self, ctx, action: str | None = None, arg1: str | None = None, arg2: str | None = None):
        """Buy, sell, or check cryptocurrency. Use '!crypto help' for details."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._ensure_not_high_roller_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "investments"):
            return

        if action is None or action.strip().lower() == "help":
            return await self._send_help(ctx, "crypto")

        action = action.strip().lower()
        if action == "buy":
            await self._crypto_buy(ctx, arg1, arg2)
        elif action == "sell":
            await self._crypto_sell(ctx, arg1)
        elif action in ("check", "price", "quote"):
            await self._crypto_check(ctx, arg1)
        elif action in ("list", "examples"):
            await self._crypto_list(ctx)
        else:
            return await self._send_help(ctx, "crypto")

    async def _crypto_buy(self, ctx, coin: str | None, amount_str: str | None):
        lb = self.lb
        if not coin:
            return await self._send_help(ctx, "crypto")
        if not amount_str:
            return await lb._send_response(ctx, "❌ Usage: `!crypto buy <coin> <amount_bucks>`")

        try:
            amount = int(amount_str)
        except ValueError:
            return await lb._send_response(ctx, "❌ Amount must be a whole number of Bucks.")
        if amount <= 0:
            return await lb._send_response(ctx, "❌ Amount must be positive.")

        coin = coin.strip().lower()
        # Allow lookup by symbol too (e.g., "btc" → "bitcoin")
        coin_info = CRYPTO_COINS.get(coin)
        if coin_info is None:
            for cid, info in CRYPTO_COINS.items():
                if info["symbol"].lower() == coin:
                    coin = cid
                    coin_info = info
                    break
        if coin_info is None:
            valid = ", ".join(f"`{k}`" for k in CRYPTO_COINS)
            return await lb._send_response(ctx, f"❌ Unknown coin. Choose from: {valid}")

        # Check position limit
        positions = self.ledger.get_crypto_positions(ctx.author.id)
        if len(positions) >= CRYPTO_MAX_POSITIONS_PER_USER:
            return await lb._send_response(
                ctx,
                f"❌ You already have **{len(positions)}/{CRYPTO_MAX_POSITIONS_PER_USER}** crypto positions. "
                f"Sell one first.",
            )

        price = await _fetch_crypto_price(coin)
        if price is None:
            return await lb._send_response(ctx, f"❌ Could not fetch price for **{coin_info['name']}**. Try again later.")

        units = amount / price
        result = await self.ledger.buy_crypto(
            ctx.author.id, coin, coin_info["symbol"], units, price, amount,
        )
        if not result["success"]:
            return await lb._send_response(ctx, f"❌ {result['reason']}. Cost: **{amount:,}** Bucks.")

        embed = discord.Embed(title="🪙 Crypto Purchased!", colour=discord.Colour.green())
        embed.description = (
            f"Bought **{units:.8g}** {coin_info['symbol']} ({coin_info['name']}) @ **${price:,.2f}**\n\n"
            f"💰 Total Cost: **{amount:,}** Bucks\n"
            f"🏦 Bank Balance: **{result['bank_balance']:,}**\n\n"
            f"⚠️ *Crypto is highly volatile — prices can swing dramatically!*"
        )
        embed.set_footer(text=f"Position ID: {result['position_id']}")
        await lb._send_response(ctx, embed=embed)

    async def _crypto_sell(self, ctx, position_id: str | None):
        lb = self.lb
        if not position_id:
            return await lb._send_response(ctx, "❌ Usage: `!crypto sell <position_id>`")

        position_id = position_id.strip().upper()
        positions = self.ledger.get_crypto_positions(ctx.author.id)
        pos = next((p for p in positions if p["position_id"] == position_id), None)
        if pos is None:
            return await lb._send_response(ctx, f"❌ No crypto position found with ID `{position_id}`.")

        price = await _fetch_crypto_price(pos["coin_id"])
        if price is None:
            return await lb._send_response(
                ctx, f"❌ Could not fetch current price for **{pos['symbol']}**. Try again later."
            )

        coin_info = CRYPTO_COINS.get(pos["coin_id"], {"name": pos["coin_id"]})
        result = await self.ledger.sell_crypto(ctx.author.id, position_id, price)
        if not result["success"]:
            return await lb._send_response(ctx, f"❌ {result['reason']}")

        pnl_emoji = "📈" if result["pnl"] >= 0 else "📉"
        colour = discord.Colour.green() if result["pnl"] >= 0 else discord.Colour.red()
        embed = discord.Embed(title=f"{pnl_emoji} Crypto Sold!", colour=colour)
        embed.description = (
            f"Sold **{pos['units']:.8g}** {pos['symbol']} ({coin_info.get('name', pos['symbol'])}) @ **${price:,.2f}**\n\n"
            f"💰 Proceeds: **{result['proceeds']:,}** Bucks\n"
            f"📊 Cost Basis: **{result['cost_basis']:,}**\n"
            f"{'📈' if result['pnl'] >= 0 else '📉'} P&L: **{result['pnl']:+,}** Bucks\n"
            f"🏦 Bank Balance: **{result['bank_balance']:,}**"
        )
        await lb._send_response(ctx, embed=embed)

    async def _crypto_check(self, ctx, coin: str | None):
        lb = self.lb
        if not coin:
            # Show portfolio
            positions = self.ledger.get_crypto_positions(ctx.author.id)
            if not positions:
                return await lb._send_response(ctx, "ℹ️ You have no crypto positions. Use `!crypto buy <coin> <amount>`.")

            embed = discord.Embed(
                title=f"🪙 {ctx.author.display_name}'s Crypto Portfolio",
                colour=discord.Colour.gold(),
            )
            coin_ids = list({p["coin_id"] for p in positions})
            prices = await _fetch_crypto_prices_bulk(coin_ids)
            for pos in positions:
                price = prices.get(pos["coin_id"])
                coin_info = CRYPTO_COINS.get(pos["coin_id"], {"name": pos["coin_id"]})
                cost = pos["buy_cost_bucks"]
                if price:
                    current_val = int(pos["units"] * price)
                    pnl = current_val - cost
                    pnl_str = f"**{pnl:+,}** {'📈' if pnl >= 0 else '📉'}"
                    val_str = f"Current: **{current_val:,}** · P&L: {pnl_str}"
                else:
                    val_str = "Price unavailable"
                embed.add_field(
                    name=f"{pos['symbol']} ({coin_info.get('name', pos['symbol'])}) — `{pos['position_id']}`",
                    value=f"{pos['units']:.8g} units @ ${pos['buy_price_usd']:,.2f} (cost: {cost:,})\n{val_str}",
                    inline=False,
                )
            await lb._send_response(ctx, embed=embed)
        else:
            coin = coin.strip().lower()
            coin_info = CRYPTO_COINS.get(coin)
            if coin_info is None:
                for cid, info in CRYPTO_COINS.items():
                    if info["symbol"].lower() == coin:
                        coin = cid
                        coin_info = info
                        break
            if coin_info is None:
                return await lb._send_response(ctx, f"❌ Unknown coin `{coin}`. Use `!crypto list` to see available coins.")

            price = await _fetch_crypto_price(coin)
            if price is None:
                return await lb._send_response(ctx, f"❌ Could not fetch price for **{coin_info['name']}**.")
            embed = discord.Embed(
                title=f"🪙 {coin_info['symbol']} ({coin_info['name']})",
                description=f"Current Price: **${price:,.2f}** (1 USD = 1 Buck)",
                colour=discord.Colour.blurple(),
            )
            await lb._send_response(ctx, embed=embed)

    async def _crypto_list(self, ctx):
        lb = self.lb
        coin_ids = list(CRYPTO_COINS.keys())
        prices = await _fetch_crypto_prices_bulk(coin_ids)
        lines = []
        for cid, info in CRYPTO_COINS.items():
            price = prices.get(cid)
            price_str = f"${price:,.2f}" if price else "unavailable"
            lines.append(f"**{info['symbol']}** ({info['name']}) — {price_str}")

        embed = discord.Embed(
            title="🪙 Available Cryptocurrencies",
            description="\n".join(lines),
            colour=discord.Colour.blurple(),
        )
        p = getattr(self.bot, "command_prefix", "!") or "!"
        embed.set_footer(text=f"Buy: {p}crypto buy <coin> <amount_bucks>")
        await lb._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # !commodity (!comm, !metal)
    # ------------------------------------------------------------------

    @commands.hybrid_command(name="commodity", aliases=["comm", "metal"])
    @app_commands.describe(action="buy, sell, check, or list", arg1="Asset or position ID", arg2="Amount in Bucks")
    async def commodity_cmd(self, ctx, action: str | None = None, arg1: str | None = None, arg2: str | None = None):
        """Buy, sell, or check commodities and metals. Use '!commodity help' for details."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._ensure_not_high_roller_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "investments"):
            return

        if action is None or action.strip().lower() == "help":
            return await self._send_help(ctx, "commodity")

        action = action.strip().lower()
        if action == "buy":
            await self._commodity_buy(ctx, arg1, arg2)
        elif action == "sell":
            await self._commodity_sell(ctx, arg1)
        elif action in ("check", "price", "quote"):
            await self._commodity_check(ctx, arg1)
        elif action in ("list", "examples"):
            await self._commodity_list(ctx)
        else:
            return await self._send_help(ctx, "commodity")

    async def _commodity_buy(self, ctx, asset: str | None, amount_str: str | None):
        lb = self.lb
        if not asset:
            return await self._send_help(ctx, "commodity")
        if not amount_str:
            return await lb._send_response(ctx, "❌ Usage: `!commodity buy <asset> <amount_bucks>`")

        try:
            amount = int(amount_str)
        except ValueError:
            return await lb._send_response(ctx, "❌ Amount must be a whole number of Bucks.")

        result = await self.buy_commodity_asset(ctx.author.id, asset, amount)
        if not result["success"]:
            return await lb._send_response(ctx, f"❌ {result['reason']}")

        embed = discord.Embed(title="🏗️ Commodity Purchased!", colour=discord.Colour.green())
        embed.description = (
            f"Bought **{result['units']:.8g}** {result['ticker']} ({result['name']}) @ **${result['price']:,.2f}**\n\n"
            f"💰 Total Cost: **{result['total_cost']:,}** Bucks\n"
            f"🏦 Bank Balance: **{result['bank_balance']:,}**"
        )
        embed.set_footer(text=f"Position ID: {result['position_id']}")
        await lb._send_response(ctx, embed=embed)

    async def _commodity_sell(self, ctx, position_id: str | None):
        lb = self.lb
        if not position_id:
            return await lb._send_response(ctx, "❌ Usage: `!commodity sell <position_id>`")

        result = await self.sell_commodity_position(ctx.author.id, position_id)
        if not result["success"]:
            return await lb._send_response(ctx, f"❌ {result['reason']}")

        pnl_emoji = "📈" if result["pnl"] >= 0 else "📉"
        colour = discord.Colour.green() if result["pnl"] >= 0 else discord.Colour.red()
        embed = discord.Embed(title=f"{pnl_emoji} Commodity Sold!", colour=colour)
        embed.description = (
            f"Sold **{result['units']:.8g}** {result['ticker']} ({result['name']}) @ **${result['price']:,.2f}**\n\n"
            f"💰 Proceeds: **{result['proceeds']:,}** Bucks\n"
            f"📊 Cost Basis: **{result['cost_basis']:,}**\n"
            f"{pnl_emoji} P&L: **{result['pnl']:+,}** Bucks\n"
            f"🏦 Bank Balance: **{result['bank_balance']:,}**"
        )
        await lb._send_response(ctx, embed=embed)

    async def _commodity_check(self, ctx, asset: str | None):
        lb = self.lb
        if not asset:
            positions = self.ledger.get_commodity_positions(ctx.author.id)
            if not positions:
                return await lb._send_response(ctx, "ℹ️ You have no commodity positions. Use `!commodity buy <asset> <amount>`.")

            embed = discord.Embed(
                title=f"🏗️ {ctx.author.display_name}'s Commodities",
                colour=discord.Colour.gold(),
            )
            for pos in positions:
                price = await _fetch_stock_price(pos["ticker"])
                cost = pos["buy_cost_bucks"]
                if price:
                    current_val = int(pos["units"] * price)
                    pnl = current_val - cost
                    pnl_str = f"**{pnl:+,}** {'📈' if pnl >= 0 else '📉'}"
                    val_str = f"Current: **{current_val:,}** · P&L: {pnl_str}"
                else:
                    val_str = "Price unavailable"
                embed.add_field(
                    name=f"{pos['ticker']} ({pos['display_name']}) — `{pos['position_id']}`",
                    value=f"{pos['units']:.8g} units @ ${pos['buy_price_usd']:,.2f} (cost: {cost:,})\n{val_str}",
                    inline=False,
                )
            await lb._send_response(ctx, embed=embed)
        else:
            asset = asset.strip().lower()
            asset_info = COMMODITY_ASSETS.get(asset)
            if asset_info is None:
                return await lb._send_response(ctx, f"❌ Unknown asset `{asset}`. Use `!commodity list` to see available assets.")

            price = await _fetch_stock_price(asset_info["ticker"])
            if price is None:
                return await lb._send_response(ctx, f"❌ Could not fetch price for **{asset_info['name']}**.")
            embed = discord.Embed(
                title=f"🏗️ {asset_info['ticker']} ({asset_info['name']})",
                description=f"Current Price: **${price:,.2f}** (1 USD = 1 Buck)",
                colour=discord.Colour.blurple(),
            )
            await lb._send_response(ctx, embed=embed)

    async def _commodity_list(self, ctx):
        lb = self.lb
        categories = {}
        for key, info in COMMODITY_ASSETS.items():
            cat = info["category"].title()
            if cat not in categories:
                categories[cat] = []
            price = await _fetch_stock_price(info["ticker"])
            price_str = f"${price:,.2f}" if price else "unavailable"
            categories[cat].append(f"**{info['name']}** (`{key}`) — {price_str}")

        embed = discord.Embed(title="🏗️ Available Commodities", colour=discord.Colour.blurple())
        for cat, items in categories.items():
            embed.add_field(name=cat, value="\n".join(items), inline=False)
        p = getattr(self.bot, "command_prefix", "!") or "!"
        embed.set_footer(text=f"Buy: {p}commodity buy <asset> <amount_bucks>")
        await lb._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # !index
    # ------------------------------------------------------------------

    @commands.hybrid_command(name="index")
    @app_commands.describe(action="buy, sell, check, or list", arg1="Fund key or position ID", arg2="Number of shares")
    async def index_cmd(self, ctx, action: str | None = None, arg1: str | None = None, arg2: str | None = None):
        """Buy, sell, or check index funds. Use '!index help' for details."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._ensure_not_high_roller_channel(ctx):
            return
        if not await lb._check_game_enabled(ctx, "investments"):
            return

        if action is None or action.strip().lower() == "help":
            return await self._send_help(ctx, "index")

        action = action.strip().lower()
        if action == "buy":
            await self._index_buy(ctx, arg1, arg2)
        elif action == "sell":
            await self._index_sell(ctx, arg1)
        elif action in ("check", "portfolio"):
            await self._index_check(ctx)
        elif action in ("list", "examples"):
            await self._index_list(ctx)
        else:
            return await self._send_help(ctx, "index")

    async def _index_buy(self, ctx, fund_key: str | None, shares_str: str | None):
        lb = self.lb
        if not fund_key:
            return await self._send_help(ctx, "index")
        if not shares_str:
            return await lb._send_response(ctx, "❌ Usage: `!index buy <fund> <shares>`")

        try:
            shares = int(shares_str)
        except ValueError:
            return await lb._send_response(ctx, "❌ Shares must be a whole number.")
        if shares <= 0:
            return await lb._send_response(ctx, "❌ Must buy at least 1 share.")

        fund_key = fund_key.strip().lower()
        # Allow lookup by ticker too
        fund_info = INDEX_FUNDS.get(fund_key)
        if fund_info is None:
            for fk, info in INDEX_FUNDS.items():
                if info["ticker"].lower() == fund_key:
                    fund_key = fk
                    fund_info = info
                    break
        if fund_info is None:
            valid = ", ".join(f"`{k}`" for k in INDEX_FUNDS)
            return await lb._send_response(ctx, f"❌ Unknown fund. Choose from: {valid}")

        positions = self.ledger.get_index_fund_positions(ctx.author.id)
        if len(positions) >= INDEX_MAX_POSITIONS_PER_USER:
            return await lb._send_response(
                ctx,
                f"❌ You already have **{len(positions)}/{INDEX_MAX_POSITIONS_PER_USER}** index fund positions. "
                f"Sell one first.",
            )

        price = await _fetch_stock_price(fund_info["ticker"])
        if price is None:
            return await lb._send_response(ctx, f"❌ Could not fetch price for **{fund_info['name']}**. Try again later.")

        total_cost = int(shares * price)
        result = await self.ledger.buy_index_fund(
            ctx.author.id, fund_info["ticker"], fund_info["name"], shares, price,
        )
        if not result["success"]:
            return await lb._send_response(ctx, f"❌ {result['reason']}. Cost would be **{total_cost:,}** Bucks.")

        embed = discord.Embed(title="📊 Index Fund Purchased!", colour=discord.Colour.green())
        embed.description = (
            f"Bought **{shares}** shares of **{fund_info['ticker']}** ({fund_info['name']}) @ **${price:.2f}**\n\n"
            f"💰 Total Cost: **{total_cost:,}** Bucks\n"
            f"🏦 Bank Balance: **{result['bank_balance']:,}**"
        )
        embed.set_footer(text=f"Position ID: {result['position_id']}")
        await lb._send_response(ctx, embed=embed)

    async def _index_sell(self, ctx, position_id: str | None):
        lb = self.lb
        if not position_id:
            return await lb._send_response(ctx, "❌ Usage: `!index sell <position_id>`")

        position_id = position_id.strip().upper()
        positions = self.ledger.get_index_fund_positions(ctx.author.id)
        pos = next((p for p in positions if p["position_id"] == position_id), None)
        if pos is None:
            return await lb._send_response(ctx, f"❌ No index fund position found with ID `{position_id}`.")

        price = await _fetch_stock_price(pos["ticker"])
        if price is None:
            return await lb._send_response(
                ctx, f"❌ Could not fetch current price for **{pos['fund_name']}**. Try again later."
            )

        result = await self.ledger.sell_index_fund(ctx.author.id, position_id, price)
        if not result["success"]:
            return await lb._send_response(ctx, f"❌ {result['reason']}")

        pnl_emoji = "📈" if result["pnl"] >= 0 else "📉"
        colour = discord.Colour.green() if result["pnl"] >= 0 else discord.Colour.red()
        embed = discord.Embed(title=f"{pnl_emoji} Index Fund Sold!", colour=colour)
        embed.description = (
            f"Sold **{pos['shares']}** shares of **{pos['ticker']}** ({pos['fund_name']}) @ **${price:.2f}**\n\n"
            f"💰 Proceeds: **{result['proceeds']:,}** Bucks\n"
            f"📊 Cost Basis: **{result['cost_basis']:,}**\n"
            f"{'📈' if result['pnl'] >= 0 else '📉'} P&L: **{result['pnl']:+,}** Bucks\n"
            f"🏦 Bank Balance: **{result['bank_balance']:,}**"
        )
        await lb._send_response(ctx, embed=embed)

    async def _index_check(self, ctx):
        lb = self.lb
        positions = self.ledger.get_index_fund_positions(ctx.author.id)
        if not positions:
            return await lb._send_response(ctx, "ℹ️ You have no index fund positions. Use `!index buy <fund> <shares>`.")

        embed = discord.Embed(
            title=f"📊 {ctx.author.display_name}'s Index Funds",
            colour=discord.Colour.gold(),
        )
        for pos in positions:
            price = await _fetch_stock_price(pos["ticker"])
            cost = int(pos["shares"] * pos["buy_price"])
            if price:
                current_val = int(pos["shares"] * price)
                pnl = current_val - cost
                pnl_str = f"**{pnl:+,}** {'📈' if pnl >= 0 else '📉'}"
                val_str = f"Current: **{current_val:,}** · P&L: {pnl_str}"
            else:
                val_str = "Price unavailable"
            embed.add_field(
                name=f"{pos['ticker']} ({pos['fund_name']}) — `{pos['position_id']}`",
                value=f"{pos['shares']} shares @ ${pos['buy_price']:.2f} (cost: {cost:,})\n{val_str}",
                inline=False,
            )
        await lb._send_response(ctx, embed=embed)

    async def _index_list(self, ctx):
        lb = self.lb
        lines = []
        for key, info in INDEX_FUNDS.items():
            price = await _fetch_stock_price(info["ticker"])
            price_str = f"${price:.2f}" if price else "unavailable"
            lines.append(f"**{info['ticker']}** ({info['name']}) — {price_str} · key: `{key}`")

        embed = discord.Embed(
            title="📊 Available Index Funds",
            description="\n".join(lines),
            colour=discord.Colour.blurple(),
        )
        p = getattr(self.bot, "command_prefix", "!") or "!"
        embed.set_footer(text=f"Buy: {p}index buy <fund_key> <shares>")
        await lb._send_response(ctx, embed=embed)

    # ------------------------------------------------------------------
    # Net worth computation (used by leaderboard and portfolio)
    # ------------------------------------------------------------------

    async def compute_user_net_worth(self, user_id: int) -> int:
        """Return total net worth: wallet + bank + bonds + live investment values.

        Falls back to cost basis when a live price is unavailable.
        """
        lb = self.lb
        if not lb:
            return 0

        # Wallet
        stats = await lb.server_leaderboard.get_user_stats(user_id)
        total = stats.get("currency", 0)

        # Bank balance
        total += self.ledger.get_bank_balance(user_id)

        # Bonds (face value — always redeemable)
        for bond in self.ledger.get_active_bonds(user_id):
            total += bond["amount"]

        # Stocks
        for pos in self.ledger.get_stock_positions(user_id):
            price = await _fetch_stock_price(pos["ticker"])
            if price is not None:
                total += int(pos["shares"] * price)
            else:
                total += int(pos["shares"] * pos["buy_price"])

        # Crypto
        crypto_positions = self.ledger.get_crypto_positions(user_id)
        if crypto_positions:
            coin_ids = list({p["coin_id"] for p in crypto_positions})
            prices = await _fetch_crypto_prices_bulk(coin_ids)
            for pos in crypto_positions:
                price = prices.get(pos["coin_id"])
                if price:
                    total += int(pos["units"] * price)
                else:
                    total += pos["buy_cost_bucks"]

        # Commodities
        for pos in self.ledger.get_commodity_positions(user_id):
            price = await _fetch_stock_price(pos["ticker"])
            if price:
                total += int(pos["units"] * price)
            else:
                total += pos["buy_cost_bucks"]

        # Index Funds
        for pos in self.ledger.get_index_fund_positions(user_id):
            price = await _fetch_stock_price(pos["ticker"])
            if price:
                total += int(pos["shares"] * price)
            else:
                total += int(pos["shares"] * pos["buy_price"])

        return total

    # ------------------------------------------------------------------
    # !portfolio (also accessible as !bank portfolio)
    # ------------------------------------------------------------------

    @commands.hybrid_command(name="portfolio")
    async def portfolio_cmd(self, ctx):
        """View a unified summary of all your investments."""
        lb = self.lb
        if not lb:
            return
        if not await lb._ensure_allowed_channel(ctx):
            return
        if not await lb._ensure_not_high_roller_channel(ctx):
            return
        await self._build_and_send_portfolio(ctx)

    async def _build_and_send_portfolio(self, ctx):
        """Shared helper for !portfolio and !bank portfolio — builds and sends the portfolio embed."""
        lb = self.lb
        uid = ctx.author.id
        embed = discord.Embed(
            title=f"📊 {ctx.author.display_name}'s Investment Portfolio",
            colour=discord.Colour.gold(),
        )

        balance = self.ledger.get_bank_balance(uid)
        wallet_stats = await lb.server_leaderboard.get_user_stats(uid)
        embed.add_field(
            name="Balances",
            value=f"💼 Wallet: **{wallet_stats['currency']:,}** · 🏦 Bank: **{balance:,}**",
            inline=False,
        )

        grand_total_value = balance
        grand_total_cost = 0

        # Stocks
        stocks = self.ledger.get_stock_positions(uid)
        if stocks:
            lines = []
            for s in stocks[:10]:
                price = await _fetch_stock_price(s["ticker"])
                cost = int(s["shares"] * s["buy_price"])
                grand_total_cost += cost
                if price:
                    val = int(s["shares"] * price)
                    grand_total_value += val
                    pnl = val - cost
                    lines.append(f"**{s['ticker']}** {s['shares']}x — {pnl:+,} {'📈' if pnl >= 0 else '📉'}")
                else:
                    grand_total_value += cost
                    lines.append(f"**{s['ticker']}** {s['shares']}x — *price N/A*")
            more = f"\n*...and {len(stocks) - 10} more*" if len(stocks) > 10 else ""
            embed.add_field(name=f"Stocks ({len(stocks)})", value="\n".join(lines) + more, inline=False)

        # Crypto
        crypto = self.ledger.get_crypto_positions(uid)
        if crypto:
            coin_ids = list({p["coin_id"] for p in crypto})
            prices = await _fetch_crypto_prices_bulk(coin_ids)
            lines = []
            for c in crypto[:10]:
                price = prices.get(c["coin_id"])
                cost = c["buy_cost_bucks"]
                grand_total_cost += cost
                coin_info = CRYPTO_COINS.get(c["coin_id"], {"name": c["coin_id"]})
                if price:
                    val = int(c["units"] * price)
                    grand_total_value += val
                    pnl = val - cost
                    lines.append(f"**{c['symbol']}** ({coin_info.get('name', c['symbol'])}) — {pnl:+,} {'📈' if pnl >= 0 else '📉'}")
                else:
                    grand_total_value += cost
                    lines.append(f"**{c['symbol']}** — *price N/A*")
            embed.add_field(name=f"Crypto ({len(crypto)})", value="\n".join(lines), inline=False)

        # Commodities
        comms = self.ledger.get_commodity_positions(uid)
        if comms:
            lines = []
            for c in comms[:10]:
                price = await _fetch_stock_price(c["ticker"])
                cost = c["buy_cost_bucks"]
                grand_total_cost += cost
                if price:
                    val = int(c["units"] * price)
                    grand_total_value += val
                    pnl = val - cost
                    lines.append(f"**{c['ticker']}** ({c['display_name']}) — {pnl:+,} {'📈' if pnl >= 0 else '📉'}")
                else:
                    grand_total_value += cost
                    lines.append(f"**{c['ticker']}** ({c['display_name']}) — *price N/A*")
            embed.add_field(name=f"Commodities ({len(comms)})", value="\n".join(lines), inline=False)

        # Index Funds
        index_funds = self.ledger.get_index_fund_positions(uid)
        if index_funds:
            lines = []
            for f in index_funds[:10]:
                price = await _fetch_stock_price(f["ticker"])
                cost = int(f["shares"] * f["buy_price"])
                grand_total_cost += cost
                if price:
                    val = int(f["shares"] * price)
                    grand_total_value += val
                    pnl = val - cost
                    lines.append(f"**{f['ticker']}** ({f['fund_name']}) — {pnl:+,} {'📈' if pnl >= 0 else '📉'}")
                else:
                    grand_total_value += cost
                    lines.append(f"**{f['ticker']}** ({f['fund_name']}) — *price N/A*")
            embed.add_field(name=f"Index Funds ({len(index_funds)})", value="\n".join(lines), inline=False)

        # Bonds
        bonds = self.ledger.get_active_bonds(uid)
        if bonds:
            bond_value = sum(b["amount"] for b in bonds)
            grand_total_value += bond_value
            grand_total_cost += bond_value
            embed.add_field(
                name=f"Bonds ({len(bonds)})",
                value=f"Locked: **{bond_value:,}** Bucks",
                inline=False,
            )

        if not any([stocks, crypto, comms, index_funds, bonds]):
            embed.add_field(name="Investments", value="*No active investments.*", inline=False)

        embed.set_footer(text=f"Total Portfolio Value: {grand_total_value:,} Bucks (bank + investments)")
        await lb._send_response(ctx, embed=embed)


async def setup(bot):
    await bot.add_cog(Economy(bot))
