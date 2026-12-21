#!/usr/bin/env bash
# Installed as server.sh inside the RTX data volume. No login-shell changes.
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")"
R="$(pwd -P)"
export HOME="$R/home" TMPDIR="$R/tmp" XDG_CACHE_HOME="$R/cache"
export HF_HOME="$R/cache/huggingface" HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 PYTHONUNBUFFERED=1
export CUDA_CACHE_PATH="$R/cache/cuda" OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=2
export VIRTUAL_ENV="$R/rua/accelerate/runtime"
export CUDA_HOME="$VIRTUAL_ENV/lib/python3.12/site-packages/nvidia/cu13"
export PATH="$VIRTUAL_ENV/bin:$CUDA_HOME/bin:$PATH"
export LD_LIBRARY_PATH="$CUDA_HOME/lib"
export VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1
mkdir -p "$HOME" "$TMPDIR" "$XDG_CACHE_HOME"
exec "$@"
