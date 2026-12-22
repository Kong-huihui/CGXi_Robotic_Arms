#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

if docker compose exec -T mongodb test -f /mongo/register-subscriber.js; then
  docker compose exec -T mongodb mongosh --quiet open5gs /mongo/register-subscriber.js
else
  docker compose exec -T mongodb mongosh --quiet open5gs < mongo/register-subscriber.js
fi
