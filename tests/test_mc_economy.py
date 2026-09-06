"""
Tests for the Open MCEconomic API server (utils/mc_economy.py).

Two things are load-bearing here and get the most attention:

* **Idempotency.** A Minecraft server times out and retries. If a replay applies
  twice, players are charged twice; if a conflicting key is accepted, one
  operation silently overwrites another.
* **Stats isolation.** Minecraft money is real but is not play. It must not reach
  house profit or any per-game statistic.
"""

import json
import os
import tempfile

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from utils.EconomyLedger import EconomyLedger
from utils.mc_economy import (
    AUDIT_GAME_KEY,
    BASE_PATH,
    CURRENCY_CODE,
    TX_TYPE_DEPOSIT,
    TX_TYPE_WITHDRAWAL,
    McEconomyAPI,
)
from utils.mc_idempotency import IdempotencyStore, body_fingerprint
from utils.minecraft_links import MinecraftLinks, normalize_uuid

SECRET = "test-secret"
UUID_A = "11111111-1111-4111-8111-111111111111"
UUID_B = "22222222-2222-4222-8222-222222222222"
DISCORD_A = 111111111111111111


class _FakeAudit:
    """Captures audit writes so the tests can assert what was recorded."""

    def __init__(self):
        self.entries = []

    async def record_result(self, **kwargs):
        self.entries.append(kwargs)
        return kwargs


class _FakeLeaderboard:
    def __init__(self):
        self.gambling_audit = _FakeAudit()


@pytest.fixture
def tmp_files(tmp_path, monkeypatch):
    monkeypatch.setenv("MC_ECONOMY_SECRET", SECRET)
    monkeypatch.setenv("MC_ECONOMY_REQUIRE_ONLINE_MODE", "true")
    monkeypatch.setenv("MC_ECONOMY_ALLOW_INTEGRATED", "false")
    return tmp_path


@pytest.fixture
def api(tmp_files, monkeypatch):
    ledger = EconomyLedger(data_file=str(tmp_files / "economy.json"))
    links = MinecraftLinks(data_file=str(tmp_files / "links.json"))
    lb = _FakeLeaderboard()
    instance = McEconomyAPI(
        bot=None,
        links_getter=lambda: links,
        ledger_getter=lambda: ledger,
        lb_getter=lambda: lb,
    )
    instance.idempotency = IdempotencyStore(data_file=str(tmp_files / "idem.json"))
    instance._ledger = ledger
    instance._lb = lb
    return instance


@pytest.fixture
async def client(api):
    """An HTTP client bound to a real aiohttp server running the protocol routes.

    Built from ``aiohttp.test_utils`` rather than the ``aiohttp_client`` fixture so
    this module needs no extra test dependency; aiohttp is already required.
    """
    app = web.Application()
    api.register(app)
    async with TestClient(TestServer(app)) as test_client:
        yield test_client


def headers(**overrides):
    base = {
        "Authorization": f"Bearer {SECRET}",
        "X-MCE-Protocol-Version": "1.0",
        "X-MCE-Instance": "test",
        "X-MCE-Environment": "dedicated",
        "X-MCE-Online-Mode": "true",
    }
    base.update(overrides)
    return base


def deposit_body(key, amount=500, uuid=UUID_A, tx_type="atm_deposit"):
    return {
        "idempotencyKey": key,
        "type": tx_type,
        "amount": amount,
        "currency": CURRENCY_CODE,
        "source": {"type": "cash", "id": "atm:overworld:1:2:3"},
        "destination": {"type": "player", "playerUuid": uuid, "playerName": "Tester"},
        "instance": "test",
    }


# --------------------------------------------------------------------- auth --

