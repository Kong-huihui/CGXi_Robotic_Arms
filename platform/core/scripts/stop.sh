#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

compose_file="${ORANLAB_COMPOSE_FILE:-${COMPOSE_FILE:-docker-compose.yml}}"

docker compose -f "$compose_file" down
