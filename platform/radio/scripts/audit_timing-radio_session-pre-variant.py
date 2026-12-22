"""One bounded radio launch, explicit hardware, no restart and no robot control."""
import argparse, hashlib, json, os, re, signal, subprocess, time, shutil, struct
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument('role',choices=['gnb','ue'])
p.add_argument('name')
p.add_argument('--seconds',type=int,default=180)
p.add_argument('--security',choices=['nea0','nea2'],default='nea2')
p.add_argument('--rxgain',type=int,default=30)
p.add_argument('--txgain',type=int,default=0)
p.add_argument('--driver',choices=['installed','rebuilt'],default='installed')
p.add_argument('--ue-control-reliable',action='store_true',help='Use bounded UE control state verification; own stack only until reference overlay is rebuilt')
p.add_argument('--ue-aligned-tx-layout',action='store_true',help='Paired UE TX coordinates, preserving desired advance and writer admission')
p.add_argument('--iq-diagnostics',action='store_true')
mlx5_options=p.add_mutually_exclusive_group()
mlx5_options.add_argument('--mlx5-safe',action='store_true')
mlx5_options.add_argument('--mlx5-no-cqe-comp',action='store_true',help='gNB only: disable RX CQE compression, preserving other mlx5 defaults')
p.add_argument('--packet-lead',type=int,default=64)
p.add_argument('--tx-backoff',type=int,default=36)
p.add_argument('--rx-shift',type=int,default=0)
p.add_argument('--rx-headroom',action='store_true')
p.add_argument('--rx-after-sync-shift',type=int,choices=range(5))
p.add_argument('--dl-min-mcs',type=int,default=0)
p.add_argument('--min-rxtxtime',type=int,choices=[6,8],default=6)
p.add_argument('--ue-reference',action='store_true')
p.add_argument('--gnb-reference',action='store_true')
p.add_argument('--reference-current-io',action='store_true',help='Reference stack with verified current-I/O adapter overlay; requires role reference, rebuilt driver and Haswell DPDK')
p.add_argument('--burst-tx',action='store_true')
p.add_argument('--cont-fo-comp',type=int,choices=[0,1],default=0)
p.add_argument('--ue-wide-cpus',action='store_true')
p.add_argument('--gnb-ru-cpus',action='store_true')
p.add_argument('--gnb-tpool-split',action='store_true',help='Owned gNB only: keep two workers, move second from CPU15 to CPU3')
p.add_argument('--force-dl-64qam',action='store_true')
p.add_argument('--tx-generation-diag',action='store_true')
p.add_argument('--poll-diag',action='store_true')
p.add_argument('--quiet-hotpath',action='store_true')
p.add_argument('--siso-copy-mode',choices=['off','rx-skip','tx-zero','both'],default='off')
p.add_argument('--rx-burst-limit',type=int,choices=[8,16,32,64],default=64)
p.add_argument('--dpdk-haswell',action='store_true')
p.add_argument('--oai-timing',action='store_true')
p.add_argument('--pcore-workers',action='store_true',help='UE:4 decoder workers on0,6,8,10; gNB:3 coding workers on2,6,14')
p.add_argument('--mac-lock-diag',action='store_true')
p.add_argument('--mac-rate-diag',action='store_true')
p.add_argument('--harq-link-diag',action='store_true',help='Sparse feedback-frame HARQ metadata; own stacks only')
p.add_argument('--ue-rx-generation-diag',action='store_true')
a=p.parse_args()
assert os.geteuid()==0 and re.fullmatch('[A-Za-z0-9_-]+',a.name)
assert 1<=a.seconds<=7200 and 0<=a.rxgain<=30 and 0<=a.txgain<=30
assert 26<=a.tx_backoff<=36
assert 0<=a.rx_shift<=4
assert 0<=a.dl_min_mcs<=20
if a.ue_control_reliable:
 assert a.role=='ue' and a.driver=='rebuilt' and not a.ue_reference and not a.cont_fo_comp