class TestAuth:
    async def test_missing_token_is_rejected(self, client):
        resp = await client.get(f"{BASE_PATH}/health")
        assert resp.status == 401
        body = await resp.json()
        assert body["ok"] is False
        assert body["error"]["code"] == "UNAUTHENTICATED"

    async def test_wrong_token_is_rejected(self, client):
        resp = await client.get(f"{BASE_PATH}/health",
                                headers=headers(Authorization="Bearer nope"))
        assert resp.status == 401

    async def test_health_requires_auth_too(self, client):
        """Capabilities must not be readable anonymously."""
        resp = await client.get(f"{BASE_PATH}/health", headers={})
        assert resp.status == 401

    async def test_offline_mode_server_is_refused(self, client):
        # A UUID from an offline-mode server is an unverified claim, so there is
        # no meaningful answer to "whose balance is this".
        resp = await client.get(f"{BASE_PATH}/health",
                                headers=headers(**{"X-MCE-Online-Mode": "false"}))
        assert resp.status == 403
        body = await resp.json()
        assert body["error"]["code"] == "ENVIRONMENT_REJECTED"
        assert body["error"]["details"]["reason"] == "online_mode_required"

    async def test_integrated_server_is_refused_by_default(self, client):
        resp = await client.get(f"{BASE_PATH}/health",
                                headers=headers(**{"X-MCE-Environment": "integrated"}))
        assert resp.status == 403
        body = await resp.json()
        assert body["error"]["details"]["reason"] == "integrated_server_refused"

    async def test_protocol_major_version_must_match(self, client):
        resp = await client.get(f"{BASE_PATH}/health",
                                headers=headers(**{"X-MCE-Protocol-Version": "2.0"}))
        assert resp.status == 400
        body = await resp.json()
        assert body["error"]["code"] == "PROTOCOL_VERSION_UNSUPPORTED"


# ------------------------------------------------------------------- health --

class TestHealth:
    async def test_declares_whole_unit_currency(self, client):
        resp = await client.get(f"{BASE_PATH}/health", headers=headers())
        assert resp.status == 200
        body = await resp.json()
        assert body["ok"] is True
        # Bucks are integers, so a Buck IS the minor unit. SUM reads this and
        # rounds its prices up, which is why the scale must be advertised.
        assert body["currency"]["minorUnitDigits"] == 0
        assert body["currency"]["code"] == CURRENCY_CODE
        assert body["settledPartyTypes"] == ["player"]

    async def test_declares_only_implemented_capabilities(self, client):
        resp = await client.get(f"{BASE_PATH}/health", headers=headers())
        caps = (await resp.json())["capabilities"]
        assert caps["void"] is True
        assert caps["events"] is True
        # Claiming an unimplemented capability would make SUM skip its fallback.
        assert caps["holds"] is False
        assert caps["fees"] is False
        assert caps["setBalance"] is False

    async def test_required_headers_are_published(self, client):
        resp = await client.get(f"{BASE_PATH}/getRequiredHeaders", headers=headers())
        body = await resp.json()
        names = {h["name"] for h in body["headers"] if h["requirement"] == "required"}
        assert "Authorization" in names
        assert "X-MCE-Online-Mode" in names


# ----------------------------------------------------------------- accounts --

