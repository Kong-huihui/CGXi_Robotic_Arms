"""Tiny non-RF parser test in new idle supplier /tmp dir; original trees unchanged."""
from pathlib import Path
import sys,json,shlex,hashlib,time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import connect
local=Path(__file__).resolve().parent
files={'test_bearer_libconfig.c':local/'test_bearer_libconfig.c',
       'nr_pdcp_configuration.h':local/'bearer_config_source_gnb/openair2/LAYER2/nr_pdcp/nr_pdcp_configuration.h'}
c=connect('vendor_gnb')
try:
 si,so,se=c.exec_command('mktemp -d /tmp/own-bearer-config-test.XXXXXXXX',timeout=10)
 remote=so.read().decode().strip();assert so.channel.recv_exit_status()==0 and remote.startswith('/tmp/own-bearer-config-test.')
 sftp=c.open_sftp()
 for name,p in files.items():
  with sftp.open(remote+'/'+name,'wb') as f:f.write(p.read_bytes())
 command='cd '+shlex.quote(remote)+' && taskset -c 2 nice -n 10 cc -O0 -Wall -Wextra -Werror -fsanitize=address,undefined test_bearer_libconfig.c -lconfig -o test_bearer && ./test_bearer'
 si,so,se=c.exec_command(command,timeout=20)
 out=so.read().decode();err=se.read().decode();rc=so.channel.recv_exit_status()
 result={'remote_role':'vendor_gnb','temporary_directory':remote,'original_trees_unchanged':True,'radio_started':False,'exit':rc,'stdout':out,'stderr':err,'input_sha256':{n:hashlib.sha256(p.read_bytes()).hexdigest()for n,p in files.items()}}
 (local/'bearer_config_parser_test.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
 print(json.dumps(result))
finally:c.close()
