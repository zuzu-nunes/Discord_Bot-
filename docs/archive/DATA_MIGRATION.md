# Data File Migration — Docker Pull Steps

This pull does two things:

1. Untracks all data files from git (they move to `.gitignore`)
2. Moves `server_gambling_log.json` from the repo root into `data/`

On the Docker host, `git pull` will delete the previously-tracked data files.
Follow these steps **once** to preserve live bot data.

## Before pulling

1. **Stop the bot** so no writes are in flight.

2. **Back up all data files:**

```bash
cp -r data/ /tmp/data_backup/
cp server_gambling_log.json /tmp/ 2>/dev/null
cp server_gambling_log.json.bak /tmp/ 2>/dev/null
```

3. **Verify the backup:**

```bash
ls /tmp/data_backup/
ls /tmp/server_gambling_log.json
```

## Pull the changes

```bash
git pull --rebase
```

Git will remove the previously-tracked data files. This is expected.

## Restore data files

The gambling log now lives in `data/` instead of the repo root.

```bash
mkdir -p data/backups
cp -r /tmp/data_backup/* data/
cp /tmp/server_gambling_log.json data/server_gambling_log.json
cp /tmp/server_gambling_log.json.bak data/server_gambling_log.json.bak 2>/dev/null
```

**Do NOT restore to the root directory** — the bot now reads/writes
`data/server_gambling_log.json`.

## Verify and restart

```bash
ls data/*.json
python main.py  # or restart the container
```

You should see at minimum: `config.json`, `economy.json`, `game_states.json`,
`lottery.json`, `quests.json`, `rpg_progress.json`, `server_gambling_log.json`,
`server_leaderboard_data.json`.

## After this one-time migration

All data files live in `data/` and the entire directory is gitignored. Future
`git pull` commands will never touch them again.
