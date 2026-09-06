"""
Open MCEconomic API -- server side.

Implements the protocol a Minecraft server (SUM) speaks to treat this bot as the
authoritative owner of player **bank accounts**. The spec lives in the SUM repo as
``docs/OPEN_MCECONOMIC_API_SPECIFICATION``; this module is the conforming implementation of its core
profile plus the ``void`` and ``events`` capabilities.

Where the money actually is
---------------------------
There are two wallets and one bank, and only the bank is shared::

    Minecraft wallet  <--ATM-->  BANK  <--!deposit/!withdraw-->  Discord wallet

The Minecraft wallet (bills, shop spending) is local to the game and never reaches
us. The Discord wallet is what casino games stake. If this bridge touched the
Discord wallet, a shop purchase in Minecraft would move a player's stake mid-hand.
It therefore operates strictly on ``EconomyLedger`` bank balances.

Keeping game stats clean
------------------------
Money arriving from Minecraft is real, but it is not *play*. Three deliberate
choices keep it out of the game statistics:

* Ledger entries use their own ``tx_type`` values (``minecraft_*``). Every stats
  aggregation in ``cogs/economy.py`` filters by type, so these are invisible to
  interest/bond/stock/realised-P&L figures while still appearing in a user's
  transaction history -- which is where an audit trail belongs.
* Audit entries use the ``minecraft`` game key, which is listed in
  ``GamblingAudit._NON_GAMBLING_KEYS`` and so excluded from ``!house`` profit.
* Nothing here touches per-game win/loss counters. Those are written by the games
  themselves; a Minecraft transfer never calls them.

Wealth leaderboards *do* include this money, which is correct: it is genuinely the
player's balance, however they earned it.
"""

import logging
import os
import time
import uuid as uuid_module
from datetime import datetime, timezone

from aiohttp import web

from utils.mc_idempotency import IdempotencyStore, body_fingerprint
from utils.minecraft_links import normalize_uuid

logger = logging.getLogger(__name__)

PROTOCOL_VERSION = "1.0"
BASE_PATH = "/api/economic/v1"

# Bucks are whole numbers, so the protocol's minor unit *is* a Buck. SUM reads this
# from /health and rounds its own prices up to whole units before charging, so a
# fractional in-game price can never settle for less than it asked.
MINOR_UNIT_DIGITS = 0
CURRENCY_CODE = "BUCKS"
CURRENCY_SYMBOL = "$"

# Ledger transaction types. Distinct from "deposit"/"withdrawal", which mean a
# Discord-wallet move; these mean money crossing between Minecraft and the bank.
TX_TYPE_DEPOSIT = "minecraft_deposit"
TX_TYPE_WITHDRAWAL = "minecraft_withdrawal"
TX_TYPE_ADMIN = "minecraft_admin"
TX_TYPE_REVERSAL = "minecraft_reversal"

# Audit game key. Must appear in GamblingAudit._NON_GAMBLING_KEYS or Minecraft
# traffic would be counted as house profit.
AUDIT_GAME_KEY = "minecraft"

MAX_BATCH_ACCOUNTS = 100
MAX_TRANSACTION_AMOUNT = 1_000_000_000
MAX_EVENT_LIMIT = 500
DEFAULT_EVENT_LIMIT = 100

