#!/bin/bash
set -euo pipefail
export JOB="$(dirname "$(realpath "$0")")"
cd "$JOB/../../.."
exec 8>".isaacsim-local/ros2/simulator.lock"
flock -w 300 8 || { echo "Another ROS simulator is running";exit 2; }
exec 9>".isaacsim-local/check/lock"
flock -w 30 9 || { echo "Simulator work directory busy";exit 2; }
(( $#<=12 && $#%3==0 ))
slot=0
pids=()
while (($#)); do
  label="$1"
  export CGXI_IDS="$2" CGXI_PLANS="$3" slot
  cpus=("0-5,12,13" "6-11,14,15")
  taskset -c "${cpus[$slot]}" bash "$JOB/worker.sh" table-layout-check > "$JOB/test_$label.log" 2>&1 &
  pids+=($!)
  shift 3
  slot=$((slot+1))
done
code=0
for pid in "${pids[@]}";do wait "$pid" || code=1; done
exit "$code"