if a.ue_aligned_tx_layout: assert a.role=='ue' and a.ue_control_reliable
if a.harq_link_diag: assert not a.ue_reference and not a.gnb_reference
if a.pcore_workers: assert not a.ue_reference and not a.gnb_reference
if a.gnb_tpool_split: assert a.role=='gnb' and not a.pcore_workers and not a.gnb_reference, 'Split profile requires the owned two-worker gNB'
if a.mlx5_no_cqe_comp: assert a.role=='gnb', 'mlx5 CQE option only applies to gNB'
if a.reference_current_io:
 assert (a.gnb_reference and not a.ue_reference) if a.role=='gnb' else (a.ue_reference and not a.gnb_reference), 'Current-I/O overlay requires the matching reference role only'
 assert a.driver=='rebuilt' and a.dpdk_haswell, 'Current-I/O reference comparison requires --driver rebuilt --dpdk-haswell'
os.umask(0o077)
# Read-only Git provenance must not refresh a user's index as root with umask 077.
os.environ['GIT_OPTIONAL_LOCKS']='0'
root=Path(__file__).resolve().parents[1]
for x in Path('/proc').glob('[0-9]*'):
 try:
  if (x/'exe').resolve().name in ('nr-softmodem','nr-uesoftmodem'):
   raise RuntimeError('RF process already active; refusing overlapping launch')
 except (FileNotFoundError,PermissionError): pass
work=root/'private'/a.name
work.mkdir(exist_ok=False)
build=root/'ran/build-dpdkrf'
if a.ue_reference:
 assert a.role=='ue'
 build=root/'reference-ue-bin'
if a.gnb_reference:
 assert a.role=='gnb'
 build=root/'reference-gnb/build-reference'
loader_dir=build
if a.reference_current_io:
 loader_dir=root/'reference-current-io'/f'{a.role}-current-v1'/'loader'
 adapter=loader_dir/'liboai_dpdkrfdevif.so'
 alias=loader_dir/'liboai_device.so'
 expected_adapter_sha256={
  'gnb':'660c7664237e91d0762501941e5968c15a20f1aeb5b94b8d7350eaa4462ed22a',
  'ue':'1743127e566b660d8249b6c7012c8b012cdd4c0a4647bb60a11842f6b17de30f'}[a.role]
 assert adapter.is_file() and alias.is_symlink() and alias.resolve()==adapter.resolve(), 'Missing or unexpected verified overlay adapter/symlink'
 assert hashlib.sha256(adapter.read_bytes()).hexdigest()==expected_adapter_sha256, 'Reference current-I/O adapter hash differs from verified build'
 assert not (build/'libdpdkrf.so').exists() and not list(build.glob('librte_*.so*')), 'Reference build would override selected driver/DPDK libraries'
env=os.environ.copy()
if a.ue_control_reliable: env['DPDKRF_UE_CTRL_RELIABLE']='1'
if a.ue_aligned_tx_layout: env['DPDKRF_UE_ALIGNED_TX_LAYOUT']='1'
if a.harq_link_diag: env['OAI_HARQ_LINK_DIAG']='1'
if a.ue_rx_generation_diag:
 assert a.role=='ue'
 env['DPDKRF_UE_RX_GENERATION_DIAG']='1'
if a.mac_lock_diag:
 assert a.role=='gnb'
 env['OAI_MAC_LOCK_DIAG']='1'
if a.mac_rate_diag:
 assert a.role=='gnb'
 env['OAI_MAC_RATE_DIAG']='1'

driverdir=root/'deps/lib'
if a.driver=='rebuilt':
 driverdir=root/('driver-source/OAI_IF' if a.role=='gnb' else 'driver-source/dpdkrf_v4/linux_drv/OAI_IF')
env['LD_LIBRARY_PATH']=str(build)+':'+str(driverdir)+':'+str(root/'deps/lib')
if a.dpdk_haswell:
 new_dpdk=root/'deps-haswell/lib'
 assert (new_dpdk/'librte_eal.so.21').exists()
 env['LD_LIBRARY_PATH']=str(build)+':'+str(new_dpdk)+':'+str(driverdir)+':'+str(root/'deps/lib')
