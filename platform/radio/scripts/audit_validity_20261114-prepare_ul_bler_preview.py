"""Prepare a narrow configuration-only preview, without modifying root launchers."""
from pathlib import Path
import difflib, hashlib, json

ROOT=Path(__file__).resolve().parents[1]
OUT=Path(__file__).with_name('ul_bler_preview')

def replace(text, old, new):
    assert text.count(old)==1, old
    return text.replace(old,new,1)

CONFIG_FUNCTION='''def configure_ul_bler_diagnostic(text, lower):
 """A scheduler experiment; preserve real HARQ/CRC and every other setting."""
 if lower is None:return text
 assert type(lower) is float and lower==0.11, 'Only the explicit 0.11/0.15 profile is registered'
 clean=re.sub(r'/\\*.*?\\*/|//[^\\n]*|#[^\\n]*','',text,flags=re.S)
 for key in ('ul_bler_target_lower','ul_bler_target_upper'):
  assert not re.search(r'\\b'+key+r'\\s*=',clean), 'Duplicate UL BLER override'
 maximum=re.findall(r'\\bul_max_mcs\\s*=\\s*([0-9]+)\\s*;',clean)
 minimum=re.findall(r'\\bul_min_mcs\\s*=\\s*([0-9]+)\\s*;',clean)
 assert maximum==['28'] and minimum in ([],['0']), 'Preserve UL MCS range 0..28'
 assert text.count('  ul_max_mcs')==1
 return text.replace('  ul_max_mcs','  ul_bler_target_lower = 0.11;\\n  ul_bler_target_upper = 0.15;\\n  ul_max_mcs',1)

def bind_ul_bler_diagnostic(manifest, config, lower):
 if lower is None:return
 assert manifest['role']=='gnb' and type(lower) is float and lower==0.11
 assert manifest['command'].count('-O')==1
 assert manifest['command'][manifest['command'].index('-O')+1]==str(config)
 raw=config.read_bytes()
 clean=re.sub(r'/\\*.*?\\*/|//[^\\n]*|#[^\\n]*','',raw.decode(),flags=re.S)
 def vals(key):return re.findall(r'\\b'+key+r'\\s*=\\s*([^;\\s]+)\\s*;',clean)
 assert vals('ul_bler_target_lower')==['0.11'] and vals('ul_bler_target_upper')==['0.15']
 assert vals('ul_max_mcs')==['28'] and vals('ul_min_mcs') in ([],['0'])
 sha=hashlib.sha256(raw).hexdigest()
 assert manifest['files'][str(config)]==sha, 'Config changed after manifest hashing'
 manifest['experiment_options']['ul_bler_lower']=lower
 manifest['ul_bler_diagnostic']={'schema':1,'profile':'lower-0.11-upper-0.15',
  'config_path':str(config),'config_sha256':sha,'lower':0.11,'upper':0.15,
  'min_mcs':0,'max_mcs':28,'proof':'Exact generated config bound to process -O argument; not a CRC or throughput result'}

'''

