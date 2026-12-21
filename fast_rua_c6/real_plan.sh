#!/usr/bin/env bash
set -euo pipefail
cd "$ROOT"
sim="${ISAACSIM_DIR:-$(getent passwd "$(id -u)"|cut -d: -f6)/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0}"
ros="$sim/exts/isaacsim.ros2.bridge/humble"
usd=("$sim"/extscache/omni.usd.libs-*)
unset CONDA_PREFIX PYTHONHOME VIRTUAL_ENV PYTHONEXE
export OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_NUM_THREADS=1 ROS_DISTRO=humble
export PYTHONPATH="$PWD:$PWD/calibration:$PWD/calibration/c6_ros2:${usd[0]}:$ros/rclpy"
export LD_LIBRARY_PATH="${usd[0]}/bin:${usd[0]}/bin/deps:$ros/lib"
if [[ "${1:-}" == --tcp ]]; then
    export PYTHONPATH="$PYTHONPATH:${FAST_RUA_WORK:-$PWD/.isaacsim-local/fast-rua}/upstream/harness/src"
    export PYTHONPATH="$PWD/fast_rua_c6:$PYTHONPATH"; exec "$sim/python.sh" -Bu "$J/way.py" "$CASE"
fi
"$sim/python.sh" -B fast_rua_c6/plan.py "$@"
