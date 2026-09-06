#!/usr/bin/env bash
# Full rebuild: pull latest, build activity client, rebuild bot image, restart service.
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "=== Pulling latest ==="
git fetch origin
STASHED=0
if ! git diff --quiet || ! git diff --cached --quiet; then
    git stash
    STASHED=1
fi
git rebase origin/main
if [ "$STASHED" -eq 1 ]; then
    git stash pop
fi

echo ""
echo "=== Building activity client ==="
cd activity
npm install --silent
npm run build
cd ..

echo ""
echo "=== Building bot image ==="
# Pass the git commit/branch into the build so build_info.json records a real
# version (the image itself ships without git). Build time + LOC are stamped
# regardless; these args just add the commit hash.
GIT_COMMIT="$(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
GIT_BRANCH="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo unknown)"
podman build \
    --build-arg GIT_COMMIT="$GIT_COMMIT" \
    --build-arg GIT_BRANCH="$GIT_BRANCH" \
    -t localhost/discord-bot:latest .

echo ""
echo "=== Restarting service ==="
systemctl --user restart discord-bot

echo ""
echo "=== Waiting for bot to connect (~20s) ==="
sleep 20
podman logs discord-bot 2>&1 | grep -E "Skipped|ERROR|CRITICAL" | tail -3

echo ""
echo "Done. Bot is live."
