#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")"
root="$PWD"
sim="${ISAACSIM_DIR:-$(getent passwd "$(id -u)"|cut -d: -f6)/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0}"
mode="$1";shift
slot="${SLOT:-$mode}"
[[ "$slot" =~ ^[A-Za-z0-9_-]+$ ]] || exit 2
work="$PWD/work/$slot"
mkdir -p "$work"/{home,tmp,xdg,cache,shm,portable} "$root"/{run,data}
chmod 700 "$work/xdg"
exec 9>"$work/lock"
flock -n 9 || exit 2
unset PYTHONHOME PYTHONPATH CONDA_PREFIX VIRTUAL_ENV
export HOME="$work/home" XDG_RUNTIME_DIR="$work/xdg" TMPDIR="$work/tmp" XDG_CACHE_HOME="$work/cache" XDG_CONFIG_HOME="$work/home/.config" XDG_DATA_HOME="$work/home/.local/share"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 TORCH_HOME="$work/torch" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 TOKENIZERS_PARALLELISM=false TRANSFORMERS_OFFLINE=1 HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 HF_HOME="$work/hf" CUDA_CACHE_PATH="$work/cuda" OPTIX_CACHE_PATH="$work/optix"
export SMOL_WORK="$work" SMOL_ARGS="$*" SMOL_MODE="$mode"
ulimit -c 0
writable=()
case "$mode" in
 bench|train|evaluate|export|gallery|restore|encode|formal|validate_run|metrics)
   export PYTHONPATH="$root/packages"
   cmd=("$root/../.env/bin/python" -B -u "$root/$mode.py" "$@");;
 inspect_cell|plan|audit)
   usd=("$sim"/extscache/omni.usd.libs-*)
   export PYTHONPATH="${usd[0]}:$root/../..:$root/../../calibration"
   export LD_LIBRARY_PATH="${usd[0]}/bin:${usd[0]}/bin/deps:${LD_LIBRARY_PATH:-}"
   cmd=("$sim/python.sh" -B -u "$root/$mode.py" "$@");;
 collect|probe|test)
   export PYTHONPATH="$root/../..:$root/../../calibration"
   if [[ "$mode" == collect ]]; then writable+=(--bind "$root/data" "$root/data");fi
   cmd=("$sim/python.sh" -B -u "$root/single.py" vla-rollout --portable-root "$work/portable");;
 *) exit 2;;
esac
exec bwrap --ro-bind / / --proc /proc --dev-bind /dev /dev --unshare-net --bind "$work" "$work" --bind "$work/tmp" /tmp --bind "$work/shm" /dev/shm --bind "$root/run" "$root/run" "${writable[@]}" --chdir "$root" "${cmd[@]}"