def transform(name,t):
    if name=='radio_session.py':
        anchor="p.add_argument('--dl-max-mcs',"
        line=next(x for x in t.splitlines(True) if x.startswith(anchor))
        t=replace(t,line,line+"p.add_argument('--ul-bler-lower',type=float,choices=[0.11],help='Owned gNB diagnostic UL BLER lower0.11/upper0.15; omitted keeps .05/.15')\n")
        anchor="if a.dl_max_mcs is not None: assert a.role=='gnb' and not a.gnb_reference and a.dl_min_mcs<=a.dl_max_mcs\n"
        t=replace(t,anchor,anchor+"if a.ul_bler_lower is not None: assert a.role=='gnb' and not a.gnb_reference and not a.ue_reference and not a.reference_current_io\n")
        anchor="if a.role=='gnb':\n exe=build/'nr-softmodem'\n"
        t=replace(t,anchor,CONFIG_FUNCTION+anchor)
        anchor=" config.write_text(text.replace('  ul_max_mcs',f'  dl_min_mcs = {a.dl_min_mcs};\\n'+dl_ceiling+'  ul_max_mcs',1))\n"
        t=replace(t,anchor,anchor+" if a.ul_bler_lower is not None: config.write_text(configure_ul_bler_diagnostic(config.read_text(),a.ul_bler_lower))\n")
        anchor="if capture_binding:\n manifest['prach_capture']=capture_binding\n"
        t=replace(t,anchor,"bind_ul_bler_diagnostic(manifest,config,a.ul_bler_lower)\n"+anchor)
    elif name=='platform_control.py':
        line=next(x for x in t.splitlines(True) if x.startswith("p.add_argument('--dl-max-mcs',"))
        t=replace(t,line,line+"p.add_argument('--ul-bler-lower',type=float,choices=[0.11],help='Owned gNB diagnostic lower0.11/upper0.15; omitted keeps native defaults')\n")
        anchor="if a.dl_max_mcs is not None: assert not a.gnb_reference and a.dl_min_mcs<=a.dl_max_mcs\n"
        t=replace(t,anchor,anchor+"if a.ul_bler_lower is not None: assert not a.gnb_reference and not a.ue_reference and not a.reference_current_io\n")
        anchor="   if role=='gnb' and a.dl_max_mcs is not None: command=command.replace(' > ',f' --dl-max-mcs {a.dl_max_mcs} > ',1)\n"
        t=replace(t,anchor,anchor+"   if role=='gnb' and a.ul_bler_lower is not None: command=command.replace(' > ',f' --ul-bler-lower {a.ul_bler_lower} > ',1)\n")
    elif name=='run_link_trial.py':
        anchor="p.add_argument('--ue-chest-freq',"
        line=next(x for x in t.splitlines(True) if x.startswith(anchor))
        t=replace(t,line,line+"p.add_argument('--ul-bler-lower',type=float,choices=[0.11],help='UL scheduler diagnostic: lower0.11/upper0.15, retaining MCS0..28 and real HARQ')\n")
        anchor="if a.private_llr_capture:\n"
        t=replace(t,anchor,"if a.ul_bler_lower is not None: assert not a.gnb_reference and not a.reference_reliable_v2\n"+anchor)
        anchor="if a.ue_chest_freq is not None:args+=['--ue-chest-freq',str(a.ue_chest_freq)]\n"
        t=replace(t,anchor,anchor+"if a.ul_bler_lower is not None:args+=['--ul-bler-lower',str(a.ul_bler_lower)]\n")
    return t

def main():
    OUT.mkdir(exist_ok=True)
    report={'scope':'Local preview only. No RF, SSH, binary changes, CRC/HARQ bypass, security changes or automatic deployment.','files':{},'source_proof':{}}
    patch=[]
    for name in ('radio_session.py','platform_control.py','run_link_trial.py'):
        before=(ROOT/name).read_text(encoding='utf8');after=transform(name,before)
        compile(after,name,'exec');(OUT/name).write_text(after,encoding='utf8',newline='\n')
        report['files'][name]={'before_sha256':hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),'preview_sha256':hashlib.sha256((OUT/name).read_bytes()).hexdigest()}
        patch.extend(difflib.unified_diff(before.splitlines(True),after.splitlines(True),fromfile='a/'+name,tofile='b/'+name))
    p=OUT/'ul-bler-diagnostic.patch';p.write_text(''.join(patch),encoding='utf8',newline='\n')
    report['patch_sha256']=hashlib.sha256(p.read_bytes()).hexdigest()
    for path,lines in [('audit_vendor_rf/link_adaptation_gnb/openair2/GNB_APP/MACRLC_nr_paramdef.h','41-44 names;107-110 double .15/.05 and uint8 0/28'),('audit_vendor_rf/link_adaptation_gnb/openair2/GNB_APP/gnb_config.c','1724-1732 copies parser into ul_bler; HARQ unchanged'),('audit_vendor_rf/link_adaptation_gnb/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_primitives.c','889-928: 100ms EMA and strict lower/upper comparisons')]:
        report['source_proof'][path]={'sha256':hashlib.sha256((ROOT/path).read_bytes()).hexdigest(),'lines':lines}
    (OUT/'delivery.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
    print(json.dumps(report,indent=2))

if __name__=='__main__':main()
