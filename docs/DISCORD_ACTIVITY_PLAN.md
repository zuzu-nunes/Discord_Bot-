# Discord Activity Integration Plan

> **Status:** **Implemented & running in mock mode** (suite 1209 green) — not yet
> exercised live in Discord. See **§C** for current build status and **§D** for the
> in-Discord deploy runbook. (§1–§10 below are the original design/reference;
> apply §A where they differ.)
> **Author:** Planning doc for the embedded "game arcade" Activity.
> **Scope:** Add a Discord *Activity* (embedded web app) offering a multi-game home screen — a driving simulator plus visual versions of the bot's existing multiplayer games (Xtreme Hold'em, Poker, etc.). This document covers what an Activity is, why it must be a separate web app (not Python), how it integrates with the existing bot's economy, and how to lay it out as a **monorepo subfolder inside this repo**.

---

## 1. TL;DR — the key architectural facts

1. **A Discord Activity is a web app in an `<iframe>`, not Python.** It runs HTML/JS/CSS inside the Discord client and talks to Discord via the **Embedded App SDK** (`@discord/embedded-app-sdk`) over RPC. Our discord.py bot **cannot be** the Activity. The Activity is a *new front end* that lives beside the bot.

2. **It is NOT a separate Discord application.** An Activity is a *capability you enable on the existing application* — the same app object that owns our bot, OAuth2 credentials, and slash commands. The bot and the Activity share one **Client ID** and **Client Secret**. So "integrate into the bot" is true at the *application* and *data* level, even though the runtime is separate.

3. **How many pieces to deploy — see §A (decided): host it all from the bot.**
   The frontend is always a static React iframe app. For *this* single-server,
   vetted deployment we **host the server side from the Python bot** (OAuth
   exchange + economy API + realtime WS rooms) behind **one Cloudflare tunnel**,
   instead of a separate Node/Colyseus backend. This removes the cross-process
   economy race and the TS rules-port entirely. (The original three-deployable
   design — Vite frontend + Node OAuth backend + Colyseus realtime server — is
   kept below for reference; §A explains why we collapsed it.)

4. **The economy is the integration seam.** The Activity must read/write the same "Bot Bucks" balances the bot uses. The cleanest path is a **new authenticated HTTP API exposed by the Python bot** that wraps `ServerLeaderboard`, so there is one writer and one lock. Details in §6.

5. **Monorepo:** put the whole web stack in a top-level **`activity/`** folder in this repo (a JS workspace), keeping the Python bot at the root. Details in §7.

---

## §A. Architecture decision: host everything from the Python bot (RECOMMENDED)

> **This supersedes the three-deployable (Node + Colyseus) design in §3/§6/§7 below.**
> Decided after weighing simplicity vs. the separate-backend approach for a
> **single-server, vetted-friends** deployment.

Instead of a separate Node/Colyseus backend, the **Python bot hosts the whole
server side** and a **single Cloudflare tunnel** exposes one HTTPS origin:

```
Discord iframe (static React client)
   │  /api/*  +  /ws/*   (one origin, through Discord's proxy)
   ▼
Cloudflare tunnel ──► Python bot web server (cogs/activity_api.py, in-process)
   ├─ /api/auth/token   OAuth code→token exchange (client secret stays here)
   ├─ /api/economy/*    wraps ServerLeaderboard — SAME process, SAME asyncio.Lock
   ├─ /ws/*             authoritative game rooms (reuse utils/casino_logic directly)
   └─ (optional) static client from ACTIVITY_STATIC_DIR
```

**Why this is simpler *and* safer here:**

1. **The cross-process economy risk disappears.** The original worry (§6 option 1)
   was two processes racing on `ServerLeaderboard`'s lock. Running the web server
   *inside the bot process* (which `cogs/activity_api.py` already does) means one
   `ServerLeaderboard` instance and one lock — no second writer, no race.
2. **No TypeScript rules port, no parity tests.** A Python realtime layer
   (aiohttp WebSockets) calls `utils/casino_logic` **directly**. The entire
   "port poker rules to TS and keep them in sync" workstream is eliminated.
3. **One tunnel, one origin, one URL Mapping.** `/`, `/api`, `/ws` all share the
   tunnel origin — simplest possible CSP / URL-mapping config. The bot needs a
   tunnel regardless, so this is no extra ops.
4. **Node + Colyseus dropped.** Turn-based poker isn't high-frequency; asyncio
   WebSockets are plenty, and Discord's proxy supports WebSocket.

**The one real change it forces — browser-facing auth.** In the Node-backend
model the browser talked to a trusted backend holding a shared secret. With the
bot serving the API directly, the browser can't hold a secret, so the economy
endpoints must **validate the user's Discord OAuth2 access token server-side and
derive `user_id` from it** — never trust a client-supplied `user_id` for
money-moving calls. The bot already owns the client secret and does the
`code`→`token` exchange (`/api/auth/token`), so it can verify identity. For a
vetted single-server friend group this posture is appropriate.

*Status:* **implemented.** `/api/auth/token` (OAuth exchange), optional static
serving, and the **token-validation bridge** are all in `cogs/activity_api.py`.
`_resolve_user` accepts either the shared `ACTIVITY_API_SECRET` (trusted
server-to-server / dev proxy) or a Discord OAuth2 access token (validated via
`/oauth2/@me`, confirmed to belong to this application, `user_id` derived from
the token — spoofed ids are rejected 403). Bank deposit/withdraw writes are
implemented too (see §6).

