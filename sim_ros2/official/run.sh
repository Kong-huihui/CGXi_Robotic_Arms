#!/usr/bin/env bash
# Offline PICO solver comparison. Only the new result folder is writable.
set -euo pipefail
cd "$(dirname "$0")/../.."
sim="${ISAACSIM_DIR:-$HOME/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0}"
usd=("$sim"/extscache/omni.usd.libs-*)
mkdir -p .isaacsim-local/official
out="$(mktemp -d "$PWD/.isaacsim-local/official/run.XXXXXXXX")"
echo "OFFICIAL_RESULT $out"
export HOME="$out" TMPDIR="$out" PYTHONDONTWRITEBYTECODE=1
unset PYTHONHOME VIRTUAL_ENV CONDA_PREFIX
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
export PYTHONPATH="$PWD:$PWD/calibration:$PWD/calibration/c6_ros2:${usd[0]}"
export LD_LIBRARY_PATH="${usd[0]}/bin:${usd[0]}/bin/deps"
ulimit -c 0
entry=(sim_ros2/official/compare_planners.py "$out" "$@")
if [[ "$#" == 1 && "$1" == --test ]]; then
    export CGXI_TEST_DIR="$out"
    entry=(-m unittest sim_ros2.official.test_planners)
fi
exec bwrap --ro-bind / / --dev /dev --proc /proc --unshare-net --bind "$out" "$out" \
    --chdir "$PWD" "$sim/python.sh" -Bu "${entry[@]}"
