"""Apply the existing own-UE SDAP End-Marker fix to the reference comparison."""
from remote_ops import connect
import io
r='/home/yuzhuo/fix_oran/hardware_migration_20261113'
u='/home/kong/fix_oran/hardware_migration_20261113'
a=connect('gnb');b=connect('ue')
try:
 _,out,err=b.exec_command(f'git -C {u}/ran diff c89068c^ c89068c -- openair2/LAYER2/nr_pdcp/nr_pdcp_entity.c')
 patch=out.read();assert out.channel.recv_exit_status()==0,err.read().decode()
 assert patch and b'nr_pdcp_security_nea2.c' not in patch
 a.open_sftp().putfo(io.BytesIO(patch),r+'/patches/reference-ue-pdcp-compat.patch')
 _,out,err=a.exec_command(f'git -C {r}/reference-ue apply --check {r}/patches/reference-ue-pdcp-compat.patch && git -C {r}/reference-ue apply {r}/patches/reference-ue-pdcp-compat.patch')
 result=out.read();assert out.channel.recv_exit_status()==0,err.read().decode()
 print('Applied own UE c89068c PDCP compatibility; reference PHY/MAC unchanged')
finally:a.close();b.close()
