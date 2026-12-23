#!/usr/bin/env bash
# Run one policy at a time while training. Use only the same GPU and completed saves.
set -euo pipefail
cd "$(dirname "$0")"
umask 077
exec 6>.intermediate.lock
flock -n 6
sha256sum -c layouts.sha256
py=/home/kong/miniconda3/envs/myenv/bin/python
remote=219.223.251.229
tag=c6_nailong_20261218_4ep
project=/home/ysy/CGxi
sshcmd=(ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o UpdateHostKeys=no -o ConnectTimeout=10 -o ForwardAgent=no -o ServerAliveInterval=20)
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 TMPDIR="$PWD" XDG_CACHE_HOME="$PWD/cache"
server() {
    "${sshcmd[@]}" "$remote" "cd $project && test \"\$(pwd -P)\" = $project && $1"
}
for step in "$@"; do
    case "$step" in
        20320|24562|28805) ;;
        *) exit 2 ;;
    esac
    until data=$(server "tail -1 outputs/$tag/metrics.csv && grep -Eo 'C6_SAVED epoch=[0-9.]+ step=$step[^0-9]?' logs/$tag.log | tail -1"); do sleep 45; done
    until [[ "$data" == *"C6_SAVED epoch="*"step=$step"* ]]; do
        current=$(head -1 <<<"$data" | cut -d, -f1)
        [[ $current =~ ^[0-9]+$ ]] && ((current < 33047)) || exit 1
        echo "$(date +%T) waiting for $step, now $current"
        if (( step-current > 700 )); then sleep 600
        elif (( step-current > 105 )); then sleep 90
        else sleep 15; fi
        until data=$(server "tail -1 outputs/$tag/metrics.csv && grep -Eo 'C6_SAVED epoch=[0-9.]+ step=$step[^0-9]?' logs/$tag.log | tail -1"); do sleep 45; done
    done
    echo "$(date +%T) $data"
    server "python3 -B -c 'from pathlib import Path; from logs.stop_after_save import check_checkpoint; check_checkpoint(Path(\"outputs/$tag/checkpoint-$step\"), $step)'"
    rsync -rtz --chmod=F600 --timeout=120 -e "${sshcmd[*]}" "$remote:$project/outputs/$tag/"{metrics.csv,loss.png} "../$tag/"
    (
        cd repeat
        exec 8>../../../../.isaacsim-local/ros2/simulator.lock
        exec 9>../../../../.isaacsim-local/check/lock
        flock -n 8 && flock -n 9 || exit 2
        export TMPDIR=$PWD XDG_CACHE_HOME=$PWD/cache
        for slot in 0 1; do
            cpus=('0-7' '8-15')
            echo "$(date +%T) step=$step slot=$slot"
            taskset -c "${cpus[$slot]}" "$py" -B -u compare.py "$slot" "$step" >>"slot$slot.log" 2>&1
        done
    )
    "$py" -B metrics.py partial
    echo "$(date +%T) complete $step"
done
