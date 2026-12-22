#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
root="$PWD"
exp="$root/run/standing"
mode="$1"; shift
slot="${SLOT:-B}"
[[ "$slot" =~ ^[ABCD]$ ]] || exit 2
unset STAND_PARENT STAND_FRESH PYTHONHOME CONDA_PREFIX VIRTUAL_ENV SMOL_DATA
export REC_MODEL="${REC_MODEL:-mixed}"
[[ "$REC_MODEL" == mixed || "$REC_MODEL" == control ]] || exit 2
case "$mode" in
 collect|train_sim|validation_sim|fresh_sim|parent_sim)
    work="$root/work/$slot"
    mkdir -p "$work/portable"
    sim="${ISAACSIM_DIR:-$(getent passwd "$(id -u)"|cut -d: -f6)/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0}"
    export SMOL_WORK="$work" SMOL_MODE=closed_loop SMOL_ARGS="$*" SMOL_SPLIT="${mode%_sim}"
    export PYTHONPATH="$root:$root/../..:$root/../../calibration"
    if [[ "$mode" == collect ]];then
        export SMOL_SPLIT=train
        out="$exp/cases"; program=collect
    else
        program=evaluate_sim
        if [[ "$mode" == parent_sim ]];then
            export STAND_PARENT=1 SMOL_SPLIT=validation REC_MODEL=mixed
            out="$exp/parent/fresh"
        elif [[ "$mode" == fresh_sim ]];then
            export STAND_FRESH=1 SMOL_SPLIT=validation
            out="$exp/$REC_MODEL/fresh"
        else out="$exp/$REC_MODEL/$SMOL_SPLIT";fi
    fi
    cmd=("$sim/python.sh" -B -u "$root/standing/$program.py" vla-rollout --portable-root "$work/portable")
    ;;
 train|audit|report|verify|fresh)
    work="$root/work/standing_${mode}_$REC_MODEL"
    out="$exp/$REC_MODEL"
    if [[ "$mode" == audit || "$mode" == report || "$mode" == fresh ]];then out="$exp/results";fi
    export PYTHONPATH="$root/packages:$root/no_gap:$root"
    cmd=("$root/../.env/bin/python" -B -u "$root/standing/$mode.py" "$@")
    if [[ "$mode" == train || "$mode" == verify ]];then cmd=("$root/../.env/bin/python" -B -u "$root/standing/finetune.py" "$mode");fi
    ;;
 *) exit 2;;
esac
mkdir -p "$work"/{tmp,home,cache,xdg,shm} "$out"
chmod 700 "$work/xdg"
exec 9>"$work/lock"
flock -n 9 || exit 2
export HOME="$work/home" XDG_RUNTIME_DIR="$work/xdg" TMPDIR="$work/tmp" XDG_CACHE_HOME="$work/cache" XDG_CONFIG_HOME="$work/home/.config" XDG_DATA_HOME="$work/home/.local/share"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 TORCH_HOME="$work/torch" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 TOKENIZERS_PARALLELISM=false TRANSFORMERS_OFFLINE=1 HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 HF_HOME="$work/hf" CUDA_CACHE_PATH="$work/cuda" OPTIX_CACHE_PATH="$work/optix"
ulimit -c 0
exec bwrap --ro-bind / / --proc /proc --dev-bind /dev /dev --unshare-net --bind "$work" "$work" --bind "$work/tmp" /tmp --bind "$work/shm" /dev/shm --bind "$out" "$out" --chdir "$root" "${cmd[@]}"
