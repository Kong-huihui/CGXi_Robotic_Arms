"""Bounded UPF-only receive-buffer experiment, default read-only.

Run on own gNB host. The only production mutation supported is SO_RCVBUFFORCE
on PID3162's existing UDP127.0.0.7:2152 socket, or exact getter-value restore.
No sysctl, recv/send, process pause, ptrace attach, namespace change or fallback.
pidfd_getfd denial is a terminal failure. --self-test uses only a fresh child UDP
socket on an ephemeral localhost port and never looks up the production UPF.

Linux references: man7.org/linux/man-pages/man2/pidfd_getfd.2.html
                 man7.org/linux/man-pages/man7/socket.7.html
"""
from pathlib import Path
import argparse,contextlib,ctypes,errno,json,os,platform,re,socket,stat,subprocess,sys,time

PID=3162
CONTAINER='oranlab-open5gs-5gc'
EXE='/opt/open5gs/bin/open5gs-upfd'
ENDPOINT=('127.0.0.7',2152)
ROOT=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
REQUEST=4*1024*1024
EFFECTIVE=2*REQUEST
ORIGINAL=212992
SO_RCVBUFFORCE=33
SO_DOMAIN=39
SO_PROTOCOL=38

def require(ok,message):
    if not ok:raise RuntimeError(message)

def pid_start(pid):
    return int((Path('/proc')/str(pid)/'stat').read_text().rsplit(')',1)[1].split()[19])

def netns(pid):return os.readlink('/proc/'+str(pid)+'/ns/net')

def duplicate_pid_fd(pid,target_fd):
    require(platform.system()=='Linux' and platform.machine()=='x86_64','Verified syscall438 mapping is Linux x86_64 only')
    pidfd=os.pidfd_open(pid,0)
    try:
        libc=ctypes.CDLL(None,use_errno=True);libc.syscall.restype=ctypes.c_long
        fd=libc.syscall(ctypes.c_long(438),ctypes.c_int(pidfd),ctypes.c_int(target_fd),ctypes.c_uint(0))
        if fd<0:
            code=ctypes.get_errno()
            raise OSError(code,'pidfd_getfd failed: '+os.strerror(code)+'; no bypass/fallback attempted')
        return int(fd)
    finally:os.close(pidfd)

def docker_identity():
    template='{"id":{{json .Id}},"name":{{json .Name}},"init_pid":{{json .State.Pid}},"running":{{json .State.Running}},"network_mode":{{json .HostConfig.NetworkMode}}}'
    p=subprocess.run(['docker','inspect','--format',template,CONTAINER],text=True,capture_output=True,timeout=10)
    require(p.returncode==0,'Cannot verify named Docker container: '+p.stderr.strip())
    d=json.loads(p.stdout)
    require(d['name']=='/'+CONTAINER and d['running'] is True,'Named Docker container is not running')
    require(d['network_mode']=='host','Container is not in host network mode')
    require(re.fullmatch('[0-9a-f]{64}',d['id']) is not None,'Unexpected Docker container ID')
    return d

def udp_rows(pid,endpoint):
    expected_ip=socket.inet_aton(endpoint[0])[::-1].hex().upper()
    expected=expected_ip+':'+format(endpoint[1],'04X')
    rows=[]
    for line in (Path('/proc')/str(pid)/'net/udp').read_text().splitlines()[1:]:
        f=line.split()
        if len(f)>=13 and f[1]==expected:
            require(f[2]=='00000000:0000' and f[3]=='07','Expected unconnected UDP socket state changed')
            tx,rx=(int(x,16) for x in f[4].split(':'))
            rows.append({'inode':int(f[9]),'local':list(endpoint),'tx_queue_bytes':tx,'rx_queue_bytes':rx,'drops':int(f[-1])})
    require(len(rows)==1,'Expected exactly one UDP endpoint row; found '+str(len(rows)))
    return rows[0]

def identity_keys(d):
    return {k:d[k] for k in ['pid','start_ticks','exe','cwd','container_id','container_init_pid',
            'container_init_start_ticks','cgroup','netns','pidns','fd','inode','local']}

def assert_same_identity(before,after):
    require(identity_keys(before)==identity_keys(after),'Process/container/socket identity changed; refuse mutation or restore')

