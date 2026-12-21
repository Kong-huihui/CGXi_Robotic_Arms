#!/usr/bin/env bash
set -euo pipefail
umask 077
src=$(realpath "$(dirname "$0")")
dir=$(realpath -e "$1")
cd "$dir"
[[ ! -e move && ! -e camera.end && ! -e ../stop.request && ! -e ../panel.closed ]]
sha256sum -c verified
bash "$src/camera.sh" "$dir" record >camera.log 2>&1 &
cam=$!
finish(){
    touch camera.end
    wait "$cam" || { tail -15 camera.log; exit 1; }
}
trap finish EXIT
until [[ -f camera.ready ]]; do
    kill -0 "$cam"
    [[ ! -e camera.failed && ! -e ../stop.request ]]
    sleep .08
done
[[ "$(cat camera.ready)" == "$cam" ]]
bash "$src/bridge.sh" "$dir" move >execution.log 2>&1 || { tail -22 execution.log; exit 1; }
tail -6 execution.log
