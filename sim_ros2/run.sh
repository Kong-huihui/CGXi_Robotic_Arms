#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
project="$PWD"
sim="${ISAACSIM_DIR:-$(getent passwd "$(id -u)"|cut -d: -f6)/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0}"
ros="$sim/exts/isaacsim.ros2.bridge/humble"
smol="$project/act_experiment/sticker_smol"
mode="${1:-smol}"
if (( $# ));then shift;fi
script="$project/sim_ros2/main.py"
mounts=()
work="$project/.isaacsim-local/check"
unset PICO_CLIP PICO_DIRECTIONS PICO_IK CGXI_FLAT_CASE CGXI_TABLE_PICK CGXI_MEASURED_PICK PICO_SIM_COMBINED
if [[ "$mode" == pico-combined-live || "$mode" == pico-combined-check ]]; then
  export PICO_SIM_COMBINED=1 PICO_SIM_SMOOTH=1
  mode="pico-rmpflow-${mode##*-}"
fi
prestarted=""
if [[ "$mode" == act-park-check ]]; then
  [[ $# == 1 ]] || exit 2
  JOB=$(realpath -e -- "$1")
  [[ "${JOB%/*}" == "$work" && "${JOB##*/}" =~ ^act40\.[a-z0-9_]{8}$ && -O "$JOB" ]] || exit 2
  export JOB PICO_IK=rmpflow
  script="$JOB/park_physics.py"
  mode=pico-check
fi
if [[ "$mode" == pick-batch-check ]]; then
  [[ $# -ge 1 && $# -le 25 ]] || { echo "Provide 1 to 25 scene IDs"; exit 2; }
  for scene in "$@"; do
    [[ "$scene" =~ ^(0?[1-9]|[1-9][0-9]|100)$ ]] || exit 2
  done
  script="$project/sim_ros2/check_table_batch.py"
  export PICO_IK=flat-pick CGXI_IDS="$*" CGXI_PLANS="$project/sim_ros2/preview/pick_100"
  mode=pico-check
fi
if [[ "$mode" == measured-pick || "$mode" == measured-pick-check ]]; then
  export CGXI_MEASURED_PICK=1
  mode="table-${mode#measured-}"
fi
if [[ "$mode" == table-pick || "$mode" == table-pick-check ]]; then
  export CGXI_TABLE_PICK=1
  mode="flat-${mode#table-}"
fi
if [[ "$mode" == flat-collect ]]; then
  [[ $# -eq 1 && "$1" =~ ^[0-4]$ ]] || { echo "Usage: $0 flat-collect ID (0..4)"; exit 2; }
  unset CGXI_PREVIEW CGXI_VIDEO
  export CGXI_FLAT_CASE="$1"
  mode=flat-pick-check
fi
if [[ "$mode" == table-layout || "$mode" == table-layout-check ]]; then
  script="$project/sim_ros2/table_layout.py"
  export PICO_IK=flat-pick
  if [[ "$mode" == table-layout-check ]]; then mode=pico-check; else mode=pico-replay; fi
fi
if [[ "$mode" == flat-scene || "$mode" == flat-scene-check ]]; then
  script="$project/sim_ros2/flat_scene.py"
  export PICO_IK=flat-pick
  if [[ "$mode" == flat-scene-check ]]; then mode=pico-check; else mode=pico-replay; fi
fi
if [[ "$mode" == flat-pick || "$mode" == flat-pick-check ]]; then
  export PICO_IK=flat-pick
  if [[ "$mode" == flat-pick ]]; then mode=pico-replay; else mode=pico-check; fi
fi
if [[ "$mode" == endpoint-live || "$mode" == endpoint-input-check ]]; then
  export PICO_IK=endpoint-input
  if [[ "$mode" == endpoint-live ]]; then
    mode=pico-live
    prestarted="${1:-}"
  else
    mode=pico-check
    export PICO_CLIP="$(realpath -e -- "${1:?Provide a controller clip}")"
    [[ "$PICO_CLIP" == "$project/"* && -f "$PICO_CLIP" ]] || exit 2
  fi
fi
if [[ "$mode" == low-check || "$mode" == inward-check || "$mode" == free-inward-check || "$mode" == endpoint-check ]]; then
  export PICO_IK="${mode%-check}"
  mode=pico-check
fi
if [[ "$mode" =~ ^pico-(placo|servo|rmpflow)-(check|live)$ ]]; then
  export PICO_IK="${BASH_REMATCH[1]}"
  if [[ "${BASH_REMATCH[2]}" == check ]]; then
    mode=pico-check
    export PICO_CLIP="$(realpath -e -- "${1:?Provide a controller clip}")"
    [[ "$PICO_CLIP" == "$project/"* && -f "$PICO_CLIP" ]] || exit 2
  else
    mode=pico-live
  fi
  if [[ -n "${PICO_SIM_START:-}" ]]; then
    export PICO_SIM_START="$(realpath -e -- "$PICO_SIM_START")"
    [[ "$PICO_SIM_START" == "$project/.isaacsim-local/pico-c6/"*/session.json && -f "$PICO_SIM_START" ]] || exit 2
  fi
fi
if [[ "$mode" == official-check ]]; then
  export PICO_IK=official
  mode=pico-check
fi
if [[ "$mode" == axes || "$mode" == axes-check ]]; then
  export PICO_IK=axes
  if [[ "$mode" == axes ]]; then mode=pico-replay; else mode=pico-check; fi
fi
if [[ "$mode" =~ ^pico-ik(-tilt|-ready)?(-check)?$ ]]; then
  export PICO_IK=1
  if [[ "$mode" == pico-ik-tilt* ]]; then export PICO_IK=tilt; fi
  if [[ "$mode" == pico-ik-ready* ]]; then export PICO_IK=ready; fi
  if [[ "$mode" == *-check ]]; then mode=pico-check; else mode=pico-replay; fi
fi
if [[ "$mode" == pico-directions || "$mode" == pico-directions-check ]]; then
  export PICO_DIRECTIONS=1
  if [[ "$mode" == pico-directions ]]; then mode=pico-replay; else mode=pico-check; fi
fi
if [[ -z "${PICO_IK:-}" && ( "$mode" == pico-check || "$mode" == pico-replay ) ]]; then
  export PICO_CLIP="$(realpath -e -- "${1:?Provide the recorded controller JSONL}")"
  [[ "$PICO_CLIP" == "$project/"* && -f "$PICO_CLIP" ]] || exit 2
fi
case "$mode" in
  test) script="$project/sim_ros2/test_bus.py"; work="$project/.isaacsim-local/ros-test";;
  pico-check|check|plush-check|handoff-check) ;;
  live|plush-live|handoff-live|pico-live|pico-replay)
    work="$project/.isaacsim-local/live"
    mounts=(--ro-bind /tmp/.X11-unix /tmp/.X11-unix);;
  smol)
    work="$smol/work/B"
    export SMOL_MODE=closed_loop SMOL_WORK="$work" SMOL_SPLIT=validation SMOL_ARGS="${*:-24}"
    export REC_MODEL=mixed
    mode=vla-rollout
    ;;
  *) echo "Usage: $0 {test|check|live|pick-batch-check IDs|flat-collect ID|table-layout[-check]|table-pick[-check]|measured-pick[-check]|flat-scene[-check]|flat-pick[-check]|official-check|pico-{placo,servo,rmpflow,combined}-{check CLIP,live}|axes[-check]|low-check|inward-check|free-inward-check|endpoint-check|pico-live|pico-check CLIP|pico-replay CLIP|pico-directions[-check] CLIP|pico-ik[-tilt|-ready][-check]|plush-live|plush-check|handoff-live|handoff-check|smol [validation IDs]}";exit 2;;
esac
[[ -d "$ros/rclpy" && -x "$sim/python.sh" ]]
mkdir -p "$work"/{home,tmp,portable,shm,xdg,cache,optix,ros} .isaacsim-local/ros2
exec 8>".isaacsim-local/ros2/simulator.lock"
flock -n 8 || { echo "Another ROS simulator is running";exit 2; }
exec 9>"$work/lock"
flock -n 9 || { echo "Simulator work directory busy";exit 2; }
chmod 700 "$work/xdg"
panel_dir="${PICO_SIM_PANEL_DIR:-}"
if [[ -n "$panel_dir" ]]; then
  [[ "$mode" == pico-live && "${PICO_SIM_COMBINED:-}" == 1 &&
     "$panel_dir" == "$project"/.isaacsim-local/pico-c6/listen.*/reset-* &&
     "$(realpath -e -- "$panel_dir")" == "$panel_dir" && -d "$panel_dir" &&
     -O "$panel_dir" && ! -e "$panel_dir/sim.ready" ]] || exit 2
  out="$panel_dir"
elif [[ -n "$prestarted" ]]; then
  out="$prestarted"
  [[ "${out%/*}" == "$project/.isaacsim-local/ros2" && "${out##*/}" =~ ^endpoint-xr\.[[:alnum:]]{8}$ &&
     -d "$out" && -O "$out" && ! -L "$out" && -e "$out/receiver.ready" &&
     ! -e "$out/receiver.fatal" && ! -e "$out/sim.ready" ]] || exit 2
  receiver="$(cat "$out/receiver.pid")"
  [[ "$receiver" =~ ^[0-9]+$ && "$(tr '\0' ' ' < /proc/"$receiver"/cmdline)" == "/usr/bin/python3 -B -u sim_ros2/pico_input.py $out " ]] || exit 2
else
  out="$(mktemp -d "$project/.isaacsim-local/ros2/${mode}.XXXXXXXX")"
fi
echo "ROS_SIM_OUTPUT $out"
if [[ "$mode" == pico-live && -z "$panel_dir" ]]; then
  if [[ -z "$prestarted" ]]; then
    receiver_args=()
    if [[ "${PICO_SIM_ATTACH:-}" == 1 ]]; then receiver_args=(--client-only); fi
    /usr/bin/python3 -B -u sim_ros2/pico_input.py "$out" "${receiver_args[@]}" 8>&- 9>&- &
    receiver=$!
  fi
  stop_receiver() {
    if [[ -r /proc/"$receiver"/cmdline && "$(tr '\0' ' ' < /proc/"$receiver"/cmdline)" == "/usr/bin/python3 -B -u sim_ros2/pico_input.py $out "* ]]; then
      kill -TERM "$receiver" 2>/dev/null || true
    fi
    if [[ -z "$prestarted" ]]; then wait "$receiver" || true; fi
  }
  trap stop_receiver EXIT
fi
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
if [[ "$mode" == vla-rollout ]];then
  unset LD_LIBRARY_PATH PYTHONPATH
  "${isolated[@]}" "$project/act_experiment/.env/bin/python" -B "$project/sim_ros2/verify.py" "$out"
fi
