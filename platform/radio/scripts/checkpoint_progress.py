from pathlib import Path
import subprocess,json,hashlib,re,difflib
r=Path(__file__).resolve().parents[1]
ran=r/'ran'
def git(*args):
 return subprocess.check_output(['git','-c','safe.directory='+str(ran),'-C',str(ran),*args],text=True)
role='gnb' if 'yuzhuo' in r.parts else 'ue'
base='b147de6' if role=='gnb' else 'c89068c'
(r/'patches'/f'{role}-adapter.patch').write_text(git('diff',base,'--','radio'))
diag_paths=['executables','openair1','openair2','common/utils/nr/nr_harq_link_diag.h']
diagnostic_patch=git('diff',base,'--',*diag_paths)
# git diff omits untracked headers, although the built objects already use them.
harq_header='common/utils/nr/nr_harq_link_diag.h'
if (ran/harq_header).is_file() and not git('ls-files','--',harq_header).strip():
 diagnostic_patch+=''.join(difflib.unified_diff([], (ran/harq_header).read_text().splitlines(True),fromfile='/dev/null',tofile='b/'+harq_header))
(r/'patches'/f'{role}-diagnostics.patch').write_text(diagnostic_patch)
deadline_before=r/'backup'/f'{role}-oai_if.before-deadline.c'
if deadline_before.exists():
 driver_if=r/('driver-source/OAI_IF/oai_if.c' if role=='gnb' else 'driver-source/dpdkrf_v4/linux_drv/OAI_IF/oai_if.c')
 (r/'patches'/f'{role}-driver-deadline.patch').write_text(''.join(difflib.unified_diff(deadline_before.read_text().splitlines(True),driver_if.read_text().splitlines(True),fromfile='a/OAI_IF/oai_if.c',tofile='b/OAI_IF/oai_if.c')))
if role=='gnb':
 before=(r/'backup/dpdkrf_lib.before-seq64.c').read_text().replace('\r','').splitlines(True)
 after=(r/'driver-source/dpdkrf_lib.c').read_text().splitlines(True)
 (r/'patches/gnb-driver-transport.patch').write_text(''.join(difflib.unified_diff(before,after,fromfile='a/dpdkrf_lib.c',tofile='b/dpdkrf_lib.c')))
 before=(r/'backup/drv_if.before-retry.c').read_text().replace('\r','').splitlines(True)
 after=(r/'driver-source/drv_if.c').read_text().splitlines(True)
 (r/'patches/gnb-driver-control.patch').write_text(''.join(difflib.unified_diff(before,after,fromfile='a/drv_if.c',tofile='b/drv_if.c')))
if role=='ue' and (r/'backup/dpdkrf_lib.c.before-ue-rx-generation').exists():
 before=(r/'backup/dpdkrf_lib.c.before-ue-rx-generation').read_text().splitlines(True)
 after=(r/'driver-source/dpdkrf_v4/linux_drv/dpdkrf_lib.c').read_text().splitlines(True)
 (r/'patches/ue-driver-transport.patch').write_text(''.join(difflib.unified_diff(before,after,fromfile='a/dpdkrf_lib.c',tofile='b/dpdkrf_lib.c')))
if role=='ue' and (r/'backup/ue-control-before-reliable/driver-source/dpdkrf_v4/linux_drv/drv_if.c').exists():
 before=(r/'backup/ue-control-before-reliable/driver-source/dpdkrf_v4/linux_drv/drv_if.c').read_text().splitlines(True)
 after=(r/'driver-source/dpdkrf_v4/linux_drv/drv_if.c').read_text().splitlines(True)
 (r/'patches/ue-driver-control.patch').write_text(''.join(difflib.unified_diff(before,after,fromfile='a/drv_if.c',tofile='b/drv_if.c')))
