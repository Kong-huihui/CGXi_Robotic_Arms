#!/bin/bash
set -eu
export JOB=/home/kong/Desktop/CGxi/.isaacsim-local/check/duo.fDMXwInr slot=0
export VALID_SRC=/home/kong/Desktop/CGxi/sim_ros2/data/nailong_unseen_1218/closed_loop.py
cd "$JOB/../../.."
exec 8>".isaacsim-local/ros2/simulator.lock"
exec 9>".isaacsim-local/check/lock"
bash "/home/kong/Desktop/CGxi/sim_ros2/data/nailong_unseen_1218/sim_worker.sh" table-layout-check
