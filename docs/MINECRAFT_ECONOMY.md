# Minecraft Economy Bridge

Lets a Minecraft server treat this bot as the **authoritative owner of player bank
accounts**, so the same balance is reachable from Discord and from an in-game ATM.

The wire protocol is the **Open MCEconomic API**, specified in the SUM mod repo as
`docs/OPEN_MCECONOMIC_API_SPECIFICATION`. Operational setup for **this** side lives in
`docs/OPEN_MCECONOMIC_API_SETUP.tex` (and its PDF); this document is the architectural
reference behind it.

---

## Where the money is

There are two wallets and one shared bank:

```
Minecraft wallet  <--in-game ATM-->  BANK  <--!deposit / !withdraw-->  Discord wallet
```

- **Minecraft wallet** — bills in a player's inventory and their in-game spending
  money. Local to the game; this bot never sees it.
- **Bank** — `EconomyLedger` bank balance. The only thing the bridge touches.
- **Discord wallet** — `ServerLeaderboard` currency. What casino games stake.

The bank is the meeting point because both sides already treat it the same way:
savings you deliberately move in and out of. Bridging the *wallets* instead would
mean a shop purchase in Minecraft could change a player's gambling stake mid-hand.

**Consequence worth knowing:** Minecraft becomes both a faucet and a sink for this
economy. Money earned in game can be deposited here, and money earned here can be
withdrawn into the game. That widens the inflation surface — watch `!bank` totals
after enabling it.

---

## Setup

| Variable | Default | Meaning |
|---|---|---|
| `MC_ECONOMY_SECRET` | *(unset)* | Bearer token the Minecraft server must send. **The bridge is inert until this is set.** |
| `MC_ECONOMY_REQUIRE_ONLINE_MODE` | `true` | Refuse servers running `online-mode=false`. |
| `MC_ECONOMY_ALLOW_INTEGRATED` | `false` | Refuse single-player / LAN worlds. |

Routes are served by the Activity API's aiohttp app under `/api/economic/v1`, so
one tunnel covers the Activity client and the game server. That means
`ACTIVITY_API_SECRET` must also be set for the server to be listening at all —
the tokens are separate, and the Minecraft server never learns the Activity's.

Generate a token with something like `python -c "import secrets;
print(secrets.token_urlsafe(32))"`. Use a different one per Minecraft server so a
single compromised server can be revoked on its own.

### Why online-mode matters

A server with `online-mode=false` does not authenticate players against Mojang.
Anyone can join under any username and receive that username's UUID, so a UUID
from such a server is an unverified claim and "whose balance is this" has no
answer. The bridge refuses those servers by default; turning that off means
trusting the server operator completely.

---

## Linking accounts

A Minecraft UUID must be bound to a Discord user before any money can move.

- `!mclink <uuid>` — bind. Takes a **UUID**, not a username: names change and are
  re-issued, so resolving one at link time would silently bind the wrong account
  later.
- `!mclink` — show the current link.
- `!mcunlink` — remove it. The balance is untouched; in-game ATMs simply stop
  reaching it.

The mapping is strictly one-to-one in both directions. Money moves between these
two identities, so a many-to-one mapping would either let two people spend one
balance or strand funds under an identity nobody owns.

Store: `data/minecraft_links.json`, owned by the Economy cog as `self.mc_links`.

---

## Keeping game statistics clean

Minecraft money is real, but it is not *play*. Three deliberate choices keep it
out of game statistics:

| Surface | Mechanism |
|---|---|
| `!house` profit | Audit entries use the `minecraft` game key, listed in `GamblingAudit._NON_GAMBLING_KEYS`. |
| Interest / realised P&L / investment figures | Ledger entries use their own `minecraft_*` transaction types. Every aggregation in `cogs/economy.py` filters by a named type, so these are invisible to all of them. |
| Per-game win/loss records | Never written. Those are updated by the games themselves; the bridge does not call them. |

`minecraft` is deliberately **not** in `KNOWN_GAMES` — it is not playable, so it
must not appear in game enable/disable state or anything keyed off that dict.

**Wealth leaderboards do include this money**, which is correct: it is genuinely
the player's balance, however they earned it.