**What changes in the monorepo (§7):** `activity/` is now a **client-only**
Vite+React app (no `apps/server`, no `packages/game-logic`). Server
responsibilities live in Python cogs. Realtime game logic reuses
`utils/casino_logic` rather than a TS port.

The sections below (§2–§10) describe the general Activity model and the original
multi-deployable design for reference; apply §A where they differ.

---

## §B. Local testing — works today without Cloudflare or Discord ("mock mode")

Discord requires a public HTTPS origin to load the iframe, so *full in-Discord*
testing needs a tunnel. But you can develop and click through the **entire UI
against your real bot economy** in a normal browser tab right now, via mock
mode. Full runbook in `activity/README.md`; the essentials:

1. **Bot:** set `ACTIVITY_API_SECRET=<secret>` (+ `DISCORD_CLIENT_ID/SECRET` for
   real auth) in the bot `.env` and run `python main.py`. The web server comes up
   on `127.0.0.1:8765`. Smoke-test:
   `curl -H "Authorization: Bearer <secret>" http://127.0.0.1:8765/api/economy/balance/<id>`
2. **Client:** in `activity/.env` set `VITE_DEV_USER_ID=<your discord id>` (this
   flips on mock mode — the SDK is skipped and the client acts as that user),
   `BOT_API_URL=http://127.0.0.1:8765`, and `ACTIVITY_API_SECRET=<same secret>`.
   `cd activity && npm install && npm run dev` → http://localhost:5173.

In mock mode the browser sends **no** token; the Vite dev proxy injects the
shared secret **server-side** (it lives in `activity/.env`, a non-`VITE_` var, so
it never reaches the browser) and the bot treats the call as a trusted
server-to-server request keyed by the dev user id.

**When a tunnel is available** (`cloudflared tunnel --url …` or ngrok): unset
`VITE_DEV_USER_ID` to use the real Discord OAuth flow, point the tunnel at the
Vite dev server (or build the client and let the bot serve it via
`ACTIVITY_STATIC_DIR`), and register the tunnel URL as the Activity's URL Mapping.

