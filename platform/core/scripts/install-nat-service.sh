#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UNIT_SOURCE="$ROOT_DIR/systemd/oranlab-open5gs-nat.service"
UNIT_DEST="/etc/systemd/system/oranlab-open5gs-nat.service"

if [ ! -f "$UNIT_SOURCE" ]; then
  echo "ERROR: missing unit file $UNIT_SOURCE" >&2
  exit 1
fi

sudo install -o root -g root -m 0644 "$UNIT_SOURCE" "$UNIT_DEST"
sudo systemctl daemon-reload
sudo systemctl enable --now oranlab-open5gs-nat.service
sudo systemctl --no-pager --full status oranlab-open5gs-nat.service