records=[]
for name in ['attach07','attach08','iq09','iq10','iq11','attach12','mlx13','ctrl14','pad18','cqe19','attach24','attach41','sync42','gain43','scale44','scale45','sat46','head47','mcs48','rf49','reference51','reference52','lead53','reference54','reference55','reference56','lead58','library59','reference61','mlx62','burst63','cfo64','cpu65','decoder66','deadline67','pipeline68','rucpu69','avx70','ring71','fixedrx72','vendoramp73','exactvendor74','amp75','recovery76','rollback77','history78','binary79','iq80','baseline82','qam83','amp84','gen87','batch88','iq89','quiet90','banks91','quiet92','workers93','haswell94','mac95','gain96','gain97','rlc98','uerx99','pdcp100','rxzero101','clean102','quiet103','clean104','lead105','lead106','siso107','siso108','feedback109','multistream110','align111','matchedgain112','highergain113','both114','burst115','gtp116','timer117','buffer118','higher119','bbr120','floor121','refue122','bbp4123','cqe124','udp125','split126','ctrl127','ctrl128','paired129','pairoff130','pairon131','trace132','four133','backoff134','feedback135','pipeline136','worker137','worker138','stride139','cubic140','iter141','cap142','rx143','long144','cap145','cap146','long147','long148','quant149','quant150','own151','ref152','reuse153','reuse154','fixed155','software156','cubic157','software158','software159','fonocap160','own161','ref162','power163','cacheoff164','cacheon165','rlcoff166','rlcon167','cubic168','cap169','long170','ul171','pdcpctrl173','pdcp172','pdcp174']:
 d=r/'private'/name
 if not d.exists(): continue
 item={'name':name,'role':role}
 for f in ['manifest.json','session.json','runtime_tuning.json','rx_thread_pin.json','thread-tuning-pollrr.json','thread-tuning-wide.json','thread-tuning-pdcp6.json','thread-tuning-pdcp12.json','thread-tuning-rlc6.json','thread-tuning-uerxnormal.json','thread-tuning-gtp2.json','thread-tuning-timer6.json','upf-buffer.json','control-verification.json','pdcp-verification.json','reference-v2-verification.json','mbuf-reuse-verification.json','tx-zero-cache-verification.json','rlc-poll-verification.json']:
  if (d/f).exists(): item[f]=json.loads((d/f).read_text())
 if (d/'radio.log').exists():
  log=(d/'radio.log').read_text(errors='replace')
  item['radio_log_sha256']=hashlib.sha256((d/'radio.log').read_bytes()).hexdigest()
  item['counts']={k:len(re.findall(k,log)) for k in ['synch Failed','DIAG_SSB','rx frame type error','ctrl_recv_first','tx data is late','txaddr_offset']}
  item['signal_evidence']=[line for line in log.splitlines() if 'DIAG_SSB' in line or ('DIAG_FEP' in line and 'slot=0 ' in line) or ('TX_INPUT' in line and re.search(r'nonzero=[1-9]',line))][:18]
  item['link_statistics']=[line for line in log.splitlines() if any(k in line for k in ['dlsch_rounds','ulsch_rounds','MIGRATION_SSS','MIGRATION_PSS','DPDKRF_RX_SCALE','DPDKRF_TX_SCALE','DPDKRF_RX_HEADROOM'])][-250:]
  item['timing_evidence']=[line for line in log.splitlines() if any(k in line for k in ['DPDKRF_LLR_DIAG','DPDKRF_TX_MARGIN','Host RX-to-TX pipeline margin:','tx data is late','DPDKRF_TX_GENERATION','DPDKRF_POLL_DIAG','OAI_MAC_LOCK_DIAG','DPDKRF_UE_RX_GENERATION','DPDKRF_QUIET_HOTPATH_SUMMARY','OAI_MAC_RATE_DIAG'])]
 records.append(item)
(r/'evidence'/f'{role}-diagnostic-checkpoint.json').write_text(json.dumps(records,ensure_ascii=False,indent=2)+'\n')
if role=='gnb':
 probes=[]
 for name in ['driver15.log','driver16-vendor-dpdk.log','raw17.log','driver22-test22.log','lead23.log','va25.log','ofed26.log','meta27.log','ordering28.log','ctrlonly29.log','restart30.log','restart31.log','wc32.log','huge33.log','txmeta34.log','ofed36.log','restart37.log','after-reset38.log','power40.log']:
  p=r/'private'/name
  if not p.exists(): continue
  log=p.read_text(errors='replace')
  probes.append({'name':name,'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),
   'counts':{k:log.count(k) for k in ['CTRL_ACK','CTRL_RETRY','CTRL_TIMEOUT','RAW_TIMEOUT','rx frame type error','PROBE_COMPLETE']},
   'control_lines':[line for line in log.splitlines() if any(k in line for k in ['CTRL_','ctrl_recv:','RAW_','PROBE_COMPLETE','packet lead','TX_CONTROL','RF_RESTART_REQUEST'])]})
 (r/'evidence/driver-probe-checkpoint.json').write_text(json.dumps(probes,indent=2)+'\n')
print(role,'sanitized checkpoint records',len(records))
