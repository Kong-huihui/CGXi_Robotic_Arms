"""Windows management console for C6, no motion commands and no automatic restart."""
import argparse, ipaddress, json, re, time
from deploy import connect,run,C6,UE,EDGE
RADIO='/home/yuzhuo/fix_oran/hardware_migration_20261113'
BASELINE='431080685250860e52246843f9701c72acd250692cf32c1004f1520c26c729b9'
FLAGS="""--security nea2 --driver rebuilt --rf-plan n78-100mhz-inband-20261114  --packet-lead 64 --tx-backoff 26 --dl-min-mcs 0 --dl-max-mcs 17  --so101-ul-mcs-range --so101-control-al4 --so101-idle-frame --so101-two-al8  --ul-lower-band-only --gnb-ul-outcome-diag --gnb-rx-digital-shift 3  --tdd-profile dl5ul4 --pdcp-reordering-ms 100 --min-rxtxtime 6  --burst-tx --mac-rate-diag --harq-link-diag --harq-link-stride 31  --dpdk-haswell --rx-burst-limit 64 --verify-gnb-rx-burst --siso-copy-mode both  --gnb-rlc-poll-stage rlc-poll-highest-v2-ul-dci-budget01 --gnb-rlc-poll-highest  --force-dl-64qam --force-ul-64qam --cots-pusch-snr-x10 170"""
UPF='10.45.0.1'

def module(u):
    dev=run(u,"for n in /sys/class/net/*; do if [ \"$(basename \"$(readlink -f \"$n/device/driver\")\")\" = cdc_ether ] && [ \"$(cat \"$n/device/../idVendor\" 2>/dev/null)\" = 2c7c ]; then basename \"$n\"; fi; done")
    if not re.fullmatch(r'[\w.-]+',dev):raise RuntimeError('Expected one Quectel ECM device')
    return dev

def probe(u):
    dev=module(u)
    route=json.loads(run(u,'ip -j -4 route get 10.45.0.1'))[0]
    if route['dev']!=dev or not route.get('prefsrc','').startswith('10.45.0.'):
        raise RuntimeError('No 5G user plane route')
    run(u,f'ping -n -I {dev} -c 4 -W 2 {UPF}')
    return route['prefsrc']

