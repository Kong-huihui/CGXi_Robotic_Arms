"""Deploy the isolated C6 trial over known management SSH sessions, never send commands to a robot."""
import argparse, sys, io, hashlib, os
from pathlib import Path
from datetime import datetime, timezone, timedelta
import paramiko
from cryptography import x509
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import serialization as ser, hashes
from cryptography.hazmat.primitives.asymmetric import ec

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import remote_ops
C6='/home/kong/Desktop/CGxi'
UE=C6+'/calibration/c6_ros2/act_5g'
EDGE='/home/yuzhuo/fix_oran/cgxi_5g'
def connect(role):
    u,h,p,t=remote_ops._entries()[role]
    c=paramiko.SSHClient()
    c.load_system_host_keys()
    c.connect(h,port=t,username=u,password=p,look_for_keys=False,allow_agent=False,timeout=8)
    return c

def run(c,s):
    _,o,e=c.exec_command(s,timeout=180)
    out,err=o.read().decode(),e.read().decode()
    if o.channel.recv_exit_status(): raise RuntimeError(err[-1600:] or out[-600:])
    return out.strip()

def put(s,path,data):
    tmp=path+'.stage-'+os.urandom(6).hex()
    s.putfo(io.BytesIO(data),tmp,file_size=len(data))
    s.chmod(tmp,0o600)
    s.posix_rename(tmp,path)

def certs():
    # Dedicated private CA for this single pair. Never store its signing key.
    now=datetime.now(timezone.utc)
    def issue(name,signer=None):
        key=ec.generate_private_key(ec.SECP256R1())
        subject=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,name)])
        cert=(x509.CertificateBuilder().subject_name(subject)
            .issuer_name(signer[1].subject if signer else subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now-timedelta(hours=1)).not_valid_after(now+timedelta(days=90))
            .add_extension(x509.BasicConstraints(ca=not signer,path_length=None),True)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]),False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()),False))
        if signer:
            eku=x509.ExtendedKeyUsageOID.SERVER_AUTH if name=='edge.cgxi.test' else x509.ExtendedKeyUsageOID.CLIENT_AUTH
            cert=cert.add_extension(x509.ExtendedKeyUsage([eku]),False).add_extension(
                 x509.AuthorityKeyIdentifier.from_issuer_public_key(signer[0].public_key()),False)
        else:
            cert=cert.add_extension(x509.KeyUsage(True,False,False,False,False,True,True,False,False),True)
        return key,cert.sign(signer[0] if signer else key,hashes.SHA256())
    ca=issue('cgxi-lab')
    for name in ('terminal.cgxi.test','edge.cgxi.test'):
        k,crt=issue(name,ca)
        yield ca[1].public_bytes(ser.Encoding.PEM), crt.public_bytes(ser.Encoding.PEM)+k.private_bytes(
            ser.Encoding.PEM,ser.PrivateFormat.PKCS8,ser.NoEncryption())

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--init',action='store_true',help='Create shared trust and stage verified C6 weights')
    ap.add_argument('--rotate',action='store_true',help='Replace expired pair certificates while stopped')
    args=ap.parse_args()
    with connect('ue') as u, connect('gnb') as g, u.open_sftp() as su,g.open_sftp() as sg:
        targets=[(u,su,UE),(g,sg,EDGE)]
        for c,s,d in targets:
            run(c,f'umask 077; mkdir -p {d}/runs')
            if run(c,f'test -e {d}/.gitignore && echo yes || echo no')=='no':
                put(s,d+'/.gitignore',b'*.pem\nruns/\nmodel/\n*.safetensors\n__pycache__/\n')
        if args.init:
            run(g,f'umask 077; mkdir -p {EDGE}/model')
            for orig,dst in [('.isaacsim-local/check/c6_act_real30_20261218/pretrained_model/'+n,'model/'+n)
                    for n in ('model.safetensors','config.json')]+[('act_experiment/c6_real/continuous109/end109.safetensors','end109.safetensors')]:
                b=io.BytesIO()
                su.getfo(C6+'/'+orig,b)
                data=b.getvalue()
                sha=hashlib.sha256(data).hexdigest()
                print(dst,len(data),sha,flush=True)
                put(sg,EDGE+'/'+dst,data)
                if run(g,'sha256sum '+EDGE+'/'+dst).split()[0]!=sha: raise ValueError(dst)
        if args.rotate or (args.init and all(run(c,f'test -e {d}/pair.pem && echo yes || echo no')=='no' for c,s,d in targets)):
            for (_,s,d),(ca,pair) in zip(targets,certs()):
                put(s,d+'/ca.pem',ca)
                put(s,d+'/pair.pem',pair)
        for c,s,d in targets:
            run(c,f'test -s {d}/pair.pem && test -s {d}/ca.pem')
            for p in HERE.iterdir():
                if p.suffix not in ('.py','.sh') or p.name in ('deploy.py','lab.py'):continue
                if (d==UE and p.name in ('edge_model.py','server.py','edge.sh')) or (
                    d==EDGE and p.name not in ('server.py','wire.py','edge_model.py','edge.sh')):continue
                put(s,d+'/'+p.name,p.read_bytes().replace(b'\r\n',b'\n'))
            print('installed',d)
if __name__=='__main__':main()
