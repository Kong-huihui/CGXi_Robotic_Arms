#!/usr/bin/env bash
# Start the PICO service and its data viewer together. No C6 or ROS interface.
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")"
root="$PWD"
app="$root/pc/opt/apps/roboticsservice"
umask 077
ulimit -c 0
export HOME="$root/runtime" TMPDIR="$root/runtime/tmp"
export XDG_CONFIG_HOME="$HOME/config" XDG_CACHE_HOME="$HOME/cache"
export XDG_DATA_HOME="$HOME/data" XDG_RUNTIME_DIR="$HOME/xdg"
mkdir -p "$TMPDIR" "$XDG_CONFIG_HOME" "$XDG_CACHE_HOME" "$XDG_DATA_HOME" "$XDG_RUNTIME_DIR"
exec 9>"$HOME/session.lock"
flock -n 9 || { echo 'PICO 检查程序已在运行。' >&2; exit 1; }
cd "$app"
export LD_LIBRARY_PATH="$app:$app/lib:$app/SDK/x64"
export QT_PLUGIN_PATH="$app/plugins" QT_QML_PATH="$app/qml"

children=()
stop_session() {
    for pid in "${children[@]}"; do
        kill -TERM "$pid" 2>/dev/null || true
    done
    wait || true
}
trap stop_session EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP

echo '等待 PICO 数据。在头显中连接本机，开启 Controller 和 Send。按 Ctrl+C 退出。'
./RoboticsServiceProcess &
children+=("$!")
./ConsoleDemo &
children+=("$!")
wait -n "${children[@]}"