def inspect_upf():
    require(os.geteuid()==0,'Requires root for reliable read-only process and pidfd access')
    proc=Path('/proc')/str(PID);start=pid_start(PID)
    exe=os.readlink(proc/'exe')
    require(exe==EXE,'UPF PID/executable mismatch')
    docker=docker_identity();init=int(docker['init_pid'])
    require(init>1,'Invalid container init PID')
    cgroup=(proc/'cgroup').read_text().strip()
    require(docker['id'] in cgroup,'UPF cgroup does not belong to the named Docker container')
    pidns=os.readlink(proc/'ns/pid')
    require(pidns==os.readlink('/proc/'+str(init)+'/ns/pid'),'UPF PID namespace differs from container init')
    hostnet=netns(1)
    require(netns('self')==hostnet and netns(PID)==hostnet and netns(init)==hostnet,'Helper/UPF/container must share host net namespace')
    exe_stat=os.stat(proc/'exe');root_stat=os.stat(proc/'root'/EXE.lstrip('/'))
    require((exe_stat.st_dev,exe_stat.st_ino)==(root_stat.st_dev,root_stat.st_ino),'Executable does not match file in container root')
    row=udp_rows(PID,ENDPOINT);expected='socket:['+str(row['inode'])+']';fds=[]
    for p in (proc/'fd').iterdir():
        try:
            if os.readlink(p)==expected:fds.append(int(p.name))
        except FileNotFoundError:pass
    require(len(fds)==1,'Endpoint must have exactly one owning FD in expected UPF')
    require(pid_start(PID)==start,'UPF process changed during inspection')
    return {'pid':PID,'start_ticks':start,'exe':exe,'cwd':os.readlink(proc/'cwd'),
            'container_id':docker['id'],'container_init_pid':init,'container_init_start_ticks':pid_start(init),
            'cgroup':cgroup,'netns':hostnet,'pidns':pidns,'fd':fds[0],**row,'unix':time.time()}

def check_duplicate(sock,identity):
    require(stat.S_ISSOCK(os.fstat(sock.fileno()).st_mode),'Duplicated FD is not a socket')
    require(os.fstat(sock.fileno()).st_ino==identity['inode'],'Duplicated FD inode does not match verified socket')
    require(sock.getsockopt(socket.SOL_SOCKET,SO_DOMAIN)==socket.AF_INET,'Expected IPv4 socket')
    require(sock.getsockopt(socket.SOL_SOCKET,socket.SO_TYPE)==socket.SOCK_DGRAM,'Expected UDP datagram socket')
    require(sock.getsockopt(socket.SOL_SOCKET,SO_PROTOCOL)==socket.IPPROTO_UDP,'Expected IPPROTO_UDP')
    require(tuple(sock.getsockname())==tuple(identity['local']),'Duplicated socket local endpoint changed')

@contextlib.contextmanager
def verified_upf_socket(expected=None):
    before=inspect_upf()
    if expected is not None:assert_same_identity(expected,before)
    fd=duplicate_pid_fd(PID,before['fd'])
    try:sock=socket.socket(fileno=fd)
    except BaseException:os.close(fd);raise
    try:
        check_duplicate(sock,before)
        assert_same_identity(before,inspect_upf())
        yield sock,before
    finally:sock.close() # Only our duplicate; never shutdown the production socket.

def effective(sock):return sock.getsockopt(socket.SOL_SOCKET,socket.SO_RCVBUF)

