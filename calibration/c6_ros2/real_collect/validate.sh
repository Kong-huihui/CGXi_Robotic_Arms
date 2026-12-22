#!/usr/bin/env bash
set -euo pipefail
src=$(realpath "$(dirname "$0")")
dir=$(realpath -e "$1")
bash "$src/bridge.sh" "$dir" plan >"$dir/plan.log" 2>&1 || { tail -15 "$dir/plan.log"; exit 1; }
tail -1 "$dir/plan.log"
bash "$src/physics.sh" "$dir" >"$dir/sim.log" 2>&1 || { tail -15 "$dir/sim.log"; exit 1; }
tail -4 "$dir/sim.log"
grep -q '"passed": true' "$dir/sim/01.json"