# Protocol header names.
H_PROTOCOL = "X-MCE-Protocol-Version"
H_INSTANCE = "X-MCE-Instance"
H_ENVIRONMENT = "X-MCE-Environment"
H_REQUEST_ID = "X-MCE-Request-Id"
H_IDEMPOTENCY = "Idempotency-Key"
H_ONLINE_MODE = "X-MCE-Online-Mode"
H_WORLD_ID = "X-MCE-World-Id"
H_WORLD_SEQ = "X-MCE-World-Seq"
H_SESSION_ID = "X-MCE-Session-Id"
H_INITIATOR_STATE = "X-MCE-Initiator-State"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class McEconomyAPI:
    """
    Protocol handlers, mounted onto the Activity API's aiohttp app.

    Kept out of ``cogs/activity_api.py`` on purpose: that module is already very
    large and serves a different consumer (the embedded web client, with Discord
    OAuth). This speaks a documented external protocol to a game server, with its
    own bearer token, and benefits from being testable on its own.
    """

    def __init__(self, bot, *, links_getter, ledger_getter, lb_getter):
        self.bot = bot
        # Resolved lazily through the Economy cog rather than held directly: cogs
        # can reload, and a stale reference would keep writing to a store nothing
        # else reads.
        self._links_getter = links_getter
        self._ledger_getter = ledger_getter
        self._lb_getter = lb_getter
        self.idempotency = IdempotencyStore()

        self._secret = os.getenv("MC_ECONOMY_SECRET")
        # Refuse offline-mode servers by default: without Mojang authentication a
        # UUID is an unverified claim, so "who owns this balance" has no answer.
        self._require_online_mode = (
            os.getenv("MC_ECONOMY_REQUIRE_ONLINE_MODE", "true").strip().lower()
            not in {"false", "0", "no"}
        )
        # Integrated servers are single-player worlds. Refused by default so a
        # local save cannot spend a shared balance.
        self._allow_integrated = (
            os.getenv("MC_ECONOMY_ALLOW_INTEGRATED", "false").strip().lower()
            in {"true", "1", "yes"}
        )
        # Highest world sequence seen per world id, for rollback detection.
        self._world_seq: dict[str, int] = {}
        self._rollback_alerted: set[str] = set()

    @property
    def enabled(self) -> bool:
        return bool(self._secret)

    @property
    def links(self):
        return self._links_getter()

    @property
    def ledger(self):
        return self._ledger_getter()

    @property
    def lb(self):
        return self._lb_getter()

    # ------------------------------------------------------------------ routes --

    def register(self, app: web.Application) -> None:
        """Mount the protocol onto an existing aiohttp app."""
        app.router.add_get(f"{BASE_PATH}/health", self.handle_health)
        app.router.add_get(f"{BASE_PATH}/getRequiredHeaders", self.handle_required_headers)
        app.router.add_post(f"{BASE_PATH}/resolveAccounts", self.handle_resolve_accounts)
        app.router.add_post(f"{BASE_PATH}/getBalances", self.handle_get_balances)
        app.router.add_get(f"{BASE_PATH}/getBalance", self.handle_get_balance)
        app.router.add_post(f"{BASE_PATH}/processTransaction", self.handle_process_transaction)
        app.router.add_get(f"{BASE_PATH}/getTransaction", self.handle_get_transaction)
        app.router.add_post(f"{BASE_PATH}/voidTransaction", self.handle_void_transaction)
        app.router.add_get(f"{BASE_PATH}/getEvents", self.handle_get_events)

    # --------------------------------------------------------------- envelopes --

    def _envelope(self, request: web.Request, **fields) -> dict:
        body = {
            "ok": True,
            "protocolVersion": PROTOCOL_VERSION,
            "requestId": request.headers.get(H_REQUEST_ID, ""),
            "serverTime": _now_iso(),
        }
        body.update(fields)
        return body

    def _ok(self, request: web.Request, **fields) -> web.Response:
        return web.json_response(self._envelope(request, **fields),
                                 headers={H_PROTOCOL: PROTOCOL_VERSION})

    def _fail(self, request: web.Request, status: int, code: str, message: str,
              *, retryable: bool = False, details: dict | None = None,
              extra: dict | None = None) -> web.Response:
        error = {
            "code": code,
            "message": message,
            "retryable": bool(retryable),
        }
        if details:
            error["details"] = details
        body = self._envelope(request)
        body["ok"] = False
        body["error"] = error
        if extra:
            body.update(extra)
        return web.json_response(body, status=status,
                                 headers={H_PROTOCOL: PROTOCOL_VERSION})

    # -------------------------------------------------------------------- auth --

    def _authenticate(self, request: web.Request) -> web.Response | None:
        """Bearer token, protocol version, and environment policy. None if allowed."""
        if not self._secret:
            return self._fail(request, 503, "SERVICE_UNAVAILABLE",
                              "The Minecraft economy bridge is not configured.",
                              retryable=False)

        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            return self._fail(request, 401, "UNAUTHENTICATED",
                              "Missing bearer token.")
        token = header[len("Bearer "):].strip()
        # Constant-time compare: a token is a password, and an early-exit compare
        # leaks its prefix to anyone who can time requests.
        if not _constant_time_equals(token, self._secret):
            return self._fail(request, 401, "UNAUTHENTICATED", "Invalid bearer token.")

        version = request.headers.get(H_PROTOCOL, PROTOCOL_VERSION)
        if version.split(".")[0] != PROTOCOL_VERSION.split(".")[0]:
            return self._fail(request, 400, "PROTOCOL_VERSION_UNSUPPORTED",
                              f"This service speaks protocol {PROTOCOL_VERSION}.")

        return self._check_environment(request)

    def _check_environment(self, request: web.Request) -> web.Response | None:
        """Environment policy, applied to every endpoint including /health.

        Applying it at /health too is deliberate: the client checks health at
        startup, so a server we will never serve learns that immediately instead of
        on a player's first purchase.
        """
        environment = (request.headers.get(H_ENVIRONMENT) or "").strip().lower()
        if environment == "integrated" and not self._allow_integrated:
            return self._fail(
                request, 403, "ENVIRONMENT_REJECTED",
                "This economy does not accept transactions from single-player worlds.",
                details={"reason": "integrated_server_refused", "environment": environment},
            )

        if self._require_online_mode:
            online = (request.headers.get(H_ONLINE_MODE) or "").strip().lower()
            if online in {"false", "0", "no"}:
                return self._fail(
                    request, 403, "ENVIRONMENT_REJECTED",
                    "This economy requires an online-mode server: without Mojang "
                    "authentication a Minecraft UUID is an unverified claim.",
                    details={"reason": "online_mode_required", "onlineMode": False},
                )
        return None

    def _note_world_sequence(self, request: web.Request) -> None:
        """Rollback detection.

        The counter lives in the Minecraft world save, so a restored backup brings
        it back down with it. Seeing a sequence at or below one already recorded
        means in-world state has reverted while our ledger has not -- the classic
        duplication exploit. Alerting rather than refusing: a legitimate restore
        after hardware failure looks identical and needs a human decision.
        """
        world_id = (request.headers.get(H_WORLD_ID) or "").strip()
        raw_seq = (request.headers.get(H_WORLD_SEQ) or "").strip()
        if not world_id or not raw_seq:
            return
        try:
            seq = int(raw_seq)
        except ValueError:
            return
        highest = self._world_seq.get(world_id)
        if highest is not None and seq <= highest:
            if world_id not in self._rollback_alerted:
                self._rollback_alerted.add(world_id)
                logger.error(
                    "[mc-economy] World %s reported sequence %d, at or below the %d "
                    "already recorded. The world save may have been rolled back while "
                    "the ledger was not -- money spent in the reverted window is still "
                    "credited here. Investigate before trusting further transactions.",
                    world_id, seq, highest,
                )
            return
        self._world_seq[world_id] = seq
        self._rollback_alerted.discard(world_id)

    # ------------------------------------------------------------------ health --

    async def handle_health(self, request: web.Request) -> web.Response:
        denied = self._authenticate(request)
        if denied is not None:
            return denied
        return self._ok(
            request,
            status="ok",
            implementation={"name": "discord-bot-economy", "version": PROTOCOL_VERSION},
            currency={
                "code": CURRENCY_CODE,
                "symbol": CURRENCY_SYMBOL,
                "minorUnitDigits": MINOR_UNIT_DIGITS,
                "displayName": "Bucks",
            },
            capabilities={
                "void": True,
                "events": True,
                "headerPolicy": True,
                "autoProvisionAccounts": True,
                "offlinePlayers": True,
                # Not offered: this ledger has no hold mechanism, no fee field, and
                # no absolute-set endpoint. SUM degrades around each of these.
                "setBalance": False,
                "holds": False,
                "ledger": False,
                "leaderboard": False,
                "fees": False,
                "negativeBalances": False,
                "preflight": False,
                "strictTransactionTypes": False,
            },
            settledPartyTypes=["player"],
            requiredHeaders=self._required_header_names(),
            limits={
                "maxBatchAccounts": MAX_BATCH_ACCOUNTS,
                "maxTransactionAmount": MAX_TRANSACTION_AMOUNT,
                "requestsPerMinute": 600,
                "idempotencyRetentionHours": 72,
            },
        )

    def _required_header_names(self) -> list[str]:
        names = ["Authorization", H_ENVIRONMENT]
        if self._require_online_mode:
            names.append(H_ONLINE_MODE)
        return names

    async def handle_required_headers(self, request: web.Request) -> web.Response:
        denied = self._authenticate(request)
        if denied is not None:
            return denied
        headers = [
            {
                "name": "Authorization",
                "requirement": "required",
                "appliesTo": "*",
                "description": "Bearer token issued by the bot operator.",
            },
            {
                "name": H_IDEMPOTENCY,
                "requirement": "required",
                "appliesTo": [f"{BASE_PATH}/processTransaction",
                              f"{BASE_PATH}/voidTransaction"],
                "description": "UUIDv4, stable across retries of one logical operation.",
            },
            {
                "name": H_ENVIRONMENT,
                "requirement": "required",
                "appliesTo": "*",
                "acceptedValues": (["dedicated", "integrated"] if self._allow_integrated
                                   else ["dedicated"]),
                "description": ("Single-player worlds are accepted." if self._allow_integrated
                                else "This economy only accepts dedicated servers."),
            },
            {
                "name": H_ONLINE_MODE,
                "requirement": "required" if self._require_online_mode else "recommended",
                "appliesTo": "*",
                "acceptedValues": ["true"] if self._require_online_mode else None,
                "description": ("Offline-mode servers cannot authenticate a UUID."
                                if self._require_online_mode
                                else "Recorded for audit."),
            },
            {
                "name": H_WORLD_SEQ,
                "requirement": "recommended",
                "appliesTo": [f"{BASE_PATH}/processTransaction"],
                "description": "Used for world-rollback detection; requests without it are unchecked.",
            },
        ]
        for entry in headers:
            if entry.get("acceptedValues") is None:
                entry.pop("acceptedValues", None)
        return self._ok(request, headers=headers, policyVersion="2026-08-01")

    # ---------------------------------------------------------------- accounts --

    def _account_view(self, uid: int) -> dict:
        """The protocol's balance object for a linked Discord user."""
        ledger = self.ledger
        balance = ledger.get_bank_balance(uid) if ledger else 0
        return {
            "accountId": str(uid),
            "balance": int(balance),
            "available": int(balance),
            "held": 0,
            "currency": CURRENCY_CODE,
            "version": ledger.get_account_version(uid) if ledger else 0,
            "status": "active",
        }

    def _link_instructions(self, player_uuid: str) -> str:
        """The message a Minecraft server relays verbatim into an unlinked player's chat.

        Includes the UUID we were just asked about, so the player can copy the whole
        command rather than going and looking their own id up. This is the only place
        that id is known at the moment they need it -- the bot cannot derive it, and a
        player has no easy way to read it in game.

        It must say UUID, not username: !mclink rejects names on purpose, because they
        change and get re-issued.
        """
        prefix = "!"
        bot = getattr(self, "bot", None)
        candidate = getattr(bot, "command_prefix", None) if bot else None
        if isinstance(candidate, str) and candidate:
            prefix = candidate
        return (f"Run  {prefix}mclink {player_uuid}  in Discord to link this Minecraft "
                f"account to your bank.")

    async def handle_resolve_accounts(self, request: web.Request) -> web.Response:
        denied = self._authenticate(request)
        if denied is not None:
            return denied
        try:
            payload = await request.json()
        except Exception:
            return self._fail(request, 400, "MALFORMED_REQUEST", "Body is not valid JSON.")

        players = payload.get("players")
        if not isinstance(players, list) or not players:
            return self._fail(request, 400, "MALFORMED_REQUEST",
                              "'players' must be a non-empty array.")
        if len(players) > MAX_BATCH_ACCOUNTS:
            return self._fail(request, 400, "MALFORMED_REQUEST",
                              f"At most {MAX_BATCH_ACCOUNTS} players per call.")

        accounts = []
        for entry in players:
            if not isinstance(entry, dict):
                continue
            raw_uuid = entry.get("playerUuid")
            normalized = normalize_uuid(raw_uuid)
            if not normalized:
                accounts.append({
                    "playerUuid": str(raw_uuid or ""),
                    "resolved": False,
                    "reason": "MALFORMED_REQUEST",
                })
                continue

            uid = self.links.discord_id_for(normalized)
            if uid is None:
                # Not an error: an unlinked player is an expected state, and the
                # client shows the instruction below rather than failing the batch.
                accounts.append({
                    "playerUuid": normalized,
                    "resolved": False,
                    "reason": "ACCOUNT_NOT_LINKED",
                    "linkInstructions": self._link_instructions(normalized),
                })
                continue

            name = entry.get("playerName")
            if name:
                await self.links.touch_name(normalized, str(name))
            accounts.append({
                "playerUuid": normalized,
                "resolved": True,
                "accountId": str(uid),
                "displayName": self.links.name_for(uid) or str(name or ""),
                "status": "active",
                "created": False,
            })
        return self._ok(request, accounts=accounts)

    async def handle_get_balances(self, request: web.Request) -> web.Response:
        denied = self._authenticate(request)
        if denied is not None:
            return denied
        try:
            payload = await request.json()
        except Exception:
            return self._fail(request, 400, "MALFORMED_REQUEST", "Body is not valid JSON.")

        uuids = payload.get("playerUuids") or []
        account_ids = payload.get("accountIds") or []
        if not isinstance(uuids, list) or not isinstance(account_ids, list):
            return self._fail(request, 400, "MALFORMED_REQUEST",
                              "'playerUuids' and 'accountIds' must be arrays.")
        if not uuids and not account_ids:
            return self._fail(request, 400, "MALFORMED_REQUEST",
                              "Supply at least one of 'playerUuids' or 'accountIds'.")
        if len(uuids) + len(account_ids) > MAX_BATCH_ACCOUNTS:
            return self._fail(request, 400, "MALFORMED_REQUEST",
                              f"At most {MAX_BATCH_ACCOUNTS} accounts per call.")

        balances = []
        unresolved = []
        for raw in uuids:
            normalized = normalize_uuid(raw)
            uid = self.links.discord_id_for(normalized) if normalized else None
            if uid is None:
                entry = {
                    "playerUuid": normalized or str(raw or ""),
                    "reason": "ACCOUNT_NOT_LINKED",
                }
                # Same wording resolveAccounts gives, for the same reason: the client
                # shows this verbatim, and only the bot knows how its accounts are
                # created. A bare reason code leaves the player with no next step.
                if normalized:
                    entry["linkInstructions"] = self._link_instructions(normalized)
                unresolved.append(entry)
                continue
            view = self._account_view(uid)
            view["playerUuid"] = normalized
            balances.append(view)

        for raw in account_ids:
            try:
                uid = int(raw)
            except (TypeError, ValueError):
                unresolved.append({"accountId": str(raw), "reason": "UNKNOWN_ACCOUNT"})
                continue
            view = self._account_view(uid)
            linked = self.links.uuid_for(uid)
            if linked:
                view["playerUuid"] = linked
            balances.append(view)

        return self._ok(request, balances=balances, unresolved=unresolved)

    async def handle_get_balance(self, request: web.Request) -> web.Response:
        denied = self._authenticate(request)
        if denied is not None:
            return denied
        normalized = normalize_uuid(request.query.get("playerUuid"))
        uid = self.links.discord_id_for(normalized) if normalized else None
        if uid is None:
            raw_account = request.query.get("accountId")
            if raw_account:
                try:
                    uid = int(raw_account)
                except ValueError:
                    uid = None
        if uid is None:
            # A well-formed but unlinked UUID is not an unknown account: the player
            # exists and has a route to fixing this. Say so, and say how — matching
            # resolveAccounts and processTransaction. UNKNOWN_ACCOUNT stays for the
            # cases that really are unidentifiable, like a bad accountId.
            if normalized:
                return self._fail(
                    request, 409, "ACCOUNT_NOT_LINKED",
                    "That Minecraft account is not linked to a Discord user.",
                    details={
                        "playerUuid": normalized,
                        "linkInstructions": self._link_instructions(normalized),
                    },
                )
            return self._fail(request, 404, "UNKNOWN_ACCOUNT",
                              "No linked account for that identity.")
        view = self._account_view(uid)
        if normalized:
            view["playerUuid"] = normalized
        return self._ok(request, balance=view)


    # ------------------------------------------------------------ transactions --

    @staticmethod
    def _party_player_uuid(party) -> str | None:
        if not isinstance(party, dict):
            return None
        if party.get("type") != "player":
            return None
        return normalize_uuid(party.get("playerUuid"))

    @staticmethod
    def _party_label(party) -> str:
        """Short human-readable counterparty, for the ledger's details string."""
        if not isinstance(party, dict):
            return "unknown"
        kind = str(party.get("type") or "unknown")
        if kind == "player":
            return party.get("playerName") or party.get("playerUuid") or "player"
        identifier = party.get("id") or party.get("name")
        return f"{kind}:{identifier}" if identifier else kind

    async def handle_process_transaction(self, request: web.Request) -> web.Response:
        denied = self._authenticate(request)
        if denied is not None:
            return denied
        self._note_world_sequence(request)

        try:
            payload = await request.json()
        except Exception:
            return self._fail(request, 400, "MALFORMED_REQUEST", "Body is not valid JSON.")
        if not isinstance(payload, dict):
            return self._fail(request, 400, "MALFORMED_REQUEST", "Body must be an object.")

        header_key = request.headers.get(H_IDEMPOTENCY, "").strip()
        body_key = str(payload.get("idempotencyKey") or "").strip()
        if header_key and body_key and header_key != body_key:
            return self._fail(request, 400, "MALFORMED_REQUEST",
                              "Idempotency-Key header and body disagree.")
        key = header_key or body_key
        if not key:
            return self._fail(request, 400, "MALFORMED_REQUEST",
                              "An Idempotency-Key is required for this endpoint.")

        validation = self._validate_transaction(request, payload)
        if isinstance(validation, web.Response):
            return validation
        uid, delta, tx_type, amount = validation

        fingerprint = body_fingerprint(payload)
        state = await self.idempotency.lookup(key, fingerprint)
        if state["state"] == "replay":
            # Return the stored answer verbatim, flagged as a replay. Applying it
            # again is exactly the double-charge idempotency exists to prevent.
            stored = dict(state["response"])
            transaction = stored.get("transaction")
            if isinstance(transaction, dict):
                transaction = dict(transaction)
                transaction["replayed"] = True
                stored["transaction"] = transaction
            return web.json_response(stored, status=state["status"],
                                     headers={H_PROTOCOL: PROTOCOL_VERSION})
        if state["state"] == "conflict":
            return self._fail(request, 409, "IDEMPOTENCY_KEY_REUSED",
                              "That idempotency key was already used for a different "
                              "transaction.")
        if state["state"] == "in_progress":
            return self._fail(request, 409, "IDEMPOTENCY_IN_PROGRESS",
                              "An identical request is still being processed.",
                              retryable=True)

        try:
            return await self._apply_transaction(
                request, payload, key, fingerprint,
                uid=uid, delta=delta, tx_type=tx_type, amount=amount,
            )
        except Exception:
            # Release rather than store: a crash here is not an outcome, and
            # recording it would make a transient failure permanent for this key.
            await self.idempotency.release(key)
            logger.exception("[mc-economy] processTransaction failed")
            return self._fail(request, 500, "INTERNAL_ERROR",
                              "The transaction could not be processed.", retryable=True)

    def _validate_transaction(self, request: web.Request, payload: dict):
        """Returns (uid, delta, tx_type, amount) or a failure Response."""
        raw_amount = payload.get("amount")
        if not isinstance(raw_amount, int) or isinstance(raw_amount, bool):
            return self._fail(request, 400, "AMOUNT_INVALID",
                              "'amount' must be an integer count of minor units.")
        if raw_amount < 0:
            return self._fail(request, 400, "AMOUNT_INVALID",
                              "'amount' must be non-negative; direction comes from the parties.")
        if raw_amount > MAX_TRANSACTION_AMOUNT:
            return self._fail(request, 400, "AMOUNT_INVALID",
                              f"'amount' exceeds the maximum of {MAX_TRANSACTION_AMOUNT}.")

        currency = payload.get("currency")
        if currency and str(currency) != CURRENCY_CODE:
            return self._fail(request, 400, "CURRENCY_MISMATCH",
                              f"This economy settles in {CURRENCY_CODE}.")

        source = payload.get("source")
        destination = payload.get("destination")
        source_uuid = self._party_player_uuid(source)
        dest_uuid = self._party_player_uuid(destination)
        if source_uuid is None and dest_uuid is None:
            return self._fail(request, 400, "NO_SETTLED_PARTY",
                              "At least one party must be a player.")
        if source_uuid is not None and dest_uuid is not None:
            # Both sides settled would be a player-to-player transfer. SUM keeps
            # those in its own local wallets and never sends them here, and this
            # ledger has no atomic two-account move, so refuse rather than fake it.
            return self._fail(request, 400, "UNSUPPORTED_TRANSACTION_TYPE",
                              "Player-to-player transfers are not settled by this economy.")

        if source_uuid is not None:
            player_uuid, delta, tx_type = source_uuid, -raw_amount, TX_TYPE_WITHDRAWAL
        else:
            player_uuid, delta, tx_type = dest_uuid, raw_amount, TX_TYPE_DEPOSIT

        uid = self.links.discord_id_for(player_uuid)
        if uid is None:
            return self._fail(
                request, 409, "ACCOUNT_NOT_LINKED",
                "That Minecraft account is not linked to a Discord user.",
                details={
                    "playerUuid": player_uuid,
                    "linkInstructions": self._link_instructions(player_uuid),
                },
            )
        return uid, delta, tx_type, raw_amount

    async def _apply_transaction(self, request, payload, key, fingerprint, *,
                                 uid, delta, tx_type, amount) -> web.Response:
        ledger = self.ledger
        if ledger is None:
            await self.idempotency.release(key)
            return self._fail(request, 503, "SERVICE_UNAVAILABLE",
                              "The economy ledger is unavailable.", retryable=True)

        # The client's own transaction type is preserved verbatim in the details
        # string. It is the only record of *why* the money moved -- "shop_purchase"
        # and "atm_withdraw" are indistinguishable once reduced to a signed amount.
        client_type = str(payload.get("type") or "unknown")
        reason = str(payload.get("reason") or "")
        counterparty = self._party_label(
            payload.get("destination") if delta < 0 else payload.get("source")
        )
        details = f"[minecraft:{client_type}] {reason or 'Minecraft transfer'} ({counterparty})"

        balance_before = ledger.get_bank_balance(uid)
        result = await ledger.apply_external(uid, delta, tx_type, details)
        if not result.get("success"):
            await self.idempotency.store(key, fingerprint, {}, status=409)
            shortfall = amount - balance_before if delta < 0 else 0
            return self._fail(
                request, 409, "INSUFFICIENT_FUNDS",
                f"Bank balance {balance_before} is below the required {amount}.",
                details={"balance": balance_before, "required": amount,
                         "shortfall": max(0, shortfall)},
                # Returning balances on a rejection lets the client correct a stale
                # cache and tell the player exactly how short they are, in one trip.
                extra={"balances": [self._account_view(uid)]},
            )

        await self._record_audit(uid, delta, balance_before, result["bank_balance"],
                                 client_type)

        transaction = {
            "transactionId": result["tx_id"],
            "status": "committed",
            "type": client_type,
            "amount": amount,
            "currency": CURRENCY_CODE,
            "fee": {"amount": 0},
            "source": payload.get("source"),
            "destination": payload.get("destination"),
            "postedAt": _now_iso(),
            "idempotencyKey": key,
            "replayed": False,
            "instance": payload.get("instance") or request.headers.get(H_INSTANCE, ""),
        }
        body = self._envelope(request, transaction=transaction,
                              balances=[self._account_view(uid)])
        await self.idempotency.store(key, fingerprint, body, status=200)
        return web.json_response(body, headers={H_PROTOCOL: PROTOCOL_VERSION})

    async def _record_audit(self, uid: int, delta: int, before: int, after: int,
                            client_type: str) -> None:
        """Mirror the movement into the gambling audit log.

        Uses the `minecraft` game key, which lives in
        ``GamblingAudit._NON_GAMBLING_KEYS`` so this never lands in ``!house``
        profit. The client's own transaction type rides along in `outcome`, so an
        admin reading the audit can tell a shop sale from an ATM withdrawal.
        """
        lb = self.lb
        audit = getattr(lb, "gambling_audit", None) if lb else None
        if audit is None:
            return
        try:
            username = self.links.name_for(uid) or None
            await audit.record_result(
                user_id=uid,
                username=username,
                display_name=username,
                game=AUDIT_GAME_KEY,
                amount_delta=int(delta),
                balance_before=int(before),
                balance_after=int(after),
                outcome=str(client_type),
            )
        except Exception:
            # An audit failure must not undo a settled transaction; log and move on.
            logger.exception("[mc-economy] Failed to write audit entry for %s", uid)

    async def handle_get_transaction(self, request: web.Request) -> web.Response:
        """Recovery path: did this operation actually apply?

        A definitive 404 tells the client the transaction was never applied and it
        may safely retry. That is why an unreadable store must not 404 -- see below.
        """
        denied = self._authenticate(request)
        if denied is not None:
            return denied

        key = (request.query.get("idempotencyKey") or "").strip()
        tx_id = (request.query.get("transactionId") or "").strip()

        if key:
            stored = await self.idempotency.peek(key)
            if stored is not None:
                body = dict(stored["response"])
                transaction = body.get("transaction")
                if isinstance(transaction, dict):
                    transaction = dict(transaction)
                    transaction["replayed"] = True
                    body["transaction"] = transaction
                return web.json_response(body, status=stored["status"],
                                         headers={H_PROTOCOL: PROTOCOL_VERSION})
            # Definitive: nothing was ever recorded under this key, so the client
            # may safely retry from scratch.
            return self._fail(request, 404, "TRANSACTION_NOT_FOUND",
                              "No transaction was recorded for that key.")

        if tx_id:
            ledger = self.ledger
            tx = ledger.find_transaction(tx_id) if ledger else None
            if tx is None:
                return self._fail(request, 404, "TRANSACTION_NOT_FOUND",
                                  "No transaction with that id.")
            uid = int(tx.get("user_id", 0))
            return self._ok(request, transaction={
                "transactionId": tx.get("tx_id"),
                "status": "committed",
                "type": str(tx.get("tx_type") or ""),
                "amount": abs(int(tx.get("amount", 0))),
                "currency": CURRENCY_CODE,
                "postedAt": tx.get("timestamp"),
                "replayed": True,
            }, balances=[self._account_view(uid)])

        return self._fail(request, 400, "MALFORMED_REQUEST",
                          "Supply exactly one of 'transactionId' or 'idempotencyKey'.")

    async def handle_void_transaction(self, request: web.Request) -> web.Response:
        denied = self._authenticate(request)
        if denied is not None:
            return denied
        try:
            payload = await request.json()
        except Exception:
            return self._fail(request, 400, "MALFORMED_REQUEST", "Body is not valid JSON.")

        key = (request.headers.get(H_IDEMPOTENCY, "")
               or str(payload.get("idempotencyKey") or "")).strip()
        if not key:
            return self._fail(request, 400, "MALFORMED_REQUEST",
                              "An Idempotency-Key is required for this endpoint.")

        tx_id = str(payload.get("transactionId") or "").strip()
        if not tx_id:
            return self._fail(request, 400, "MALFORMED_REQUEST",
                              "'transactionId' is required.")

        fingerprint = body_fingerprint(payload)
        state = await self.idempotency.lookup(key, fingerprint)
        if state["state"] == "replay":
            return web.json_response(state["response"], status=state["status"],
                                     headers={H_PROTOCOL: PROTOCOL_VERSION})
        if state["state"] == "conflict":
            return self._fail(request, 409, "IDEMPOTENCY_KEY_REUSED",
                              "That key was already used for a different reversal.")
        if state["state"] == "in_progress":
            return self._fail(request, 409, "IDEMPOTENCY_IN_PROGRESS",
                              "That reversal is still being processed.", retryable=True)

        ledger = self.ledger
        original = ledger.find_transaction(tx_id) if ledger else None
        if original is None:
            await self.idempotency.release(key)
            return self._fail(request, 404, "TRANSACTION_NOT_FOUND",
                              "No transaction with that id.")

        uid = int(original.get("user_id", 0))
        amount = int(original.get("amount", 0))
        reason = str(payload.get("reason") or "Reversal")
        balance_before = ledger.get_bank_balance(uid)

        # A reversal is a new, opposite entry rather than an edit: the ledger is
        # append-only, and the original must stay visible in a player's history.
        result = await ledger.apply_external(
            uid, -amount, TX_TYPE_REVERSAL,
            f"[minecraft:void] {reason} (reverses {tx_id})",
        )
        if not result.get("success"):
            await self.idempotency.release(key)
            return self._fail(request, 409, "NOT_VOIDABLE",
                              "Reversing that transaction would overdraw the account.",
                              extra={"balances": [self._account_view(uid)]})

        await self._record_audit(uid, -amount, balance_before,
                                 result["bank_balance"], "void")

        body = self._envelope(request, transaction={
            "transactionId": result["tx_id"],
            "status": "committed",
            "type": "void",
            "amount": abs(amount),
            "currency": CURRENCY_CODE,
            "voidsTransactionId": tx_id,
            "postedAt": _now_iso(),
            "idempotencyKey": key,
            "replayed": False,
        }, balances=[self._account_view(uid)])
        await self.idempotency.store(key, fingerprint, body, status=200)
        return web.json_response(body, headers={H_PROTOCOL: PROTOCOL_VERSION})

    # ------------------------------------------------------------- change feed --

    async def handle_get_events(self, request: web.Request) -> web.Response:
        """Balance changes made outside Minecraft, so the game can catch up.

        A pull feed rather than webhooks: a Minecraft server is usually behind NAT
        with no inbound reachability.
        """
        denied = self._authenticate(request)
        if denied is not None:
            return denied

        ledger = self.ledger
        if ledger is None:
            return self._fail(request, 503, "SERVICE_UNAVAILABLE",
                              "The economy ledger is unavailable.", retryable=True)

        raw_cursor = (request.query.get("cursor") or "").strip()
        if raw_cursor:
            try:
                cursor = int(raw_cursor)
            except ValueError:
                return self._fail(request, 400, "MALFORMED_REQUEST",
                                  "'cursor' must be a sequence number.")
        else:
            # No cursor means "start from now": replaying the whole ledger as fresh
            # events on a client's first poll would spam every player with old news.
            cursor = ledger.latest_seq()

        try:
            limit = int(request.query.get("limit") or DEFAULT_EVENT_LIMIT)
        except ValueError:
            limit = DEFAULT_EVENT_LIMIT
        limit = max(1, min(MAX_EVENT_LIMIT, limit))

        rows = ledger.get_transactions_since_seq(cursor, limit)
        events = []
        next_cursor = cursor
        for tx in rows:
            next_cursor = int(tx.get("seq", next_cursor))
            uid = int(tx.get("user_id", 0))
            player_uuid = self.links.uuid_for(uid)
            if not player_uuid:
                # Not a linked player: nothing in Minecraft to tell.
                continue
            balance = int(tx.get("balance_after", 0))
            events.append({
                "cursor": str(next_cursor),
                "kind": "balance_changed",
                "accountId": str(uid),
                "playerUuid": player_uuid,
                "balance": balance,
                "available": balance,
                "held": 0,
                "version": int(tx.get("version", 0)),
                "occurredAt": tx.get("timestamp"),
                "transaction": {
                    "transactionId": tx.get("tx_id"),
                    "type": str(tx.get("tx_type") or ""),
                    "amount": abs(int(tx.get("amount", 0))),
                    "reason": self._event_reason(tx),
                },
            })

        return self._ok(request, events=events, nextCursor=str(next_cursor),
                        hasMore=len(rows) >= limit)

    @staticmethod
    def _event_reason(tx: dict) -> str | None:
        """Player-facing note for a change that happened outside the game.

        Only for changes Minecraft did not cause -- echoing a player's own ATM
        deposit back at them a few seconds later is noise, not news.
        """
        tx_type = str(tx.get("tx_type") or "")
        if tx_type.startswith("minecraft_"):
            return None
        friendly = {
            "interest": "Bank interest paid",
            "deposit": "Deposit in Discord",
            "withdrawal": "Withdrawal in Discord",
            "bond_maturity": "A bond matured",
            "bond_early_cash": "A bond was cashed early",
        }
        return friendly.get(tx_type, f"Discord: {tx_type}") if tx_type else None


def _constant_time_equals(a: str, b: str) -> bool:
    """Length-independent comparison, so a mismatch does not leak where it differs."""
    import hmac
    return hmac.compare_digest(str(a), str(b))
