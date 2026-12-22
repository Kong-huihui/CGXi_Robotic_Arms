"""Prepare independent three-launcher preview; no root-file writes or RF."""
from pathlib import Path
import difflib, hashlib, json
ROOT=Path(__file__).resolve().parents[1]
OUT=Path(__file__).with_name('ul_lower_band_preview')

def replace(text,old,new):
    assert text.count(old)==1,old
    return text.replace(old,new,1)

FUNCTIONS='''def ul_lower_band_config_fields(text, plan_name):
 # This is a local scheduler exclusion, not a change to the advertised BWP.
 from rf_channel_plan import validate_gnb
 plan=validate_gnb(text,plan_name)
 assert plan['prbs']==273 and plan['full_bwp_riv']==1099
 clean=re.sub(r'/\\*.*?\\*/|//[^\\n]*|#[^\\n]*','',text,flags=re.S)
 def integer(key):
  found=re.findall(r'\\b'+key+r'\\s*=\\s*([0-9]+)\\s*[,;]',clean)
  assert len(found)==1, 'Missing/duplicate reviewed PRACH setting: '+key
  return int(found[0])
 prach={key:integer(key) for key in ('prach_ConfigurationIndex','prach_msg1_FDM','prach_msg1_FrequencyStart','msg1_SubcarrierSpacing')}
 assert prach=={'prach_ConfigurationIndex':98,'prach_msg1_FDM':0,'prach_msg1_FrequencyStart':0,'msg1_SubcarrierSpacing':1}
 return prach

def configure_ul_lower_band_only(text, enabled, plan_name):
 if not enabled:return text
 assert enabled is True
 ul_lower_band_config_fields(text,plan_name)
 pattern=r'(?m)^([ \\t]*ul_prbblacklist[ \\t]*=[ \\t]*")([^"\\n]*)(")'
 matches=list(re.finditer(pattern,text))
 assert len(matches)==1 and matches[0][2]=='135,136,137,138', 'Unexpected original UL blacklist'
 replacement=','.join(str(x) for x in range(135,273))
 changed=re.sub(pattern,lambda m:m[1]+replacement+m[3],text,count=1)
 assert changed.replace('"'+replacement+'"','"135,136,137,138"',1)==text, 'Only the blacklist may change'
 return changed

def bind_ul_lower_band_only(manifest,config,enabled,plan_name):
 if not enabled:return
 assert enabled is True and manifest['role']=='gnb'
 assert manifest['command'].count('-O')==1 and manifest['command'][manifest['command'].index('-O')+1]==str(config)
 raw=config.read_bytes();prach=ul_lower_band_config_fields(raw.decode(),plan_name)
 found=re.findall(r'(?m)^[ \\t]*ul_prbblacklist[ \\t]*=[ \\t]*"([^"\\n]*)"',raw.decode())
 assert found==[','.join(str(x) for x in range(135,273))]
 sha=hashlib.sha256(raw).hexdigest()
 assert manifest['files'][str(config)]==sha, 'Config changed after manifest hashing'
 assert manifest['rf_channel_plan']['name']==plan_name and manifest['rf_channel_plan']['prbs']==273
 manifest['experiment_options']['ul_lower_band_only']=True
 manifest['ul_lower_band_diagnostic']={'schema':1,'profile':'273prb-block-135-through-272',
  'config_path':str(config),'config_sha256':sha,'blacklisted_prb_first':135,'blacklisted_prb_last':272,
  'blacklisted_prb_count':138,'unblocked_prb_first':0,'unblocked_prb_last':134,'prach':prach,
  'proof':'Exact config bound to process -O; allocation/CRC outcomes require actual runtime evidence',
  'unchanged':'RF plan, advertised full BWP, PRACH, MCS adaptation, HARQ/CRC and security settings'}

'''