class TestAccounts:
    async def test_unlinked_player_resolves_false_not_error(self, client):
        # A batch must not fail because one player is unlinked.
        resp = await client.post(f"{BASE_PATH}/resolveAccounts", headers=headers(),
                                 json={"players": [{"playerUuid": UUID_A}]})
        assert resp.status == 200
        body = await resp.json()
        assert body["ok"] is True
        entry = body["accounts"][0]
        assert entry["resolved"] is False
        assert entry["reason"] == "ACCOUNT_NOT_LINKED"
        assert "linkInstructions" in entry

    async def test_batch_balances_tell_an_unlinked_player_how_to_link(self, client):
        # getBalances reports unlinked players in `unresolved`, a 200 body with no
        # error object to hang details from, so the instruction rides on the entry
        # itself -- exactly as resolveAccounts does. Without it the player gets a
        # bare code and no next step.
        resp = await client.post(f"{BASE_PATH}/getBalances", headers=headers(),
                                 json={"playerUuids": [UUID_A]})
        assert resp.status == 200
        body = await resp.json()
        assert body["ok"] is True
        entry = body["unresolved"][0]
        assert entry["reason"] == "ACCOUNT_NOT_LINKED"
        assert entry["linkInstructions"]
        assert UUID_A in entry["linkInstructions"], "should name the UUID to link"

    async def test_single_balance_of_unlinked_player_is_not_unknown_account(self, client):
        # The spec reserves UNKNOWN_ACCOUNT for identities the service cannot place
        # at all. A well-formed UUID with no link is ACCOUNT_NOT_LINKED, 409, with
        # instructions -- the same answer processTransaction gives.
        resp = await client.get(f"{BASE_PATH}/getBalance", headers=headers(),
                                params={"playerUuid": UUID_A})
        assert resp.status == 409
        error = (await resp.json())["error"]
        assert error["code"] == "ACCOUNT_NOT_LINKED"
        assert error["details"]["linkInstructions"]
        assert error["details"]["playerUuid"] == UUID_A

    async def test_unplaceable_identity_is_still_unknown_account(self, client):
        # The other side of that line: nothing here identifies a player, so there is
        # no link to instruct anyone to make.
        resp = await client.get(f"{BASE_PATH}/getBalance", headers=headers(),
                                params={"accountId": "not-a-number"})
        assert resp.status == 404
        assert (await resp.json())["error"]["code"] == "UNKNOWN_ACCOUNT"

    async def test_linked_player_resolves_to_discord_id(self, client, api):
        await api.links.link(DISCORD_A, UUID_A, "Tester")
        resp = await client.post(f"{BASE_PATH}/resolveAccounts", headers=headers(),
                                 json={"players": [{"playerUuid": UUID_A}]})
        entry = (await resp.json())["accounts"][0]
        assert entry["resolved"] is True
        assert entry["accountId"] == str(DISCORD_A)

    async def test_results_are_one_per_request_entry(self, client, api):
        await api.links.link(DISCORD_A, UUID_A, "Tester")
        resp = await client.post(f"{BASE_PATH}/resolveAccounts", headers=headers(),
                                 json={"players": [{"playerUuid": UUID_A},
                                                   {"playerUuid": UUID_B}]})
        accounts = (await resp.json())["accounts"]
        assert len(accounts) == 2
        assert accounts[0]["playerUuid"] == UUID_A
        assert accounts[1]["playerUuid"] == UUID_B

    async def test_balances_carry_a_version(self, client, api):
        await api.links.link(DISCORD_A, UUID_A, "Tester")
        resp = await client.post(f"{BASE_PATH}/getBalances", headers=headers(),
                                 json={"playerUuids": [UUID_A]})
        balance = (await resp.json())["balances"][0]
        assert balance["balance"] == 0
        # The version guard is what stops an out-of-order response rolling a
        # player's balance backwards on the Minecraft side.
        assert "version" in balance

    async def test_oversized_batch_is_rejected_not_truncated(self, client):
        resp = await client.post(f"{BASE_PATH}/getBalances", headers=headers(),
                                 json={"playerUuids": [UUID_A] * 500})
        assert resp.status == 400
        assert (await resp.json())["error"]["code"] == "MALFORMED_REQUEST"


# ------------------------------------------------------------- transactions --

