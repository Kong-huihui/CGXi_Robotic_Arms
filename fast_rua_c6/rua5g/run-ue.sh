#!/bin/bash
# Run on the UE desktop. --link-only validates and attaches without another GUI.
set -euo pipefail
umask 077
cd "$(dirname "$(realpath "$0")")"
case "${1:-}" in
  --5g|--link-only)
    ok=0
    deadline=$((SECONDS+120))
    while ((SECONDS < deadline));do
      if line=$(sudo -n /usr/bin/python3 -B attach.py UE3 2>/dev/null) &&
          [[ "$line" =~ ^UE3\ (enx[a-zA-Z0-9]+|usb[0-9]+)\ (10\.45\.0\.[0-9]+)\ -\>\ 10\.45\.0\.1$ ]];then
        ip=${BASH_REMATCH[2]}
        pool=$(ssh -T -oBatchMode=yes -oStrictHostKeyChecking=yes -oUpdateHostKeys=no -oClearAllForwardings=yes -oConnectTimeout=7 yuzhuo@10.249.26.199 \
          'pgrep -x nr-softmodem >/dev/null || exit 1; sudo -n docker logs --since 1800s oranlab-open5gs-5gc 2>&1 | grep "src/upf/context.c:498" | grep -oE "IPv4\[10[.]45[.]0[.][0-9]+\]" | sort -u') || { echo '请检查 PRO 6000 管理 SSH、基站和核心网';exit 1; }
        if grep -Fxq "IPv4[$ip]" <<<"$pool";then ok=1;break;fi
        # The modem can keep its PDU across a gNB restart. Its assignment
        # then predates the log window. Require the existing USB route and a
        # live round-trip from the UPF tunnel to this exact UE before reuse.
        if current=$(/usr/bin/python3 -EsB -c 'import transport; print(transport.route()[1])' 2>/dev/null) &&
           [[ "$current" == "$ip" ]] &&
           ssh -T -oBatchMode=yes -oStrictHostKeyChecking=yes -oUpdateHostKeys=no -oClearAllForwardings=yes -oConnectTimeout=7 yuzhuo@10.249.26.199 \
             "pgrep -x nr-softmodem >/dev/null && ping -I ogstun -c 1 -W 2 '$ip' >/dev/null";then
          echo "已从核心网 ogstun 验证现有 UE3 会话 $ip"
          ok=1;break
        fi
      fi
      echo '正在等待 UE3 注册和 UPF 会话…'; sleep 3
    done
    if ((ok==0));then echo '接入未验证。请检查基站、模组与 SIM，会话不会改走 Wi-Fi。';exit 1;fi
    sudo -n /usr/bin/python3 -B attach.py UE3 --apply
    /usr/bin/python3 -EsB -c 'import transport; print(transport.route())'
    if [[ "$1" == --link-only ]];then exit 0;fi
    mode=5g;;
  --wifi) mode=ssh;;
  *) echo '用法  bash run-ue.sh --5g | --wifi | --link-only';exit 2;;
esac
exec /usr/bin/python3 -EsBu demo.py --link "$mode" --standby
