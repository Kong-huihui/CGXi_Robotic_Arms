#!/usr/bin/env bash
# Keep Kit, ROS, DDS and SDK files outside the writable system. No setup.bash changes.
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/../.."
sim="${ISAACSIM_DIR:-$HOME/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0}"
ros="$sim/exts/isaacsim.ros2.bridge/humble"
usd=("$sim"/extscache/omni.usd.libs-*)
lib="$PWD/ROS2-humble-v1.3b/v1.3b/cgx_ros/src/robot_arm_control/lib"
dir=calibration/c6_ros2
script="$dir/session.py"
network=(--unshare-net)
case "${1:-}" in
    read|preflight|trial|lift-check|lift|final-check|final-lift) network=() ;;
    mock|lift-mock|final-mock) ;;
    test) script="$dir/test_session.py"; shift ;;
    *) echo "Usage: bash $dir/run.sh {read|preflight|mock|test|trial|lift-check|lift-mock|lift|final-check|final-mock|final-lift}" >&2; exit 2 ;;
esac
mkdir -p .isaacsim-local/check
if [[ ${#network[@]} == 0 ]]; then
    exec 9>".isaacsim-local/check/c6-session.lock"
    flock -n 9 || { echo "C6 session already open" >&2; exit 1; }
fi
work="$(mktemp -d "$PWD/.isaacsim-local/check/c6.XXXXXXXX")"
trap 'rm -rf -- "$work"' EXIT
unset CONDA_PREFIX PYTHONHOME VIRTUAL_ENV PYTHONEXE FASTRTPS_DEFAULT_PROFILES_FILE FASTDDS_DEFAULT_PROFILES_FILE
export PYTHONPATH="${usd[0]}:$ros/rclpy:$PWD/calibration"
export LD_LIBRARY_PATH="${usd[0]}/bin:${usd[0]}/bin/deps:$ros/lib"
if [[ ${#network[@]} == 0 ]]; then export LD_LIBRARY_PATH="$LD_LIBRARY_PATH:$lib"; fi
export ROS_DISTRO=humble ROS_LOCALHOST_ONLY=1 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
export ROS_DOMAIN_ID="${C6_DOMAIN_ID:-84}" ROS_HOME="$work/ros" ROS_LOG_DIR="$work/ros/log"
export HOME="$work" TMPDIR="$work" PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
ulimit -c 0
timeout -k 3s 30s bwrap --ro-bind / / --dev /dev --proc /proc "${network[@]}" \
    --bind "$work" "$work" --chdir "$PWD" "$sim/python.sh" -B -u "$script" "$@"
