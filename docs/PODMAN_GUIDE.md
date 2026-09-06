# Podman Guide

> This project runs on **Podman** (rootless). Docker and Docker Compose are not used.
> For the full rebuild and redeploy sequence see `docs/DEPLOY_GUIDE.md`.

## Container Overview

| Container | Image | Purpose |
|---|---|---|
| `discord-bot` | `localhost/discord-bot:latest` | The bot itself |

The bot runs with `--network host` so it can reach Ollama on `127.0.0.1:11434`.
Bot data is bind-mounted from `./data/` on the host to `/app/data/` inside the container.

## Common Commands

```bash
# Status
podman ps                                      # running containers
podman ps -a                                   # all containers (including stopped)
podman images | grep discord                   # built images

# Logs
podman logs discord-bot                        # full log
podman logs -f discord-bot                     # follow (live tail)
podman logs discord-bot 2>&1 | tail -50        # last 50 lines
podman logs discord-bot 2>&1 | grep -E "ERROR|WARNING|CRITICAL"

# Shell into the running container
podman exec -it discord-bot bash

# Stop / remove
podman stop discord-bot
podman rm discord-bot

# Force-kill if stop hangs
podman kill discord-bot && podman rm discord-bot
```

## Building the Image

```bash
cd /home/<you>/Discord_bot

# If activity/src/ files changed, build the frontend FIRST:
cd activity && npm run build && cd ..

# Build the container image
podman build -t discord-bot:latest .
```

See `docs/DEPLOY_GUIDE.md` for the full start command with all flags.

## Data Persistence

| Host path | Container path | Contents |
|---|---|---|
| `./data/` | `/app/data/` | Leaderboard, economy, game states, audit logs, backups |

The `data/` directory is bind-mounted at runtime — the image does **not** contain any live data.
Changes the bot makes are immediately visible on the host.

## Containerfile

The image is defined in `Containerfile` (repo root). It:
- Starts from `python:3.12-slim`
- Installs system packages: `ffmpeg`, `build-essential`, `libgomp1`, `libsndfile1`, `libespeak-ng1`
- Installs PyTorch with CUDA 12.8 support (`cu128` wheel), then `requirements.txt`
- Copies the full repo (including `activity/dist/`) into `/app/`

Because `activity/dist/` is baked into the image, **the frontend must be rebuilt before
`podman build`** whenever `activity/src/` files change.
