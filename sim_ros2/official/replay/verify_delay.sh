#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../.."
folder=.isaacsim-local/pico-c6/listen.uJe1xaNb
pids=()
check(){
 bash sim_ros2/official/replay/delay.sh adaptive "$folder" "audit-$split" "$@" >"$out/$1.jsonl" 2>"$out/$1.log"
}
for split in test stress long train; do
 out=.isaacsim-local/official/adaptive/audit-$split
 mkdir -p "$out"
 check base & pids+=($!)
 check gain & pids+=($!)
 check r 170 4 0 .9 .25 & pids+=($!)
done
for pid in "${pids[@]}"; do wait "$pid"; done