if a.role=='gnb':
 env['DPDKRF_RX_BURST_LIMIT']=str(a.rx_burst_limit)
 if a.poll_diag: env['DPDKRF_POLL_DIAG']='1'
 if a.quiet_hotpath: env['DPDKRF_QUIET_HOTPATH']='1'
env['DPDKRF_RX_CORE']='4'
if a.gnb_reference: env['DPDKRF_REFERENCE_SINGLE_QOS']='1'
assert 64<=a.packet_lead<=1024 and a.packet_lead%8==0
if a.role=='gnb': env['DPDKRF_PACKET_LEAD']=str(a.packet_lead)
if a.role=='gnb' and a.siso_copy_mode!='off': env['DPDKRF_GNB_SISO_COPY_MODE']=a.siso_copy_mode
if a.role=='ue': env['DPDKRF_RX_SHIFT']=str(a.rx_shift)
if a.role=='ue' and a.rx_after_sync_shift is not None:
 assert not a.rx_headroom and not a.cont_fo_comp
 env['DPDKRF_RX_AFTER_TUNE_SHIFT']=str(a.rx_after_sync_shift)
if a.role=='ue' and a.rx_headroom: env['DPDKRF_RX_HEADROOM']='1'
if a.iq_diagnostics: env['DPDKRF_IQ_DIAGNOSTICS']='1'
if a.role=='gnb' and a.tx_generation_diag: env['DPDKRF_TX_GENERATION_DIAG']='1'
env['DPDKRF_CTRL_CORE']='6' if a.role=='gnb' else '12'
env['DPDKRF_EAL_ARGS']=(
 '-l 2,4,6 --main-lcore 2 -a 0000:05:00.0 --file-prefix own-gnb --socket-mem 2048'
 if a.role=='gnb' else
 '-l 2,4,12 --main-lcore 2 -a 0000:06:00.0 -a 0000:06:00.1 --file-prefix own-ue --socket-mem 3072')
if a.dpdk_haswell: env['DPDKRF_EAL_ARGS']+=' --force-max-simd-bitwidth=256'
if a.mlx5_safe and a.role=='gnb':
 env['DPDKRF_EAL_ARGS']=env['DPDKRF_EAL_ARGS'].replace('0000:05:00.0','0000:05:00.0,txq_inline_max=0,txq_inline_mpw=0,txq_mpw_en=0,rx_vec_en=0,mprq_en=0,rxq_cqe_comp_en=0')
if a.mlx5_no_cqe_comp:
 assert env['DPDKRF_EAL_ARGS'].count('0000:05:00.0')==1
 env['DPDKRF_EAL_ARGS']=env['DPDKRF_EAL_ARGS'].replace('0000:05:00.0','0000:05:00.0,rxq_cqe_comp_en=0',1)
if a.role=='gnb':
 exe=build/'nr-softmodem'
 config=work/'run.conf'
 shutil.copyfile(root/'configs'/('gnb-273-'+a.security+'.conf'),config)
 text=config.read_text()
 if a.force_dl_64qam:
  assert 'min_rxtxtime = 6;' in text
  text=text.replace('min_rxtxtime = 6;', 'min_rxtxtime = 6;\n  force_256qam_off = 1;',1)
 assert text.count('min_rxtxtime = 6;')==1
 text=text.replace('min_rxtxtime = 6;',f'min_rxtxtime = {a.min_rxtxtime};',1)
 assert '#tx_amp_backoff_dB =30;' in text
 config.write_text(text.replace('#tx_amp_backoff_dB =30;',f'tx_amp_backoff_dB = {a.tx_backoff};'))
 text=config.read_text()
 assert '  ul_max_mcs' in text
 config.write_text(text.replace('  ul_max_mcs',f'  dl_min_mcs = {a.dl_min_mcs};\n  ul_max_mcs',1))
 if a.gnb_ru_cpus:
  text=config.read_text()
  assert 'ru_thread_core = 8;' in text
  config.write_text(text.replace('ru_thread_core = 8;', 'ru_thread_core = 8;\nnum_tp_cores = 2;\ntp_cores = [2,6];',1))
 args=['-O',str(config),
       '--thread-pool',('2,6,14' if a.pcore_workers else ('14,3' if a.gnb_tpool_split else '14,15'))]
 cpus='8-15'
