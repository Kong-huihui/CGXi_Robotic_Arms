#!/usr/bin/env bash
# Use the USD libraries shipped with Isaac Sim, offline, without opening Kit.
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
sim="${ISAACSIM_DIR:-$HOME/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0}"
usd=("$sim"/extscache/omni.usd.libs-*)
unset CONDA_PREFIX PYTHONHOME VIRTUAL_ENV
export PYTHONPATH="${usd[0]}" LD_LIBRARY_PATH="${usd[0]}/bin:${usd[0]}/bin/deps:${LD_LIBRARY_PATH:-}"
export PYTHONDONTWRITEBYTECODE=1
ulimit -c 0
mkdir -p calibration/results
script=calibration/compare.py
if [[ ${1:-} == --plate540 ]]; then
    script=calibration/plate540.py
    shift
elif [[ ${1:-} == --gripper90 ]]; then
    script=calibration/gripper90.py
    shift
elif [[ ${1:-} == --clearance ]]; then
    script=calibration/clearance.py
    shift
elif [[ ${1:-} == --test-clearance ]]; then
    script=calibration/test_clearance.py
    shift
elif [[ ${1:-} == --plush-review ]]; then
    script=calibration/plush_review.py
    shift
fi
bwrap --ro-bind / / --dev /dev --proc /proc --unshare-net --chdir "$PWD" \
  --bind "$PWD/calibration/results" "$PWD/calibration/results" "$sim/python.sh" -B "$script" "$@"
