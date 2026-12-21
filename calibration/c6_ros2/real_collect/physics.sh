#!/usr/bin/env bash
set -euo pipefail
umask 077
src=$(realpath "$(dirname "$0")")
cd "$src/../../.."
project=$PWD
job=$(realpath -e "$1")
[[ "$job" == "$PWD"/.isaacsim-local/real-data/*/* || "$job" == "$PWD"/.isaacsim-local/check/trial.* ]]
sim="$(getent passwd "$(id -u)"|cut -d: -f6)/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0"
ros="$sim/exts/isaacsim.ros2.bridge/humble"
work="$project/.isaacsim-local/check"
exec 8>"$project/.isaacsim-local/ros2/simulator.lock"
exec 9>"$work/lock"
flock -n 8 && flock -n 9 || exit 2
out="$job/sim"
mkdir -p "$out"
export CGXI_PLANS="$job/plan" CGXI_IDS="${2:-1}"
[[ "$CGXI_IDS" == batch || "$CGXI_IDS" =~ ^[1-9][0-9]?(\ [1-9][0-9]?)*$ ]]
unset PICO_IK CGXI_TABLE_PICK CGXI_MEASURED_PICK PICO_SIM_START CGXI_PREVIEW CGXI_VIDEO
mode=pico-check
mounts=()
script="$src/physics.py"
smol="$project/act_experiment/sticker_smol"
unset PYTHONHOME VIRTUAL_ENV CONDA_PREFIX FASTRTPS_DEFAULT_PROFILES_FILE FASTDDS_DEFAULT_PROFILES_FILE ROS_NAMESPACE
export PYTHONPATH="$project:$project/calibration:$smol:$ros/rclpy" LD_LIBRARY_PATH="$ros/lib"
if [[ -n "${PICO_IK:-}" ]]; then export PYTHONPATH="$PYTHONPATH:$project/calibration/c6_ros2"; fi
export ROS_DISTRO=humble RMW_IMPLEMENTATION=rmw_fastrtps_cpp ROS_DOMAIN_ID=85 ROS_LOCALHOST_ONLY=1
export ROS_HOME="$work/ros" ROS_LOG_DIR="$work/ros/log" CGXI_ROS_OUTPUT="$out"
export HOME="$work/home" TMPDIR="$work/tmp" XDG_CACHE_HOME="$work/cache" XDG_RUNTIME_DIR="$work/xdg"
export XDG_CONFIG_HOME="$HOME/.config" XDG_DATA_HOME="$HOME/.local/share"
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=4 MKL_NUM_THREADS=4
export CUDA_CACHE_PATH="$work/cuda" OPTIX_CACHE_PATH="$work/optix" TORCH_HOME="$work/torch" HF_HOME="$work/hf"
export HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 TOKENIZERS_PARALLELISM=false TRANSFORMERS_OFFLINE=1
ulimit -c 0
isolated=(bwrap --ro-bind / / --dev-bind /dev /dev --proc /proc --unshare-net \
  --bind "$work" "$work" --bind "$work/tmp" /tmp --bind "$work/shm" /dev/shm \
  --bind "$out" "$out" "${mounts[@]}" --chdir "$project")
if [[ "$mode" == pico-replay ]]; then mode=pico-live; fi
"${isolated[@]}" "$sim/python.sh" -B -u "$script" "$mode" --portable-root "$work/portable"
