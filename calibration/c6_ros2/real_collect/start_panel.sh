#!/usr/bin/env bash
set -eu
umask 077
cd "$(dirname "$0")"
export XAUTHORITY="${XAUTHORITY:-$HOME/.Xauthority}" HOME="$DATA/home" XDG_CACHE_HOME="$DATA/home/.cache" TMPDIR="$DATA/tmp" PYTHONDONTWRITEBYTECODE=1
nohup setsid /usr/bin/python3 -B -u panel.py "$DATA" </dev/null >>"$DATA/panel.log" 2>&1 & echo $! >"$DATA/panel.pid"
sleep .6; ps -p "$(cat "$DATA/panel.pid")" -o pid,stat,comm
