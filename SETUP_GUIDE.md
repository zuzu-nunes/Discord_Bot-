# Setting Up Your Own Bot From This Template

This repo is a full-featured Discord bot: economy and casino games, trivia,
music and radio playback, RPG quests, pets, a Jeopardy-style game, an optional
embedded Discord Activity (web arcade), and optional AI features. It was
stripped of the original owner's tokens, IDs, and data. Everything below is
what you need to make it *yours*.

Only **Part 1** is required to get a working bot. Everything after that is
optional and can be added later.

---

## Part 1 — Minimum working bot (about 20 minutes)

### 1. Create the Discord application

1. Go to <https://discord.com/developers/applications> and click **New Application**. Name it whatever you like.
2. Open the **Bot** tab.
   - Click **Reset Token**, then **Copy**. This is your `DISCORD_TOKEN`. You only see it once. Treat it like a password.
   - Scroll to **Privileged Gateway Intents** and enable all three:
     **Presence Intent**, **Server Members Intent**, **Message Content Intent**.
     The bot will not start without these.
3. Open **OAuth2 → URL Generator**.
   - Scopes: tick `bot` and `applications.commands`.
   - Bot Permissions: the simplest choice is **Administrator**. If you prefer
     least-privilege, tick at least: View Channels, Send Messages, Embed Links,
     Attach Files, Read Message History, Add Reactions, Manage Messages, Use
     External Emojis, Connect, Speak, Manage Channels, Move Members.
   - Copy the generated URL, open it in a browser, and invite the bot to your server.

### 2. Get your own Discord IDs

The bot needs to know who its admin is.

1. In Discord: **User Settings → Advanced → Developer Mode** (turn on).
2. Right-click your own name anywhere → **Copy User ID**. Save this number.
3. Optional: right-click any channel → **Copy Channel ID** for channels you want
   the bot restricted to.

### 3. Install prerequisites

- **Python 3.12** (the code uses 3.12 syntax; 3.11 will fail).
- **FFmpeg** on your PATH (needed for music and radio).
  - Windows: `winget install Gyan.FFmpeg`, then open a new terminal.
  - macOS: `brew install ffmpeg`
  - Linux: `sudo apt install ffmpeg` or `sudo dnf install ffmpeg`
- **Git**.

### 4. Set up the project

