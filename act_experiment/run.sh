#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
work="$root/work"
out="$root/output"
sim="${ISAACSIM_DIR:-$HOME/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0}"
mkdir -p "$work"/{home,tmp,shm,xdg,portable,cache} "$out"
chmod 700 "$work/xdg"
export HOME="$work/home" TMPDIR="$work/tmp" XDG_RUNTIME_DIR="$work/xdg"
export XDG_CACHE_HOME="$work/cache" XDG_CONFIG_HOME="$HOME/.config" XDG_DATA_HOME="$HOME/.local/share"
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 TORCH_HOME="$work/torch" HF_HOME="$work/hf" HF_HUB_OFFLINE=1
export HF_HUB_DISABLE_TELEMETRY=1 CUDA_CACHE_PATH="$work/cuda" OPTIX_CACHE_PATH="$work/optix"
export OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=4
unset PYTHONPATH PYTHONHOME CONDA_PREFIX VIRTUAL_ENV
ulimit -c 0
if [[ "${1:-}" = rollout || "${1:-}" = shifted || "${1:-}" = near || "${1:-}" = side ]]; then
    export ACT_EVAL="$1"
    shift
    exec 9>"$work/sim.lock"
    flock -n 9
    cmd=("$sim/python.sh" -u "$root/sim_eval.py" vla-rollout --portable-root "$work/portable")
elif [[ "${1:-}" = report ]]; then
    cmd=("$root/.env/bin/python" -B -u "$root/report.py")
else
    cmd=("$root/.env/bin/python" -B -u "$root/experiment.py" "$@")
fi
exec bwrap --ro-bind / / --dev-bind /dev /dev --proc /proc --unshare-net \
  --bind "$work" "$work" --bind "$out" "$out" --bind "$work/tmp" /tmp \
  --bind "$work/shm" /dev/shm --chdir "$root" "${cmd[@]}"
