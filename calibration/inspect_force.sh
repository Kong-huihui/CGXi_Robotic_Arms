#!/usr/bin/env bash
# Read-only diagnostic snapshot. Never enables, zeroes or moves the system.
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
lib="$PWD/ROS2-humble-v1.3b/v1.3b/cgx_ros/src/robot_arm_control/lib"
ulimit -c 0
result="$(timeout 15s bwrap --ro-bind / / --dev /dev --proc /proc --chdir "$PWD" \
  --setenv LD_LIBRARY_PATH "$lib" /usr/bin/python3 -B -u calibration/read_force.py)"
mkdir -p calibration/inspection
/usr/bin/python3 -B - "$result" <<'PY'
import json,sys
from datetime import datetime
data=json.JSONDecoder().raw_decode(sys.argv[1].split("CGXI_FORCE=")[1])[0]
out="calibration/inspection/"+datetime.fromisoformat(data["time"]).strftime("%Y%m%d_%H%M%S_%f")+".json"
with open(out,'x') as f:
    print(json.dumps(data,indent=2,allow_nan=False),file=f)
print(out)
for k in ("time","q_deg","gripper","flange_mm_deg"):
    print(k,data[k])
diag=data['diagnostics']
rows=diag.pop("wrench")
print(diag)
print(len(rows), rows[0],rows[-1])
PY
