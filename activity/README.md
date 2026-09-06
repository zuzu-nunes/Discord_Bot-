# Bot Arcade — Discord Activity (client)

The **client** (this folder) is the embedded web app that runs in Discord's
iframe: a multi-game home screen, a driving sim, visual card games, and a
**bank / investments dashboard**.

Everything server-side — OAuth `code`→`token` exchange, the economy API, and
(later) realtime game rooms — is hosted by the **Python bot** in
`cogs/activity_api.py` and exposed through a **single Cloudflare tunnel**. There
is no separate Node backend. See `docs/DISCORD_ACTIVITY_PLAN.md` (§A) for the
full architecture and rationale.

```
Discord iframe (this client, static build)
      │  /api/*  and  /ws/*   (same origin, via the proxy)
      ▼
Cloudflare tunnel ──► Python bot web server (cogs/activity_api.py)
                          ├─ /api/auth/token   OAuth code→token (holds the secret)
                          ├─ /api/economy/*     wraps ServerLeaderboard (same process,
                          │                     same lock — no cross-process races)
                          └─ /ws/*              authoritative game rooms (reuse
                                                utils/casino_logic directly)
```

## Local testing NOW (no Cloudflare, no Discord) — "mock mode"

You can develop and click through the whole UI against your **real** bot economy
in a normal browser tab, without launching inside Discord.

**1. Bot side** — add to the bot's `.env`, then run `python main.py`:

```
ACTIVITY_API_SECRET=pick-any-secret      # enables the web server (127.0.0.1:8765)
DISCORD_CLIENT_ID=<application client id>     # only needed for real Discord auth
DISCORD_CLIENT_SECRET=<application client secret>
```

Sanity-check the API directly:

```bash
curl -H "Authorization: Bearer pick-any-secret" \
  http://127.0.0.1:8765/api/economy/balance/<your_discord_id>
```

**2. Client side** — `activity/.env`:

```
VITE_DISCORD_CLIENT_ID=<application client id>
VITE_DEV_USER_ID=<your_discord_id>       # turns on mock mode = act as this user
BOT_API_URL=http://127.0.0.1:8765
ACTIVITY_API_SECRET=pick-any-secret      # SAME as the bot; used only by the dev proxy
```

```bash
cd activity
npm install
npm run dev          # http://localhost:5173 — shows your real balance + bank view
```

In mock mode the browser sends no token; the Vite dev proxy injects the shared
secret **server-side**, so the secret never reaches the browser.

## Real Discord testing (when you have a tunnel)

Discord requires a public HTTPS origin, so this step needs a tunnel
(`cloudflared tunnel --url …` or ngrok). Unset `VITE_DEV_USER_ID` to use the
real OAuth flow, then either:

```bash
cloudflared tunnel --url http://localhost:5173    # tunnel the Vite client
# or all-in-one — build the client and let the bot serve it:
npm run build                                      # -> activity/dist
#   set ACTIVITY_STATIC_DIR=/abs/path/to/activity/dist on the bot, then:
cloudflared tunnel --url http://localhost:8765
```

Then in the Developer Portal: **Activities → Enable Activities** and set the
tunnel URL as the root **URL Mapping** target.

## Build

```bash
npm run build      # -> activity/dist  (point ACTIVITY_STATIC_DIR here, or host on Pages)
```

## Layout

```
activity/
├── index.html
├── vite.config.ts          # proxies /api + /ws to the bot in dev
├── src/
│   ├── discord.ts          # SDK init + OAuth (authorize → /api/auth/token → authenticate); mock mode
│   ├── api.ts              # economy API client (balance, networth, portfolio, deposit, withdraw)
│   ├── App.tsx             # screen router
│   ├── screens/Home.tsx    # multi-game selector + balance
│   ├── screens/BankView.tsx# net worth + portfolio + deposit/withdraw
│   └── games/driving/      # driving sim placeholder (Phaser target)
```

> **Auth model:** in real Discord, `api.ts` sends the user's Discord access
> token; the bot validates it via Discord `/oauth2/@me`, confirms it was minted
> for this application, and derives the authoritative `user_id` — money-moving
> calls never trust a client-supplied id (see `_resolve_user` in
> `cogs/activity_api.py`). A trusted server-to-server caller (or the dev proxy)
> may instead present the shared `ACTIVITY_API_SECRET`.
