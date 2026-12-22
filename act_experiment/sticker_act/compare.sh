#!/usr/bin/env bash
# Sequential evaluation, safe to rerun when the matching rollout scores already exist.
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")"
wait_for_checkpoint() {
    local epoch="$1"
    while [[ ! -s "run/epoch_$epoch/validation.json" ]]; do
        if [[ ! -e work/train/lock ]] || flock -n work/train/lock true; then
            echo "Training ended before epoch $epoch" >&2
            exit 1
        fi
        sleep 10
    done
}
for epoch in 05 10 15; do
    wait_for_checkpoint "$epoch"
    echo "Starting evaluation at epoch $epoch"
    ./run.sh test "$epoch" 10 24 25 56 57 58 >>"work/compare$epoch.log" 2>&1
done
early="$(python3 -B ranking.py)"
./run.sh test "$early" >>work/finalist.log 2>&1
wait_for_checkpoint 20
flock work/train/lock true
test -s run/summary.json
./run.sh test 20 >>work/compare20.log 2>&1
./run.sh report
