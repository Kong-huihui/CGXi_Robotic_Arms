#!/usr/bin/env bash
# One pipe, one isolated solver. Neither endpoint has a route to the cabinet.
set -euo pipefail
cd "$(dirname "$0")/../.."
envdir="$PWD/.isaacsim-local/official"
code="$PWD/sim_ros2/official"
isolate=(bwrap --die-with-parent --unshare-net --unshare-pid --clearenv
    --setenv PATH /usr/bin:/bin --setenv HOME /tmp --setenv LANG C.UTF-8
    --setenv OPENBLAS_NUM_THREADS 1 --setenv OMP_NUM_THREADS 1)
mounts=(--proc /proc --dev /dev --tmpfs /tmp --tmpfs /dev/shm --chdir /tmp)
case "$1" in
  rmpflow)
    sim="$2"
    exec "${isolate[@]}" --ro-bind / / "${mounts[@]}" \
        --setenv PYTHONPATH "$sim/exts/isaacsim.robot_motion.lula/pip_prebundle" \
        "$sim/python.sh" -Bu "$code/rmp_worker.py" ;;
  placo)
    exec "${isolate[@]}" --ro-bind / / "${mounts[@]}" \
        "$envdir/placoenv/bin/python" -Bu "$code/placo_worker.py" ;;
  servo)
    ros=/opt/ros/humble
    vendor="$PWD/ROS2-humble-v1.3b/v1.3b/cgx_ros/src"
    exec "${isolate[@]}" --ro-bind "$envdir/root" / "${mounts[@]}" \
        --ro-bind "$envdir/bin" /out --ro-bind "$code" /bench --ro-bind "$vendor" /vendor \
        --ro-bind /etc/hosts /etc/hosts --ro-bind /etc/passwd /etc/passwd \
        --setenv AMENT_PREFIX_PATH "$ros" --setenv ROS_DISTRO humble \
        --setenv ROS_LOCALHOST_ONLY 1 --setenv ROS_DOMAIN_ID 87 \
        --setenv LD_LIBRARY_PATH "$ros/lib:$ros/lib/x86_64-linux-gnu:/usr/lib/x86_64-linux-gnu/blas:/usr/lib/x86_64-linux-gnu/lapack:/usr/lib/x86_64-linux-gnu/ompi/lib" \
        --setenv PYTHONPATH "$ros/local/lib/python3.10/dist-packages:$ros/lib/python3.10/site-packages" \
        /usr/bin/python3.10 -Bu /bench/servo_worker.py ;;
  *) exit 2 ;;
esac
