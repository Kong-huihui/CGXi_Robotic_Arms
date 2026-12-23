#!/usr/bin/env bash
# Evaluation follows completed saves, independent of the trainer's lifetime.
set -euo pipefail
cd "$(dirname "$0")"
umask 077
exec 7>.evaluate.lock
flock -n 7
sha256sum -c layouts.sha256
export PYTHONDONTWRITEBYTECODE=1 TMPDIR="$PWD" OPENBLAS_NUM_THREADS=1 XDG_CACHE_HOME="$PWD/cache"
py=/home/kong/miniconda3/envs/myenv/bin/python
remote=219.223.251.229
tag=c6_nailong_20261218_4ep
project=/home/ysy/CGxi
sshcmd=(ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o UpdateHostKeys=no -o ConnectTimeout=10 -o ForwardAgent=no -o ServerAliveInterval=20)
server() {
    "${sshcmd[@]}" "$remote" "cd $project && test \"\$(pwd -P)\" = $project && $1"
}
get() {
    rsync -rtz --chmod=F600 --timeout=120 -e "${sshcmd[*]}" "$remote:$project/outputs/$tag/$1" "$2"
}
wait_saved() {
    local step=$1 current data
    while true; do
        if ! data=$(server "tail -1 outputs/$tag/metrics.csv && grep -Eo 'C6_SAVED epoch=[0-9.]+ step=$step[^0-9]?' logs/$tag.log | tail -1"); then
            echo "$(date +%T) SSH retry"
            sleep 60
            continue
        fi
        if [[ "$data" == *"C6_SAVED epoch="*"step=$step"* ]]; then break; fi
        current=$(head -1 <<<"$data" | cut -d, -f1)
        [[ $current =~ ^[0-9]+$ ]] && ((current <= step)) || exit 1
        echo "$(date +%T) waiting for $step, now $current"
        if (( step-current > 780 )); then sleep 600
        elif (( step-current > 130 )); then sleep 90
        else sleep 15; fi
    done
    server "python3 -B -c 'from pathlib import Path; from logs.stop_after_save import check_checkpoint; check_checkpoint(Path(\"outputs/$tag/checkpoint-$step\"), $step)'"
    echo "$(date +%T) verified $step"
    for f in metrics.csv loss.png experiment_cfg/half_epochs.json; do get "$f" "../$tag/"; done
}
trials() (
    cd "$1"
    local step=$2
    echo "$(date +%T) trials $1 $step"
    if [[ "$step" == 50016 ]]; then
        bash rank.sh "$step"
        return
    fi
    exec 8>../../../../.isaacsim-local/ros2/simulator.lock
    exec 9>../../../../.isaacsim-local/check/lock
    flock -w 180 8 && flock -w 180 9 || exit 2
    export TMPDIR=$PWD XDG_CACHE_HOME=$PWD/cache
    for slot in 0 1; do
        cpus=('0-7' '8-15')
        taskset -c "${cpus[$slot]}" "$py" -B -u compare.py "$slot" "$step" >>"slot$slot.log" 2>&1
    done
)
open_loop() {
    local step=$1
    if [[ ! -s "val$step.npz" ]]; then
        server "export CUDA_VISIBLE_DEVICES=GPU-a283e90c-d2de-1dd2-6bab-ee2987ed3256 TRITON_CACHE_DIR=$project/cache/triton TORCH_EXTENSIONS_DIR=$project/cache/torch_extensions TORCHINDUCTOR_CACHE_DIR=$project/cache/inductor NUMBA_CACHE_DIR=$project/cache/numba TORCH_HOME=$project/cache/torch TOKENIZERS_PARALLELISM=false && ./server.sh python -Bu outputs/$tag/eval_2ep/policy_eval.py $step score" >"validation_$step.log" 2>&1
        grep -q VAL_DONE "validation_$step.log"
        get "eval_2ep/val$step.npz" ./
    fi
    "$py" -B loss_check.py
}
refresh() {
    "$py" -B metrics.py "$@"
    "$py" -B grasp.py
    "$py" -B report.py
}
for step in "$@"; do
    case "$step" in
        33047|37289|41532|45774|50016) ;;
        *) exit 2 ;;
    esac
    wait_saved "$step"
    trials repeat "$step"
    refresh partial
    if [[ $step == 33047 || $step == 50016 ]]; then
        trials fresh "$step"
        refresh partial
    fi
    echo "$(date +%T) held-out action predictions $step"
    open_loop "$step"
    "$py" -B report.py
    if [[ $step == 33047 || $step == 50016 ]]; then
        bash render.sh "$step" repeat fresh >"render_$step.log" 2>&1
    fi
    echo "$(date +%T) COMPLETE $step"
done
if [[ $step == 50016 ]]; then refresh; fi