class TestProcessTransaction:
    async def test_deposit_credits_the_bank(self, client, api):
        await api.links.link(DISCORD_A, UUID_A, "Tester")
        resp = await client.post(f"{BASE_PATH}/processTransaction", headers=headers(),
                                 json=deposit_body("key-1", 500))
        assert resp.status == 200
        body = await resp.json()
        assert body["transaction"]["status"] == "committed"
        assert body["balances"][0]["balance"] == 500
        assert api._ledger.get_bank_balance(DISCORD_A) == 500

    async def test_withdrawal_debits_the_bank(self, client, api):
        await api.links.link(DISCORD_A, UUID_A, "Tester")
        await api._ledger.deposit(DISCORD_A, 1000)
        body = {
            "idempotencyKey": "key-w",
            "type": "atm_withdraw",
            "amount": 300,
            "currency": CURRENCY_CODE,
            "source": {"type": "player", "playerUuid": UUID_A},
            "destination": {"type": "cash", "id": "atm:1"},
        }
        resp = await client.post(f"{BASE_PATH}/processTransaction",
                                 headers=headers(), json=body)
        assert resp.status == 200
        assert api._ledger.get_bank_balance(DISCORD_A) == 700

    async def test_overdraft_is_refused_and_reports_the_shortfall(self, client, api):
        await api.links.link(DISCORD_A, UUID_A, "Tester")
        await api._ledger.deposit(DISCORD_A, 100)
        body = {
            "idempotencyKey": "key-over",
            "type": "atm_withdraw",
            "amount": 500,
            "currency": CURRENCY_CODE,
            "source": {"type": "player", "playerUuid": UUID_A},
            "destination": {"type": "cash", "id": "atm:1"},
        }
        resp = await client.post(f"{BASE_PATH}/processTransaction",
                                 headers=headers(), json=body)
        assert resp.status == 409
        payload = await resp.json()
        assert payload["error"]["code"] == "INSUFFICIENT_FUNDS"
        assert payload["error"]["details"]["shortfall"] == 400
        # Balances on a rejection let the client fix a stale cache in one trip.
        assert payload["balances"][0]["balance"] == 100
        assert api._ledger.get_bank_balance(DISCORD_A) == 100

    async def test_unlinked_player_cannot_transact(self, client):
        resp = await client.post(f"{BASE_PATH}/processTransaction", headers=headers(),
                                 json=deposit_body("key-nolink"))
        assert resp.status == 409
        assert (await resp.json())["error"]["code"] == "ACCOUNT_NOT_LINKED"

    async def test_negative_and_non_integer_amounts_are_refused(self, client, api):
        await api.links.link(DISCORD_A, UUID_A, "Tester")
        for bad in (-5, 12.5, "500", True):
            body = deposit_body("key-bad", 0)
            body["amount"] = bad
            resp = await client.post(f"{BASE_PATH}/processTransaction",
                                     headers=headers(), json=body)
            assert resp.status == 400, f"{bad!r} should be refused"
            assert (await resp.json())["error"]["code"] == "AMOUNT_INVALID"

    async def test_currency_mismatch_is_refused(self, client, api):
        await api.links.link(DISCORD_A, UUID_A, "Tester")
        body = deposit_body("key-cur")
        body["currency"] = "GOLD"
        resp = await client.post(f"{BASE_PATH}/processTransaction",
                                 headers=headers(), json=body)
        assert resp.status == 400
        assert (await resp.json())["error"]["code"] == "CURRENCY_MISMATCH"

    async def test_transaction_with_no_player_party_is_refused(self, client):
        body = {
            "idempotencyKey": "key-nosettle",
            "type": "shop_purchase",
            "amount": 10,
            "currency": CURRENCY_CODE,
            "source": {"type": "shop", "id": "shop:1"},
            "destination": {"type": "system", "id": "sink.x"},
        }
        resp = await client.post(f"{BASE_PATH}/processTransaction",
                                 headers=headers(), json=body)
        assert resp.status == 400
        assert (await resp.json())["error"]["code"] == "NO_SETTLED_PARTY"

    async def test_missing_idempotency_key_is_refused(self, client, api):
        await api.links.link(DISCORD_A, UUID_A, "Tester")
        body = deposit_body("")
        body.pop("idempotencyKey")
        resp = await client.post(f"{BASE_PATH}/processTransaction",
                                 headers=headers(), json=body)
        assert resp.status == 400


