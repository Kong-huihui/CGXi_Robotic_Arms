#!/usr/bin/env bash
set -euo pipefail
umask 077
src=$(realpath "$(dirname "$0")")
dir=$(realpath -e "$1")
cd "$dir"
test ! -e move && test ! -e camera.end
for m in mock check; do
    bash "$src/bridge.sh" "$dir" "$m" >"$m.log" 2>&1 || { tail -14 "$m.log"; exit 1; }
    tail -2 "$m.log"
done
sha256sum "$src"/{arm.py,bridge.sh,plan.py,physics.py,camera.py,camera.sh} snapshot.json plan/01.json plan/01.usda sim/01.json mock/result.json check/result.json >verified
