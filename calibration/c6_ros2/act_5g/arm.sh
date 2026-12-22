#!/bin/bash
set -euo pipefail
umask 077
job=$(realpath "$(dirname "$0")")
cd "$job/../../.."
sim="$HOME/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0"
ros="$sim/exts/isaacsim.ros2.bridge/humble"
usd=("$sim"/extscache/omni.usd.libs-*)
unset CONDA_PREFIX PYTHONHOME VIRTUAL_ENV PYTHONEXE FASTRTPS_DEFAULT_PROFILES_FILE FASTDDS_DEFAULT_PROFILES_FILE ROS_NAMESPACE
export PYTHONPATH="$PWD:$PWD/calibration:$PWD/calibration/c6_ros2:${usd[0]}:$ros/rclpy"
export LD_LIBRARY_PATH="${usd[0]}/bin:${usd[0]}/bin/deps:$ros/lib"
net=(--unshare-net)
script="$job/arm.py"
case "$*" in
  park-test|park-mock|park-check|park-move)
    script="$job/park_arm.py"
    set -- "${1#park-}" ;;
  park-read|park-ready|status) script="$job/status.py" ;;
  park-open|park-preview) script="$job/park_jaw.py" ;;
  test) script="$job/test_feedback.py" ;;
esac
case "$*" in
  mock|test|park-preview) ;;
  check|move|status|park-read|park-ready|park-open)
    [[ "$(ip -4 route get 192.168.6.7)" == "192.168.6.7 dev enp5s0 src 192.168.6.10 "* ]]
    exec 9<>.isaacsim-local/check/c6-session.lock
    flock -n 9
    [[ -z "$(ss -Hnt dst 192.168.6.7)" ]]
    net=()
    export LD_LIBRARY_PATH="$LD_LIBRARY_PATH:$PWD/ROS2-humble-v1.3b/v1.3b/cgx_ros/src/robot_arm_control/lib"
    ;;
  *) exit 2;;
esac
extra=()
if [[ "$1" == move ]]; then
    (cd "$job"; sha256sum -c verified)
    mkdir "$job/move"
    if [[ "$script" == "$job/arm.py" ]]; then
        mkdir "$job/check"
        extra=(--bind "$job/check" "$job/check")
    fi
fi
export OUT="$job/$1"
mkdir -p "$OUT"/{home,tmp,ros}
export HOME="$OUT/home" TMPDIR="$OUT/tmp" ROS_HOME="$OUT/ros" ROS_LOG_DIR="$OUT/ros/log"
export ROS_DISTRO=humble ROS_LOCALHOST_ONLY=1 RMW_IMPLEMENTATION=rmw_fastrtps_cpp ROS_DOMAIN_ID=86
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
ulimit -c 0
args=("$1")
if [[ "$script" == "$job/test_feedback.py" ]]; then args=(); fi
# Sourced by arm.sh after the original device lock, route, environment and job checks.
mounts=(--ro-bind / / --dev /dev --proc /proc "${net[@]}" --bind "$OUT" "$OUT" "${extra[@]}" --bind "$job/ipc" "$job/ipc" --chdir "$PWD")
command=("$sim/python.sh" -B -u "$script" "${args[@]}")
if /usr/bin/bwrap --ro-bind / / --dev /dev --proc /proc /usr/bin/true 2>/dev/null; then
    exec /usr/bin/bwrap "${mounts[@]}" -- "${command[@]}"
fi
# On Ubuntu with restricted user namespaces, let the system bwrap mount the
# same isolated tree. Drop all privileges before loading the project.
uid=$(/usr/bin/id -u)
gid=$(/usr/bin/id -g)
[[ "$uid" != 0 && "$PWD" == /home/kong/Desktop/CGxi && "$job" == "$PWD"/.isaacsim-local/check/* ]]
[[ "$(stat -c %u "$job")" == "$uid" && ! -L "$OUT" && ! -L "$job/ipc" ]]
env_args=()
for name in HOME PATH PYTHONPATH LD_LIBRARY_PATH TMPDIR OUT ROS_HOME ROS_LOG_DIR ROS_DISTRO ROS_LOCALHOST_ONLY RMW_IMPLEMENTATION ROS_DOMAIN_ID PYTHONDONTWRITEBYTECODE PYTHONNOUSERSITE OPENBLAS_NUM_THREADS OMP_NUM_THREADS MKL_NUM_THREADS; do
    env_args+=("$name=${!name}")
done
# Keep the existing PID namespace for arm.py's read-only policy liveness probe.
exec /usr/bin/sudo -n /usr/bin/bwrap --die-with-parent "${mounts[@]}" -- \
    /usr/bin/setpriv --reuid="$uid" --regid="$gid" --clear-groups --no-new-privs --bounding-set=-all -- \
    /usr/bin/env -i "${env_args[@]}" "${command[@]}"
