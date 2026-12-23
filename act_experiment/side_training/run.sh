#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
parent="$(dirname "$root")"
work="$parent/work"
sim="${ISAACSIM_DIR:-$HOME/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0}"
mkdir -p "$work"/{home,tmp,shm,xdg,portable,cache} "$root"/{data,tmp,results}
chmod 700 "$work/xdg"
export HOME="$work/home" TMPDIR="$work/tmp" XDG_RUNTIME_DIR="$work/xdg"
export XDG_CACHE_HOME="$work/cache" XDG_CONFIG_HOME="$HOME/.config" XDG_DATA_HOME="$HOME/.local/share"
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 TORCH_HOME="$work/torch" HF_HOME="$work/hf" HF_HUB_OFFLINE=1
export HF_HUB_DISABLE_TELEMETRY=1 CUDA_CACHE_PATH="$work/cuda" OPTIX_CACHE_PATH="$work/optix"
export OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=4
unset PYTHONPATH PYTHONHOME CONDA_PREFIX VIRTUAL_ENV
ulimit -c 0
export SIDE_MODE="$1"; shift
bindings=()
case "$SIDE_MODE" in
 probe|collect|test)
    exec 9>"$work/sim.lock"
    flock 9
    if [[ "$SIDE_MODE" = collect ]]; then bindings+=(--bind "$root/data" "$root/data"); fi
    export SIDE_IDS="${1:-}"
    cmd=("$sim/python.sh" -u "$root/sim.py" vla-rollout --portable-root "$work/portable");;
 preview) cmd=("$parent/.env/bin/python" -B -u "$root/review.py");;
 *)
    cmd=("$parent/.env/bin/python" -B -u "$root/learn.py" "$SIDE_MODE" "$@");;
esac
exec bwrap --ro-bind / / --dev-bind /dev /dev --proc /proc --unshare-net \
  --bind "$work" "$work" --bind "$root/tmp" "$root/tmp" --bind "$root/results" "$root/results" \
  --bind "$work/tmp" /tmp --bind "$work/shm" /dev/shm "${bindings[@]}" --chdir "$root" "${cmd[@]}"
