"""Management host only. Reuse the laboratory SSH inventory; never transfer credentials to Git."""
from pathlib import Path
import argparse, hashlib, sys, os
here=Path(__file__).resolve().parent
sys.path.append(str(here.parents[1]/'platform/management'))
import remote_ops
sys.path.insert(0,str(here.parents[1]/'platform/management/cgxi_5g'))
from deploy import connect,run,put,certs
UE='/home/kong/Desktop/CGxi/fast_rua_c6/rua5g'
EDGE='/home/data/yuzhuo/CGxi/rua/accelerate/rua5g'
def main():
    p=argparse.ArgumentParser()
    p.add_argument('--new-pair',action='store_true',help='Only with both relays stopped, issue 90-day mutual TLS certificates')
    a=p.parse_args()
    pair=list(certs()) if a.new_pair else None
    for i,(role,folder) in enumerate([('ue',UE),('gnb',EDGE)]):
        with connect(role) as c,c.open_sftp() as s:
            run(c,f'umask 077; mkdir -p {folder}/runs')
            put(s,folder+'/.gitignore',(here/'.gitignore').read_bytes())
            if pair:
                for name,b in zip(('ca.pem','pair.pem'),pair[i]):put(s,folder+'/'+name,b)
            run(c,f'test -s {folder}/pair.pem && test -s {folder}/ca.pem')
            for f in sorted(here.glob('*.py')):
                if f.name in ('install.py','lab.py') or f.name.startswith('test_'):continue
                if i and f.name not in ('transport.py','audit_path.py'):continue
                b=f.read_bytes().replace(b'\r\n',b'\n')
                compile(b,f.name,'exec')
                out=folder+'/'+f.name
                put(s,out,b)
                if run(c,f'sha256sum {out}').split()[0]!=hashlib.sha256(b).hexdigest():
                    raise ValueError(f.name)
                print('verified',role,f.name)
            if not i and (here/'console5g.sh').exists():
                path=folder+'/console5g.sh'
                put(s,path,(here/'console5g.sh').read_bytes().replace(b'\r\n',b'\n'))
                s.chmod(path,0o700)
                run(c,f'mkdir -p -m 700 {folder}/isolation')
                dest=folder+'/isolation/bwrap'
                put(s,dest,(here/'isolation/bwrap').read_bytes().replace(b'\r\n',b'\n'))
                s.chmod(dest,0o700)
                run(c,f'bash -n {dest}')
                put(s,folder+'/launcher.c',(here/'launcher.c').read_bytes())
                run(c,f"""set -eu
cd {folder}
bin=../../RUA27B-5G控制台
tmp=$(mktemp ./.gui.XXXXXX)
trap 'rm -f "$tmp"' EXIT
cc -Wall -Werror -O2 launcher.c -o "$tmp"
chmod 700 "$tmp"
mv -fT "$tmp" "$bin" """)
            if (here/'README.md').exists():
                put(s,folder+'/README.md',(here/'README.md').read_bytes())
if __name__=='__main__':main()
