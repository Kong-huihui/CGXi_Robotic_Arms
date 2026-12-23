#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../.."
sim="${ISAACSIM_DIR:-$HOME/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0}"
usd=("$sim"/extscache/omni.usd.libs-*)
unset CONDA_PREFIX PYTHONHOME VIRTUAL_ENV
export PYTHONPATH="$PWD:$PWD/calibration:$PWD/calibration/c6_ros2:${usd[0]}:$sim/exts/isaacsim.robot_motion.lula/pip_prebundle"
export LD_LIBRARY_PATH="${usd[0]}/bin:${usd[0]}/bin/deps"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
entry=delay
if [[ ${1:-} == adaptive ]]; then entry=adaptive; shift; fi
exec bwrap --ro-bind / / --dev /dev --proc /proc --unshare-net --tmpfs /tmp --setenv HOME /tmp \
 --chdir "$PWD" "$sim/python.sh" -Bu sim_ros2/official/replay/"$entry".py "$@"
