#!/usr/bin/env bash
# Static, isolated USD rendering. No ROS bridge, physics loop or hardware.
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
sim="${ISAACSIM_DIR:-$HOME/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0}"
runtime="$PWD/.isaacsim-local/plush-static"
out="$PWD/sim_ros2/preview"
mkdir -p "$out" "$runtime"/{tmp,home,shm,portable,xdg,optix}
chmod 700 "$runtime/xdg"
exec 9>"$runtime/lock"
flock -n 9
unset CONDA_PREFIX PYTHONHOME VIRTUAL_ENV
export HOME="$runtime/home" TMPDIR="$runtime/tmp" XDG_RUNTIME_DIR="$runtime/xdg" PYTHONPATH="$PWD"
export XDG_CACHE_HOME="$HOME/.cache" XDG_CONFIG_HOME="$HOME/.config" XDG_DATA_HOME="$HOME/.local/share"
export CUDA_CACHE_PATH="$HOME/.cuda" OPTIX_CACHE_PATH="$runtime/optix" PYTHONDONTWRITEBYTECODE=1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2
ulimit -c 0
bwrap --ro-bind / / --dev-bind /dev /dev --proc /proc --unshare-net --chdir "$PWD" \
  --bind "$runtime" "$runtime" --bind "$runtime/tmp" /tmp --bind "$runtime/shm" /dev/shm \
  --bind "$out" "$out" "$sim/python.sh" -B -u "$PWD/sim_ros2/preview_plush.py" --portable-root "$runtime/portable"
