#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
root="$PWD"
out="$root/run/no_gap"
mode="$1"; shift
case "$mode" in
  train|resume|verify|offline|report)
    work="$root/work/no_gap_$mode"
    cmd=("$root/../.env/bin/python" -B -u "$root/no_gap/ablate.py" "$mode")
    if [[ "$mode" == report || "$mode" == offline ]]; then cmd=("$root/../.env/bin/python" -B -u "$root/no_gap/$mode.py" "$@"); fi
    export PYTHONPATH="$root/packages:$root"
    ;;
  train_sim|validation_sim)
    slot="${SLOT:-B}"
    [[ "$slot" =~ ^[ABCD]$ ]] || exit 2
    work="$root/work/$slot"
    mkdir -p "$work/portable"
    sim="${ISAACSIM_DIR:-$(getent passwd "$(id -u)"|cut -d: -f6)/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0}"
    export SMOL_WORK="$work" SMOL_MODE=closed_loop SMOL_ARGS="$*" SMOL_SPLIT="${mode%_sim}"
    export PYTHONPATH="$root:$root/../..:$root/../../calibration"
    out="$out/$SMOL_SPLIT"
    cmd=("$sim/python.sh" -B -u "$root/no_gap/simrun.py" vla-rollout --portable-root "$work/portable")
    ;;
  *) exit 2;;
esac
mkdir -p "$work"/{tmp,home,cache,xdg,shm} "$out"
chmod 700 "$work/xdg"
exec 9>"$work/lock"
flock -n 9 || exit 2
unset PYTHONHOME CONDA_PREFIX VIRTUAL_ENV SMOL_DATA
export HOME="$work/home" XDG_RUNTIME_DIR="$work/xdg" TMPDIR="$work/tmp" XDG_CACHE_HOME="$work/cache" XDG_CONFIG_HOME="$work/home/.config" XDG_DATA_HOME="$work/home/.local/share"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 TORCH_HOME="$work/torch" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 TOKENIZERS_PARALLELISM=false TRANSFORMERS_OFFLINE=1 HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 HF_HOME="$work/hf" CUDA_CACHE_PATH="$work/cuda" OPTIX_CACHE_PATH="$work/optix"
ulimit -c 0
exec bwrap --ro-bind / / --proc /proc --dev-bind /dev /dev --unshare-net --bind "$work" "$work" --bind "$work/tmp" /tmp --bind "$work/shm" /dev/shm --bind "$out" "$out" --chdir "$root" "${cmd[@]}"
