#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
py="${VLA_PYTHON:-$HOME/miniconda3/envs/lerobot/bin/python}"
if [[ ! -x "$py" ]]; then py="$(command -v python3)"; fi
base="$PWD/vla/runtime"
export PYTHONDONTWRITEBYTECODE=1 TMPDIR="$base/tmp" CUDA_CACHE_PATH="$base/cuda"
export MPLCONFIGDIR="$base/mpl" XDG_CACHE_HOME="$base/cache" TORCH_HOME="$base/torch"
export OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=1
mkdir -p "$TMPDIR" "$CUDA_CACHE_PATH" "$XDG_CACHE_HOME" "$MPLCONFIGDIR" "$TORCH_HOME"
ulimit -c 0
case "${1:-}" in
    verify) exec "$py" -u -m vla.verify ;;
    baseline) exec "$py" -u -m vla.visual_baseline ;;
esac
exec "$py" -u -m vla.train "$@"
