#!/usr/bin/env bash
set -euo pipefail
umask 077
src=$(realpath "$(dirname "$0")")
work=$(realpath "$src/../../../../.isaacsim-local/camera-check")
export HOME="$work/home" TMPDIR="$work/tmp" XDG_CACHE_HOME="$work/cache" XDG_CONFIG_HOME="$work/home/.config" PYTHONPATH="$work/sdk" PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1
ulimit -c 0
exec /home/workcell/miniconda3/envs/myenv/bin/python -Bu "$src/continuous.py" "$@"
