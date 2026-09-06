"""Economy ledger — bank accounts, bonds, stock portfolio, and transaction log.

This module manages the banking/investment side of the economy. It is the
economy's own audit system, separate from GamblingAudit:

- **EconomyLedger:** Tracks ALL internal economy operations (interest, bonds,
  stocks). These do NOT touch the player's wallet balance directly.
- **GamblingAudit (existing):** Only used for deposit/withdrawal operations
  since those change the player's wallet balance.
"""

import asyncio
import json
import logging
import os
import tempfile
import time
import uuid
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

ECONOMY_DATA_FILE = "data/economy.json"
CURRENT_SCHEMA_VERSION = 1
TX_RETENTION_DAYS = 31
_PURGE_INTERVAL_SECONDS = 3600


def _atomic_write(file_path: str, data) -> None:
    """Atomic synchronous JSON write via temp-file-then-rename."""
    target_dir = os.path.dirname(os.path.abspath(file_path))
    os.makedirs(target_dir, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", dir=target_dir, suffix=".tmp", delete=False, encoding="utf-8"
        ) as tmp:
            temp_path = tmp.name
            json.dump(data, tmp, indent=2, sort_keys=True)
        os.replace(temp_path, file_path)
    except Exception:
        logger.exception("Failed to write economy file %s", file_path)
        if temp_path is not None:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
        raise