def link(u,g):
    recent=run(g,"sudo -n docker logs --since 180s oranlab-open5gs-5gc 2>&1 | grep 'src/upf/context.c:498' | grep -oE 'IPv4\\[10[.]45[.]0[.][0-9]+\\]' | sort -u")
    if not re.fullmatch(r'IPv4\[10\.45\.0\.[0-9]+\]',recent):raise RuntimeError('No unique new UPF address in last 3 min')
    ip=str(ipaddress.ip_address(recent[5:-1]))
    if ip in ('10.45.0.0',UPF):raise RuntimeError('Bad address')
    dev=module(u)
    info=json.loads(run(u,f'ip -j -4 a show dev {dev}'))[0]
    if info['operstate']!='UP':raise RuntimeError('Module not connected')
    old=[x['local'] for x in info['addr_info'] if x['prefixlen']==32 and x['local'].startswith('10.45.0.')]
    if len(old)>1 or len(old)!=len(info['addr_info']):raise RuntimeError('Unexpected ECM address')
    routes=json.loads(run(u,'ip -j -4 route show exact 10.45.0.1/32'))
    if routes and (len(routes)!=1 or routes[0].get('dev')!=dev or routes[0].get('prefsrc') not in old or routes[0].get('gateway')):
        raise RuntimeError('Conflicting UPF route')
    if ip in old and routes:return probe(u)
    if ip not in old:run(u,f'sudo -n ip addr add {ip}/32 dev {dev}')
    try:
        run(u,f'sudo -n ip route replace {UPF}/32 dev {dev} src {ip} scope link')
        if probe(u)!=ip:raise RuntimeError('Unexpected PDU IP')
    except Exception:
        if routes:run(u,f'sudo -n ip route replace {UPF}/32 dev {dev} src {old[0]} scope link')
        else:run(u,f'sudo -n ip route del {UPF}/32 dev {dev} src {ip} || true')
        if ip not in old:run(u,f'sudo -n ip addr del {ip}/32 dev {dev}')
        raise
    if old and old[0]!=ip:run(u,f'sudo -n ip addr del {old[0]}/32 dev {dev}')
    return ip

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode',choices=('status','radio','link','edge','prepare','replay','shadow','mock','check'))
    p.add_argument('--episode',type=int,choices=(15,17,24),default=15)
    p.add_argument('--run')
    args=p.parse_args()
    name='cgxi_'+time.strftime('%Y%m%d_%H%M%S')
    with connect('ue') as u,connect('gnb') as g:
        def ue(cmd):
            print(run(u,f'umask 077; cd {C6} && '+cmd))
        if args.mode=='status':
            print(run(g,'date -Iseconds; ip -br -4 a show dev ogstun; pgrep -x nr-softmodem || true; ss -lnt "sport = :22709"'))
            ue(f'ip -br -4 a show dev {module(u)}; ip -4 route get {UPF}; ip -4 route get 192.168.6.7; systemctl --user is-active cgxi-c6-act.scope || true')
            return
        if args.mode=='radio':
            print('radio',name,flush=True)
            print(run(g,f'''set -eu; umask 077; cd {RADIO}
test ! -e private/{name}
if pgrep -x nr-softmodem; then echo "Radio in use" >&2; exit 1; fi
ip link show enp5s0f0np0 | grep -q 'mtu 9000'
nohup setsid sudo -n python3 scripts/radio_session.py gnb {name} --seconds 1800 {FLAGS} </dev/null > private/{name}-launch.log 2>&1 &
for n in $(seq 1 40); do
 if sudo -n grep -q 'Received NGSetupResponse' private/{name}/radio.log 2>/dev/null; then
  sudo -n sha256sum private/{name}/run.conf | grep '^{BASELINE} ' && exit 0
  sudo -n kill -TERM "$(sudo -n cat private/{name}/supervisor.pid)"
  exit 1
 fi
 sleep 1
done
echo "Check private/{name}-launch.log" >&2; exit 1'''))
            return
        if args.mode=='link':return print(link(u,g))
        if args.mode=='prepare':return ue(f'python3 -B {UE}/prepare_live.py')
        if args.mode=='mock':
            if not re.fullmatch('[a-zA-Z0-9_-]+',args.run or ''):p.error('provide --run NAME')
            return ue(f'python3 -B {UE}/mock_return.py {args.run} --whole')
        ip=probe(u)
        if args.mode=='edge':
            print('edge',name,flush=True)
            print(run(g,f'''set -eu; cd {EDGE}; umask 077
test ! -e runs/{name}.log
test -z "$(ss -H -lnt 'sport = :22709')"
nohup setsid bash edge.sh --peer {ip} --seconds 1800 </dev/null > runs/{name}.log 2>&1 &
echo $! >runs/{name}.pid
for n in $(seq 1 60); do
 if grep '^READY' runs/{name}.log; then exit 0; fi
 kill -0 "$(cat runs/{name}.pid)" || break
 sleep 1
done
tail -10 runs/{name}.log >&2; exit 1'''))
            return
        if args.mode=='replay':
            n=args.episode
            ref={15:'x4macq0a',17:'je6e3ftd',24:'z_eg7qbr'}[n]
            name+=f'_{n}'
            print('run',name,flush=True)
            return ue(f'CGXI_CODEC=h264rgb CGXI_CRF=20 ./act_experiment/.env/bin/python -Bu {UE}/replay.py --host {UPF} --bind {ip} --episode .isaacsim-local/real-data/nailong_20261218_DjUklKPy/run{n} --reference .isaacsim-local/check/act40.{ref}/predictions.jsonl --out {UE}/runs/{name} --prime')
        if args.mode=='shadow':return ue(f'python3 -B {UE}/camera_shadow.py --steps 120')
        if not run(u,'ip -4 route get 192.168.6.7').startswith('192.168.6.7 dev enp5s0 src 192.168.6.10 '):
            raise RuntimeError('C6 not directly connected')
        out=run(u,f'cd {C6} && python3 -B {UE}/run.py check')
        print(out,flush=True)
        job=out.split('ACT_JOB ')[1].splitlines()[0]
        if not re.fullmatch(re.escape(C6)+r'/\.isaacsim-local/check/act40\.[\w-]+',job):raise ValueError(job)
        report=json.loads(run(u,f'for i in $(seq 1 60); do if test -s {job}/result.json; then cat {job}/result.json; exit 0; fi; sleep 1; done; exit 1'))
        print(report)
        if report.get('outcome')!='check_complete':raise RuntimeError('C6 check not passed')

if __name__=='__main__':main()
