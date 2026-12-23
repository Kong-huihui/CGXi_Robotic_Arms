#!/bin/bash
set -eu
cd /home/kong/Desktop/CGxi/sim_ros2/data/nailong_rank_1218
exec 8>../../../.isaacsim-local/ros2/simulator.lock
exec 9>../../../.isaacsim-local/check/lock
flock -n 8 && flock -n 9 || exit 2
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1
export TMPDIR=$PWD XDG_CACHE_HOME=$PWD/cache
pids=()
for slot in 0 1;do
    cpus=('0-7' '8-15')
    taskset -c "${cpus[$slot]}" /home/kong/miniconda3/envs/myenv/bin/python -B  -u compare.py "$slot" >>"slot$slot.log" 2>&1 &
    pids+=("$!")
    sleep 1
done
rc=0
for pid in "${pids[@]}"; do wait "$pid" || rc=1; done
exit "$rc"
