#!/usr/bin/env bash
set -euo pipefail

handoff_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
isaacsim_dir="${ISAACSIM_DIR:-$HOME/isaacsim}"
if [[ ! -x "$isaacsim_dir/python.sh" ]]; then
  printf 'Isaac Sim python.sh not found in %s. Set ISAACSIM_DIR to its installation directory.\n' "$isaacsim_dir" >&2
  exit 1
fi

gpu="$(nvidia-smi --query-gpu=index,name,uuid --format=csv,noheader |
  awk -F ', *' '$2 == "NVIDIA L20" && !found { print $1, $3; found=1 }')"
if [[ -z "$gpu" ]]; then
  printf 'NVIDIA L20 was not found on this server.\n' >&2
  exit 1
fi
read -r ISAAC_GPU_INDEX CUDA_VISIBLE_DEVICES <<< "$gpu"
export ISAAC_GPU_INDEX CUDA_VISIBLE_DEVICES
export PYTHONDONTWRITEBYTECODE=1

if [[ ${1:-} == --verify && $# -eq 1 ]]; then
  log="$(mktemp)"
  trap 'unlink "$log"' EXIT
  "$isaacsim_dir/python.sh" "$handoff_dir/verify_simulation.py" 2>&1 | tee "$log"
  if ! grep -qx AG105_VERIFIED "$log"; then
    printf 'Verification failed: no AG105_VERIFIED result.\n' >&2
    exit 1
  fi
elif [[ $# -eq 2 && ${1:-} != --verify ]]; then
  exec "$isaacsim_dir/python.sh" "$handoff_dir/isaac_ag105.py" "$1" "$2" --gpu "$ISAAC_GPU_INDEX"
else
  printf 'Usage: %s POSITION FORCE_PERCENT | --verify\n' "$0" >&2
  exit 2
fi
