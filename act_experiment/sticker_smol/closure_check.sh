#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")"
work="$PWD/work/closure_check"
out="$PWD/run/train_closed_loop"
mkdir -p "$work"/{home,tmp,cache,shm}
sim="${ISAACSIM_DIR:-$(getent passwd "$(id -u)"|cut -d: -f6)/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0}"
usd=("$sim"/extscache/omni.usd.libs-*)
unset PYTHONHOME CONDA_PREFIX VIRTUAL_ENV
export HOME="$work/home" TMPDIR="$work/tmp" XDG_CACHE_HOME="$work/cache" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH="${usd[0]}:$PWD/../..:$PWD/../../calibration" LD_LIBRARY_PATH="${usd[0]}/bin:${usd[0]}/bin/deps:${LD_LIBRARY_PATH:-}"
exec bwrap --ro-bind / / --proc /proc --dev-bind /dev /dev --unshare-net --bind "$work" "$work" --bind "$work/tmp" /tmp --bind "$work/shm" /dev/shm --bind "$out" "$out" --chdir "$PWD" "$sim/python.sh" -B -u "$PWD/closure_check.py"
