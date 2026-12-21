#!/usr/bin/env bash
# Run on the amax server. Scope all cache and environment settings to this command.
set -euo pipefail
umask 077
R="$(cd -- "$(dirname -- "$0")" && pwd)"
export HOME="$R/home" TMPDIR="$R/tmp" XDG_CACHE_HOME="$R/cache"
export HF_HOME="$R/cache/huggingface" HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
export WANDB_MODE=disabled NO_ALBUMENTATIONS_UPDATE=1
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 UV_CACHE_DIR="$R/cache/uv"
export VIRTUAL_ENV="$R/envs/gr00t" UV_PROJECT_ENVIRONMENT="$R/envs/gr00t"
export CUDA_HOME="$R/envs/cuda128"
export CPATH="$CUDA_HOME/targets/x86_64-linux/include${CPATH:+:$CPATH}"
export LIBRARY_PATH="$CUDA_HOME/targets/x86_64-linux/lib${LIBRARY_PATH:+:$LIBRARY_PATH}"
export PATH="$VIRTUAL_ENV/bin:$CUDA_HOME/bin:$R/envs/tools/bin:$PATH"
export PYTHONPATH="$R/Isaac-GR00T"
export LD_LIBRARY_PATH="$R/envs/tools/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export CUDA_CACHE_PATH="$R/cache/cuda" OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=2
export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-}"
cd "$R"
exec "$@"
