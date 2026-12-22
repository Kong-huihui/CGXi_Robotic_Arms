#!/usr/bin/env bash
# Only explicit hardware modes connect. Replay never starts XR.
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/../.."
project="$PWD"
sim="${ISAACSIM_DIR:-$HOME/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0}"
ros="$sim/exts/isaacsim.ros2.bridge/humble"
usd=("$sim"/extscache/omni.usd.libs-*)
dir=calibration/c6_ros2
script="$dir/pico_bridge.py"
mode="${1:-}"
if [[ "$mode" == plan-shadow || "$mode" == plan-snapshot || "$mode" == pose-check ]]; then
    script="$dir/plan_shadow.py"
fi
if [[ "$mode" == plan-up ]]; then script="$dir/plan_up.py"; fi
if [[ "$mode" == parallel-read ]]; then
    [[ $# == 1 ]] || exit 2
    script="$dir/parallel_read.py"
fi
network=(--unshare-net)
unset PICO_C6_DIRECT
umask 077
mkdir -p .isaacsim-local/check .isaacsim-local/pico-c6
case "$mode" in
    listen|attach)
        [[ $# == 1 ]] || exit 2
        out="$(mktemp -d "$project/.isaacsim-local/pico-c6/listen.XXXXXXXX")"
        echo "PICO_C6_RECEIVER=$out"
        echo "$$" > "$out/receiver.pid"
        extra=()
        if [[ "$mode" == attach ]]; then extra=(--client-only); fi
        exec /usr/bin/python3 -B -u sim_ros2/pico_input.py "$out" "${extra[@]}"
        ;;
    demo|timed-demo|replay|stream|preview|sim) ;;
    plan-align) script="$dir/plan_alignment.py" ;;
    plan-demo) script="$dir/plan_replay.py" ;;
    plan-play) script="$dir/plan_play.py" ;;
    plan-test) script="$dir/test_plan_stream.py"; shift ;;
    test) script="$dir/test_pico_bridge.py"; shift ;;
    shadow|follow|trial|plan-up|parallel-read|feedback-check|pose-check|plan-snapshot|plan-shadow)
        # A tunnel or the Wi-Fi default route must not receive controller requests.
        route="$(ip -4 route get 192.168.6.7)"
        dev="$(awk 'NR==1 && $2=="dev" {print $3}' <<<"$route")"
        if [[ ! "$dev" =~ ^en[a-z0-9]+$ || "$route" != *" src 192.168.6."* || -d /sys/class/net/"$dev"/wireless ]]; then
            echo "Blocked: right C6 requires a direct wired 192.168.6.x route" >&2
            exit 2
        fi
        exec 9>.isaacsim-local/check/c6-session.lock
        flock -n 9 || { echo "C6 session already open" >&2; exit 2; }
        if [[ "$mode" == parallel-read || "$mode" == feedback-check || "$mode" == pose-check || "$mode" == plan-snapshot || "$mode" == plan-shadow ]]; then
            peers="$(ss -Hnt dst 192.168.6.7)"
            [[ -z "$peers" ]] || { echo "Existing controller connection" >&2; exit 2; }
        fi
        export PICO_C6_DIRECT="$mode"
        network=()
        ;;
    *) echo "Usage: $0 {listen|attach|test|plan-demo|plan-align PLAN SNAPSHOT|plan-shadow FILE|plan-test|plan-snapshot|pose-check|demo|timed-demo|replay --clip FILE|stream [--clip FILE]|preview|shadow [--grasp]|plan-up|parallel-read|feedback-check|follow [--grasp]|plan-play FILE|trial} [--path-index N] [--seconds N]"; exit 2 ;;
esac
base="${PICO_C6_RECEIVER:-}"
if [[ "$mode" == sim && ( -z "$base" || $# != 1 ) ]]; then exit 2; fi
if [[ -n "$base" && ( "$mode" == preview || "$mode" == shadow || "$mode" == follow || "$mode" == sim ) ]]; then
    # Keep the XR service independent of the controller session. The
    # existing RoundWriter advances to a new, initially empty directory.
    [[ "${base%/*}" == "$project/.isaacsim-local/pico-c6" && "${base##*/}" =~ ^listen\.[[:alnum:]]{8}$ &&
       -d "$base" && -O "$base" && ! -L "$base" && -f "$base/receiver.ready" && ! -e "$base/receiver.fatal" ]] || exit 2
    pid="$(cat "$base/receiver.pid")"
    [[ "$pid" =~ ^[0-9]+$ && -r /proc/"$pid"/cmdline ]] || exit 2
    cmdline="$(tr '\0' ' ' < /proc/"$pid"/cmdline)"
    expected="/usr/bin/python3 -B -u sim_ros2/pico_input.py $base "
    [[ "$cmdline" == "$expected" || "$cmdline" == "$expected--client-only " ]] || exit 2
    exec 8>"$base/session.lock"
    flock -n 8 || { echo "Active PICO session" >&2; exit 2; }
    n=1
    while true; do
        printf -v out '%s/reset-%03d' "$base" "$n"
        [[ -e "$out" ]] || break
        (( ++n ))
    done
    mkdir "$out"
    trap 'touch "$out/ended"' EXIT
else
    out="$(mktemp -d "$project/.isaacsim-local/pico-c6/$mode.XXXXXXXX")"
fi
echo "PICO_C6_OUTPUT $out"
if [[ "$mode" == sim ]]; then
    unset PICO_SIM_FIXED_JAW PICO_SIM_ATTACH PICO_SIM_START
    snapshot="$project/.isaacsim-local/pico-c6/listen.JtBPQAk5/reset-002/session.json"
    if [[ -f "$snapshot" ]]; then export PICO_SIM_START="$snapshot"; fi
    # Keep the panel's receiver and session lock across Isaac's manual resets.
    PICO_SIM_PANEL_DIR="$out" ./sim_ros2/run.sh pico-combined-live
    exit
fi
mkdir -p "$out"/{home,tmp,ros}
if [[ -z "$base" && ( "$mode" == preview || "$mode" == shadow || "$mode" == follow ) ]]; then
    /usr/bin/python3 -B -u sim_ros2/pico_input.py "$out" 9>&- &
    receiver=$!
    stop_receiver() {
        kill -TERM "$receiver" 2>/dev/null || true
        wait "$receiver" || true
    }
    trap stop_receiver EXIT
fi
unset CONDA_PREFIX PYTHONHOME VIRTUAL_ENV PYTHONEXE FASTRTPS_DEFAULT_PROFILES_FILE FASTDDS_DEFAULT_PROFILES_FILE ROS_NAMESPACE
export PYTHONPATH="$project:$project/calibration:${usd[0]}:$ros/rclpy"
export LD_LIBRARY_PATH="${usd[0]}/bin:${usd[0]}/bin/deps:$ros/lib"
if [[ ${#network[@]} == 0 ]]; then
    export LD_LIBRARY_PATH="$LD_LIBRARY_PATH:$project/ROS2-humble-v1.3b/v1.3b/cgx_ros/src/robot_arm_control/lib"
fi
export ROS_DISTRO=humble ROS_LOCALHOST_ONLY=1 RMW_IMPLEMENTATION=rmw_fastrtps_cpp ROS_DOMAIN_ID=86
export PICO_C6_OUTPUT="$out" HOME="$out/home" TMPDIR="$out/tmp" ROS_HOME="$out/ros" ROS_LOG_DIR="$out/ros/log"
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
ulimit -c 0
bwrap --ro-bind / / --dev /dev --proc /proc "${network[@]}" --bind "$out" "$out" \
    --chdir "$project" "$sim/python.sh" -B -u "$script" "$@"