```bash
git clone <your-repo-url> mybot
cd mybot
python -m venv .venv

# Windows (PowerShell)
.venv\Scripts\Activate.ps1
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

`requirements.txt` includes heavy optional packages (audio and ML libraries for
the voice assistant). If the install fails or you want a lighter setup, install
just the core set instead:

```bash
pip install discord.py==2.7.1 python-dotenv aiohttp yt-dlp PyNaCl treys yfinance ollama google-genai pytest pytest-asyncio
```

The bot skips cogs whose imports are missing and logs a warning, so a lighter
install still runs.

### 5. Configure

```bash
cp .env.example .env        # Windows: copy .env.example .env
```

Open `.env` and set `DISCORD_TOKEN=` to the token from step 1. Leave everything
else blank for now.

Then open `utils/constants.py` and find the **Channel & Admin configuration**
section:

- `DEFAULT_ADMIN_USER_IDS` — add your user ID from step 2.
- `ECONOMY_GODS` — replace the placeholder `123456789012345678` with your user ID.
  This gates the `!reseteconomy` command.
- `DEFAULT_ALLOWED_TEXT_CHANNEL_IDS` — leave empty to allow every channel, or
  list channel IDs to restrict the bot.

You can also manage these at runtime once the bot is up:
`!config addadmin <id>`, `!config addchannel <id>`, `!config show`.

Two optional voice features use category IDs, both currently `0` (disabled):

- `WAVELENGTH_VOICE_CATEGORY_ID` in `utils/constants.py`
- `GAME_VC_CATEGORY_ID` in `cogs/game_vc.py`

Set them to a voice-channel category ID in your server if you want those.

### 6. Run it

```bash
python main.py
```

Nothing prints on success by default (logging is at WARNING level). The bot
should show as online in your server. Type `!cmdhelp` in a channel to see the
command list. Press Ctrl+C to stop.

For verbose logs while testing, set `DEBUG_MODE = True` in `main.py`. Note that
debug mode switches the prefix to `!!` and reads `DEV_DISCORD_TOKEN` instead of
`DISCORD_TOKEN`, so either set both tokens to the same value or flip it back.

### 7. Run the tests (optional but recommended)

```bash
python -m pytest -q
```

Everything should pass out of the box. Tests stub Discord, so no token is needed.

---

## Part 2 — Optional features

Each of these is off until you provide its key. See `.env.example` for the
full list with one-line descriptions.

| Feature | What to set | Where to get it |
|---|---|---|
| AI-generated RPG quests (cloud) | `GEMINI_API_KEY` | <https://aistudio.google.com/app/apikey> (free tier works) |
| AI quests / insults / assistant (local, no cloud) | `OLLAMA_HOST`, `OLLAMA_MODEL` | Install Ollama, then `ollama pull qwen2.5:3b`. See `docs/LOCAL_LLM_GUIDE.md`. |
| Steam account linking | `STEAM_API_KEY` | <https://steamcommunity.com/dev/apikey> |
| GIFs in the July 4th challenge cog | `TENOR_API_KEY` | Google Cloud console, Tenor API |
| Minecraft economy bridge | `MC_ECONOMY_SECRET` | Any long random string. See `docs/MINECRAFT_ECONOMY.md`. |
| Voice assistant (speech in voice chat) | `PROFESSOR_*`, `RVC_*` | Needs an NVIDIA GPU and model downloads. See `docs/BUILD-PLAN.md`. Skip unless you want a project. |

### The Discord Activity (web arcade)

The `activity/` folder is a React app that runs *inside* Discord as an
Activity. It is the most involved optional piece: it needs Node.js, a build
step, a public HTTPS URL (a Cloudflare tunnel works), and URL mappings in the
Developer Portal. The full walkthrough is `docs/DISCORD_ACTIVITY_PLAN.md`,
section D. Short version:

```bash
cd activity
cp .env.example .env         # set VITE_DISCORD_CLIENT_ID to your app's Client ID
npm install
npm run build                # outputs activity/dist, served by the Python bot
```

And in the root `.env` set `ACTIVITY_API_SECRET` (any random string),
`DISCORD_CLIENT_ID`, and `DISCORD_CLIENT_SECRET` from **OAuth2** in the
Developer Portal.

### Overwatch emoji

`data/templates/` has two JSON templates for the Overwatch cog. Copy them into
`data/` and fill in your own server's custom emoji IDs. Instructions are inside
the files. Without them the cog falls back to Unicode.

---

## Part 3 — Running it 24/7

`python main.py` in a terminal works, but the bot stops when you close it.
Options, easiest first:

1. **A spare PC or Raspberry Pi**: run it in a `tmux`/`screen` session or as a
   systemd service.
2. **Docker Compose** (bot plus a local Ollama sidecar): see the comments at
   the top of `docker-compose.yml`. `docker compose up -d --build` is the whole
   thing.
3. **Podman** with a rootless container: `docs/PODMAN_GUIDE.md` and
   `docs/DEPLOY_GUIDE.md`. The `rebuild.sh` script assumes this layout and a
   user-level systemd unit named `discord-bot`.
4. **A cheap VPS** (Hetzner, DigitalOcean, etc.): same as option 1 on a rented box.

---

## Things you will probably want to rename

The template still carries the original server's flavour in a few places. None
of it is sensitive, but you may want your own branding:

- **"Bot Bucks" / "Bot Arcade"**: placeholder names for the currency and the
  activity. Search the repo for `Bot Bucks`, `Bot Buck`, `Bot Arcade`,
  `BOT ARCADE`, `Bot VIP`, and `Bot Shop` and replace with your own names. A few
  tests match on these strings, so update `tests/` and `activity/src/*.test.tsx`
  in the same pass.
- **"Jeffprady"**: the Jeopardy-style game is named after one of the original
  server's members. It is wired into help text, stats, and tests under that key.
- **`cogs/freedom250.py`**: a July 4th drinking-challenge cog. Remove
  `"cogs.freedom250"` from the extension list in `main.py` if you do not want it.

---

## Where things live

| Path | What it is |
|---|---|
| `main.py` | Entry point. Token selection, intents, cog loading. |
| `cogs/` | One file per feature. `leaderboard.py` is the economy core and must load first. |
| `utils/` | Shared logic: persistence, game engines, constants. |
| `data/` | Runtime JSON state. Gitignored. Created on first run. |
| `activity/` | The optional Discord Activity web client. |
| `tests/` | pytest suite. Discord is stubbed via `tests/conftest.py`. |
| `docs/` | Feature guides and design plans. `CLAUDE.md` at the root is the architecture overview, written for AI coding assistants but useful for humans too. |

## Safety rules for your fork

- Never commit `.env`. It is gitignored. If you ever paste a token into chat or
  a commit, go to the Developer Portal and **Reset Token** immediately.
- `data/` holds your users' balances and game state. Back it up. The bot writes
  startup backups to `data/backups/` automatically.
- Keep the repo private if you add anything server-specific.
