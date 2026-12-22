#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
parent="$(dirname "$root")"
base="$parent/side_training"
sim="${ISAACSIM_DIR:-$HOME/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0}"
export VISION_RUN=results
if [[ "${1:-}" = --expanded ]]; then
    export VISION_RUN=expanded
    shift
fi
mode="${1:-}"
case "$mode" in
    train|evaluate|test|report|live|collect|generalize|probe_starts) shift ;;
    *) echo "Usage: $0 [--expanded] train | evaluate | collect [IDs] | test [IDs] | generalize [IDs] | report | live [--verify]" >&2; exit 2 ;;
esac
out="$root/$VISION_RUN"
work="$root/work/$mode"
if [[ "$mode" = collect ]]; then
    work="$work-all"
fi
mkdir -p "$out" "$work"/{home,tmp,shm,xdg,portable,cache}
chmod 700 "$work/xdg"
exec 9>"$work/lock"
flock -n 9 || { echo "Already running $mode" >&2; exit 1; }
if [[ "$mode" =~ ^(test|collect|generalize|live)$ ]] && [[ -d "$parent/work/portable/cache/nv_shadercache" && ! -e "$work/seeded" ]]; then
    # Reuse compiled GPU shaders only. Dataset and model remain in separate locations.
    mkdir -p "$work/portable/cache"
    shader_cache="$parent/work/portable/cache"
    if [[ "$mode" = live && -d "$parent/live_act/runtime/portable/cache/nv_shadercache" ]]; then
        shader_cache="$parent/live_act/runtime/portable/cache"
    fi
    cp -a "$shader_cache/nv_shadercache" "$shader_cache/shadercache" "$work/portable/cache/"
    touch "$work/seeded"
fi
export HOME="$work/home" TMPDIR="$work/tmp" XDG_RUNTIME_DIR="$work/xdg"
export XDG_CACHE_HOME="$work/cache" XDG_CONFIG_HOME="$HOME/.config" XDG_DATA_HOME="$HOME/.local/share"
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 TORCH_HOME="$work/torch" HF_HOME="$work/hf" HF_HUB_OFFLINE=1
export HF_HUB_DISABLE_TELEMETRY=1 CUDA_CACHE_PATH="$work/cuda" OPTIX_CACHE_PATH="$work/optix"
export OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=4
unset PYTHONPATH PYTHONHOME CONDA_PREFIX VIRTUAL_ENV
ulimit -c 0
bindings=()
case "$mode" in
    train|evaluate|report|probe_starts)
        bindings+=(--bind "$out" "$out")
        cmd=("$parent/.env/bin/python" -B -u "$root/$mode.py" "$@")
        ;;
    collect)
        mkdir -p "$root/data"
        bindings+=(--bind "$root/data" "$root/data")
        export POSITION_MODE=collect POSITION_IDS="${1:-}"
        cmd=("$sim/python.sh" -u "$root/simulate.py" vla-rollout --portable-root "$work/portable")
        ;;
    test|live|generalize)
        test -f "$out/pretrained_model/model.safetensors"
        (cd "$out" && sha256sum -c weights.sha256)
        # Only this sandbox sees the new weights at the existing worker path.
        bindings+=(--ro-bind "$out/pretrained_model" "$base/results/pretrained_model")
        if [[ "$mode" = generalize ]]; then
            mkdir -p "$out/test"
            bindings+=(--bind "$out/test" "$out/test")
            export POSITION_MODE=generalize POSITION_RESULTS="$(basename "$out")" POSITION_IDS="${1:-}"
            cmd=("$sim/python.sh" -u "$root/simulate.py" vla-rollout --portable-root "$work/portable")
        elif [[ "$mode" = test ]]; then
            mkdir -p "$out/test"
            bindings+=(--bind "$out/test" "$base/results/test")
            export SIDE_MODE=test SIDE_IDS="${1:-16,17,18,19,25}"
            cmd=("$sim/python.sh" -u "$base/sim.py" vla-rollout --portable-root "$work/portable")
        else
            title="CGXi - Vision ACT"
            script="$parent/live_act/live.py"
            if [[ "$VISION_RUN" = expanded ]]; then
                title="CGXi - Vision ACT 33"
                script="$root/interactive.py"
            fi
            export ACT_VERIFY=0
            if [[ "${1:-}" = --verify ]]; then export ACT_VERIFY=1; fi
            bindings+=(--ro-bind /tmp/.X11-unix /tmp/.X11-unix --bind "$work" "$parent/live_act/runtime")
            cmd=("$sim/python.sh" -u "$script" plush-live --portable-root "$work/portable"
                --/app/hydraEngine/waitIdle=true --/app/updateOrder/checkForHydraRenderComplete=1000
                --/app/window/title="$title" --/rtx/post/aa/op=0)
        fi
        # Confirm precisely what the unmodified inference worker will read.
        cmd=(/bin/bash -euc '
            cd "$1"
            sha256sum -c "$2/weights.sha256"
            sha256sum pretrained_model/model.safetensors
            test "$(stat -c "%d:%i" pretrained_model)" = "$(stat -c "%d:%i" "$2/pretrained_model")"
            cd "$3"
            shift 3
            exec "$@"
        ' vision-check "$base/results" "$out" "$root" "${cmd[@]}")
        ;;
esac
exec bwrap --ro-bind / / --dev-bind /dev /dev --proc /proc --unshare-net \
  --bind "$work" "$work" --bind "$work/tmp" /tmp --bind "$work/shm" /dev/shm \
  "${bindings[@]}" --chdir "$root" "${cmd[@]}"
