#!/usr/bin/env bash
# Original benchmark, feedback pairs, validation triples or free-form Robot calls.
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
export FAST_RUA_WORK="${FAST_RUA_WORK:-$PWD/.isaacsim-local/fast-rua}"
W=$(realpath -e "$FAST_RUA_WORK")
[[ "$W" == "$PWD/"* && -f "$W/model/model.safetensors" ]] || exit 2
P="${FAST_RUA_PYTHON:-/home/kong/miniconda3/envs/myenv/bin/python}"
mkdir -p "$W"/{home,cache,tmp,runs}
export HOME="$W/home" TMPDIR="$W/tmp" XDG_CACHE_HOME="$W/cache" HF_HOME="$W/cache/hf"
export TORCH_HOME="$W/cache/torch" CUDA_CACHE_PATH="$W/cache/cuda" XDG_CONFIG_HOME="$W/home"
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=4 MKL_NUM_THREADS=2
export HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 TOKENIZERS_PARALLELISM=false
export PYTHONPATH="$PWD:$W/deps:$W/upstream/harness/src:$PWD/fast_rua_c6"
unset CONDA_PREFIX VIRTUAL_ENV
[[ $# -eq 0 || "${1:-}" =~ ^(motion|harness|blocks)$ || ( $# -eq 1 && "$1" =~ ^(feedback|validation)$ ) ]] || { echo "Usage: $0 [feedback|validation|motion|harness|blocks] [options]" >&2; exit 2; }
out=$(mktemp -d "$W/runs/isaac.XXXXXXXX")
echo "Fast-RUA output $out"
if [[ "${1:-}" == blocks ]]; then
    shift
    export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
    "$P" -Bu fast_rua_c6/blocks.py "$out" "$@"
    "$P" -Bu fast_rua_c6/blocks_report.py "$out"
    exit 0
fi
if [[ "${1:-}" == motion || "${1:-}" == harness ]]; then
    mode=$1
    shift
    if [[ "$mode" == harness ]]; then
        export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
    fi
    "$P" -Bu "fast_rua_c6/${mode}_sim.py" "$out" "$@"
    if [[ -s "$out/results.npz" ]]; then
        "$P" -Bu fast_rua_c6/motion_report.py "$out"
    fi
    exit 0
fi
if [[ $# == 1 ]]; then
    "$P" -B fast_rua_c6/paired_scenes.py "$out" "$1"
    "$P" -B fast_rua_c6/infer.py "$out"
    "$P" -B fast_rua_c6/geometry.py "$out"
    "$P" -B fast_rua_c6/geometry.py "$out" --orientation
    bash fast_rua_c6/plan.sh "$out/orientation"
    "$P" -Bu fast_rua_c6/closed.py "$out"
    "$P" -B fast_rua_c6/recheck.py "$out"
    "$P" -B fast_rua_c6/evaluate.py "$out"
    "$P" -B fast_rua_c6/paired_report.py "$out"
    echo "$out/report/index.html"
    exit 0
fi
"$P" -B fast_rua_c6/simulator.py "$out"
"$P" -B fast_rua_c6/infer.py "$out"
"$P" -B fast_rua_c6/geometry.py "$out"
"$P" -B fast_rua_c6/geometry.py "$out" --orientation
bash fast_rua_c6/plan.sh "$out/direct" "$out/refined" "$out/orientation"
for mode in direct refined orientation; do
    "$P" -B fast_rua_c6/simulator.py "$out/$mode" evaluate
done
"$P" -B fast_rua_c6/replay.py "$out"
"$P" -B fast_rua_c6/replay.py "$out" --orientation
echo "$out/compare.mp4"
echo "$out/orientation.mp4"