else:
 exe=build/'nr-uesoftmodem'
 config=Path('/opt/oranlab/private/nrue-ota.conf')
 args=['-O','/opt/oranlab/private/nrue-ota.conf','-C','3349380000','-r','273',
       '--numerology','1','--band','78','--ssb','1488',
       '--ue-rxgain',str(a.rxgain),'--ue-txgain',str(a.txgain),'--ue-fo-compensation',
       '--ue-nb-ant-tx','1','--ue-nb-ant-rx','1','--num-ul-actors','2','--num-dl-actors','4',
       '--thread-pool',('0,6,8,10' if a.pcore_workers else ('6,8,10' if a.ue_wide_cpus else '8,10')),'--uecap_file',str(root/'ran/targets/PROJECTS/GENERIC-NR-5GC/CONF/uecap_ports1.xml')]
 cpus='0-1,6-11' if a.pcore_workers else '6-11'
if a.oai_timing:
 assert a.role=='gnb'
 args+=['-q']
if not a.burst_tx: args+=['--continuous-tx']
if a.role=='ue' and a.cont_fo_comp: args+=['--cont-fo-comp',str(a.cont_fo_comp)]
args+=['--loader.oai_device.shlibpath',str(loader_dir)]
command=['taskset','-c',cpus,str(exe),*args]
manifest={'role':a.role,'command':command,'env':{k:v for k,v in env.items() if k.startswith('DPDKRF') or k.startswith('OAI_MAC_') or k.startswith('OAI_HARQ_') or k=='LD_LIBRARY_PATH'},
 'experiment_options':{'gnb_tpool_split':a.gnb_tpool_split,'mlx5_no_cqe_comp':a.mlx5_no_cqe_comp,'mlx5_safe':a.mlx5_safe,'reference_current_io':a.reference_current_io},
 'started_unix':time.time(),'maximum_seconds':a.seconds,'source_head':subprocess.check_output(['git','-C',str(root/'ran'),'rev-parse','HEAD'],text=True).strip(),
 'source_status':subprocess.check_output(['git','-C',str(root/'ran'),'status','--porcelain'],text=True),
 'files':{str(x):hashlib.sha256(x.read_bytes()).hexdigest() for x in [exe,loader_dir/'liboai_dpdkrfdevif.so',driverdir/'libdpdkrf.so',config]}}
if a.reference_current_io:
 assert manifest['files'][str(adapter)]==expected_adapter_sha256, 'Overlay changed during launch preparation'
 manifest['radio_loader']={'mode':'reference-current-io','directory':str(loader_dir),
  'adapter':str(adapter),'adapter_sha256':expected_adapter_sha256,'alias':str(alias),
  'reference_library_directory':str(build),'driver_directory':str(driverdir),
  'reference_original_adapter':str(build/'liboai_dpdkrfdevif.so'),
  'reference_original_adapter_sha256':hashlib.sha256((build/'liboai_dpdkrfdevif.so').read_bytes()).hexdigest()}
cache=build/'CMakeCache.txt'
if cache.exists():
 manifest['build_settings']=[line for line in cache.read_text().splitlines() if line.startswith(('NRUE_RX_TO_TX_SLOTS:','AVX512:','CMAKE_C_FLAGS:','CMAKE_CXX_FLAGS:'))]
if a.ue_reference:
 manifest['source_head']=json.loads((build/'source_manifest.json').read_text())['source_head']
 manifest['source_status']='reference build; see reference_source_manifest'
 manifest['reference_source_manifest']=json.loads((build/'source_manifest.json').read_text())
