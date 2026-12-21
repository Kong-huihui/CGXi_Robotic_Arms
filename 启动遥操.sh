#!/bin/bash
set -eu
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
exec /usr/bin/python3 -B calibration/c6_ros2/pico_panel.py
