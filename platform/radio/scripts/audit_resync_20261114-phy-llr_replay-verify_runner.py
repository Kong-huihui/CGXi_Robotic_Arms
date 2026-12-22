"""Smoke the hash-gated public replay entry point against known synthetic TB."""
from pathlib import Path
import hashlib,json,shlex,sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[2]))
import remote_ops

scratch=json.loads((HERE/'scratch-build.json').read_text())['scratch']
expected=json.loads((HERE/'roundtrip-results.json').read_text())['fixtures'][0]['result']
record={'scope':'Supplier scratch; finalized synthetic nonzero input; no RF','scratch':scratch}
client=remote_ops.connect('vendor_gnb')
try:
    sftp=client.open_sftp()
    for leaf in ('run_replay.py','metadata.py','offline-registry.json'):
        sftp.put(str(HERE/leaf),scratch+'/'+leaf);sftp.chmod(scratch+'/'+leaf,0o600)
    sftp.close()
    script=r'''
import json,pathlib,hashlib,tempfile,sys,shutil
s=pathlib.Path(SCRATCH);sys.path.insert(0,str(s))
from run_replay import run
from metadata import segmentation,decoder_selector
expected=EXPECTED
d=pathlib.Path(tempfile.mkdtemp(prefix='runner-',dir=s));d.chmod(0o700)
raw=(s/'nonzero-own-19.llr16').read_bytes();(d/'test.llr16').write_bytes(raw);(d/'test.llr16').chmod(0o600)
C,K,Z,F=segmentation(118896,1);G=235872;rem=G//6%C;segments=[];off=0
for r in range(C):
 E=6*(G//(6*C)+(r>=C-rem));segments.append({'r':r,'E':E,'R':decoder_selector(E,1,Z),'llr_offset':off});off+=E
m={'format':'oai-llr-rv0-v1','record_id':'synthetic-nonzero','input_domain':'post_unscrambling_pre_deinterleave_int16_le',
 'mcs_table':0,'mcs':19,'target_code_rate_x10':5170,'first_rx':1,'rv':0,'clear_soft_history':True,'input_shift':0,
 'layers':1,'Qm':6,'decoder_return':0,'all_tasks_joined':True,'G':G,'A':118896,'BG':1,'C':C,'K':K,'Z':Z,'F':F,
 'nb_rb':273,'segments':segments,'first_rE2':C-rem,'llr_bytes':len(raw),'llr_sha256':hashlib.sha256(raw).hexdigest(),
 'llr_file':'test.llr16','online_decode_success':[True]*C,'online_processed_segments':C,
 'online_tb_crc_ok':True,'online_zero_pdu_rejected':False,'max_iterations':8,'tbslbrm':0,'synthetic':True}
p=d/'capture.json';p.write_text(json.dumps(m));p.chmod(0o600)
out={'tests':[]}
for name in ['own','vendor']:
 lib=next((s/(name+'_snapshot/ran')).rglob('libldpc.so'));adapter=s/('adapter-'+name)
 for mode in ['shared','independent']:
  result=run(p,s/'offline-registry.json',name,adapter,lib,mode)
  out['tests'].append({'name':name,'mode':mode,'passed':result['result']['accepted'] and result['result']['output_sha256']==expected['expected_output_sha256'],'result':result})
 # A wrong library identity must be rejected, not executed.
 reg=json.loads((s/'offline-registry.json').read_text());reg['adapters'][name]['library_sha256']='0'*64
 bad=d/('bad-'+name+'.json');bad.write_text(json.dumps(reg))
 try:run(p,bad,name,adapter,lib);rejected=False
 except ValueError as e:rejected='hash mismatch' in str(e)
 out['tests'].append({'name':name,'mode':'wrong_library_hash','passed':rejected})
 m['rv']=2;p.write_text(json.dumps(m))
 try:run(p,s/'offline-registry.json',name,adapter,lib);rejected=False
 except ValueError as e:rejected='HARQ history' in str(e)
 out['tests'].append({'name':name,'mode':'retransmission','passed':rejected})
 m['rv']=0;p.write_text(json.dumps(m))
out['all_passed']=len(out['tests'])==8 and all(x['passed'] for x in out['tests'])
print(json.dumps(out))
'''.replace('SCRATCH',repr(scratch)).replace('EXPECTED',repr(expected))
    _,stdout,stderr=client.exec_command('nice -n 19 taskset -c 0 python3 -c '+shlex.quote(script),timeout=75)
    raw=stdout.read().decode();record['exit']=stdout.channel.recv_exit_status();record['stderr']=stderr.read().decode()
    if record['exit']==0:record.update(json.loads(raw))
    else:record['stdout']=raw
finally:
    client.close();(HERE/'runner-test-results.json').write_text(json.dumps(record,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'exit':record.get('exit'),'passed':record.get('all_passed'),'test_count':len(record.get('tests',[])),
                 'stderr':record.get('stderr'),'failures':[x for x in record.get('tests',[]) if not x['passed']]}))
