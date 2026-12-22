#!/bin/bash
set -euo pipefail
root="$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
parent="$(dirname "$root")"
sim="${ISAACSIM_DIR:-$HOME/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0}"
mode="${1:-}"; shift || true
case "$mode" in
  verify|train|test|report|offline|live|ui-check|feedback|ablation) ;;
  *) echo 'Usage: ./run.sh verify | train | test | report | offline | live | ui-check | feedback | ablation' >&2; exit 2;;
esac
slot="$mode"
if [[ ("$mode" == test || "$mode" == ablation) && -n "${TEST_SLOT:-}" ]]; then
    [[ "$TEST_SLOT" =~ ^[a-zA-Z0-9_-]+$ ]] || exit 2
    slot="${mode}_$TEST_SLOT"
fi
work="$root/work/$slot"
mkdir -p "$root/run" "$work"/{tmp,home,xdg,shm,cache,portable}
chmod 700 "$work/xdg"
exec 9>"$work/lock"
flock -n 9 || { echo "Already running $mode" >&2; exit 1; }
export HOME="$work/home" TMPDIR="$work/tmp" XDG_RUNTIME_DIR="$work/xdg" XDG_CACHE_HOME="$work/cache"
export XDG_CONFIG_HOME="$HOME/.config" XDG_DATA_HOME="$HOME/.local/share" PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1
export TORCH_HOME="$work/torch" HF_HOME="$work/hf" HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
export CUDA_CACHE_PATH="$work/cuda" OPTIX_CACHE_PATH="$work/optix" OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 OPENBLAS_NUM_THREADS=1
export STICKER_MODE="replay" STICKER_ARGS="$*" STICKER_WORK="$work"
unset PYTHONPATH PYTHONHOME CONDA_PREFIX VIRTUAL_ENV
ulimit -c 0
binds=(--bind "$root/run" "$root/run")
case "$mode" in
 verify) cmd=(/bin/bash -euc 'cd ../vision_act/expanded && sha256sum --quiet -c weights.sha256 && cd ../../sticker200 && sha256sum --quiet -c results/sha256.txt && echo VERIFIED');;
 test|ablation|live|ui-check)
   if [[ ! -f "$work/seeded" ]]; then
     mkdir -p "$work/portable/cache"
     for key in nv_shadercache shadercache; do
       if [[ -d "$parent/work/portable/cache/$key" ]]; then cp -a "$parent/work/portable/cache/$key" "$work/portable/cache/"; fi
     done
     touch "$work/seeded"
   fi
   if [[ "$mode" == test || "$mode" == ablation ]]; then
        cmd=("$sim/python.sh" -u "$root/$mode.py" vla-rollout --portable-root "$work/portable")
   else
        action=plush-live
        if [[ "$mode" == ui-check ]]; then action=vla-rollout
        else binds+=(--ro-bind /tmp/.X11-unix /tmp/.X11-unix); fi
        export STICKER_MODE="$mode"
        cmd=("$sim/python.sh" -u "$root/interactive.py" "$action" --portable-root "$work/portable"
            --/app/hydraEngine/waitIdle=true --/app/updateOrder/checkForHydraRenderComplete=1000
            --/app/window/title="CGXi - ACT Sticker 200" --/rtx/post/aa/op=0)
   fi;;
 *) cmd=("$parent/.env/bin/python" -B -u "$root/$mode.py" "$@");;
esac
exec bwrap --ro-bind / / --dev-bind /dev /dev --proc /proc --unshare-net \
 --bind "$work" "$work" --bind "$work/tmp" /tmp --bind "$work/shm" /dev/shm \
 "${binds[@]}" --chdir "$root" "${cmd[@]}"
