"""Management workstation. No robot movement and no automatic service or radio startup."""
import argparse,re
from install import connect,run,UE,EDGE

BASE='/home/yuzhuo/fix_oran/hardware_migration_20261113'
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('action',choices=['status','radio','link'])
    a=ap.parse_args()
    with connect('gnb') as g,connect('ue') as u:
        if a.action=='radio':
            print(run(g,f"""set -eu
cd {BASE}
test -d private
sudo -n true
ip -4 addr show dev ogstun | grep -q '10.45.0.1/'
if pgrep -x nr-softmodem >/dev/null; then echo 'Already running; no change';exit 0;fi
umask 077
log=private/rua5g_$(date +%Y%m%d_%H%M%S)_launch.log
nohup setsid bash experiments/dual_cots_20261221/gnb_dual.sh </dev/null >"$log" 2>&1 &
sleep 1
name=$(awk '$1=="Run"{{print $2;exit}}' "$log")
[[ "$name" =~ ^dual_cots_[0-9]{{8}}_[0-9]{{6}}$ ]]
for t in $(seq 1 35); do
    if sudo -n grep -qs Received.\\*NGSetupResponse private/$name/radio.log;then
        echo "$name registered, supervised for 1800s";sudo -n sha256sum private/$name/run.conf;exit 0
    fi
    sleep 1
done
echo "Inspect $log" >&2;exit 1"""))
        elif a.action=='link':
            if not run(g,'pgrep -x nr-softmodem || true'):raise RuntimeError('No active gNB')
            line=run(u,f'cd {UE} && sudo -n python3 -B attach.py UE3')
            print(line)
            match=re.fullmatch(r'UE3 (?:enx\w+|usb\d+) (10\.45\.0\.\d+) -> 10\.45\.0\.1',line)
            if not match:raise RuntimeError('No matching module session')
            addr=match[1]
            pool=run(g,"sudo -n docker logs --since 1800s oranlab-open5gs-5gc 2>&1 | grep 'src/upf/context.c:498' | grep -oE 'IPv4\\[10[.]45[.]0[.][0-9]+\\]' | sort -u")
            if f'IPv4[{addr}]' not in pool.splitlines():raise RuntimeError('No matching PDU record on UPF')
            print(run(u,f'cd {UE} && sudo -n python3 -B attach.py UE3 --apply && python3 -B -c "import transport; print(transport.route())"'))
        else:
            print(run(g,f"cd {EDGE}; date -Iseconds; pgrep -x nr-softmodem || true; ip -br addr show dev ogstun; ss -lnt 'sport = :22727 or sport = :18727'; nvidia-smi --query-gpu=name,memory.free --format=csv"))
            print(run(u,f"cd {UE}; date -Iseconds; ip -4 route get 10.45.0.1; ip -4 route show default; ss -lnt 'sport = :18728'; ip -4 route get 192.168.6.7"))
if __name__=='__main__':main()