class EconomyLedger:
    """Manages bank accounts, bonds, stock positions, and economy transactions."""

    def __init__(self, data_file: str = ECONOMY_DATA_FILE):
        self.data_file = data_file
        self._lock = asyncio.Lock()
        self._last_purge_time: float = 0.0
        self._data = self._load_data()
        # Build O(1) tx lookup index
        self._tx_index: dict[str, dict] = {
            tx["tx_id"]: tx
            for tx in self._data.get("transactions", [])
            if "tx_id" in tx
        }

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def _load_data(self) -> dict:
        backup_file = self.data_file + ".bak"
        data = self._try_load(self.data_file)
        if data is None:
            logger.warning("Primary economy file unreadable; trying backup")
            data = self._try_load(backup_file)
            if data is None:
                logger.warning("Backup also unreadable; starting fresh")
                return self._empty_data()

        # Save a known-good backup on successful load
        try:
            _atomic_write(backup_file, self._wrap(data))
        except Exception:
            logger.warning("Could not write economy backup", exc_info=True)

        return data

    @staticmethod
    def _try_load(path: str) -> dict | None:
        if not os.path.exists(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
        except (json.JSONDecodeError, OSError):
            return None
        # Unwrap versioned envelope
        if isinstance(raw, dict) and "schema_version" in raw:
            data = raw.get("data", raw)
        else:
            data = raw
        if not isinstance(data, dict):
            return None
        # Ensure required top-level keys
        data.setdefault("accounts", {})
        data.setdefault("transactions", [])
        data.setdefault("portfolio_snapshots", {})
        # Recover the change-feed cursor from the transactions rather than trusting the
        # stored value alone. `seq` went unpersisted for a while, so a file written by
        # that version reloads with no cursor and would restart numbering at 0 —
        # reissuing sequence numbers an API client has already consumed, which makes
        # every one of those events invisible to it forever. Taking the high-water mark
        # of what is on disk repairs such a file on first load.
        highest = 0
        for tx in data["transactions"]:
            if not isinstance(tx, dict):
                continue
            try:
                highest = max(highest, int(tx.get("seq") or 0))
            except (TypeError, ValueError):
                continue
        try:
            stored = int(data.get("seq") or 0)
        except (TypeError, ValueError):
            stored = 0
        data["seq"] = max(stored, highest)
        return data

    @staticmethod
    def _empty_data() -> dict:
        return {"accounts": {}, "transactions": [], "portfolio_snapshots": {}, "seq": 0}

    async def clear_all(self) -> dict:
        """Nuclear wipe of the banking and investment ledger. Called by the
        !reseteconomy command.

        Wipes all accounts (bank balances, bonds, stock/crypto/commodity
        positions, index fund holdings), all transactions, and all portfolio
        snapshots. Rebuilds the empty transaction index and persists. Idempotent.

        Returns a summary dict with before-counts so the reset command can
        report how much was wiped:
            accounts_cleared: int
            transactions_cleared: int
            snapshots_cleared: int
            total_bank_balance_wiped: int — sum of all bank balances that existed
        """
        async with self._lock:
            accounts_before = self._data.get("accounts", {})
            accounts_cleared = len(accounts_before)
            transactions_cleared = len(self._data.get("transactions", []))
            snapshots = self._data.get("portfolio_snapshots", {})
            snapshots_cleared = sum(len(user_snaps) for user_snaps in snapshots.values())

            total_bank_balance_wiped = 0
            for acc in accounts_before.values():
                if isinstance(acc, dict):
                    total_bank_balance_wiped += int(acc.get("balance", 0) or 0)

            # Carry the change-feed cursor across the wipe. Everything else here is
            # meant to go, but `seq` is a position an API client may already hold:
            # winding it back to 0 would make every transaction after the reset look
            # older than what that client has seen, and it would ignore them all.
            carried_seq = int(self._data.get("seq", 0))
            self._data = self._empty_data()
            self._data["seq"] = carried_seq
            self._tx_index = {}
            await self._save()

            return {
                "accounts_cleared": accounts_cleared,
                "transactions_cleared": transactions_cleared,
                "snapshots_cleared": snapshots_cleared,
                "total_bank_balance_wiped": total_bank_balance_wiped,
            }

    def get_portfolio_snapshots(self, user_id: int) -> dict[str, dict]:
        """Return {date_str: snapshot} for a user's portfolio snapshots."""
        uid = str(user_id)
        return self._data.get("portfolio_snapshots", {}).get(uid, {})

    async def record_portfolio_snapshot(self, user_id: int, date_str: str,
                                        total_value: int, cost_basis: int,
                                        positions: list[dict]) -> None:
        """Store a daily portfolio value snapshot for a user."""
        async with self._lock:
            snapshots = self._data.setdefault("portfolio_snapshots", {})
            user_snaps = snapshots.setdefault(str(user_id), {})
            user_snaps[date_str] = {
                "total_value": total_value,
                "cost_basis": cost_basis,
                "positions": positions,
                "timestamp": time.time(),
            }
            # Keep only the last 31 days of snapshots
            if len(user_snaps) > 31:
                sorted_dates = sorted(user_snaps.keys())
                for old_date in sorted_dates[:-31]:
                    del user_snaps[old_date]
            await self._save()

    @staticmethod
    def _wrap(data: dict) -> dict:
        return {"schema_version": CURRENT_SCHEMA_VERSION, "data": data}

    async def _save(self) -> None:
        snapshot = {
            "accounts": dict(self._data["accounts"]),
            "transactions": list(self._data["transactions"]),
            "portfolio_snapshots": dict(self._data.get("portfolio_snapshots", {})),
            # The change feed's cursor, and the one field here that is not simply a
            # copy of in-memory state. Leaving it out reset the counter to 0 on every
            # restart, so new transactions reused sequence numbers a Minecraft server
            # had already polled past and its next request skipped them in silence.
            "seq": int(self._data.get("seq", 0)),
        }
        await asyncio.to_thread(_atomic_write, self.data_file, self._wrap(snapshot))

    # ------------------------------------------------------------------
    # Purge
    # ------------------------------------------------------------------

    def _purge_old_transactions(self, now: float) -> bool:
        cutoff = now - (TX_RETENTION_DAYS * 86400)
        txs = self._data["transactions"]
        original = len(txs)
        self._data["transactions"] = [
            tx for tx in txs if tx.get("timestamp_unix", 0.0) >= cutoff
        ]
        if len(self._data["transactions"]) != original:
            self._tx_index = {
                tx["tx_id"]: tx
                for tx in self._data["transactions"]
                if "tx_id" in tx
            }
            return True
        return False

    async def _maybe_purge(self, now: float) -> None:
        if now - self._last_purge_time < _PURGE_INTERVAL_SECONDS:
            return
        self._last_purge_time = now
        if self._purge_old_transactions(now):
            await self._save()

    # ------------------------------------------------------------------
    # Account helpers
    # ------------------------------------------------------------------

    def _get_account(self, user_id: int) -> dict:
        uid = str(user_id)
        if uid not in self._data["accounts"]:
            self._data["accounts"][uid] = {
                "bank_balance": 0,
                "last_interest_time": 0.0,
                "last_withdrawal_time": 0.0,
                "bonds": [],
                "stocks": [],
                "crypto": [],
                "commodities": [],
                "index_funds": [],
                "version": 0,
            }
        else:
            # Backfill new fields for existing accounts
            acct = self._data["accounts"][uid]
            acct.setdefault("crypto", [])
            acct.setdefault("commodities", [])
            acct.setdefault("index_funds", [])
            acct.setdefault("version", 0)
        return self._data["accounts"][uid]

    def get_bank_balance(self, user_id: int) -> int:
        uid = str(user_id)
        acct = self._data["accounts"].get(uid)
        if acct is None:
            return 0
        return acct.get("bank_balance", 0)

    # ------------------------------------------------------------------
    # Transaction logging
    # ------------------------------------------------------------------

    @staticmethod
    def _build_tx_id(prefix: str = "ET") -> str:
        return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"

    async def _record_tx(self, *, user_id: int, tx_type: str, amount: int,
                         details: str = "") -> dict:
        """Record an economy transaction. Must be called under self._lock."""
        now = time.time()
        await self._maybe_purge(now)
        tx_id = self._build_tx_id()
        acct = self._get_account(user_id)
        acct["version"] = int(acct.get("version", 0)) + 1
        self._data["seq"] = int(self._data.get("seq", 0)) + 1
        entry = {
            "tx_id": tx_id,
            "user_id": int(user_id),
            "tx_type": tx_type,
            "amount": int(amount),
            "details": details,
            "timestamp": datetime.fromtimestamp(now, tz=timezone.utc).isoformat(),
            "timestamp_unix": now,
            # Added for the Minecraft economy bridge. `version` is the account's
            # monotonic revision, which the protocol requires so a remote cache can
            # discard a response that arrives out of order; `seq` orders every
            # transaction server-wide, backing the change feed's cursor.
            "version": acct["version"],
            "seq": self._data["seq"],
            "balance_after": acct.get("bank_balance", 0),
        }
        self._data["transactions"].append(entry)
        self._tx_index[tx_id] = entry
        return entry

    def get_user_transactions_by_type(
        self, user_id: int, tx_type: str | list[str],
        since_unix: float = 0.0,
    ) -> list[dict]:
        """Return transactions for *user_id* filtered by type(s) and time."""
        uid = int(user_id)
        types = {tx_type} if isinstance(tx_type, str) else set(tx_type)
        return [
            tx for tx in self._data["transactions"]
            if tx.get("user_id") == uid
            and tx.get("tx_type") in types
            and tx.get("timestamp_unix", 0.0) >= since_unix
        ]

    def sum_transaction_amounts(
        self, user_id: int, tx_type: str | list[str],
        since_unix: float = 0.0, field: str = "amount",
    ) -> int:
        """Sum a numeric *field* across matching transactions."""
        return sum(
            tx.get(field, 0)
            for tx in self.get_user_transactions_by_type(user_id, tx_type, since_unix)
        )

    def find_transaction(self, tx_id: str) -> dict | None:
        return self._tx_index.get(tx_id.strip().upper())

    def get_user_transactions(self, user_id: int, limit: int = 20) -> list[dict]:
        uid = int(user_id)
        txs = [tx for tx in self._data["transactions"] if tx.get("user_id") == uid]
        return txs[-limit:]

    # ------------------------------------------------------------------
    # Deposit / Withdraw
    # ------------------------------------------------------------------

    async def deposit(self, user_id: int, amount: int) -> dict:
        """Add funds to bank balance. Returns {success, bank_balance, tx_id}."""
        async with self._lock:
            acct = self._get_account(user_id)
            acct["bank_balance"] += amount
            tx = await self._record_tx(
                user_id=user_id, tx_type="deposit", amount=amount,
                details=f"Deposit {amount:,} to bank",
            )
            await self._save()
            return {
                "success": True,
                "bank_balance": acct["bank_balance"],
                "tx_id": tx["tx_id"],
            }

    async def withdraw(self, user_id: int, amount: int) -> dict:
        """Remove funds from bank balance. Returns {success, bank_balance, tx_id, reason?}."""
        async with self._lock:
            acct = self._get_account(user_id)
            if acct["bank_balance"] < amount:
                return {
                    "success": False,
                    "reason": "Insufficient bank balance",
                    "bank_balance": acct["bank_balance"],
                }
            acct["bank_balance"] -= amount
            tx = await self._record_tx(
                user_id=user_id, tx_type="withdrawal", amount=-amount,
                details=f"Withdraw {amount:,} from bank",
            )
            await self._save()
            return {
                "success": True,
                "bank_balance": acct["bank_balance"],
                "tx_id": tx["tx_id"],
            }

    def check_withdrawal_cooldown(self, user_id: int, cooldown_seconds: int) -> dict:
        """Check if user is on withdrawal cooldown. Returns {on_cooldown, remaining}."""
        acct = self._get_account(user_id)
        now = time.time()
        elapsed = now - acct.get("last_withdrawal_time", 0.0)
        if elapsed < cooldown_seconds:
            return {"on_cooldown": True, "remaining": int(cooldown_seconds - elapsed)}
        return {"on_cooldown": False, "remaining": 0}

    async def set_withdrawal_time(self, user_id: int) -> None:
        """Mark the current time as last withdrawal. Call after a successful withdraw."""
        async with self._lock:
            acct = self._get_account(user_id)
            acct["last_withdrawal_time"] = time.time()
            await self._save()

    # ------------------------------------------------------------------
    # Interest
    # ------------------------------------------------------------------

    async def pay_interest(self, user_id: int, rate: float, cap: int) -> dict:
        """Pay daily interest on bank balance. Returns {paid, new_balance} or {paid: 0} if already paid."""
        async with self._lock:
            acct = self._get_account(user_id)
            balance = acct["bank_balance"]
            if balance <= 0:
                return {"paid": 0, "new_balance": balance}

            interest = min(int(balance * rate), cap)
            if interest <= 0:
                return {"paid": 0, "new_balance": balance}

            acct["bank_balance"] += interest
            acct["last_interest_time"] = time.time()
            await self._record_tx(
                user_id=user_id, tx_type="interest", amount=interest,
                details=f"Daily interest: {rate*100:.1f}% on {balance:,} = {interest:,} (cap {cap:,})",
            )
            await self._save()
            return {"paid": interest, "new_balance": acct["bank_balance"]}

    def get_account_version(self, user_id: int) -> int:
        """The account's monotonic revision, bumped on every balance change.

        The Open MCEconomic API requires this so a Minecraft server can discard a
        balance response that arrives out of order -- without it, a slow batch read
        landing after a fast transaction would roll a player's balance backwards.
        """
        acct = self._data["accounts"].get(str(user_id))
        return int(acct.get("version", 0)) if acct else 0

    def get_transactions_since_seq(self, since_seq: int, limit: int = 100) -> list[dict]:
        """Transactions with a sequence above `since_seq`, oldest first.

        Backs the change feed the Minecraft server polls, which is how a deposit
        made in Discord shows up in game. Transactions predating the bridge have no
        `seq` and are skipped rather than replayed as fresh events.
        """
        out = []
        for tx in self._data.get("transactions", []):
            seq = tx.get("seq")
            if seq is None or int(seq) <= int(since_seq):
                continue
            out.append(tx)
            if len(out) >= limit:
                break
        out.sort(key=lambda t: int(t.get("seq", 0)))
        return out

    def latest_seq(self) -> int:
        """Current top of the sequence, for a client starting its feed from 'now'."""
        return int(self._data.get("seq", 0))

    async def apply_external(self, user_id: int, delta: int, tx_type: str,
                             details: str = "") -> dict:
        """
        Apply a balance change originating outside Discord, recording its own
        transaction type.

        Used by the Minecraft economy bridge. Deliberately separate from
        `deposit`/`withdraw`: those mean "the user moved money between their Discord
        wallet and the bank" and are typed accordingly, whereas this is money
        crossing in or out of the Discord economy entirely. Keeping the types
        distinct is what lets the stats and house-profit aggregations ignore it.

        Returns {success, bank_balance, version, tx_id, reason?}.
        """
        async with self._lock:
            acct = self._get_account(user_id)
            balance = acct["bank_balance"]
            if delta < 0 and balance < -delta:
                return {
                    "success": False,
                    "reason": "Insufficient bank balance",
                    "bank_balance": balance,
                    "version": int(acct.get("version", 0)),
                }
            acct["bank_balance"] = balance + int(delta)
            tx = await self._record_tx(
                user_id=user_id, tx_type=str(tx_type), amount=int(delta),
                details=details,
            )
            await self._save()
            return {
                "success": True,
                "bank_balance": acct["bank_balance"],
                "version": int(acct["version"]),
                "tx_id": tx["tx_id"],
            }

    def get_all_depositors(self) -> list[int]:
        """Return user IDs of all accounts with positive bank balance."""
        return [
            int(uid) for uid, acct in self._data["accounts"].items()
            if uid != "__schema_version__" and acct.get("bank_balance", 0) > 0
        ]

    # ------------------------------------------------------------------
    # Bonds
    # ------------------------------------------------------------------

    async def purchase_bond(self, user_id: int, bond_type: str, amount: int,
                            duration_days: int, yield_rate: float) -> dict:
        """Buy a bond with bank balance. Returns {success, bond_id, bank_balance}."""
        async with self._lock:
            acct = self._get_account(user_id)
            if acct["bank_balance"] < amount:
                return {"success": False, "reason": "Insufficient bank balance"}

            active = [b for b in acct["bonds"] if b["status"] == "active"]
            # Max bonds check is done by caller, but guard here too
            bond_id = self._build_tx_id("B")
            now = time.time()
            bond = {
                "bond_id": bond_id,
                "type": bond_type,
                "amount": amount,
                "purchase_time": now,
                "maturity_time": now + (duration_days * 86400),
                "yield_rate": yield_rate,
                "status": "active",
            }
            acct["bank_balance"] -= amount
            acct["bonds"].append(bond)
            await self._record_tx(
                user_id=user_id, tx_type="bond_purchase", amount=-amount,
                details=f"Bond {bond_id}: {bond_type} {amount:,} for {duration_days}d at {yield_rate*100:.0f}%",
            )
            await self._save()
            return {
                "success": True,
                "bond_id": bond_id,
                "bond": bond,
                "bank_balance": acct["bank_balance"],
            }

    async def mature_bond(self, user_id: int, bond_id: str) -> dict:
        """Cash out a matured bond. Returns {success, payout, bank_balance}."""
        async with self._lock:
            acct = self._get_account(user_id)
            bond = next((b for b in acct["bonds"] if b["bond_id"] == bond_id), None)
            if bond is None:
                return {"success": False, "reason": "Bond not found"}
            if bond["status"] != "active":
                return {"success": False, "reason": "Bond already cashed"}
            if time.time() < bond["maturity_time"]:
                return {"success": False, "reason": "Bond not yet matured"}

            interest_earned = int(bond["amount"] * bond["yield_rate"])
            payout = bond["amount"] + interest_earned
            bond["status"] = "matured"
            acct["bank_balance"] += payout
            tx = await self._record_tx(
                user_id=user_id, tx_type="bond_maturity", amount=payout,
                details=f"Bond {bond_id} matured: {bond['amount']:,} + {interest_earned:,} interest",
            )
            tx["principal"] = bond["amount"]
            tx["interest_earned"] = interest_earned
            await self._save()
            return {
                "success": True,
                "payout": payout,
                "interest_earned": payout - bond["amount"],
                "bank_balance": acct["bank_balance"],
            }

    async def early_cash_bond(self, user_id: int, bond_id: str,
                              penalty_rate: float) -> dict:
        """Cash out a bond early with penalty. Returns {success, payout, penalty, bank_balance}."""
        async with self._lock:
            acct = self._get_account(user_id)
            bond = next((b for b in acct["bonds"] if b["bond_id"] == bond_id), None)
            if bond is None:
                return {"success": False, "reason": "Bond not found"}
            if bond["status"] != "active":
                return {"success": False, "reason": "Bond already cashed"}

            now = time.time()
            elapsed_fraction = min(
                (now - bond["purchase_time"]) / (bond["maturity_time"] - bond["purchase_time"]),
                1.0,
            )
            full_interest = int(bond["amount"] * bond["yield_rate"])
            earned_interest = int(full_interest * elapsed_fraction)
            penalty = int(earned_interest * penalty_rate)
            net_interest = earned_interest - penalty
            payout = bond["amount"] + net_interest

            bond["status"] = "cashed_early"
            acct["bank_balance"] += payout
            tx = await self._record_tx(
                user_id=user_id, tx_type="bond_early_cash", amount=payout,
                details=(
                    f"Bond {bond_id} cashed early: {bond['amount']:,} principal"
                    f" + {net_interest:,} interest ({penalty:,} penalty)"
                ),
            )
            tx["principal"] = bond["amount"]
            tx["interest_earned"] = net_interest
            tx["penalty"] = penalty
            await self._save()
            return {
                "success": True,
                "payout": payout,
                "interest_earned": net_interest,
                "penalty": penalty,
                "bank_balance": acct["bank_balance"],
            }

    def get_active_bonds(self, user_id: int) -> list[dict]:
        acct = self._data["accounts"].get(str(user_id))
        if acct is None:
            return []
        return [b for b in acct.get("bonds", []) if b["status"] == "active"]

    def get_all_users_with_active_bonds(self) -> list[tuple[int, list[dict]]]:
        """Return [(user_id, [matured_bonds])] for bonds past maturity time."""
        now = time.time()
        results = []
        for uid, acct in self._data["accounts"].items():
            if uid == "__schema_version__":
                continue
            matured = [
                b for b in acct.get("bonds", [])
                if b["status"] == "active" and now >= b["maturity_time"]
            ]
            if matured:
                results.append((int(uid), matured))
        return results

    # ------------------------------------------------------------------
    # Stocks
    # ------------------------------------------------------------------

    async def buy_stock(self, user_id: int, ticker: str, shares: int,
                        price_per_share: float) -> dict:
        """Buy shares with bank balance. Returns {success, position_id, bank_balance}."""
        total_cost = int(shares * price_per_share)
        async with self._lock:
            acct = self._get_account(user_id)
            if acct["bank_balance"] < total_cost:
                return {"success": False, "reason": "Insufficient bank balance"}

            position_id = self._build_tx_id("S")
            position = {
                "position_id": position_id,
                "ticker": ticker.upper(),
                "shares": shares,
                "buy_price": price_per_share,
                "buy_time": time.time(),
            }
            acct["bank_balance"] -= total_cost
            acct["stocks"].append(position)
            await self._record_tx(
                user_id=user_id, tx_type="stock_buy", amount=-total_cost,
                details=f"Buy {shares}x {ticker.upper()} @ ${price_per_share:.2f} = {total_cost:,}",
            )
            await self._save()
            return {
                "success": True,
                "position_id": position_id,
                "position": position,
                "total_cost": total_cost,
                "bank_balance": acct["bank_balance"],
            }

    async def sell_stock(self, user_id: int, position_id: str,
                         current_price: float) -> dict:
        """Sell a stock position at current price. Returns {success, proceeds, pnl, bank_balance}."""
        async with self._lock:
            acct = self._get_account(user_id)
            pos = next(
                (s for s in acct["stocks"] if s["position_id"] == position_id), None
            )
            if pos is None:
                return {"success": False, "reason": "Position not found"}

            proceeds = int(pos["shares"] * current_price)
            cost_basis = int(pos["shares"] * pos["buy_price"])
            pnl = proceeds - cost_basis

            acct["stocks"].remove(pos)
            acct["bank_balance"] += proceeds
            tx = await self._record_tx(
                user_id=user_id, tx_type="stock_sell", amount=proceeds,
                details=(
                    f"Sell {pos['shares']}x {pos['ticker']} @ ${current_price:.2f}"
                    f" = {proceeds:,} (P&L: {pnl:+,})"
                ),
            )
            tx["cost_basis"] = cost_basis
            tx["pnl"] = pnl
            await self._save()
            return {
                "success": True,
                "proceeds": proceeds,
                "cost_basis": cost_basis,
                "pnl": pnl,
                "bank_balance": acct["bank_balance"],
            }

    def get_stock_positions(self, user_id: int) -> list[dict]:
        acct = self._data["accounts"].get(str(user_id))
        if acct is None:
            return []
        return list(acct.get("stocks", []))

    def get_all_users_with_stocks(self) -> list[int]:
        """Return user IDs of all accounts with at least one stock position."""
        return [
            int(uid) for uid, acct in self._data["accounts"].items()
            if uid != "__schema_version__" and acct.get("stocks")
        ]

    # ------------------------------------------------------------------
    # Cryptocurrency
    # ------------------------------------------------------------------

    async def buy_crypto(self, user_id: int, coin_id: str, symbol: str,
                         units: float, price_usd: float,
                         cost_bucks: int) -> dict:
        """Buy crypto with bank balance. Returns {success, position_id, bank_balance}."""
        async with self._lock:
            acct = self._get_account(user_id)
            if acct["bank_balance"] < cost_bucks:
                return {"success": False, "reason": "Insufficient bank balance"}

            position_id = self._build_tx_id("C")
            position = {
                "position_id": position_id,
                "coin_id": coin_id,
                "symbol": symbol,
                "units": units,
                "buy_price_usd": price_usd,
                "buy_cost_bucks": cost_bucks,
                "buy_time": time.time(),
            }
            acct["bank_balance"] -= cost_bucks
            acct["crypto"].append(position)
            await self._record_tx(
                user_id=user_id, tx_type="crypto_buy", amount=-cost_bucks,
                details=f"Buy {units:.8g} {symbol} @ ${price_usd:,.2f} = {cost_bucks:,}",
            )
            await self._save()
            return {
                "success": True,
                "position_id": position_id,
                "position": position,
                "total_cost": cost_bucks,
                "bank_balance": acct["bank_balance"],
            }

    async def sell_crypto(self, user_id: int, position_id: str,
                          current_price_usd: float) -> dict:
        """Sell a crypto position. Returns {success, proceeds, pnl, bank_balance}."""
        async with self._lock:
            acct = self._get_account(user_id)
            pos = next(
                (c for c in acct["crypto"] if c["position_id"] == position_id), None
            )
            if pos is None:
                return {"success": False, "reason": "Position not found"}

            proceeds = int(pos["units"] * current_price_usd)
            cost_basis = pos["buy_cost_bucks"]
            pnl = proceeds - cost_basis

            acct["crypto"].remove(pos)
            acct["bank_balance"] += proceeds
            tx = await self._record_tx(
                user_id=user_id, tx_type="crypto_sell", amount=proceeds,
                details=(
                    f"Sell {pos['units']:.8g} {pos['symbol']} @ ${current_price_usd:,.2f}"
                    f" = {proceeds:,} (P&L: {pnl:+,})"
                ),
            )
            tx["cost_basis"] = cost_basis
            tx["pnl"] = pnl
            await self._save()
            return {
                "success": True,
                "proceeds": proceeds,
                "cost_basis": cost_basis,
                "pnl": pnl,
                "bank_balance": acct["bank_balance"],
            }

    def get_crypto_positions(self, user_id: int) -> list[dict]:
        acct = self._data["accounts"].get(str(user_id))
        if acct is None:
            return []
        return list(acct.get("crypto", []))

    def get_all_users_with_crypto(self) -> list[int]:
        return [
            int(uid) for uid, acct in self._data["accounts"].items()
            if uid != "__schema_version__" and acct.get("crypto")
        ]

    # ------------------------------------------------------------------
    # Commodities
    # ------------------------------------------------------------------

    async def buy_commodity(self, user_id: int, ticker: str, display_name: str,
                            category: str, units: float, price_usd: float,
                            cost_bucks: int) -> dict:
        """Buy a commodity with bank balance. Returns {success, position_id, bank_balance}."""
        async with self._lock:
            acct = self._get_account(user_id)
            if acct["bank_balance"] < cost_bucks:
                return {"success": False, "reason": "Insufficient bank balance"}

            position_id = self._build_tx_id("M")
            position = {
                "position_id": position_id,
                "ticker": ticker,
                "display_name": display_name,
                "category": category,
                "units": units,
                "buy_price_usd": price_usd,
                "buy_cost_bucks": cost_bucks,
                "buy_time": time.time(),
            }
            acct["bank_balance"] -= cost_bucks
            acct["commodities"].append(position)
            await self._record_tx(
                user_id=user_id, tx_type="commodity_buy", amount=-cost_bucks,
                details=f"Buy {units:.8g} {display_name} @ ${price_usd:,.2f} = {cost_bucks:,}",
            )
            await self._save()
            return {
                "success": True,
                "position_id": position_id,
                "position": position,
                "total_cost": cost_bucks,
                "bank_balance": acct["bank_balance"],
            }

    async def sell_commodity(self, user_id: int, position_id: str,
                             current_price_usd: float) -> dict:
        """Sell a commodity position. Returns {success, proceeds, pnl, bank_balance}."""
        async with self._lock:
            acct = self._get_account(user_id)
            pos = next(
                (c for c in acct["commodities"] if c["position_id"] == position_id), None
            )
            if pos is None:
                return {"success": False, "reason": "Position not found"}

            proceeds = int(pos["units"] * current_price_usd)
            cost_basis = pos["buy_cost_bucks"]
            pnl = proceeds - cost_basis

            acct["commodities"].remove(pos)
            acct["bank_balance"] += proceeds
            tx = await self._record_tx(
                user_id=user_id, tx_type="commodity_sell", amount=proceeds,
                details=(
                    f"Sell {pos['units']:.8g} {pos['display_name']} @ ${current_price_usd:,.2f}"
                    f" = {proceeds:,} (P&L: {pnl:+,})"
                ),
            )
            tx["cost_basis"] = cost_basis
            tx["pnl"] = pnl
            await self._save()
            return {
                "success": True,
                "proceeds": proceeds,
                "cost_basis": cost_basis,
                "pnl": pnl,
                "bank_balance": acct["bank_balance"],
            }

    def get_commodity_positions(self, user_id: int) -> list[dict]:
        acct = self._data["accounts"].get(str(user_id))
        if acct is None:
            return []
        return list(acct.get("commodities", []))

    def get_all_users_with_commodities(self) -> list[int]:
        return [
            int(uid) for uid, acct in self._data["accounts"].items()
            if uid != "__schema_version__" and acct.get("commodities")
        ]

    # ------------------------------------------------------------------
    # Index Funds
    # ------------------------------------------------------------------

    async def buy_index_fund(self, user_id: int, ticker: str, fund_name: str,
                             shares: int, price_per_share: float) -> dict:
        """Buy index fund shares with bank balance. Returns {success, position_id, bank_balance}."""
        total_cost = int(shares * price_per_share)
        async with self._lock:
            acct = self._get_account(user_id)
            if acct["bank_balance"] < total_cost:
                return {"success": False, "reason": "Insufficient bank balance"}

            position_id = self._build_tx_id("I")
            position = {
                "position_id": position_id,
                "ticker": ticker.upper(),
                "fund_name": fund_name,
                "shares": shares,
                "buy_price": price_per_share,
                "buy_time": time.time(),
            }
            acct["bank_balance"] -= total_cost
            acct["index_funds"].append(position)
            await self._record_tx(
                user_id=user_id, tx_type="index_buy", amount=-total_cost,
                details=f"Buy {shares}x {ticker.upper()} ({fund_name}) @ ${price_per_share:.2f} = {total_cost:,}",
            )
            await self._save()
            return {
                "success": True,
                "position_id": position_id,
                "position": position,
                "total_cost": total_cost,
                "bank_balance": acct["bank_balance"],
            }

    async def sell_index_fund(self, user_id: int, position_id: str,
                              current_price: float) -> dict:
        """Sell an index fund position. Returns {success, proceeds, pnl, bank_balance}."""
        async with self._lock:
            acct = self._get_account(user_id)
            pos = next(
                (f for f in acct["index_funds"] if f["position_id"] == position_id), None
            )
            if pos is None:
                return {"success": False, "reason": "Position not found"}

            proceeds = int(pos["shares"] * current_price)
            cost_basis = int(pos["shares"] * pos["buy_price"])
            pnl = proceeds - cost_basis

            acct["index_funds"].remove(pos)
            acct["bank_balance"] += proceeds
            tx = await self._record_tx(
                user_id=user_id, tx_type="index_sell", amount=proceeds,
                details=(
                    f"Sell {pos['shares']}x {pos['ticker']} ({pos['fund_name']}) @ ${current_price:.2f}"
                    f" = {proceeds:,} (P&L: {pnl:+,})"
                ),
            )
            tx["cost_basis"] = cost_basis
            tx["pnl"] = pnl
            await self._save()
            return {
                "success": True,
                "proceeds": proceeds,
                "cost_basis": cost_basis,
                "pnl": pnl,
                "bank_balance": acct["bank_balance"],
            }

    def get_index_fund_positions(self, user_id: int) -> list[dict]:
        acct = self._data["accounts"].get(str(user_id))
        if acct is None:
            return []
        return list(acct.get("index_funds", []))

    def get_all_users_with_index_funds(self) -> list[int]:
        return [
            int(uid) for uid, acct in self._data["accounts"].items()
            if uid != "__schema_version__" and acct.get("index_funds")
        ]

    # ------------------------------------------------------------------
    # Admin / stats
    # ------------------------------------------------------------------

    def get_economy_stats(self) -> dict:
        """Aggregate economy stats for admin dashboard."""
        total_deposited = 0
        total_bonds_locked = 0
        total_stock_invested = 0
        total_crypto_invested = 0
        total_commodity_invested = 0
        total_index_invested = 0
        depositor_count = 0

        for uid, acct in self._data["accounts"].items():
            if uid == "__schema_version__":
                continue
            bal = acct.get("bank_balance", 0)
            if bal > 0:
                depositor_count += 1
            total_deposited += bal
            for bond in acct.get("bonds", []):
                if bond["status"] == "active":
                    total_bonds_locked += bond["amount"]
            for pos in acct.get("stocks", []):
                total_stock_invested += int(pos["shares"] * pos["buy_price"])
            for pos in acct.get("crypto", []):
                total_crypto_invested += pos.get("buy_cost_bucks", 0)
            for pos in acct.get("commodities", []):
                total_commodity_invested += pos.get("buy_cost_bucks", 0)
            for pos in acct.get("index_funds", []):
                total_index_invested += int(pos["shares"] * pos["buy_price"])

        return {
            "total_bank_balances": total_deposited,
            "depositor_count": depositor_count,
            "total_bonds_locked": total_bonds_locked,
            "total_stock_cost_basis": total_stock_invested,
            "total_crypto_cost_basis": total_crypto_invested,
            "total_commodity_cost_basis": total_commodity_invested,
            "total_index_cost_basis": total_index_invested,
            "transaction_count": len(self._data["transactions"]),
        }
