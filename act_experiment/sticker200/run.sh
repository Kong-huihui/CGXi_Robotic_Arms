#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
parent="$(dirname "$root")"
sim="${ISAACSIM_DIR:-$HOME/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0}"
mode="${1:-}"; shift || true
case "$mode" in
   collect|export|sample|probe|replay|movie|live|check|summary|dataset) ;;
   *) echo "Run ./run.sh {collect|check|summary|dataset|live|replay|movie|export}" >&2; exit 2 ;;
esac
if [[ "$mode" != collect ]]; then SLOT="${SLOT:-$mode}"; fi
[[ "${SLOT:-main}" =~ ^[a-zA-Z0-9_-]+$ ]] || exit 2
work="$root/work/${SLOT:-main}"
mkdir -p "$root"/{data,results} "$work"/{home,tmp,shm,xdg,portable,cache}
chmod 700 "$work/xdg"
exec 9>"$work/lock"
flock -n 9 || { echo "This simulation slot is running" >&2; exit 1; }
if [[ ! "$mode" =~ ^(check|summary|dataset)$ && ! -e "$work/seeded" ]]; then
    mkdir -p "$work/portable/cache"
    shader_cache="$parent/work/portable/cache"
    [[ "$mode" != live ]] || shader_cache="$parent/live_act/runtime/portable/cache"
    for cache in nv_shadercache shadercache; do
        if [[ -d "$shader_cache/$cache" ]]; then cp -a "$shader_cache/$cache" "$work/portable/cache/"; fi
    done
    touch "$work/seeded"
fi
export HOME="$work/home" TMPDIR="$work/tmp" XDG_RUNTIME_DIR="$work/xdg"
export XDG_CACHE_HOME="$work/cache" XDG_CONFIG_HOME="$HOME/.config" XDG_DATA_HOME="$HOME/.local/share"
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 TORCH_HOME="$work/torch" HF_HOME="$work/hf" HF_HUB_OFFLINE=1
export HF_HUB_DISABLE_TELEMETRY=1 CUDA_CACHE_PATH="$work/cuda" OPTIX_CACHE_PATH="$work/optix"
export OMP_NUM_THREADS=3 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=3
unset PYTHONPATH PYTHONHOME CONDA_PREFIX VIRTUAL_ENV
ulimit -c 0
export STICKER_MODE="$mode" STICKER_ARGS="$*" STICKER_WORK="$work"
binds=()
if [[ "$mode" == collect ]]; then binds+=(--bind "$root/data" "$root/data"); fi
if [[ "$mode" =~ ^(collect|export|movie|summary|check)$ ]]; then binds+=(--bind "$root/results" "$root/results"); fi
case "$mode" in
    live)
       binds+=(--ro-bind /tmp/.X11-unix /tmp/.X11-unix)
       cmd=("$sim/python.sh" -u "$root/show.py" plush-live --portable-root "$work/portable" --/app/window/title="CGXi - Sticker 200")
       ;;
    replay) cmd=("$sim/python.sh" -u "$root/show.py" vla-rollout --portable-root "$work/portable");;
    check|summary|dataset) cmd=("$parent/.env/bin/python" -B -u "$root/$mode.py" "$@");;
    *) cmd=("$sim/python.sh" -u "$root/scene.py" vla-rollout --portable-root "$work/portable");;
esac
exec bwrap --ro-bind / / --dev-bind /dev /dev --proc /proc --unshare-net \
  --bind "$work" "$work" --bind "$work/tmp" /tmp --bind "$work/shm" /dev/shm \
  "${binds[@]}" --chdir "$root" "${cmd[@]}"
