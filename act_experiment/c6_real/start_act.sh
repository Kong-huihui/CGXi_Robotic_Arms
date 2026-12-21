#!/usr/bin/env bash
set -euo pipefail
umask 077
cd /home/operator/CGxi
tag=c6_act_real30_20261218
C=$PWD/act/$tag
D=$PWD/datasets/$tag
O=$PWD/outputs/$tag
exec 9>"$O/act.lock"
flock -n 9
echo $$ >"$O/act.pid"
trap 'echo "ACT_EXIT=$? $(date -Iseconds)"' EXIT
test ! -f "$O/done.json"
while [[ ! -e "$O/verified_data.json" ]]; do
    kill -0 "$(cat "$O/decode.pid")" || { test -e "$O/verified_data.json" || exit 2; }
    sleep 2
done
(cd "$D"; sha256sum -c --quiet SHA256SUMS)
echo "VERIFIED $(date -Iseconds)"
bash "$C/run.sh" train.py
test -s "$O/done.json"
