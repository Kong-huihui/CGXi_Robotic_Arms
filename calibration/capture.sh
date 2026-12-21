#!/usr/bin/env bash
# Take one read-only sample. Only the parent process can write the JSON file.
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
[[ ${1:-} =~ ^P[0-9]+[a-z]?$ ]] || { echo "Usage: bash calibration/capture.sh P2" >&2; exit 2; }
out="calibration/poses/$1.json"
[[ ! -e "$out" ]] || { echo "$out already exists" >&2; exit 1; }
lib="$PWD/ROS2-humble-v1.3b/v1.3b/cgx_ros/src/robot_arm_control/lib"
ulimit -c 0
result="$(timeout 12s bwrap --ro-bind / / --dev /dev --proc /proc --chdir "$PWD" \
  --setenv LD_LIBRARY_PATH "$lib" /usr/bin/python3 -B -u calibration/read_pose.py)"
mkdir -p calibration/poses
/usr/bin/python3 -B - "$out" "$result" <<'PY'
import sys, json
data = json.JSONDecoder().raw_decode(sys.argv[2].split("CGXI_SAMPLE=")[1])[0]
with open(sys.argv[1], "x") as f:
    print(json.dumps(data, indent=2), file=f)
for key in ("time", "q_deg", "span_deg", "gripper", "flange_mm_deg"):
    print(key, data[key])
PY
