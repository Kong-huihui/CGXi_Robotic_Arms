#!/bin/bash
set -euo pipefail
umask 077
export CGXI_CUDA_GRAPH=${CGXI_CUDA_GRAPH:-1}
cd "$(dirname "$0")"
base=/home/yuzhuo/fix_oran/so101_on_dpdkrf_20261119
export PYTHONPATH="$base/vendor/lerobot_src" PYTHONNOUSERSITE=1 HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
export OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=2 OMP_NUM_THREADS=2 OPENCV_IO_MAX_IMAGE_PIXELS=65536
exec "$base/.venv/bin/python" -Bu server.py "$@"
