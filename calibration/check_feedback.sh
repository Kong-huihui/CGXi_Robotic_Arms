#!/usr/bin/env bash
# Two-second diagnostic. Only the SDK reader has network access.
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
lib="$PWD/ROS2-humble-v1.3b/v1.3b/cgx_ros/src/robot_arm_control/lib"
ulimit -c 0
timeout 12s bwrap --ro-bind / / --dev /dev --proc /proc --chdir "$PWD" \
    --setenv LD_LIBRARY_PATH "$lib" /usr/bin/python3 -B -u calibration/observe_pose.py |
    timeout 15s bash calibration/offline.sh --clearance --stationary-feedback
