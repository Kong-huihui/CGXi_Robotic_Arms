#!/usr/bin/env bash
# Launch the local dual-arm Isaac Sim scene without modifying the installed simulator.
set -euo pipefail
project="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
cd "$project"
sim="${ISAACSIM_DIR:-$HOME/ROS2_ORAN_Co_Design/isaac_stack/isaacsim-5.1.0}"
if [[ ! -x "$sim/python.sh" ]]; then
    printf 'Set ISAACSIM_DIR to your Isaac Sim 5.1 installation.\n' >&2
    exit 1
fi
sim="$(cd "$sim" && pwd -P)"
case "${1:-}" in
    --check|--pick-check|--handoff-check|--plush-check|--camera-check|--vla-check|--vla-rollout) mode=check ;;
    ""|--pick|--handoff|--plush) mode=live ;;
    *) printf 'Usage: %s [--handoff | --plush | --pick | --check | --pick-check | --handoff-check | --plush-check | --camera-check | --vla-check | --vla-rollout]\n' "$0" >&2; exit 2 ;;
esac
action="$mode"
[[ "${1:-}" == --pick* ]] && action="pick-$mode"
[[ "${1:-}" == --handoff* ]] && action="handoff-$mode"
[[ "${1:-}" == --plush* ]] && action="plush-$mode"
[[ "${1:-}" == --camera-check ]] && action=camera-check
[[ "${1:-}" == --vla-check ]] && action=vla-check
[[ "${1:-}" == --vla-rollout ]] && action=vla-rollout
local_dir="$project/.isaacsim-local"
runtime="$local_dir/$mode"
mkdir -p "$runtime"/{home,tmp,portable,shm,xdg,optix}
[[ -e "$local_dir/.gitignore" ]] || printf '*\n' > "$local_dir/.gitignore"
exec 9>"$runtime/lock"
flock -n 9 || { echo "G6 $mode is already running." >&2; exit 1; }
chmod 700 "$runtime/xdg"
display_args=()
if [[ "$mode" == live ]]; then
    display_args=(--ro-bind /tmp/.X11-unix /tmp/.X11-unix)
elif [[ "$action" == vla-check ]]; then
    mkdir -p "$project/vla/data"
    display_args=(--bind "$project/vla/data" "$project/vla/data")
elif [[ "$action" == vla-rollout ]]; then
    mkdir -p "$project/vla/runs/rollout"
    display_args=(--bind "$project/vla/runs/rollout" "$project/vla/runs/rollout")
fi
unset CONDA_PREFIX PYTHONPATH PYTHONHOME VIRTUAL_ENV
export HOME="$runtime/home" TMPDIR="$runtime/tmp" XDG_RUNTIME_DIR="$runtime/xdg"
export XDG_CACHE_HOME="$HOME/.cache" XDG_CONFIG_HOME="$HOME/.config" XDG_DATA_HOME="$HOME/.local/share"
export CUDA_CACHE_PATH="$HOME/.cuda" OPTIX_CACHE_PATH="$runtime/optix" PYTHONDONTWRITEBYTECODE=1
ulimit -c 0
# Keep the install and the two USD assets read-only. Runtime files stay inside the project.
bwrap --ro-bind / / --dev-bind /dev /dev --proc /proc --unshare-net \
    --bind "$runtime" "$runtime" --bind "$runtime/shm" /dev/shm --bind "$runtime/tmp" /tmp \
    "${display_args[@]}" --chdir "$project" "$sim/python.sh" -u "$project/g6_live.py" "$action" \
    --portable-root "$runtime/portable"
