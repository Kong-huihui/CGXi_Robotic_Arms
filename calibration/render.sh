#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
sim="${ISAACSIM_DIR:-$HOME/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0}"
runtime="$PWD/.isaacsim-local/calibration"
mkdir -p "$runtime"/{tmp,shm,home,portable,xdg,optix}
chmod 700 "$runtime/xdg"
unset CONDA_PREFIX PYTHONHOME PYTHONPATH VIRTUAL_ENV
export HOME="$runtime/home" TMPDIR="$runtime/tmp" XDG_RUNTIME_DIR="$runtime/xdg"
export XDG_CACHE_HOME="$HOME/.cache" XDG_CONFIG_HOME="$HOME/.config" XDG_DATA_HOME="$HOME/.local/share"
export CUDA_CACHE_PATH="$HOME/.cuda" OPTIX_CACHE_PATH="$runtime/optix" PYTHONDONTWRITEBYTECODE=1
ulimit -c 0
exec 9>"$runtime/lock"
flock -n 9
bwrap --ro-bind / / --dev-bind /dev /dev --proc /proc --unshare-net --chdir "$PWD" \
  --bind "$runtime" "$runtime" --bind "$runtime/tmp" /tmp --bind "$runtime/shm" /dev/shm \
  --bind "$PWD/calibration/results" "$PWD/calibration/results" \
  "$sim/python.sh" -u "$PWD/calibration/render.py" --portable-root "$runtime/portable"
