#!/usr/bin/env bash
# Offline export using the existing ACT / SmolVLA environment.
set -euo pipefail
batch=$(realpath -e -- "${1:?Provide the directory printed by collect_flat.sh}")
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
[[ "${batch%/*}" == "$PWD/sim_ros2/data" && "${batch##*/}" =~ ^soft_side_pick\.[[:alnum:]]{8}$ ]] || exit 2
work="$PWD/.isaacsim-local/flat-export"
mkdir -p "$work"/{tmp,shm,home,cache,hf}
exec 9>"$work/lock"
flock -n 9 || exit 2
unset PYTHONHOME CONDA_PREFIX VIRTUAL_ENV
export HOME="$work/home" TMPDIR="$work/tmp" XDG_CACHE_HOME="$work/cache" HF_HOME="$work/hf"
export HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 TRANSFORMERS_OFFLINE=1 TOKENIZERS_PARALLELISM=false
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
export PYTHONPATH="$PWD/act_experiment/sticker_smol:$PWD/act_experiment/sticker_smol/packages"
exec bwrap --ro-bind / / --proc /proc --dev /dev --unshare-net \
  --bind "$work" "$work" --bind "$work/tmp" /tmp --bind "$work/shm" /dev/shm \
  --bind "$batch" "$batch" --chdir "$PWD" \
  ./act_experiment/.env/bin/python -B -u sim_ros2/export_flat.py "$batch"