def transform(name,t):
    if name in ('platform_control.py','run_link_trial.py'):
        t=replace(t,'from rf_channel_plan import NAME,NAMES\n','from rf_channel_plan import NAME,NAMES,values\n')
    if name in ('radio_session.py','platform_control.py'):
        line=next(x for x in t.splitlines(True) if x.startswith("p.add_argument('--dl-max-mcs',"))
        t=replace(t,line,line+"p.add_argument('--ul-lower-band-only',action='store_true',help='Diagnostic273PRB scheduler exclusion: allow UL0..134, retain full BWP/PRACH/HARQ')\n")
        anchor=next(x for x in t.splitlines(True) if x.startswith('if a.dl_max_mcs is not None:'))
        guard="if a.ul_lower_band_only:\n assert not a.gnb_reference and not a.ue_reference and not a.reference_current_io and values(a.rf_plan)['prbs']==273\n"
        if name=='radio_session.py':guard+=" assert a.role=='gnb'\n"
        t=replace(t,anchor,anchor+guard)
        if name=='radio_session.py':
            anchor="if a.role=='gnb':\n exe=build/'nr-softmodem'\n"
            t=replace(t,anchor,FUNCTIONS+anchor)
            anchor="  config.write_text(configure_pdcp_reordering(config.read_text(),a.pdcp_reordering_ms))\n"
            t=replace(t,anchor,anchor+" if a.ul_lower_band_only: config.write_text(configure_ul_lower_band_only(config.read_text(),True,a.rf_plan))\n")
            anchor="if capture_binding:\n manifest['prach_capture']=capture_binding\n"
            t=replace(t,anchor,"bind_ul_lower_band_only(manifest,config,a.ul_lower_band_only,a.rf_plan)\n"+anchor)
        else:
            anchor="   if role=='gnb' and a.dl_max_mcs is not None: command=command.replace(' > ',f' --dl-max-mcs {a.dl_max_mcs} > ',1)\n"
            t=replace(t,anchor,anchor+"   if role=='gnb' and a.ul_lower_band_only: command=command.replace(' > ',' --ul-lower-band-only > ',1)\n")
    else:
        line=next(x for x in t.splitlines(True) if x.startswith("p.add_argument('--ue-chest-freq',"))
        t=replace(t,line,line+"p.add_argument('--ul-lower-band-only',action='store_true',help='273PRB-only UL lower-half allocation diagnostic; leaves full BWP and real CRC intact')\n")
        anchor="if a.private_llr_capture:\n"
        t=replace(t,anchor,"if a.ul_lower_band_only: assert not a.gnb_reference and not a.reference_reliable_v2 and values(a.rf_plan)['prbs']==273\n"+anchor)
        anchor="if a.ue_chest_freq is not None:args+=['--ue-chest-freq',str(a.ue_chest_freq)]\n"
        t=replace(t,anchor,anchor+"if a.ul_lower_band_only:args+=['--ul-lower-band-only']\n")
    return t

def main():
    OUT.mkdir(exist_ok=True);patch=[]
    report={'scope':'Local independent preview only; does not depend on or include UL BLER preview. No SSH/RF/production changes.','files':{},'source_proof':{}}
    for name in ('radio_session.py','platform_control.py','run_link_trial.py'):
        old=(ROOT/name).read_text(encoding='utf8');new=transform(name,old);compile(new,name,'exec')
        (OUT/name).write_text(new,encoding='utf8',newline='\n')
        patch.extend(difflib.unified_diff(old.splitlines(True),new.splitlines(True),fromfile='a/'+name,tofile='b/'+name))
        report['files'][name]={'before_sha256':hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),'preview_sha256':hashlib.sha256((OUT/name).read_bytes()).hexdigest()}
    p=OUT/'ul-lower-band-only.patch';p.write_text(''.join(patch),encoding='utf8',newline='\n')
    report['patch_sha256']=hashlib.sha256(p.read_bytes()).hexdigest()
    for f,proof in [('audit_vendor_rf/bearer_source_gnb/openair2/GNB_APP/gnb_paramdef.h','ul_prbblacklist is a gNB string parameter'),('audit_vendor_rf/link_adaptation_gnb/openair2/GNB_APP/gnb_config.c','741-769 comma-separated integer PRBs set0x3fff;1735-1740 copied into MAC'),('audit_timing/gnb/ran/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler.c','146 seeds future UL VRB map from ulprbbl'),('audit_vendor_rf/bearer_source_gnb/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_ulsch.c','69-122 chooses longest unblocked interval and TDA; SRS dynamic blacklist rewrite only beamManagement1501, current actual RRC codebook skips that case')]:
        report['source_proof'][f]={'sha256':hashlib.sha256((ROOT/f).read_bytes()).hexdigest(),'proof':proof}
    report['allocation_prediction']={'ordinary':{'before_start':0,'before_length':135,'after_start':0,'after_length':135},'prach_reserved_lower12':{'before_start':139,'before_length':134,'after_start':12,'after_length':123},'caveat':'Prediction assumes current Type1/BWP0 and cited PRACH reservation; actual bounded UL CRC/allocation counter must confirm.'}
    (OUT/'delivery.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf8');print(json.dumps(report,indent=2))

if __name__=='__main__':main()