### Transaction types

| Type | Meaning |
|---|---|
| `minecraft_deposit` | Money moved from the game into the bank. |
| `minecraft_withdrawal` | Money moved from the bank into the game. |
| `minecraft_reversal` | A transaction the game asked to void. |

The game's own transaction type (`atm_deposit`, `shop_payout`, …) is preserved
verbatim in the entry's `details` string and in the audit entry's `outcome`.
Reducing every movement to a signed integer would lose *why* it happened, which
is most of the value of an audit trail.

These appear in a player's `!bank` history, which is exactly where an audit trail
belongs — they are just invisible to the *statistical* aggregations above.

---

## What is implemented

Core profile plus `void` and `events`:

| Endpoint | Notes |
|---|---|
| `GET /health` | Declares currency scale, capabilities, limits. Requires auth. |
| `GET /getRequiredHeaders` | Publishes the header policy so a client can check it at startup. |
| `POST /resolveAccounts` | UUID → Discord id. An unlinked player is `resolved: false`, not an error. |
| `POST /getBalances` | Batch read. |
| `GET /getBalance` | Single-account convenience read. |
| `POST /processTransaction` | The core operation. Idempotent. |
| `GET /getTransaction` | Recovery path after a timeout. |
| `POST /voidTransaction` | Reversal, recorded as its own append-only entry. |
| `GET /getEvents` | Change feed, so Discord-side changes reach the game. |

**Not implemented**, and declared `false` in `/health` so the client uses its own
fallback: `holds`, `fees`, `setBalance`, `ledger`, `leaderboard`, `preflight`,
`negativeBalances`.

### Currency scale

Bucks are whole numbers, so `minorUnitDigits` is **0** — a Buck *is* the protocol's
minor unit.

The Minecraft client reads this from `/health` and snaps every transfer **down**
to a whole Buck before either side moves, leaving the odd change in the player's
in-game wallet. Depositing $354.50 moves $354 here and keeps 50c in game.

Down is the only direction that conserves value: rounding the bank side up would
credit money the wallet never gave up, and rounding the wallet side up would
charge for money the bank never received.

**In-game prices are unaffected.** Shops, plots and job escrow spend the player's
*local* wallet, which keeps cents regardless of what this service declares. Only
bank transfers cross the boundary, so a whole-Buck currency here never changes
what anything costs in Minecraft.

---

## Correctness notes

**Idempotency is the load-bearing guarantee.** A Minecraft server times out and
retries; without it, a retried purchase is indistinguishable from a new one and
the player is charged twice. Keys are stored with the response they produced
(`data/mc_idempotency.json`, 72 hours) and a replay returns the stored answer
rather than re-applying. A key reused with a *different* body is rejected outright.

Bodies are compared by a hash of the semantically meaningful fields, not raw
bytes: the protocol does not guarantee stable JSON key ordering across retries, so
a byte comparison would reject a client's own honest retry.

**`GET /getTransaction` must never 404 a transaction that actually applied.** A
404 is the client's signal that it may safely retry from scratch. If the store is
unreadable the correct answer is `503`, not `404`.

**Account versions.** Every balance change bumps `accounts[uid]["version"]` inside
`EconomyLedger._record_tx`, which every mutation already funnels through. The
protocol requires this so a Minecraft server can discard a balance response that
arrives out of order — without it, a slow batch read landing after a fast
transaction would roll a player's balance backwards in game.

**Rollback detection.** `X-MCE-World-Seq` is a counter stored in the Minecraft
world save. A restored backup takes it back down, so a sequence at or below one
already recorded means in-world state reverted while this ledger did not — the
classic duplication exploit. The bridge **logs an error and keeps serving** rather
than refusing: a legitimate restore after hardware failure looks identical and
needs a human decision.

---

## Files

| Path | Role |
|---|---|
| `utils/mc_economy.py` | Protocol handlers. Kept out of `cogs/activity_api.py`, which is already very large and serves a different consumer. |
| `utils/mc_idempotency.py` | Key → response store. |
| `utils/minecraft_links.py` | UUID ↔ Discord id, both directions. |
| `tests/test_mc_economy.py` | Protocol, idempotency, and stats-isolation tests. |
