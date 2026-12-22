#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

if [ ! -d open5gs/.git ]; then
  git clone --depth 1 https://github.com/open5gs/open5gs.git open5gs
fi

compose_file="${ORANLAB_COMPOSE_FILE:-docker-compose.yml}"

if [ "$compose_file" = "docker-compose.yml" ]; then
  if docker compose -f "$compose_file" build base &&
     docker compose -f "$compose_file" build open5gs-build &&
     docker compose -f "$compose_file" build webui; then
    :
  else
    echo "Official source-build path failed; falling back to docker-compose.cached.yml" >&2
    compose_file="docker-compose.cached.yml"
  fi
fi

docker compose -f "$compose_file" up -d mongodb
docker compose -f "$compose_file" up -d open5gs webui

COMPOSE_FILE="$compose_file" ./scripts/register-subscriber.sh
./scripts/configure-nat.sh

docker compose -f "$compose_file" ps