if a.gnb_reference:
 manifest['source_head']=subprocess.check_output(['git','-C',str(root/'reference-gnb'),'rev-parse','HEAD'],text=True).strip()
 manifest['source_status']=subprocess.check_output(['git','-C',str(root/'reference-gnb'),'status','--porcelain'],text=True)
 manifest['reference_source_manifest']=json.loads((root/'evidence/reference-gnb-source-manifest.json').read_text())
(work/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
stop=False
def stopping(*unused):
 global stop
 stop=True
signal.signal(signal.SIGTERM,stopping)
signal.signal(signal.SIGINT,stopping)
proc=None
start=time.monotonic()
rt_budget=Path('/proc/sys/kernel/sched_rt_runtime_us')
old_rt=rt_budget.read_text()
governors={}
for cpu in (range(2,16) if a.role=='gnb' else ((0,1,2,3,4,6,7,8,9,10,11,12) if a.pcore_workers else (2,4,6,7,8,9,10,11,12))):
 g=Path('/sys/devices/system/cpu')/f'cpu{cpu}/cpufreq/scaling_governor'
 if g.exists(): governors[g]=g.read_text()
qos_fd=None
try:
 rt_budget.write_text('-1\n')
 for g in governors: g.write_text('performance\n')
 if Path('/dev/cpu_dma_latency').exists():
  qos_fd=os.open('/dev/cpu_dma_latency',os.O_RDWR)
  os.write(qos_fd,struct.pack('i',0))
 (work/'runtime_tuning.json').write_text(json.dumps({'rt_budget_before':old_rt.strip(),'rt_budget_during':-1,'governors_before':{str(k):v.strip() for k,v in governors.items()}},indent=2)+'\n')
 with (work/'radio.log').open('w') as out:
  proc=subprocess.Popen(command,cwd=work,env=env,stdout=out,stderr=subprocess.STDOUT,start_new_session=True)
  (work/'radio.pid').write_text(str(proc.pid))
  (work/'supervisor.pid').write_text(str(os.getpid()))
  recorded=False
  rx_thread_pinned=False
  while proc.poll() is None and not stop and time.monotonic()-start<a.seconds:
   if a.role=='ue' and (a.ue_wide_cpus or a.pcore_workers) and not rx_thread_pinned:
    for task in (Path('/proc')/str(proc.pid)/'task').iterdir():
     try:
      if (task/'comm').read_text().strip()=='UEthread_0':
       tid=int(task.name)
       before=sorted(os.sched_getaffinity(tid))
       os.sched_setaffinity(tid,{3})
       (work/'rx_thread_pin.json').write_text(json.dumps({'pid':proc.pid,'tid':tid,'before':before,'after':[3],'profile':('UE Tpool0,6,8,10; RX3' if a.pcore_workers else 'UE Tpool6,8,10; RX3')},indent=2)+'\n')
       rx_thread_pinned=True
     except (FileNotFoundError,ProcessLookupError): pass
   if not recorded and time.monotonic()-start>12:
    maps=Path('/proc')/str(proc.pid)/'maps'
    libraries=sorted(set(line.split()[-1] for line in maps.read_text().splitlines() if '/' in line and any(z in line for z in ('dpdkrf','librte_','libmlx5','libibverbs','libldpc','libdfts'))))
    manifest['mapped_libraries']={f:hashlib.sha256(Path(f).read_bytes()).hexdigest() for f in libraries if Path(f).is_file()}
    (work/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    recorded=True
   time.sleep(.5)
finally:
 if proc and proc.poll() is None:
  for sig,delay in [(signal.SIGINT,8),(signal.SIGTERM,3),(signal.SIGKILL,3)]:
   try:
    os.killpg(proc.pid,sig)
    proc.wait(timeout=delay)
    break
   except ProcessLookupError: break
   except subprocess.TimeoutExpired: pass
 rt_budget.write_text(old_rt)
 for g,value in governors.items(): g.write_text(value)
 if qos_fd is not None: os.close(qos_fd)
 result={'exit':proc.returncode if proc else None,'elapsed':time.monotonic()-start,'external_stop':stop,'no_restart':True}
 (work/'session.json').write_text(json.dumps(result,indent=2)+'\n')
 print(json.dumps(result),flush=True)
