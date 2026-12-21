#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
root="$PWD/.isaacsim-local/official/root"
mkdir -p "$root/out" "$root/bench" "$root/proc" "$root/dev" "$root/tmp" .isaacsim-local/official/bin
ros=/opt/ros/humble
includes=(-I"$ros/include" -I/usr/include/eigen3)
for dir in "$root$ros"/include/*; do [[ ! -d "$dir" ]] || includes+=(-I"${dir#"$root"}"); done
bwrap --ro-bind "$root" / --proc /proc --dev /dev --tmpfs /tmp --unshare-net --clearenv \
  --setenv PATH /usr/bin:/bin --setenv LC_ALL C --chdir /tmp \
  --ro-bind "$PWD/sim_ros2/official" /bench --bind "$PWD/.isaacsim-local/official/bin" /out \
  g++ -std=c++17 -O1 "${includes[@]}" /bench/servo_main.cpp -o /out/cgxi_servo \
    -L"$ros/lib" -Wl,-rpath-link,"$ros/lib:$ros/lib/x86_64-linux-gnu:/usr/lib/x86_64-linux-gnu/blas:/usr/lib/x86_64-linux-gnu/lapack" \
    -lmoveit_servo_lib -lmoveit_servo_lib_parameters -lmoveit_planning_scene_monitor \
    -lmoveit_robot_model -lrclcpp -lrcl -lrcutils -ltracetools -lrmw -lmoveit_kinematics_base -lstd_srvs__rosidl_typesupport_cpp
