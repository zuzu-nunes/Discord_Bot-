# Deploy Guide (Podman)

This guide covers rebuilding and restarting the bot after code changes.
The bot runs as a rootless Podman container (`discord-bot`) on the host.

## Full Rebuild Sequence

Run these steps **in order** every time you push code changes:

### Step 1 — Build the Activity frontend (REQUIRED if `activity/src/` changed)

```bash
cd /home/<you>/Discord_bot/activity
npm run build
```

> **Why this matters:** The container bakes `activity/dist/` (the compiled JS/CSS) into
> the image at build time. If you skip this step and rebuild the container, the live bot
> will serve the old compiled bundle — your frontend changes will appear missing even
> though the source is correct.
>
> Skip this step only if you changed Python files with no frontend changes.

### Step 2 — Rebuild the container image

```bash
cd /home/<you>/Discord_bot
podman build \
  --build-arg GIT_COMMIT="$(git rev-parse --short HEAD)" \
  --build-arg GIT_BRANCH="$(git rev-parse --abbrev-ref HEAD)" \
  -t discord-bot:latest .
```

> **Version stamping:** The build runs `utils.build_meta` to write `build_info.json`
> (git commit + UTC build time + a one-time lines-of-code count) into the image.
> The bot reads that file at runtime for `!loc`, `!host`, and the Activity
> "About the Bot" page — git is **not** present in the container. The `--build-arg`
> flags record the commit hash; omit them and the version falls back to
> `built <timestamp>` (build time + LOC are stamped regardless). `rebuild.sh`
> passes these automatically.

### Step 3 — Stop and remove the old container

```bash
podman stop discord-bot && podman rm discord-bot
```

### Step 4 — Start the new container

```bash
podman run -d \
  --name discord-bot \
  --network host \
  --env-file /home/<you>/Discord_bot/.env \
  -e OLLAMA_HOST=http://127.0.0.1:11434 \
  -e ACTIVITY_STATIC_DIR=activity/dist \
  -v /home/<you>/Discord_bot/data:/app/data:z \
  -v /home/<you>/models/rvc:/app/models/rvc:z \
  -v /home/<you>/Discord_bot/activity/dist:/app/activity/dist:z \
  localhost/discord-bot:latest
```

> **SELinux note:** The `:z` suffix is required on all volume mounts under SELinux enforcing.
> It relabels the host directory with a shared `container_file_t:s0` label so the container
> can access it regardless of which MCS pair it is assigned at start. Omitting `:z` causes
> silent `PermissionError` on every file access after the first container is retired.

### Step 5 — Confirm the bot is online

```bash
podman ps | grep discord-bot          # container should be "Up"
podman logs discord-bot 2>&1 | tail -20
```

The bot is connected when you see:
```
Skipped command sync — Entry Point command must be preserved. All commands are already registered.
```
(This comes from `on_ready`, which only runs after a successful Discord login.)

---

## Quick Reference — Python-only changes

If only Python files changed (no `activity/src/` edits), skip Step 1:

```bash
cd /home/<you>/Discord_bot
podman build \
       --build-arg GIT_COMMIT="$(git rev-parse --short HEAD)" \
       --build-arg GIT_BRANCH="$(git rev-parse --abbrev-ref HEAD)" \
       -t discord-bot:latest . \
  && podman stop discord-bot && podman rm discord-bot \
  && podman run -d \
       --name discord-bot \
       --network host \
       --env-file /home/<you>/Discord_bot/.env \
       -e OLLAMA_HOST=http://127.0.0.1:11434 \
       -e ACTIVITY_STATIC_DIR=activity/dist \
       -v /home/<you>/Discord_bot/data:/app/data:z \
       -v /home/<you>/models/rvc:/app/models/rvc:z \
       -v /home/<you>/Discord_bot/activity/dist:/app/activity/dist:z \
       localhost/discord-bot:latest
```

---

## Checking Logs

```bash
# Live log tail
podman logs -f discord-bot

# Last 50 lines
podman logs discord-bot 2>&1 | tail -50

# Errors and warnings only
podman logs discord-bot 2>&1 | grep -E "ERROR|WARNING|CRITICAL"
```

Note: In production (`DEBUG_MODE = False`), only `WARNING`-level and above messages are
printed. Info-level startup messages (cog list, "Logged in as…") are suppressed by design.

---

## Optional environment variables

| Var | Purpose | If unset |
|---|---|---|
| `STEAM_API_KEY` | Steam Web API key (from https://steamcommunity.com/dev/apikey). Powers `!steam` linking + the Custom Wheel "shared games" feature. | `!steam link` accepts only a raw SteamID64 (no vanity-name lookup); the wheel's shared-games panel is hidden. Everything else works. |

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Activity UI looks outdated | `activity/dist/` not rebuilt before image build | Run `npm run build` then full rebuild |
| `PermissionError` on `data/` files | File created outside Podman with wrong mode | `chmod 664 data/<file>` on the host |
| Bot exits immediately | Bad token or `.env` missing | Check `.env` has `DISCORD_TOKEN` set |
| `model not found` errors | Ollama hasn't pulled the model | `ollama pull hermes3:8b` (or whichever `OLLAMA_MODEL` is set to) |
| Container won't stop | SIGTERM ignored by Python | `podman kill discord-bot` then `podman rm discord-bot` |
