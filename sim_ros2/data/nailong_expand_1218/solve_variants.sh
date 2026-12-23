#!/usr/bin/env bash
# Replan into a new local directory without overwriting the checked batch.
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/../../.."
sim="${ISAACSIM_DIR:-$HOME/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0}"
ros="$sim/exts/isaacsim.ros2.bridge/humble"
usd=("$sim"/extscache/omni.usd.libs-*)
work="$PWD/.isaacsim-local/check"
mkdir -p "$work/tmp"
unset CONDA_PREFIX PYTHONHOME VIRTUAL_ENV PYTHONEXE
export HOME="$work" TMPDIR="$work/tmp" PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 ROS_DISTRO=humble
export PYTHONPATH="$PWD:$PWD/calibration:$PWD/calibration/c6_ros2:${usd[0]}:$ros/rclpy"
export LD_LIBRARY_PATH="${usd[0]}/bin:${usd[0]}/bin/deps:$ros/lib"
export PXR_WORK_THREAD_LIMIT=1
printf '%s\n' "$@" | xargs -P 6 -n 5 "$sim/python.sh" -B sim_ros2/data/nailong_expand_1218/solve_variants.py
