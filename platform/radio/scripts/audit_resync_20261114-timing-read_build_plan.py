"""Own UE read-only Ninja plan/commands for root review, no source modification."""
import json
import fetch_sources as fetch
prefix=fetch.CODE[:fetch.CODE.index('def git(')]
code=prefix+r'''
import shlex
assert not radios and not supervisors,'RF_or_supervisor_present'
build=root/'build-dpdkrf'
def run(argv):
 p=subprocess.run(argv,cwd=build,capture_output=True,text=True,timeout=30)
 assert p.returncode==0,(argv,p.stderr)
 return p.stdout
all_commands=run(['ninja','-t','commands','nr-uesoftmodem']).splitlines()
compile=[];link=[]
for line in all_commands:
 args=shlex.split(line)
 if '-c' in args and str(root/'executables/nr-ue.c') in args:compile.append(line)
 if '-o' in args and args[args.index('-o')+1]=='nr-uesoftmodem':link.append(line)
assert len(compile)==len(link)==1
args=shlex.split(compile[0]);obj=args[args.index('-o')+1]
result={'read_only':True,'RF_started':False,'radio_processes':radios,'supervisors':supervisors,
        'build':str(build),'compile':compile[0],'link':link[0],'object':obj,
        'baseline_ninja_dry_run':run(['ninja','-n','-v','nr-uesoftmodem']),
        'object_query':run(['ninja','-t','query',obj]),
        'target_query':run(['ninja','-t','query','nr-uesoftmodem']),
        'cache_sha256':hashlib.sha256((build/'CMakeCache.txt').read_bytes()).hexdigest(),
        'ninja_sha256':hashlib.sha256((build/'build.ninja').read_bytes()).hexdigest()}
print(json.dumps(result),flush=True)
'''
c=fetch.remote_ops.connect('ue')
try:
 stdin,stdout,stderr=c.exec_command('sudo -n python3 -B -',timeout=60)
 stdin.write('ROOTPATH='+repr(fetch.ROOTS['ue'])+'\n'+code);stdin.flush();stdin.channel.shutdown_write()
 raw=stdout.read();rc=stdout.channel.recv_exit_status();assert rc==0,'readonly_build_plan_failed'
 d=json.loads(raw);(fetch.OUT/'ninja-readonly-plan.json').write_text(json.dumps(d,indent=2)+'\n',encoding='utf-8',newline='\n')
 print(json.dumps({'object':d['object'],'dry_run':d['baseline_ninja_dry_run'],'compile':d['compile'],'link_chars':len(d['link'])}))
finally:c.close()
