#!/usr/bin/env bash
set -euo pipefail
umask 077
src=$(realpath "$(dirname "$0")")
cd "$src/../../.."
export JOB=$(realpath -e "$1")
[[ "$JOB" == "$src" && -O "$JOB" && "$JOB" == "$PWD"/.isaacsim-local/check/trial.* ]]
sim="$(getent passwd "$(id -u)"|cut -d: -f6)/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0"
ros="$sim/exts/isaacsim.ros2.bridge/humble"
usd=("$sim"/extscache/omni.usd.libs-*)
unset CONDA_PREFIX PYTHONHOME VIRTUAL_ENV PYTHONEXE FASTRTPS_DEFAULT_PROFILES_FILE FASTDDS_DEFAULT_PROFILES_FILE ROS_NAMESPACE CGXI_MEASURED_PICK PICO_IK PICO_SIM_START
export PYTHONPATH="$PWD:$PWD/calibration:$PWD/calibration/c6_ros2:${usd[0]}:$ros/rclpy"
export LD_LIBRARY_PATH="${usd[0]}/bin:${usd[0]}/bin/deps:$ros/lib"
net=(--unshare-net)
case "$2" in
 plan|preview|mock|test) ;;
 check|move|status|end_session)
    [[ -f "$JOB/live-scan.json" && ! -f "$JOB/replay" ]]
    [[ "$(ip -4 route get 192.168.6.7)" == "192.168.6.7 dev enp5s0 src 192.168.6.10 "* ]]
    exec 9<>.isaacsim-local/check/c6-session.lock
    case "$2" in
        status|end_session) flock -w 2 9 ;;
        *) flock -n 9 ;;
    esac
    [[ -z "$(ss -Hnt dst 192.168.6.7)" ]]
    net=()
    export LD_LIBRARY_PATH="$LD_LIBRARY_PATH:$PWD/ROS2-humble-v1.3b/v1.3b/cgx_ros/src/robot_arm_control/lib"
    ;;
 *) exit 2;;
esac
if [[ "$2" == move ]]; then
    (cd "$JOB"; sha256sum -c verified)
    mkdir "$JOB/move"
fi
script="$src/arm.py"
export OUT="$JOB/$2"
case "$2" in
    plan|preview) script="$src/plan.py" ;;
    status|end_session) script="$src/$2.py"; export OUT="$JOB/status" ;;
esac
mkdir -p "$OUT"/{home,tmp,ros}
export HOME="$OUT/home" TMPDIR="$OUT/tmp" ROS_HOME="$OUT/ros" ROS_LOG_DIR="$OUT/ros/log"
export ROS_DISTRO=humble ROS_LOCALHOST_ONLY=1 RMW_IMPLEMENTATION=rmw_fastrtps_cpp ROS_DOMAIN_ID=86
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PXR_WORK_THREAD_LIMIT=1
ulimit -c 0
exec bwrap --ro-bind / / --dev /dev --proc /proc "${net[@]}" --bind "$OUT" "$OUT" --chdir "$PWD" "$sim/python.sh" -B -u "$script" "$2"
