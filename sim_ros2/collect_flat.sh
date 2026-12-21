#!/usr/bin/env bash
# Isolated demonstrations. One simulator at a time. Never retry a failed case.
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
mkdir -p sim_ros2/data
batch="$(mktemp -d "$PWD/sim_ros2/data/soft_side_pick.XXXXXXXX")"
echo "FLAT_BATCH $batch"
if (( $# == 0 )); then set -- 0 1 2 3 4; fi
for id in "$@"; do
    [[ "$id" =~ ^[0-4]$ ]] || { echo "Expected case 0..4"; exit 2; }
    episode="$(printf 'episode_%03d' "$id")"
    log="$batch/$episode.log"
    [[ ! -e "$log" && ! -e "$batch/$episode" ]] || exit 2
    echo "Starting $episode"
    if ! ./sim_ros2/run.sh flat-collect "$id" > "$log" 2>&1; then
        tail -24 "$log"
        exit 1
    fi
    read -r tag out < "$log"
    [[ "$tag" == ROS_SIM_OUTPUT && "${out%/*}" == "$PWD/.isaacsim-local/ros2" &&
       "${out##*/}" =~ ^pico-check\.[[:alnum:]]{8}$ && -f "$out/episode.json" ]] || exit 1
    mv -T -- "$out" "$batch/$episode"
    grep '^FLAT_COLLECT_OK' "$log"
done
