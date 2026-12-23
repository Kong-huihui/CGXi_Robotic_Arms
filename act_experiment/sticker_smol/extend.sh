#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")"
root="$PWD"
work="$root/work/extension"
dest="$root/run/extension"
mkdir -p "$work"/{tmp,home,cache,xdg,shm} "$dest"
chmod 700 "$work/xdg"
exec 9>"$work/lock"
flock -n 9 || exit 2
unset PYTHONHOME PYTHONPATH CONDA_PREFIX VIRTUAL_ENV SMOL_DATA
export HOME="$work/home" XDG_RUNTIME_DIR="$work/xdg" TMPDIR="$work/tmp" XDG_CACHE_HOME="$work/cache" XDG_CONFIG_HOME="$work/home/.config" XDG_DATA_HOME="$work/home/.local/share"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 TORCH_HOME="$work/torch" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 TOKENIZERS_PARALLELISM=false TRANSFORMERS_OFFLINE=1 HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 HF_HOME="$work/hf" CUDA_CACHE_PATH="$work/cuda" PYTHONPATH="$root/packages"
ulimit -c 0
exec bwrap --ro-bind / / --proc /proc --dev-bind /dev /dev --unshare-net --bind "$work" "$work" --bind "$work/tmp" /tmp --bind "$work/shm" /dev/shm --bind "$dest" "$dest" --chdir "$root" "$root/../.env/bin/python" -B -u "$root/extend.py" "$@"
