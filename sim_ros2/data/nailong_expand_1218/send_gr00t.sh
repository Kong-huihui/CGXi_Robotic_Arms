#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
sent=0
while true; do
 n=$(find out/gr00t/data/train/data -name '*.parquet'|wc -l)
 if (( n>sent )); then
   if rsync -rt --partial --timeout=120 --chmod=D700,F600 -e 'ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o UpdateHostKeys=no -o ConnectTimeout=10 -o ForwardAgent=no -o ServerAliveInterval=20' --stats out/gr00t/ 219.223.251.229:/home/ysy/CGxi/datasets/.c6_nailong_20261218.incoming/gr00t/; then
     sent=$n
     echo "TRAINED_FILES $sent $(date +%T)"
     if (( sent==190 ));then break;fi
   else sleep 5;fi
 else sleep 6;fi
done
