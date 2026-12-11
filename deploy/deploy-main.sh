#!/usr/bin/env bash
set -euo pipefail

cd /opt/azpu/prod
git fetch --quiet origin main
candidate=$(git rev-parse FETCH_HEAD)
previous=$(git rev-parse HEAD)

# The first deployment waits until main contains the deployment files.
if [[ "$candidate" == "$previous" ]] || ! git cat-file -e "$candidate:deploy/deploy-main.sh" 2>/dev/null; then
    exit 0
fi

export AZPU_HTTP_PORT=8000
previous_container=$(docker compose -p prod ps -q app)
previous_image=$(docker inspect --format '{{.Config.Image}}' "$previous_container")
git switch --detach "$candidate"
export AZPU_IMAGE="azpu-prod:$candidate"
if docker compose -p prod up --build -d --wait --wait-timeout 90; then
    printf 'AZPU deployed %s\n' "$candidate"
    exit 0
fi

printf 'AZPU deployment failed for %s; restoring %s\n' "$candidate" "$previous" >&2
git switch --detach "$previous"
export AZPU_IMAGE="$previous_image"
docker compose -p prod up -d --wait --wait-timeout 90
exit 1
