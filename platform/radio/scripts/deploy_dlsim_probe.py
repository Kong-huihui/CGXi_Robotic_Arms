"""Run the portable no-RF PHY simulator on the actual UE CPU."""
from remote_ops import connect
import hashlib,io,json
g='/home/yuzhuo/fix_oran/hardware_migration_20261113'
u='/home/kong/fix_oran/hardware_migration_20261113'
a=connect('gnb');b=connect('ue')
try:
 _,out,err=b.exec_command(f'mkdir -p {u}/private/dlsim60')
 assert out.channel.recv_exit_status()==0,err.read().decode()
 sa=a.open_sftp();sb=b.open_sftp()
 with sa.open(g+'/reference-gnb/build-reference/nr_dlsim','rb') as f: content=f.read()
 sb.putfo(io.BytesIO(content),u+'/private/dlsim60/nr_dlsim')
 sb.chmod(u+'/private/dlsim60/nr_dlsim',0o755)
 print('Copied no-RF PHY simulator',hashlib.sha256(content).hexdigest())
finally:a.close();b.close()
