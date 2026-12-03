#!/bin/bash
# Builds and deploys whatever CI last marked as passing (the deploy branch).
# Runs from cron every minute; does nothing when that commit is already live.
set -euo pipefail

cd "$(dirname "$0")"

# A build can outlast the cron interval; let it finish instead of starting another.
exec 9>.deploy.lock
flock -n 9 || exit 0

git fetch --quiet origin deploy 2>/dev/null || exit 0  # no deploy branch yet, or GitHub unreachable
target=$(git rev-parse FETCH_HEAD)
deployed=$(cat .deployed-sha 2>/dev/null || true)

if [ "$target" = "$deployed" ]; then
    exit 0
fi

echo "$(date): Deploying ${target:0:7}..."

# Build from the exact commit CI tested, not from this working tree, so local
# edits never reach production. A failed build exits here (set -e), leaves the
# running containers alone, and is retried on the next run.
src=$(mktemp -d)
trap 'rm -rf "$src"' EXIT
git archive "$target" | tar -x -C "$src"
docker build --quiet -t household-app-backend:latest "$src/backend"
docker build --quiet -t household-app-frontend:latest "$src/frontend"

backend_before=$(docker compose ps -q backend)
docker compose up -d
docker image prune -f

# Recreating the backend mid-scan leaves BlueZ's discovery stuck, and the
# new scanner never receives an advertisement. Only restarting bluetoothd
# clears it, and the backend then needs a fresh scanner on the healthy daemon.
if [ "$(docker compose ps -q backend)" != "$backend_before" ]; then
    echo "$(date): Backend recreated, restarting bluetooth and the BLE scanner..."
    sudo systemctl restart bluetooth
    sleep 3
    docker compose restart backend

    # nginx looks up "backend" once at startup and exits if it can't, and
    # after the restart above the frontend was left crash-looping on that
    # until it was recreated. Recreate it now the backend is back.
    docker compose up -d --force-recreate --no-deps frontend
fi

echo "$target" > .deployed-sha
echo "$(date): Deployed ${target:0:7}."
