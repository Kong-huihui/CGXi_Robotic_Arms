#!/usr/bin/env bash
# Display a private, read-only copy of the project scene, with a local ACT worker.
set -euo pipefail
root="$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
sim="${ISAACSIM_DIR:-$HOME/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0}"
runtime="$root/runtime"
case "${1:-}" in
    "") export ACT_VERIFY=0 ;;
    --verify) export ACT_VERIFY=1 ;;
    *) echo "Usage: $0 [--verify]" >&2; exit 2 ;;
esac
mkdir -p "$runtime"/{home,tmp,shm,xdg,portable,cache}
chmod 700 "$runtime/xdg"
exec 9>"$runtime/lock"
flock -n 9 || { echo 'An ACT Test window is already running.' >&2; exit 1; }
test -x "$sim/python.sh"
test -f "$root/../side_training/results/pretrained_model/model.safetensors"
export HOME="$runtime/home" TMPDIR="$runtime/tmp" XDG_RUNTIME_DIR="$runtime/xdg"
export XDG_CACHE_HOME="$runtime/cache" XDG_CONFIG_HOME="$HOME/.config" XDG_DATA_HOME="$HOME/.local/share"
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 TORCH_HOME="$runtime/torch" HF_HOME="$runtime/hf" HF_HUB_OFFLINE=1
export HF_HUB_DISABLE_TELEMETRY=1 CUDA_CACHE_PATH="$runtime/cuda" OPTIX_CACHE_PATH="$runtime/optix"
export OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=4
unset PYTHONPATH PYTHONHOME CONDA_PREFIX VIRTUAL_ENV
ulimit -c 0
exec bwrap --ro-bind / / --dev-bind /dev /dev --proc /proc --unshare-net \
  --bind "$runtime" "$runtime" --bind "$runtime/tmp" /tmp --bind "$runtime/shm" /dev/shm \
  --ro-bind /tmp/.X11-unix /tmp/.X11-unix --chdir "$root" \
  "$sim/python.sh" -u "$root/live.py" plush-live --portable-root "$runtime/portable" \
  --/app/hydraEngine/waitIdle=true --/app/updateOrder/checkForHydraRenderComplete=1000 \
  --/app/window/title="CGXi - ACT Test" --/rtx/post/aa/op=0
