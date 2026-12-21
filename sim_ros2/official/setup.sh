#!/usr/bin/env bash
# Only unpack verified packages inside the checkout. Never run package scripts.
set -euo pipefail
cd "$(dirname "$0")/../.."
dir="$PWD/.isaacsim-local/official"
mkdir -p "$dir"/{home,tmp,lists/partial,archives/partial,root,log}
cd "$dir"
export HOME="$dir/home" TMPDIR="$dir/tmp" UV_CACHE_DIR="$dir/cache" UV_SYSTEM_CERTS=true
if [[ ! -x placoenv/bin/python ]]; then uv venv -p /usr/bin/python3 placoenv; fi
uv pip install -p placoenv/bin/python --index-url https://pypi.org/simple 'placo==0.12.0' pyyaml
mirror="${MIRROR:-https://mirrors.tuna.tsinghua.edu.cn}"
cat > packages.list <<LIST
deb [arch=amd64 signed-by=/usr/share/keyrings/ros-archive-keyring.gpg] $mirror/ros2/ubuntu jammy main
deb [arch=amd64 signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] $mirror/ubuntu jammy main universe
deb [arch=amd64 signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] $mirror/ubuntu jammy-updates main universe
LIST
mkdir -p apt-empty
touch status
cat > apt.conf <<CONF
Dir::Etc::parts "$dir/apt-empty";
Dir::Etc::main "/dev/null";
Dir::Etc::sourcelist "$dir/packages.list";
Dir::Etc::sourceparts "$dir/apt-empty";
Dir::State "$dir";
Dir::State::status "$dir/status";
Dir::State::Lists "$dir/lists/";
Dir::Cache "$dir/";
Dir::Cache::archives "$dir/archives/";
Dir::Log "$dir/log/";
Acquire::Languages "none";
Acquire::Retries "3";
APT::Install-Recommends "0";
CONF
export APT_CONFIG="$dir/apt.conf"
apt-get update --error-on=any
apt-get --download-only -y install ros-humble-moveit-servo ros-humble-moveit-kinematics \
    ros-humble-rclpy ros-humble-robot-state-publisher ros-humble-rmw-fastrtps-cpp python3-yaml g++
for deb in archives/*.deb; do dpkg-deb -x "$deb" root; done
mkdir -p root/{proc,tmp,dev,vendor,bench,etc}
touch root/etc/{hosts,passwd}
test -x root/opt/ros/humble/lib/moveit_servo/servo_node_main
../../sim_ros2/official/build.sh
