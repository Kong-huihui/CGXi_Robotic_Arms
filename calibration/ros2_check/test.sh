#!/usr/bin/env bash
# Network isolation is mandatory here. Only the scratch directory is writable.
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/../.."
mkdir -p .isaacsim-local/check
scratch="$(mktemp -d "$PWD/.isaacsim-local/check/ros2-faults.XXXXXXXX")"
trap 'rm -rf -- "$scratch"' EXIT
ulimit -c 0
bwrap --ro-bind / / --dev /dev --proc /proc --unshare-net --chdir "$PWD" \
    --bind "$scratch" /tmp --setenv HOME /tmp --setenv TMPDIR /tmp \
    --unsetenv LD_LIBRARY_PATH --setenv PATH /usr/bin:/bin /bin/bash -seu -- "$@" <<'TEST'
dir=calibration/ros2_check
pkg=ROS2-humble-v1.3b/v1.3b/cgx_ros/src/robot_arm_control
file="$pkg/src/moveit_controller.cpp"
cp "$file" /tmp/review.cpp
patch --quiet /tmp/review.cpp <"$dir/stop_review.patch"
if [[ ${1:-} == --force ]]; then
    sed -n '/^    void execute(/,/^    }$/p' /tmp/review.cpp >/tmp/execute.inc
    g++ -std=c++17 -O0 -DFORCE_REPLAY -I/tmp -I"$pkg/include" "$dir/faults.cpp" -o /tmp/probe
    exec python3 -B "$dir/force_replay.py" /tmp/probe
fi
echo "variant,scenario,stream_requests,downloads,stops,path_reads,motion_reads,outcome"
for variant in original review; do
    flags=()
    if [[ "$variant" == review ]]; then file=/tmp/review.cpp; flags=(-DREVIEW); fi
    sed -n '/^    void execute(/,/^    }$/p' "$file" >/tmp/execute.inc
    g++ -std=c++17 -O0 -I/tmp -I"$pkg/include" "${flags[@]}" "$dir/faults.cpp" -o /tmp/probe
    /tmp/probe >/tmp/out
    sed "s/^/$variant,/" /tmp/out
done
TEST
