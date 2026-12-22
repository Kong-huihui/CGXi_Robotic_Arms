#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")"
root="$PWD"
slot="${SLOT:-B}"
[[ "$slot" =~ ^[ABCD]$ ]] || exit 2
work="$root/work/$slot"
out="$root/run/closed_loop"
export SMOL_SPLIT=validation
if [[ "${1:-}" == --matched-train ]]; then
    export SMOL_SPLIT=train
    out="$root/run/train_closed_loop"
    shift
fi
sim="${ISAACSIM_DIR:-$(getent passwd "$(id -u)"|cut -d: -f6)/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0}"
mkdir -p "$work"/{home,xdg,tmp,shm,cache,portable} "$out"
chmod 700 "$work/xdg"
exec 9>"$work/lock"
flock -n 9 || exit 2
unset PYTHONHOME PYTHONPATH CONDA_PREFIX VIRTUAL_ENV SMOL_DATA
export HOME="$work/home" XDG_RUNTIME_DIR="$work/xdg" TMPDIR="$work/tmp" XDG_CACHE_HOME="$work/cache" XDG_CONFIG_HOME="$work/home/.config" XDG_DATA_HOME="$work/home/.local/share"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 TORCH_HOME="$work/torch" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 TOKENIZERS_PARALLELISM=false TRANSFORMERS_OFFLINE=1 HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 HF_HOME="$work/hf" CUDA_CACHE_PATH="$work/cuda" OPTIX_CACHE_PATH="$work/optix"
export SMOL_WORK="$work" SMOL_MODE=closed_loop SMOL_ARGS="$*" PYTHONPATH="$root/../..:$root/../../calibration"
ulimit -c 0
exec bwrap --ro-bind / / --proc /proc --dev-bind /dev /dev --unshare-net --bind "$work" "$work" --bind "$work/tmp" /tmp --bind "$work/shm" /dev/shm --bind "$out" "$out" --chdir "$root" "$sim/python.sh" -B -u "$root/closed_loop.py" vla-rollout --portable-root "$work/portable"