*Verified:* `npm run build` compiles the client (tsc strict + Vite) and the
Python API has 35 tests in `tests/test_activity_api.py`. **Not yet exercised:**
the live in-browser mock-mode loop and the real in-Discord OAuth flow (both need
the user's env/tunnel).

---

## §C. Current build status (as of 2026-05-31)

**Architecture in place:** Python bot hosts everything (OAuth exchange + economy
API + realtime WS rooms) in-process via `cogs/activity_api.py`; the `activity/`
Vite+React client is the iframe. Auth bridge done (`_resolve_user`: shared
secret **or** validated Discord token). Mock mode (`VITE_DEV_USER_ID`) for local
dev without Discord. **Test suite 1209 green.** **In-Discord deploy procedure
(tunnel + Dev Portal) is now documented in §D** — the real OAuth/tunnel loop is
written up but still needs to be exercised live.

**Games shipped (all server-authoritative, engine in `utils/`, unit-tested, verified live):**

| Game | Engine | Endpoint(s) | game_key |
|---|---|---|---|
| Driving Sim (2 tracks, leaderboard) | client (Phaser) + `activity_scores.py` | `/api/drive/*` | `drivingsim` |
| Coin Flip | inline | `/api/games/coinflip` | `visualcoinflip` |
| Texas Hold'em (realtime MP) | `poker_table.py` | `/ws/poker` | `visualpoker` |
| Xtreme Hold'em (solo, full side bets) | `xtreme_holdem_game.py` | `/api/games/xtreme/*` | `visualxtremeholdem` |
| Xtreme Hold'em (MP table, full side bets) | `xtreme_table.py` | `/ws/xtreme` | `visualxtremeholdem` |
| Video Poker | `video_poker_game.py` | `/api/games/videopoker/*` | `visualvideopoker` |
| Blackjack | `blackjack_game.py` | `/api/games/blackjack/*` | `visualblackjack` |
| Slots (animated) | `slots_game.py` | `/api/games/slots/spin` | `visualslots` |
| High-Low | `highlow_game.py` | `/api/games/highlow/*` | `visualhighlow` |
| Horse Race (animated) | `horserace_game.py` | `/api/games/horserace/*` | `visualhorserace` |
| War | `war_game.py` | `/api/games/war/play` | `visualwar` |
| Baccarat | `baccarat_game.py` | `/api/games/baccarat/play` | `visualbaccarat` |
| Roulette | `roulette_game.py` | `/api/games/roulette/play` | `visualroulette` |
| Keno | `keno_game.py` | `/api/games/keno/play` | `visualkeno` |
| Plinko (animated) | `plinko_game.py` | `/api/games/plinko/play` | `visualplinko` |
| Mines | `mines_game.py` | `/api/games/mines/*` | `visualmines` |
| Bank & Investments | wraps Economy cog | `/api/economy/*` | (bank_* keys) |

Plus: win/loss effects (`src/effects.ts`, confetti/red-flash), Transaction IDs
surfaced on every wager, ticker autocomplete (`/api/economy/tickers`).

**Xtreme Hold'em side bets (solo + MP, parity with the command game):** Hole
Card Bonus, Spadez, Bonus Spin (total-return), and the free Bonus Wheel on a
3-of-a-kind+ win — shared `resolve_side_bets()` reusing
`utils/casino_logic/side_bets` + the `XTREME_HOLDEM_*` paytables/segments; client
`games/xtreme/SideBets.tsx`.

**Back-button safety:** multi-step single-player games (blackjack/mines/highlow/
videopoker/xtreme-solo) prompt a forfeit confirmation if you leave mid-hand →
`POST /api/games/forfeit` settles the held stake as a loss (cards already seen,
so a loss — not a refund — is the fair, non-exploitable outcome). Reusable
`ConfirmDialog` + `useBackGuard`. Multiplayer/WS games already settle on leave.

**Beyond the casino (added later):** Player Hub (profile / server leaderboard /
achievements / **daily claim with live countdown** when already claimed, via
`GET /api/economy/daily/{id}`), Game-of-the-Day banner (games-only allowlist),
**RPG Quests** (procedural CYOA, no LLM), **Pets** (view + PvE auto-battle),
**Shop** (quick buffs + full shop + inventory + use-item), **Lottery** (buy/pot),
**Trivia** (single-player **and** multiplayer "Everyone Trivia" WS table at
`/ws/trivia`), **Music** (now-playing/queue + transport controls + **queue a
track that joins your voice channel** via `Music.enqueue_external`, the same path
as `!play`/`!playnext`), **visual Game Stats** (date range + self/server), a
searchable **Help & Guide** (games + bot commands), an active-**effects** panel
(`/api/economy/effects`, read-only — does NOT consume curses), and **5 themes**
that re-tint surfaces/borders/accent via CSS tokens (not just the background) +
responsive grid (ThemePicker).

**Admin / ops suite (all gated by `lb._is_admin_user` on the *resolved*
identity):**
- **Admin panel** — audit log (now shows the **Discord username**, not the UID),
  issue refunds, **reset cooldowns** (per-user or all: daily/quest/transfer/
  dispatch), and **force-close stuck single-player games** (refunds the held
  stake; uses `target_id` to avoid the mock-mode caller-id injection).
- **Service Health** (`/api/admin/health`) — host info mirroring `!host` (commit,
  hostname, docker, OS, python, uptime, RAM), Ollama LLM status, music-voice
  status, in-flight game counts; **+ an `aiload` button** (`/api/admin/aiload` →
  `utils.llm.load_model`).
- **Game Control** (`/api/admin/games` + `.../set`) — enable/disable any game via
  `GameMgmt`.
- **Bug reports** — any signed-in user submits (`POST /api/bugreport` →
  `utils/bug_reports.py` JSON store); admins view + resolve.

**Conventions for a new game** (well-worn now): engine module in `utils/` (pure,
no Discord) → game-key checklist (KNOWN_GAMES, `_build_default_game_stats`, both
`rank` display maps, audit-summary emojis, `ACTIVITY_GAME_KEYS`, `game_states.json`)
→ cog endpoint(s) using `_play_simple` (single-action) or per-user state
(stateful) + `_settle_simple` → client screen + Home tile + tests.

**Known follow-ups (not done):**
- **Lottery + announcement-channel management from the admin UI** — deliberately
  deferred when expanding the admin view; needs guild-channel enumeration and
  draw mechanics that are riskier to expose over the web.
- Poker v1 has **no side pots** (multi-way unequal all-ins).
- **Command↔Activity rules unification**: `poker_table.py` / `xtreme_holdem_game.py` /
  `casino_logic` are Discord-free so the prefix-command cogs *could* migrate onto
  them; not done yet. (Xtreme side bets already share `resolve_side_bets`.)
- Phaser makes the JS bundle ~1.9 MB — consider lazy-loading game routes.
- Real **in-Discord** OAuth flow + a Cloudflare tunnel **documented (§D) but not
  yet exercised live** (we've only run mock mode). Needs `DISCORD_CLIENT_ID`/
  `SECRET` set + a tunnel.
- `.env` is **tracked** by git — never commit it (Discord tokens live there).

### Run locally (mock mode)
1. Bot `.env`: `ACTIVITY_API_SECRET=<secret>` (+ `DISCORD_CLIENT_ID/SECRET` for real auth) → `python main.py` (starts the API on `127.0.0.1:8765`).
2. `activity/.env`: `VITE_DEV_USER_ID=<your discord id>`, `BOT_API_URL=http://127.0.0.1:8765`, `ACTIVITY_API_SECRET=<same secret>` → `cd activity && npm install && npm run dev` → http://localhost:5173.
3. Stop: kill the listeners on ports 8765 + 5173.

### 📋 Resume prompt (paste this to pick back up)
> We're building the Discord Activity for this bot (see `docs/DISCORD_ACTIVITY_PLAN.md`, esp. §A architecture, §C status, §D in-Discord deploy). The Python bot hosts the economy API + realtime WS rooms in-process in `cogs/activity_api.py`; the `activity/` folder is the Vite+React iframe client. Dev is **mock mode** (`activity/.env` has `VITE_DEV_USER_ID=234567890123456789`, my real UID, so it shows my real balance in a normal browser tab — no Discord needed). **Suite is 1209 green.** ~16 casino games + driving sim, plus Player Hub, Shop, Lottery, single+multiplayer Trivia, Quests, Pets, Bank/investments, Music (with voice-joining queue), Game Stats, Help, and an **admin/ops suite** (audit log w/ usernames + refunds + cooldown resets + force-close games, Service Health + aiload, Game Control, Bug reports). Xtreme Hold'em has the **full side-bet suite** (HCB/Spadez/Spin/Wheel) in solo + MP. Multi-step games have a forfeit-confirm **back-button guard**.
>
> **To resume:** start the bot (`python main.py` — serves the API on `127.0.0.1:8765`) and the client (`cd activity && npm run dev` → http://localhost:5173) per §C "Run locally". Restart the bot after any backend edit; Vite HMR handles client edits.
>
> **Likely next tasks:** (a) **exercise the real in-Discord OAuth + Cloudflare tunnel** loop using the §D runbook (only mock mode has been tested); (b) lottery + announcement-channel **admin management** (deferred — needs guild channel enumeration + draw mechanics); (c) poker **side pots**; (d) migrate the prefix-command poker/xtreme cogs onto the shared `utils/*_game.py` engines (Xtreme side bets already share `resolve_side_bets`); (e) lazy-load Phaser to shrink the ~1.9 MB bundle; (f) more games/features if wanted.
>
> **Rules:** never commit `.env` or `DEBUG_MODE`; only commit my own changes; never push (a human pushes); run `python -m pytest -q` before committing; engines live in `utils/` (pure, Discord-free) and follow the game-key checklist; admin endpoints must gate on the **resolved** identity, never a client-supplied id.

---

## 2. What a Discord Activity is (and the constraints that shape the plan)

| Aspect | Detail | Consequence for us |
|---|---|---|
| Runtime | Web app in a sandboxed iframe, served from `https://{clientId}.discordsays.com` | Must build a JS frontend; cannot reuse Python UI |
| SDK | `@discord/embedded-app-sdk` — `new DiscordSDK(clientId)`, `await sdk.ready()` | Standard init handshake |
| Auth | 2-step OAuth2: `commands.authorize({response_type:"code", scope})` → send `code` to **our backend** → backend exchanges with client secret → `commands.authenticate({access_token})` | Need a backend; secret never in iframe |
| Networking | All traffic routed through Discord's **Activity Proxy** (Cloudflare). CSP blocks arbitrary cross-origin calls. External hosts must be declared as **URL Mappings** (PREFIX → TARGET) in the Dev Portal; proxied paths surface under `/.proxy/` | Every backend/API host must be registered as a URL mapping |
| Transport | WebSocket **is** supported through the proxy; **WebRTC / WebTransport are not** | Use WS for realtime; voice/video stay native to Discord |
| Hosting | **We self-host.** Discord only proxies to whatever public HTTPS URL we point a mapping at | Need our own hosting (VPS/Cloud) + HTTPS |
| Instances | A shared session is an **instance** keyed by `instanceId` (available immediately from the SDK). `getInstanceConnectedParticipants()` + `ACTIVITY_INSTANCE_PARTICIPANTS_UPDATE` give participant discovery | Use `instanceId` as the realtime room key |
| State sync | **None built in** | We run our own authoritative game server |
| Launching | App Launcher ("rocket" button) in a voice channel, or the auto-created **Entry Point command** ("Launch"). Handler `DISCORD_LAUNCH_ACTIVITY` lets Discord open it automatically | Enabling Activities creates the launch path for us |
| Limits | Unverified app capped at the standard **100-server limit**; broad distribution + monetization require **verification** | Fine for a private/single-server bot; note for later |
| Cookies | Must be `SameSite=None; Partitioned`, scoped to `{clientId}.discordsays.com` | Session handling detail for the backend |

**Bottom line:** the Activity *must* be a separate web app. It is "integrated with the bot" by sharing the Discord application identity and the bot's economy data — not by running inside the Python process.

---

## 3. Recommended tech stack

Aligned with Discord's official examples and the realtime requirement:

- **Frontend:** Vite + React + TypeScript. Home screen / menu UI in React. Game canvases:
  - **Card games (poker, Xtreme Hold'em):** React + a light canvas or just DOM/CSS for cards (Pixi.js optional for polish).
  - **Driving simulator:** **Phaser 3** (2D top-down/arcade) is the pragmatic first target. (A 3D engine like Three.js / Wonderland is possible later but much heavier; start 2D.)
- **Realtime/game server:** **Colyseus** (Node, authoritative rooms, has an official `colyseus/discord-activity` template). Room key = `instanceId`.
- **Activity auth backend:** small **Express/Fastify** service (can be folded into the Colyseus server process) for the OAuth2 token exchange + instance validation.
- **Economy integration:** new HTTP API on the **Python bot** (aiohttp server) — see §6.
- **Reference templates:** `github.com/discord/embedded-app-sdk-examples` (Vite+React starter, SDK Playground) and `colyseus/discord-activity`.

---

## 4. Proposed product surface

**Home screen (multi-game selector):**
- Shows the player's Bot Bucks balance (pulled from the bot economy API).
- Tile grid of destinations: **Driving Sim**, **Xtreme Hold'em**, **Texas Hold'em Poker**, the **Bank / Investments** dashboard, plus room to add more (Blackjack table, etc.).
- Shows who else is in the current Activity instance (participant avatars).

**Bank / Investments view:**
- A non-game dashboard screen. Shows **net worth** (wallet + bank + bonds + live-valued investments), the **bank balance**, and a **portfolio** breakdown (bonds, stocks, crypto, commodities, index funds).
- Read-only at MVP (powered by `/api/economy/networth` + `/api/economy/portfolio`). Deposit/withdraw/invest actions are a fast-follow once the Economy ledger logic is extracted from its command handlers (see §6).
- Lowest-risk surface — mostly reads, **no realtime sync** needed — so it's a good early build alongside the driving sim.

**Phase rollout (suggested):**
1. **MVP:** Home screen + auth + balance display + a single-player **Driving Sim** with a leaderboard. No money at risk → lowest economy-integration risk while we prove the plumbing.
2. **Bank / Investments view (read-only):** net worth + portfolio dashboard. No realtime, no wagering — exercises the economy read API and gives immediate value.
3. **Multiplayer card game (visual Poker):** authoritative Colyseus room mirroring the existing poker rules, real Bucks wagering through the economy API.
4. **Xtreme Hold'em visual table:** the richer game (side bets, bonus wheels, continue system).
5. **Bank-view writes** (deposit/withdraw/invest) once Economy ledger logic is extracted, then polish / more games.

---

## 5. What we can reuse from the existing bot

The pure game logic is the most valuable reusable asset, but it's **Python** — the Activity's game server is **Node**. Two options:

- **(A) Port the rules to TypeScript** in the game server. Most reliable for an authoritative Node server; keeps realtime logic in one language. Use the Python modules as the *spec*.
- **(B) Call back into Python** for evaluation via the bot API. Avoids duplicating rules but adds latency/coupling to every hand. Not ideal for per-action realtime.

**Recommendation:** port to TS (option A) and keep the Python implementations as the source-of-truth reference, with shared test vectors to guarantee parity.

Reusable logic (all pure, no Discord deps — good porting targets):

| Logic | Location |
|---|---|
| `evaluate_holdem_hand()` | `utils/casino_logic/poker_hands.py` |
| Side bets (`evaluate_hole_card_bonus`, `flop_qualifies_for_spin`, `hole_cards_are_pair`) | `utils/casino_logic/side_bets.py` |
| Card/score helpers (`calculate_bj_score`, `format_hand`, `calculate_baccarat_score`) | `utils/casino_logic/cards.py` |
| `TablePlayerState` shape | `utils/casino_logic/models.py` |
| Paytables / timeouts / bet constants | `utils/ServerLeaderboard.py` (`XTREME_HOLDEM_*`), `cogs/poker.py` |
| Texas Hold'em ranking | currently `treys` (Python) — Node equivalent: `pokersolver` or port |

**Not reusable** (Discord-View / asyncio-bound): the lobby/table `discord.ui.View` classes, turn timers driven by message edits, and all embed UI. These get rebuilt as Colyseus room state + React UI.

**Current state of the bot's web surface:** none. `aiohttp` is present but used only as an outbound *client*. There is no HTTP server, no exposed port (the bot is a Discord WebSocket client). So the economy API in §6 is net-new.

---

## 6. Economy integration — the critical seam

The Activity needs authoritative access to balances. Constraints to respect (from `CLAUDE.md`):
- All JSON writes go through `ServerLeaderboard` behind a single `asyncio.Lock`.
- Gambling flow must log via `GamblingAudit.record_result(...)` and respect `game_key` conventions.
- `data/` is gitignored live data with a single-process writer model.

**Options considered:**

1. **Shared JSON files across processes** — ❌ Reject. The `asyncio.Lock` only guards a single process. Two processes writing `server_leaderboard_data.json` will corrupt/race it.

2. **Migrate economy to a shared DB (SQLite WAL / Postgres)** — ✅ Robust but large. Decouples writers cleanly. Big migration; defer unless we're already planning it.

3. **New authenticated HTTP API on the Python bot wrapping `ServerLeaderboard`** — ✅ **Recommended.** Keeps the bot as the single writer/owner of economy state and the existing lock stays valid. The Activity's game server calls these endpoints.

### Recommended: economy API on the bot

A small **aiohttp** web server is started from `main.py` via **`cogs/activity_api.py`** (the `ActivityAPI` cog). **Implemented** endpoints:

- `GET  /api/health` → liveness (no auth)
- `GET  /api/economy/balance/{user_id}` → wraps `ServerLeaderboard.get_user_stats()`
- `GET  /api/economy/buffs/{user_id}` → `get_buffs()` + `get_winnings_multiplier()` (luck charm / curse apply consistently)
- `GET  /api/economy/networth/{user_id}` → wraps `Economy.compute_user_net_worth()` (live-valued) — **bank/net-worth view**
- `GET  /api/economy/portfolio/{user_id}` → bank balance + bonds/stocks/crypto/commodities/index-fund positions (cost basis) — **bank/investments view**
- `POST /api/economy/wager` → atomic deduct (wraps `modify_currency`, validated, idempotency key, logs `wager_placed`)
- `POST /api/economy/settle` → credit payout + audit resolution entry with the correct `game_key` and round-net `amount_delta`
- `POST /api/economy/bank/deposit` → wallet → bank (delegates to `Economy.deposit_funds`, idempotent)
- `POST /api/economy/bank/withdraw` → bank → wallet (delegates to `Economy.withdraw_funds`, idempotent; 429 on cooldown)
- `POST /api/auth/token` → OAuth2 `code`→`token` exchange (client secret stays server-side)

The server is **opt-in**: it only starts when `ACTIVITY_API_SECRET` is set (binds `127.0.0.1:8765` by default; override with `ACTIVITY_API_HOST`/`ACTIVITY_API_PORT`). A standard bot deployment is unaffected — the cog loads but opens no port.

**Bank-view writes — implemented for cash.** `Economy.deposit_funds()` / `withdraw_funds()` were extracted from the `!deposit` / `!withdraw` command handlers into `ctx`-free methods (the commands now call them too), and the API exposes them. **Investment writes** (buy/sell bonds, stocks, crypto, commodities, index funds) are the remaining follow-up — their logic is still embedded in the Economy command handlers and involves live prices, so they stay read-only in the bank view for now.

**Security model (must-have):**
- The browser/iframe never calls this directly. Flow: iframe → **Activity backend** (validates the Discord OAuth2 access token, derives the real `user_id`) → **bot economy API** (authenticated via a shared service secret, never exposed to the client).
- Validate the Discord user server-side; treat all client-supplied amounts/user IDs as untrusted. Re-verify instance legitimacy via the Activity Instance API.
- All wager/settle calls carry an **idempotency key** (the bot already uses idempotent audit IDs) so retries can't double-spend.
- Register the bot API host as a **URL Mapping** so the proxy/CSP allows it.

**New game keys:** any Activity game that wagers must add a `game_key` to `KNOWN_GAMES`, `DEFAULT_STATES`, `data/game_states.json`, `_build_default_game_stats()`, and the audit/`!house` exclusion logic per the "Adding a New Game" checklist in `CLAUDE.md`. The visual versions can reuse the existing `xtremeholdem` / `poker` keys if rules match, so `!house` and `!rank` stay unified.

**Reliability note:** in-flight Activity game state (community cards, turn position) lives in the Colyseus room, not the bot. Money only moves through the economy API at well-defined points (ante in, settle out), so a bot restart never loses an Activity table's *funds*, only forces the table to settle/abort gracefully.

---

## 7. Monorepo layout (web stack inside this repo)

**Yes — keep it in this repo** under a top-level `activity/` folder. The Python bot stays at the repo root; the Activity is a self-contained JS workspace. They share the repo, git history, and the Dev Portal application, but have independent toolchains.

```
Discord_bot/                      # repo root (Python bot, unchanged)
├── main.py
├── cogs/
│   ├── activity_api.py           # NEW: aiohttp economy API for the Activity (Python side)
│   └── ...
├── utils/
├── data/                         # gitignored live data (unchanged)
├── docs/
│   └── DISCORD_ACTIVITY_PLAN.md  # this file
│
└── activity/                     # NEW: the whole web stack (JS/TS monorepo workspace)
    ├── package.json              # workspace root (npm/pnpm workspaces)
    ├── pnpm-workspace.yaml        # or npm workspaces in package.json
    ├── .env.example              # VITE_DISCORD_CLIENT_ID, DISCORD_CLIENT_SECRET, BOT_API_URL, BOT_API_SECRET
    ├── README.md                 # how to run the activity locally (tunnel + Dev Portal mapping)
    ├── apps/
    │   ├── client/               # Vite + React iframe frontend
    │   │   ├── src/
    │   │   │   ├── home/          # multi-game selector home screen
    │   │   │   ├── games/driving/ # Phaser driving sim
    │   │   │   ├── games/poker/   # visual Texas Hold'em
    │   │   │   └── games/xtreme/  # visual Xtreme Hold'em
    │   │   └── vite.config.ts
    │   └── server/               # Colyseus + OAuth2 token exchange + bot-API client
    │       ├── src/rooms/        # PokerRoom, XtremeRoom, DrivingRoom (keyed by instanceId)
    │       └── src/auth/         # /token endpoint, instance validation
    └── packages/
        └── game-logic/           # shared TS port of casino_logic (poker eval, side bets)
                                  # mirrored from utils/casino_logic/* with shared test vectors
```

### Monorepo considerations / decisions

- **Two toolchains, one repo.** Python (root) and Node (`activity/`) don't share a package manager. This is normal for a polyglot monorepo; keep them isolated. The root `requirements.txt` and `activity/package.json` never overlap.
- **`.gitignore`:** add `activity/node_modules/`, `activity/**/dist/`, `activity/.env`. Do **not** ignore `activity/` source.
- **JS workspaces:** use **pnpm workspaces** (or npm workspaces) with `apps/client`, `apps/server`, `packages/game-logic`. This is what the Colyseus Discord template uses (`apps/client` + `apps/server`).
- **Shared game logic package** (`packages/game-logic`): the TS port of `utils/casino_logic`. Import it from the server (authoritative) and optionally the client (optimistic UI). Add a parity test that runs the same card vectors against the Python and TS implementations to prevent rules drift.
- **Secrets:** the bot already uses `.env` (gitignored) for tokens. The Activity adds its own `activity/.env` (client secret, bot-API service secret). Keep them separate; never put `DISCORD_CLIENT_SECRET` or `BOT_API_SECRET` in any `VITE_`-prefixed var (those are shipped to the browser). Only `VITE_DISCORD_CLIENT_ID` is client-safe.
- **CI/tests:** `python -m pytest -q` at root stays as-is. Add a separate JS test/lint job scoped to `activity/`. They run independently.
- **Docker / deployment:** the existing `docker-compose.yml` runs the bot + Ollama. Add:
  - The bot container also exposes the new economy API port (internal network only; reachable by the activity server, not the public internet).
  - An `activity-server` service (Colyseus + auth) — needs a public HTTPS endpoint (reverse proxy / Caddy / Cloudflare Tunnel).
  - The `client` build is static — host on Cloudflare Pages/Vercel/Netlify or serve from the activity server. Whichever host is used must be registered as the Activity's URL Mapping target.
  - **Local dev:** `cloudflared tunnel --url http://localhost:5173` (or the server port), then set that tunnel URL as the URL Mapping TARGET in the Dev Portal. Discord requires public HTTPS even for testing.
- **Alternative (separate repo):** viable if the web team wants fully independent versioning/CI. Trade-off: loses the convenience of shared PRs and the in-repo parity tests against `utils/casino_logic`. **Recommendation: monorepo** (`activity/` folder) for as long as the same person/team maintains both.

---

## 8. Developer Portal & setup checklist

1. In the existing application's Dev Portal: **Activities → Enable Activities**. This auto-creates the "Launch" Entry Point command (handler `DISCORD_LAUNCH_ACTIVITY`).
2. Enable **User Install** + **Guild Install** contexts.
3. **OAuth2:** copy Client ID → `VITE_DISCORD_CLIENT_ID`; Client Secret → backend-only `DISCORD_CLIENT_SECRET`; add redirect URI.
4. **Activities → URL Mappings:** add PREFIX `/` → TARGET = the deployed/tunneled frontend; add mappings for the activity backend and the bot economy API hosts.
5. Enable **Developer Mode** on the test account.
6. ⚠️ Don't blanket-overwrite the app's commands later — it can wipe the Entry Point "Launch" command and remove the rocket-button entry.

---

## 9. Risks & open questions

- **Economy concurrency** is the #1 risk. The HTTP-API-on-bot approach (§6) keeps the single-writer/single-lock invariant — do **not** let the activity server touch `data/*.json` directly.
- **Rules parity** between the Python bot and the TS port — mitigate with shared test vectors in `packages/game-logic`.
- **Verification / 100-server cap** — fine for current scale; revisit before any public distribution or monetization.
- **Driving sim scope** — start 2D (Phaser) single-player with a leaderboard; multiplayer racing is a much larger lift.
- **Hosting cost / ops** — we go from "one always-on bot process" to also running a public HTTPS realtime server. Confirm where it will be hosted.
- **Audit/`!house` consistency** — decide per game whether the Activity version reuses an existing `game_key` (unified stats) or introduces a new one (separate stats); update all the places in the `CLAUDE.md` "Adding a New Game" list accordingly.

## 10. Suggested next steps

1. Decide hosting target for the activity server (VPS vs Cloudflare/Vercel + tunnel for dev).
2. Confirm economy integration approach: **HTTP API on the bot** (recommended) vs DB migration.
3. Scaffold `activity/` from the Discord Vite+React starter + Colyseus template (MVP = home screen + auth + balance display).
4. Build the **Driving Sim MVP** (no wagering) to validate the full launch → auth → economy-read loop end to end.
5. Then port poker rules to `packages/game-logic` and build the first wagering multiplayer table.

---

## References

- Discord Activities overview — https://docs.discord.com/developers/activities/overview
- Building an Activity — https://docs.discord.com/developers/activities/building-an-activity
- Embedded App SDK — https://docs.discord.com/developers/developer-tools/embedded-app-sdk
- Development guides — https://docs.discord.com/developers/activities/development-guides
- Example apps — https://github.com/discord/embedded-app-sdk-examples
- Colyseus Discord Activity template — https://docs.colyseus.io/getting-started/discord-activity

---

## §D. Configuring the Activity in Discord — production runbook (tunnel + Dev Portal)

> This is the **end-to-end "go live in Discord"** procedure for the architecture
> we actually shipped (§A): the **Python bot serves everything** — the built
> client, `/api/*`, and `/ws/*` — on **one port**, behind **one Cloudflare
> tunnel**, so Discord needs only a **single root URL Mapping**. (Mock mode in §B
> needs none of this; this section is for loading the Activity *inside Discord*.)

### D.0 — Mental model (why it's just one origin + one tunnel)

The client calls the API with **relative** paths (`fetch("/api/…")`, `new
WebSocket("…/ws/…")` off `location.host`). Inside Discord the iframe is served
from `https://<CLIENT_ID>.discordsays.com`, and Discord's proxy forwards
requests to whatever host the **URL Mapping** points at — your tunnel. Because
the client, the REST API, and the WebSockets are **the same origin** (the bot on
`:8765`), a single mapping `/ → <tunnel host>` covers all of them. WebSockets
*are* supported through the proxy, so `/ws/poker`, `/ws/xtreme`, `/ws/trivia`
work with no extra config.

```
Discord client ──iframe──► https://<CLIENT_ID>.discordsays.com
        │ relative /api/* and /ws/*  (proxied, surface under /.proxy/)
        ▼
Discord Activity Proxy ──► Cloudflare tunnel ──► 127.0.0.1:8765 (the bot)
                                                  ├─ static client (ACTIVITY_STATIC_DIR)
                                                  ├─ /api/*  (economy, games, admin)
                                                  └─ /ws/*   (poker / xtreme / trivia)
```

### D.1 — One-time: Discord Developer Portal

Use the **same application that owns the bot** (one Client ID for bot + Activity).

1. **Enable Activities:** Dev Portal → your app → **Activities → Settings → Enable
   Activities**. This auto-creates the **"Launch" Entry Point** command (handler
   `DISCORD_LAUNCH_ACTIVITY`) — that's the rocket-button / launcher entry.
2. **Install contexts:** enable **Guild Install** (and **User Install** if you
   want it launchable from DMs).
3. **OAuth2 → General:** note the **Client ID** and **Client Secret**. Under
   **Redirects**, add your tunnel origin (e.g. `https://activity.example.com`).
   The embedded flow uses the SDK, but a registered redirect must exist.
4. **OAuth2 scopes used by the client:** `identify` (+ `guilds` only if you ever
   need guild context). The two-step Activity auth is
   `authorize({response_type:"code", scope:["identify"]})` → POST the `code` to
   our **`/api/auth/token`** (the bot does the secret-bearing exchange) →
   `authenticate({access_token})`.
5. ⚠️ **Do not blanket-overwrite the app's application commands afterwards** — a
   global command sync that wipes everything can delete the Entry Point "Launch"
   command and remove the launcher entry. (Our bot syncs its own commands; that's
   fine — just don't `bulk_overwrite` the *global* set to empty.)

### D.2 — Bot env (`.env`, never committed)

```dotenv
ACTIVITY_API_SECRET=<long random string>     # turns the API server ON (opt-in)
DISCORD_CLIENT_ID=<application client id>     # for the OAuth code→token exchange
DISCORD_CLIENT_SECRET=<application secret>    # stays server-side, never shipped to browser
ACTIVITY_STATIC_DIR=activity/dist             # serve the built client from the bot (one origin)
# Optional overrides (defaults shown):
# ACTIVITY_API_HOST=127.0.0.1
# ACTIVITY_API_PORT=8765
```

The server only starts when `ACTIVITY_API_SECRET` is set; with
`ACTIVITY_STATIC_DIR` pointing at the built client, the bot serves the iframe app
**and** the API **and** the WS rooms on the one port.

### D.3 — Build the client for production

```bash
cd activity
# Real (in-Discord) build: use the SDK, NOT mock mode.
#   - set VITE_DISCORD_CLIENT_ID=<client id>
#   - make sure VITE_DEV_USER_ID is UNSET/empty (its presence forces mock mode)
npm install
npm run build        # → activity/dist  (this is what ACTIVITY_STATIC_DIR points at)
```

Rebuild (`npm run build`) and restart the bot whenever client code changes; in
production there's no Vite dev server — the bot serves the static `dist/`.

### D.4 — Start the Cloudflare tunnel (pick one)

**Quick tunnel (fastest, ephemeral URL — good for first test):**
```bash
cloudflared tunnel --url http://localhost:8765
# prints  https://<random>.trycloudflare.com   ← your TARGET for the URL Mapping
```
The hostname changes every run, so you'd re-paste it into the URL Mapping each
time. Fine for a smoke test, not for daily use.

**Named tunnel (stable hostname — recommended for real use):**
```bash
cloudflared tunnel login                       # one-time, authorizes a domain you control
cloudflared tunnel create bot-activity      # creates a tunnel + credentials file
cloudflared tunnel route dns bot-activity activity.example.com
```
`~/.cloudflared/config.yml`:
```yaml
tunnel: bot-activity
credentials-file: /home/<you>/.cloudflared/<tunnel-id>.json
ingress:
  - hostname: activity.example.com
    service: http://localhost:8765
  - service: http_status:404
```
```bash
cloudflared tunnel run bot-activity         # leave running (or install as a service)
```
Now `https://activity.example.com` is a stable origin → the bot on `:8765`.
(Containerized? add a `cloudflared` service to `docker-compose.yml` with the same
config; point `service:` at the bot container, e.g. `http://bot:8765`.)

### D.5 — Register the URL Mapping

Dev Portal → your app → **Activities → URL Mappings → Add**:

| PREFIX | TARGET |
|---|---|
| `/` | `activity.example.com`  *(host only — no `https://`, no path)* |

A **single root mapping is enough** because client + `/api` + `/ws` are one
origin. (The older multi-host design in §7/§8 needed several mappings; with §A
you don't.) Save.

### D.6 — Launch & verify

1. In a server where the app is installed, open a voice channel → **Activities /
   rocket button** → launch your Activity (or use the **Launch** command).
2. Expect: the home screen loads, your **real balance** shows (proves
   `authorize → /api/auth/token → authenticate` and the token-validated
   `/api/economy/*` path work), and a WS game (poker/xtreme/trivia) connects.
3. If something's blank, see D.7.

### D.7 — Troubleshooting

- **Iframe blank / CSP or "failed to load" errors** → the URL Mapping TARGET is
  wrong or missing. It must be the **host only** (no scheme/path) and match the
  tunnel hostname exactly. Quick tunnels change hostname on restart — update the
  mapping.
- **Balance never loads / 401 / 403** → OAuth misconfig. Confirm
  `DISCORD_CLIENT_ID`/`DISCORD_CLIENT_SECRET` are set in the bot `.env` and match
  the app, the redirect URI is registered, and the client built with
  `VITE_DISCORD_CLIENT_ID` set and `VITE_DEV_USER_ID` **unset** (otherwise it runs
  mock mode and sends no token). `_resolve_user` returns 403 if a client-supplied
  `user_id` doesn't match the token — that's the spoofing guard, expected.
- **WebSocket games won't connect** → confirm `cloudflared` is still running and
  the tunnel points at `:8765`; WS shares the same origin/mapping, so if REST
  works, WS should too. Check the bot log for `/ws/*` upgrade lines.
- **Rocket button missing** → Activities not enabled, or a global command
  overwrite wiped the Entry Point command (re-enable Activities to recreate it).
- **API server didn't start** → `ACTIVITY_API_SECRET` isn't set; the cog logs
  "economy API server disabled" and opens no port.

### D.8 — Production checklist (copy/paste)

```
[ ] Dev Portal: Activities enabled (Launch command exists)
[ ] Dev Portal: OAuth2 redirect URI = https://<tunnel-host>
[ ] Dev Portal: URL Mapping  / → <tunnel-host>   (host only)
[ ] Bot .env: ACTIVITY_API_SECRET, DISCORD_CLIENT_ID, DISCORD_CLIENT_SECRET, ACTIVITY_STATIC_DIR=activity/dist
[ ] Client built for real mode: VITE_DISCORD_CLIENT_ID set, VITE_DEV_USER_ID unset → npm run build
[ ] cloudflared tunnel running → 127.0.0.1:8765 (named tunnel for a stable host)
[ ] python main.py  (log shows "economy API listening on http://127.0.0.1:8765")
[ ] Launch in a voice channel → balance loads, a WS game connects
```