# ------------------------------------------------------------- idempotency --

class TestIdempotency:
    async def test_replay_returns_the_stored_response_without_reapplying(self, client, api):
        await api.links.link(DISCORD_A, UUID_A, "Tester")
        body = deposit_body("key-replay", 500)

        first = await client.post(f"{BASE_PATH}/processTransaction",
                                  headers=headers(), json=body)
        assert first.status == 200
        assert api._ledger.get_bank_balance(DISCORD_A) == 500

        second = await client.post(f"{BASE_PATH}/processTransaction",
                                   headers=headers(), json=body)
        assert second.status == 200
        payload = await second.json()
        assert payload["transaction"]["replayed"] is True
        # The whole point: a retried deposit must not credit twice.
        assert api._ledger.get_bank_balance(DISCORD_A) == 500

    async def test_same_key_different_body_conflicts(self, client, api):
        await api.links.link(DISCORD_A, UUID_A, "Tester")
        await client.post(f"{BASE_PATH}/processTransaction", headers=headers(),
                          json=deposit_body("key-x", 500))
        resp = await client.post(f"{BASE_PATH}/processTransaction", headers=headers(),
                                 json=deposit_body("key-x", 900))
        assert resp.status == 409
        assert (await resp.json())["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"
        assert api._ledger.get_bank_balance(DISCORD_A) == 500

    async def test_header_and_body_key_must_agree(self, client, api):
        await api.links.link(DISCORD_A, UUID_A, "Tester")
        resp = await client.post(
            f"{BASE_PATH}/processTransaction",
            headers=headers(**{"Idempotency-Key": "header-key"}),
            json=deposit_body("body-key"),
        )
        assert resp.status == 400

    async def test_get_transaction_recovers_a_lost_response(self, client, api):
        await api.links.link(DISCORD_A, UUID_A, "Tester")
        await client.post(f"{BASE_PATH}/processTransaction", headers=headers(),
                          json=deposit_body("key-recover", 250))
        # This is what SUM does after a timeout: ask whether it actually applied.
        resp = await client.get(f"{BASE_PATH}/getTransaction",
                                params={"idempotencyKey": "key-recover"},
                                headers=headers())
        assert resp.status == 200
        assert (await resp.json())["transaction"]["replayed"] is True

    async def test_unknown_key_is_a_definitive_404(self, client):
        # A 404 tells the client it may safely retry from scratch, so it must only
        # be returned when the transaction genuinely never applied.
        resp = await client.get(f"{BASE_PATH}/getTransaction",
                                params={"idempotencyKey": "never-seen"},
                                headers=headers())
        assert resp.status == 404
        assert (await resp.json())["error"]["code"] == "TRANSACTION_NOT_FOUND"

    def test_fingerprint_ignores_key_order(self):
        # SUM does not guarantee stable JSON key ordering across retries, so a
        # raw-byte comparison would reject a client's own honest retry.
        a = {"type": "atm_deposit", "amount": 5, "currency": "BUCKS"}
        b = {"currency": "BUCKS", "amount": 5, "type": "atm_deposit"}
        assert body_fingerprint(a) == body_fingerprint(b)

    def test_fingerprint_changes_with_amount(self):
        a = {"type": "atm_deposit", "amount": 5}
        b = {"type": "atm_deposit", "amount": 6}
        assert body_fingerprint(a) != body_fingerprint(b)


# ------------------------------------------------------------------- voids --

class TestVoid:
    async def test_void_reverses_with_a_new_entry(self, client, api):
        await api.links.link(DISCORD_A, UUID_A, "Tester")
        first = await client.post(f"{BASE_PATH}/processTransaction", headers=headers(),
                                  json=deposit_body("key-v", 400))
        tx_id = (await first.json())["transaction"]["transactionId"]
        assert api._ledger.get_bank_balance(DISCORD_A) == 400

        resp = await client.post(f"{BASE_PATH}/voidTransaction", headers=headers(),
                                 json={"idempotencyKey": "key-void",
                                       "transactionId": tx_id,
                                       "reason": "Item delivery failed"})
        assert resp.status == 200
        body = await resp.json()
        assert body["transaction"]["voidsTransactionId"] == tx_id
        assert api._ledger.get_bank_balance(DISCORD_A) == 0

        # Append-only: the original must survive alongside its reversal.
        assert api._ledger.find_transaction(tx_id) is not None

    async def test_void_of_unknown_transaction_404s(self, client):
        resp = await client.post(f"{BASE_PATH}/voidTransaction", headers=headers(),
                                 json={"idempotencyKey": "k", "transactionId": "ET-NOPE"})
        assert resp.status == 404


# ------------------------------------------------------------- stats safety --

class TestStatsIsolation:
    """The requirement that Minecraft money must not corrupt game statistics."""

    async def test_audit_uses_the_non_gambling_minecraft_key(self, client, api):
        await api.links.link(DISCORD_A, UUID_A, "Tester")
        await client.post(f"{BASE_PATH}/processTransaction", headers=headers(),
                          json=deposit_body("key-audit", 700))
        entry = api._lb.gambling_audit.entries[0]
        assert entry["game"] == AUDIT_GAME_KEY

    def test_minecraft_key_is_excluded_from_house_profit(self):
        from utils.GamblingAudit import GamblingAudit
        # Without this, !house would track the Minecraft economy's net flow as if
        # it were casino winnings.
        assert AUDIT_GAME_KEY in GamblingAudit._NON_GAMBLING_KEYS

    def test_minecraft_is_not_a_known_game(self):
        from utils.GameMgmt import KNOWN_GAMES
        # It is not playable, so it must not appear in game enable/disable state
        # or any per-game statistic keyed off KNOWN_GAMES.
        assert AUDIT_GAME_KEY not in KNOWN_GAMES

    async def test_ledger_type_is_distinct_from_discord_transfers(self, client, api):
        await api.links.link(DISCORD_A, UUID_A, "Tester")
        await client.post(f"{BASE_PATH}/processTransaction", headers=headers(),
                          json=deposit_body("key-type", 100))
        txs = api._ledger.get_user_transactions(DISCORD_A, limit=5)
        assert txs[0]["tx_type"] == TX_TYPE_DEPOSIT
        # A plain "deposit" would be picked up by Discord-side reporting as if the
        # user had moved their own wallet into the bank.
        assert txs[0]["tx_type"] != "deposit"

    async def test_client_transaction_type_is_preserved_in_the_ledger(self, client, api):
        await api.links.link(DISCORD_A, UUID_A, "Tester")
        await client.post(f"{BASE_PATH}/processTransaction", headers=headers(),
                          json=deposit_body("key-detail", 100, tx_type="shop_payout"))
        txs = api._ledger.get_user_transactions(DISCORD_A, limit=5)
        # Reducing every movement to a signed integer would lose why it happened.
        assert "shop_payout" in txs[0]["details"]

    async def test_minecraft_money_is_invisible_to_typed_aggregations(self, client, api):
        await api.links.link(DISCORD_A, UUID_A, "Tester")
        await client.post(f"{BASE_PATH}/processTransaction", headers=headers(),
                          json=deposit_body("key-agg", 5000))
        # Every stats figure in cogs/economy.py sums a *named* type. A Minecraft
        # deposit must not inflate interest or realised investment P&L.
        for reported_type in ("interest", "deposit", "stock_sell", "bond_maturity"):
            assert api._ledger.sum_transaction_amounts(DISCORD_A, reported_type, 0) == 0


# ------------------------------------------------------------- change feed --

class TestEvents:
    async def test_feed_starts_from_now_by_default(self, client, api):
        await api.links.link(DISCORD_A, UUID_A, "Tester")
        await api._ledger.deposit(DISCORD_A, 100)
        # Replaying history as fresh events would spam every player with old news.
        resp = await client.get(f"{BASE_PATH}/getEvents", headers=headers())
        assert (await resp.json())["events"] == []

    async def test_discord_side_change_appears_in_the_feed(self, client, api):
        await api.links.link(DISCORD_A, UUID_A, "Tester")
        start = api._ledger.latest_seq()
        await api._ledger.deposit(DISCORD_A, 250)

        resp = await client.get(f"{BASE_PATH}/getEvents",
                                params={"cursor": str(start)}, headers=headers())
        body = await resp.json()
        assert len(body["events"]) == 1
        event = body["events"][0]
        assert event["kind"] == "balance_changed"
        assert event["playerUuid"] == UUID_A
        assert event["balance"] == 250
        assert event["transaction"]["reason"] == "Deposit in Discord"

    async def test_minecrafts_own_transaction_carries_no_player_message(self, client, api):
        await api.links.link(DISCORD_A, UUID_A, "Tester")
        start = api._ledger.latest_seq()
        await client.post(f"{BASE_PATH}/processTransaction", headers=headers(),
                          json=deposit_body("key-feed", 100))
        resp = await client.get(f"{BASE_PATH}/getEvents",
                                params={"cursor": str(start)}, headers=headers())
        event = (await resp.json())["events"][0]
        # Echoing a player's own ATM deposit back at them is noise, not news.
        assert event["transaction"]["reason"] is None

    async def test_unlinked_users_changes_are_not_emitted(self, client, api):
        start = api._ledger.latest_seq()
        await api._ledger.deposit(999999999999999999, 100)
        resp = await client.get(f"{BASE_PATH}/getEvents",
                                params={"cursor": str(start)}, headers=headers())
        assert (await resp.json())["events"] == []


# -------------------------------------------------------------------- links --

class TestMinecraftLinks:
    def test_uuid_normalisation_accepts_both_forms(self):
        assert normalize_uuid(UUID_A) == UUID_A
        assert normalize_uuid(UUID_A.replace("-", "")) == UUID_A
        assert normalize_uuid(UUID_A.upper()) == UUID_A
        assert normalize_uuid("not-a-uuid") is None
        assert normalize_uuid(None) is None

    async def test_link_is_bidirectional(self, tmp_path):
        links = MinecraftLinks(data_file=str(tmp_path / "l.json"))
        await links.link(DISCORD_A, UUID_A, "Tester")
        assert links.uuid_for(DISCORD_A) == UUID_A
        assert links.discord_id_for(UUID_A) == DISCORD_A

    async def test_one_uuid_cannot_serve_two_discord_users(self, tmp_path):
        # Money moves between these identities; a many-to-one mapping would let
        # two people spend one balance.
        links = MinecraftLinks(data_file=str(tmp_path / "l.json"))
        await links.link(DISCORD_A, UUID_A, "Tester")
        result = await links.link(DISCORD_A + 1, UUID_A, "Other")
        assert result["success"] is False
        assert links.discord_id_for(UUID_A) == DISCORD_A

    async def test_relinking_retires_the_old_uuid(self, tmp_path):
        links = MinecraftLinks(data_file=str(tmp_path / "l.json"))
        await links.link(DISCORD_A, UUID_A, "Tester")
        await links.link(DISCORD_A, UUID_B, "Tester")
        # The old id must stop resolving, or it keeps reaching this balance.
        assert links.discord_id_for(UUID_A) is None
        assert links.discord_id_for(UUID_B) == DISCORD_A

    async def test_links_survive_a_reload(self, tmp_path):
        path = str(tmp_path / "l.json")
        links = MinecraftLinks(data_file=path)
        await links.link(DISCORD_A, UUID_A, "Tester")
        assert MinecraftLinks(data_file=path).discord_id_for(UUID_A) == DISCORD_A
