#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
sent=-1
while :; do
 count=$(find out/simulation/dual_rgb/sync -name '*.json'|wc -l)
 if [ -f final_sync ]; then
   opt='-c'
 elif (( count>sent )); then
   opt=''
 else
   sleep 10
   continue
 fi
 if rsync -rtz --partial --timeout=120 --chmod=D700,F600 -e 'ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o UpdateHostKeys=no -o ConnectTimeout=10 -o ForwardAgent=no -o ServerAliveInterval=20' $opt --stats out/ 219.223.251.229:/home/ysy/CGxi/datasets/.c6_nailong_20261218.incoming/; then
   echo "SYNCED $count $(date +%T) $opt"
   sent=$count
   if [[ -n "$opt" ]];then exit 0;fi
 else
   echo "RETRY $(date +%T)"
   sleep 8
 fi
done
