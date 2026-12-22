"""Record the exact reviewed local channel integration version; no network."""
from pathlib import Path
import hashlib,json,time,sys
BASE=Path(__file__).resolve().parent;ROOT=BASE.parents[1];sys.path.insert(0,str(ROOT))
import rf_channel_plan
report={'status':'review_pass_no_blocking_finding','unix':time.time(),'RF_started':False,'remote_changes':False,
 'files':{n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in ['rf_channel_plan.py','radio_session.py','ue_software_fo.py','verify_ue_control.py']},
 'verified_values':rf_channel_plan.values(),'tests':'test_channel_integration.py: 6 test groups PASS',
 'evidence':['Four cached own/vendor gNB configurations transform only absoluteFrequencySSB and dl_absoluteFrequencyPointA numeric assignments, both+96.',
 '273PRB,30kHz,relativeSSB1488,1RX/1TX resources unchanged; actual UEargv tested by AST extraction, without importing/executing launcher.',
 'Plan binding includes helperSHA and rejects changed frequency/resource fields or provenance.',
 'Explicit new nominal accepts new hardware reply; rejects old nominal and49.14MHz under newplan. Offline historical default remains explicit legacy.',
 'rf_channel_plan.configure_gnb rejects duplicate or unexpected legacy anchors and explicit UL PointA; no assumption of silently equal UL anchor.',
 'Resync production patch has no nominal-frequency constant; new3350.82MHz fixtures pass exact-function ASan/UBSan.'],
 'limitations':['This independent review verifies arithmetic/configuration consistency, not RF emission compliance or measured EVM/ACLR.',
 'Official GSCN/bandwidth/raster confirmation is assigned to vendor audit.',
 'Both remote hosts must receive identical reviewed rf_channel_plan.py bytes; live manifest/actualcontrol gate must run before accepting the next trial.',
 'New channel is a frequency change; earlier throughput evidence remains historical and must not be relabelled as measured on new channel.']}
(BASE/'channel-plan-review.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8',newline='\n')
print(json.dumps({'status':report['status'],'report':'channel-plan-review.json','files':report['files']},indent=2))
