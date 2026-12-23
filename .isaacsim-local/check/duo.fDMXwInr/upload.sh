#!/bin/bash
set -eu
D=/home/kong/Desktop/CGxi/.isaacsim-local/check/duo.fDMXwInr
cd "$D"
sent=0
until [ -f stop_sync ]; do
    count=$(find out/simulation/dual_rgb/sync -name '*.json' |wc -l)
    if (( count>sent )); then
        if rsync -rtz --partial --stats --chmod=D700,F600 -e 'ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o UpdateHostKeys=no -o ConnectTimeout=10 -o ForwardAgent=no -o ServerAliveInterval=20' "$D/out/" 219.223.251.229:/home/ysy/CGxi/datasets/.c6_nailong_20261217.incoming/; then
            echo SENT "$count" "$(date +%T)"
            sent=$count
            if (( count==100 ));then exit 0;fi
        else
            echo RETRY; sleep 15
        fi
    else sleep 10;fi
done