def set_effective(sock,value,force=True):
    require(value>=256 and value%2==0,'Cannot restore odd or too-small kernel getter value exactly')
    sock.setsockopt(socket.SOL_SOCKET,SO_RCVBUFFORCE if force else socket.SO_RCVBUF,value//2)
    got=effective(sock)
    require(got==value,'Kernel getter mismatch: wanted '+str(value)+', got '+str(got))
    return got

def write_state(path,data,new=False):
    target=path if new else path.with_name(path.name+'.tmp-'+str(os.getpid()))
    fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w') as f:
        json.dump(data,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
    if not new:os.replace(target,path) # Keep the prepared restore record intact until replacement.

def state_path(path):
    require(path is not None,'--state is required for apply/restore')
    path=path.resolve()
    require(path.is_relative_to(ROOT),'State file must be under the isolated own gNB workspace')
    require(path.parent.is_dir(),'State parent must already exist')
    return path

def production(args):
    if args.restore:
        path=state_path(args.state);saved=json.loads(path.read_text())
        require(saved['requested_bytes']==REQUEST and saved['expected_effective']==EFFECTIVE and saved['original_effective']==ORIGINAL,'Unrecognized saved buffer experiment')
        with verified_upf_socket(saved['identity']) as (sock,now):
            prior=effective(sock)
            require(prior in [ORIGINAL,EFFECTIVE],'Receive-buffer changed externally; refuse overwrite')
            assert_same_identity(saved['identity'],inspect_upf());check_duplicate(sock,now)
            if prior==EFFECTIVE:set_effective(sock,ORIGINAL)
            require(effective(sock)==ORIGINAL,'Exact original getter value not restored')
            assert_same_identity(saved['identity'],inspect_upf())
            saved.update(status='restored',restored_unix=time.time(),restore_before=prior,restore_after=effective(sock))
            write_state(path,saved)
            return {'status':'restored','before':prior,'after':ORIGINAL,'identity':now,'state':str(path)}
    with verified_upf_socket() as (sock,identity):
        before=effective(sock)
        report={'status':'read_only_plan','identity':identity,'original_effective':before,
                'requested_bytes':REQUEST,'expected_effective':EFFECTIVE,
                'getter_restore_request_bytes':before//2,'no_global_settings_changed':True,
                'restoration_scope':'SO_RCVBUF getter; Linux internal SOCK_RCVBUF_LOCK may remain set by setsockopt'}
        if not args.apply:return report
        require(before==ORIGINAL,'Baseline differs from verified212992; refuse changing externally tuned socket')
        path=state_path(args.state)
        report.update(status='prepared',prepared_unix=time.time())
        write_state(path,report,new=True) # Persist restoration target before any socket mutation.
        assert_same_identity(identity,inspect_upf());check_duplicate(sock,identity)
        try:
            set_effective(sock,EFFECTIVE)
            assert_same_identity(identity,inspect_upf())
            report.update(status='applied',applied_unix=time.time(),actual_effective=effective(sock),after=inspect_upf())
            write_state(path,report)
        except BaseException as exc:
            report.update(status='apply_failed',error=type(exc).__name__+': '+str(exc))
            try:
                # Never touch a new process/FD after restart/reuse. Old duplicate
                # cannot retarget a different socket even during this check.
                assert_same_identity(identity,inspect_upf());check_duplicate(sock,identity)
                if effective(sock)!=before:set_effective(sock,before)
                report['failure_restore_effective']=effective(sock)
            except BaseException as restore_error:
                report['failure_restore_error']=type(restore_error).__name__+': '+str(restore_error)
            write_state(path,report);raise
        return report

def self_test():
    # Only the child creates a fresh empty UDP socket; no packet send/receive.
    child=r'''import json,os,socket,sys
s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
s.bind(('127.0.0.1',0))
print(json.dumps({'pid':os.getpid(),'fd':s.fileno(),'inode':os.fstat(s.fileno()).st_ino,'local':s.getsockname(),'initial':s.getsockopt(socket.SOL_SOCKET,socket.SO_RCVBUF)}),flush=True)
sys.stdin.read()
print(json.dumps({'final':s.getsockopt(socket.SOL_SOCKET,socket.SO_RCVBUF)}),flush=True)
s.close()
'''
    p=subprocess.Popen([sys.executable,'-u','-c',child],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    result={'status':'self_test_started','production_socket_accessed':False}
    try:
        target=json.loads(p.stdout.readline());require(target['pid']==p.pid,'Child identity mismatch')
        target['start_ticks']=pid_start(p.pid)
        parsed=udp_rows(p.pid,tuple(target['local']))
        require(parsed['inode']==target['inode'],'Proc UDP endpoint/inode parser mismatch')
        require(os.readlink('/proc/'+str(p.pid)+'/fd/'+str(target['fd']))=='socket:['+str(target['inode'])+']','Proc FD/inode parser mismatch')
        fd=duplicate_pid_fd(p.pid,target['fd'])
        with socket.socket(fileno=fd) as sock:
            check_duplicate(sock,target);old=effective(sock)
            require(old==target['initial'],'Child and duplicate getters differ')
            set_effective(sock,131072,force=False)
            smaller=effective(sock)
            set_effective(sock,old,force=False)
            result.update(child=target,proc_udp_parser=parsed,small_request=65536,small_getter=smaller,ordinary_restored=effective(sock))
            try:
                set_effective(sock,EFFECTIVE)
                result['forced_getter']=effective(sock)
                set_effective(sock,old)
                result['forced_restored']=effective(sock)
            except OSError as exc:
                result['force_error']={'errno':exc.errno,'message':str(exc)}
                if effective(sock)!=old:set_effective(sock,old,force=False)
            require(effective(sock)==old,'Self-test restore failed')
            require(pid_start(p.pid)==target['start_ticks'],'Child restarted unexpectedly')
            # No syscall on a wrong socket: prove production identity guard rejects
            # every field change, including FD reuse, PID restart and Docker ID.
            fake={k:0 for k in ['pid','start_ticks','exe','cwd','container_id','container_init_pid','container_init_start_ticks','cgroup','netns','pidns','fd','inode','local']}
            rejected=[]
            for key in fake:
                wrong=dict(fake);wrong[key]=1
                try:assert_same_identity(fake,wrong)
                except RuntimeError:rejected.append(key)
            require(len(rejected)==len(fake),'Identity guard accepted a mismatch')
            result['identity_mismatch_rejections']=rejected
        p.stdin.close();final=json.loads(p.stdout.readline());p.wait(timeout=5)
        require(final['final']==target['initial'],'Child sees a changed final buffer')
        result.update(status='self_test_passed' if 'force_error' not in result else 'getter_restore_passed_force_unavailable',child_final=final['final'],child_exit=p.returncode)
        return result
    finally:
        if p.poll() is None:
            p.stdin.close();p.wait(timeout=5)

def main():
    p=argparse.ArgumentParser()
    actions=p.add_mutually_exclusive_group()
    actions.add_argument('--apply',action='store_true');actions.add_argument('--restore',action='store_true');actions.add_argument('--self-test',action='store_true')
    p.add_argument('--state',type=Path)
    args=p.parse_args()
    require(not args.self_test or args.state is None,'Self-test does not use production state files')
    try:result=self_test() if args.self_test else production(args)
    except BaseException as exc:
        print(json.dumps({'status':'failed','error':type(exc).__name__+': '+str(exc),'no_fallback_attempted':True}),flush=True)
        raise SystemExit(2)
    print(json.dumps(result,indent=2),flush=True)

if __name__=='__main__':main()
