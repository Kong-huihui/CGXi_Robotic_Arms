#!/usr/bin/env bash
set -euo pipefail
umask 077
job=$(realpath "$1")
mode="$2"
cd "$(dirname "$(realpath "$0")")/.."
[[ "$job" == "$PWD/.isaacsim-local/check/"rua-primitive.* ]]
sim="/home/kong/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0"
ros="$sim/exts/isaacsim.ros2.bridge/humble"
usd=("$sim"/extscache/omni.usd.libs-*)
unset CONDA_PREFIX PYTHONHOME VIRTUAL_ENV PYTHONEXE FASTRTPS_DEFAULT_PROFILES_FILE FASTDDS_DEFAULT_PROFILES_FILE ROS_NAMESPACE
export PYTHONPATH="$PWD:$PWD/calibration:$PWD/calibration/c6_ros2:$PWD/fast_rua_c6:$PWD/.isaacsim-local/fast-rua/upstream/harness/src:${usd[0]}:$ros/rclpy"
export LD_LIBRARY_PATH="${usd[0]}/bin:${usd[0]}/bin/deps:$ros/lib"
net=(--unshare-net)
startup_error() {
    printf 'RUA_ERROR %s\n' "$1" >&2
    exit 1
}
case "$mode" in
 mock|session_mock) ;;
 state|preview|move|session|session_read|recover)
    [[ "$(ip -4 route get 192.168.6.7)" == "192.168.6.7 dev enp5s0 src 192.168.6.10 "* ]] ||
        startup_error "右臂控制柜 192.168.6.7 的直连路由未就绪（enp5s0，192.168.6.10）"
    exec 9<>.isaacsim-local/check/c6-session.lock
    flock -n 9 || startup_error "未取得本机 C6 会话锁，可能已有控制会话"
    [[ -z "$(ss -Hnt dst 192.168.6.7)" ]] || startup_error "本机已有到右臂控制柜 192.168.6.7 的 TCP 连接"
    net=()
    export LD_LIBRARY_PATH="$LD_LIBRARY_PATH:$PWD/ROS2-humble-v1.3b/v1.3b/cgx_ros/src/robot_arm_control/lib"
    ;;
 *) exit 2;;
esac
export OUT="$job/$mode"
mkdir -p "$OUT"/{home,tmp,ros}
export HOME="$OUT/home" TMPDIR="$OUT/tmp" ROS_HOME="$OUT/ros" ROS_LOG_DIR="$OUT/ros/log"
export ROS_DISTRO=humble ROS_LOCALHOST_ONLY=1 RMW_IMPLEMENTATION=rmw_fastrtps_cpp ROS_DOMAIN_ID=86
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
ulimit -c 0
exec bwrap --ro-bind / / --dev /dev --proc /proc "${net[@]}" --bind "$OUT" "$OUT" --chdir "$PWD" "$sim/python.sh" -B -u fast_rua_c6/primitive.py "$mode"
