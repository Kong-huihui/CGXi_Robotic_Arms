"""Separate config-only gNB iteration-budget candidate; root files are untouched."""
from pathlib import Path
import difflib,hashlib,json
ROOT=Path(__file__).resolve().parents[1];OUT=Path(__file__).with_name('gnb_ldpc_preview');OUT.mkdir(exist_ok=True)
def repl(t,a,b):
    assert t.count(a)==1,a
    return t.replace(a,b,1)

FUNCTIONS=r'''def _gnb_l1_block(text):
    # Mask comments/strings without moving byte positions. This intentionally
    # accepts only the existing single flat L1 instance, not arbitrary config.
    clean=re.sub(r'"(?:\\.|[^"\\])*"|/\*.*?\*/|//[^\n]*|\#[^\n]*',
                 lambda m:''.join('\n' if c=='\n' else ' ' for c in m[0]),text,flags=re.S)
    found=list(re.finditer(r'\bL1s\s*=\s*\(\s*\{',clean))
    assert len(found)==1, 'Exactly one L1s list is required'
    m=found[0];opening=clean.rfind('{',m.start(),m.end());closing=clean.find('}',opening+1)
    assert closing>opening and '{' not in clean[opening+1:closing], 'Nested L1 blocks are not supported'
    assert re.match(r'\s*\)\s*;',clean[closing+1:]), 'Exactly one L1 instance is required'
    assert clean[:m.start()].count('{')==clean[:m.start()].count('}'), 'L1s must be top-level'
    body=clean[opening+1:closing]
    assert re.findall(r'\bnum_cc\s*=\s*([0-9]+)\s*;',body)==['1'], 'Unexpected L1 carrier count'
    return clean,opening,closing


def gnb_ldpc_config_value(text):
    clean,opening,closing=_gnb_l1_block(text)
    all_keys=list(re.finditer(r'\bmax_ldpc_iterations\b',clean))
    assert len(all_keys)==1 and opening<all_keys[0].start()<closing, 'Iteration key missing, duplicated or outside L1s'
    values=re.findall(r'\bmax_ldpc_iterations\s*=\s*([0-9]+)\s*;',clean[opening+1:closing])
    assert len(values)==1 and int(values[0]) in (8,16), 'Unexpected iteration budget'
    return int(values[0])


def configure_gnb_ldpc_iterations(text,value):
    if value is None:return text
    assert type(value) is int and value in (8,16)
    clean,opening,closing=_gnb_l1_block(text)
    assert not re.search(r'\bmax_ldpc_iterations\b',clean), 'Expected the reviewed implicit default; refusing replacement'
    addition='\n  max_ldpc_iterations = '+str(value)+';'
    changed=text[:opening+1]+addition+text[opening+1:]
    assert changed[:opening+1]+changed[opening+1+len(addition):]==text
    assert gnb_ldpc_config_value(changed)==value
    return changed


def bind_gnb_ldpc_iterations(manifest,config,value):
    assert type(value) is int and value in (8,16) and manifest['role']=='gnb'
    config=Path(config)
    assert config.name=='run.conf' and config.parent.parent==ROOT/'private' and re.fullmatch('[A-Za-z0-9_-]+',config.parent.name)
    assert not config.is_symlink() and config.resolve()==config
    command=manifest['command']
    assert command[:2]==['taskset','-c'] and command[3]==str(MAIN)
    assert command.count('-O')==1 and command[command.index('-O')+1]==str(config)
    assert not any('max_ldpc_iterations' in a or 'max-ldpc-iterations' in a or a.startswith('--L1s') for a in command), 'Conflicting native iteration override'
    raw=config.read_bytes();digest=hashlib.sha256(raw).hexdigest()
    assert manifest['files'][str(config)]==digest and manifest['files'][str(MAIN)]==EXPECTED_MAIN_SHA256
    assert gnb_ldpc_config_value(raw.decode('utf-8'))==value
    manifest['experiment_options']['gnb_ldpc_iterations']=value
    binding={'schema':1,'config_path':str(config),'config_sha256':digest,'L1_index':0,'max_ldpc_iterations':value,
             'main_sha256':EXPECTED_MAIN_SHA256,'proof':'Registered main and exact single-L1 configuration; real CRC/HARQ unchanged'}
    manifest['gnb_ldpc_iteration_diagnostic']=binding
    return binding


def verify_ldpc_config(root,work,manifest,actual_argv,prior):
    value=manifest.get('experiment_options',{}).get('gnb_ldpc_iterations')
    if value is None:return None
    assert Path(root)==ROOT and manifest['experiment_options'].get('gnb_ul_outcome_diag') is True
    assert prior['state_verified'] is True and prior['executable_sha256']==EXPECTED_MAIN_SHA256
    assert actual_argv==manifest['command'][3:], 'Actual config-loading argv mismatch'
    expected=manifest['gnb_ldpc_iteration_diagnostic']
    # bind uses only the current file/command/main hash, not the saved binding.
    shadow={**manifest,'experiment_options':dict(manifest['experiment_options'])}
    observed=bind_gnb_ldpc_iterations(shadow,Path(work)/'run.conf',value)
    assert observed==expected, 'Iteration configuration changed since launch'
    return {'state_verified':True,'requested':value,'observed_config':observed,
            'proof':'Known parser and registered main, actual -O argv and SHA-bound run.conf; no invented decoder INIT or performance claim'}


'''

def transform(name,t):
    if name in ('radio_session.py','platform_control.py','run_link_trial.py'):
        line=next(x for x in t.splitlines(True) if x.startswith("p.add_argument('--gnb-chest-freq'"))
        t=repl(t,line,line+"p.add_argument('--gnb-ldpc-iterations',type=int,choices=[8,16],help='Optional gNB L1 decoder budget; omitted keeps implicit8; real CRC/HARQ retained')\n")
        pos=t.index('if a.gnb_chest_freq is not None:')
        guard="if a.gnb_ldpc_iterations is not None:\n assert a.gnb_ul_outcome_diag, 'gNB iteration comparison requires the registered UL diagnostic'\n"
        if name=='radio_session.py':guard+=" assert a.role=='gnb'\n"
        t=t[:pos]+guard+t[pos:]
        if name=='radio_session.py':
            line=" if a.ul_lower_band_only: config.write_text(configure_ul_lower_band_only(config.read_text(),True,a.rf_plan))\n"
            t=repl(t,line,line+" if a.gnb_ldpc_iterations is not None:\n  from gnb_ul_outcome_diag import configure_gnb_ldpc_iterations\n  config.write_text(configure_gnb_ldpc_iterations(config.read_text(),a.gnb_ldpc_iterations))\n")
            line="bind_ul_lower_band_only(manifest,config,a.ul_lower_band_only,a.rf_plan)\n"
            t=repl(t,line,line+"if a.gnb_ldpc_iterations is not None:\n from gnb_ul_outcome_diag import bind_gnb_ldpc_iterations\n bind_gnb_ldpc_iterations(manifest,config,a.gnb_ldpc_iterations)\n")
        elif name=='platform_control.py':
            line="   if role=='gnb' and a.gnb_chest_freq is not None: command=command.replace(' > ',f' --gnb-chest-freq {a.gnb_chest_freq} > ',1)\n"
            t=repl(t,line,line+"   if role=='gnb' and a.gnb_ldpc_iterations is not None: command=command.replace(' > ',f' --gnb-ldpc-iterations {a.gnb_ldpc_iterations} > ',1)\n")
        else:
            line="if a.gnb_chest_freq is not None:args+=['--gnb-chest-freq',str(a.gnb_chest_freq)]\n"
            t=repl(t,line,line+"if a.gnb_ldpc_iterations is not None:args+=['--gnb-ldpc-iterations',str(a.gnb_ldpc_iterations)]\n")
    else:
        t=repl(t,'def verify_live(root,work,manifest):\n',FUNCTIONS+'def verify_live(root,work,manifest):\n')
        line='    chest=verify_chest_argument(manifest,argv,prior)\n'
        t=repl(t,line,line+'    iterations=verify_ldpc_config(root,work,manifest,argv,prior)\n')
        line="    if chest is not None:result['channel_estimator_verification']=chest\n"
        t=repl(t,line,line+"    if iterations is not None:result['ldpc_iteration_verification']=iterations\n")
    return t

def main():
    receipt={'scope':'Local preview only; separate from chest option; no binary/CRC/HARQ/RLC/security changes','files':{}};patch=[]
    for n in ('radio_session.py','platform_control.py','run_link_trial.py','gnb_ul_outcome_diag.py'):
        old=(ROOT/n).read_text(encoding='utf8');new=transform(n,old);compile(new,n,'exec');(OUT/n).write_text(new,encoding='utf8',newline='\n')
        patch.extend(difflib.unified_diff(old.splitlines(True),new.splitlines(True),fromfile='a/'+n,tofile='b/'+n))
        receipt['files'][n]={'before_sha256':hashlib.sha256((ROOT/n).read_bytes()).hexdigest(),'preview_sha256':hashlib.sha256((OUT/n).read_bytes()).hexdigest()}
    p=OUT/'gnb-ldpc-iterations.patch';p.write_text(''.join(patch),encoding='utf8',newline='\n');receipt['patch_sha256']=hashlib.sha256(p.read_bytes()).hexdigest()
    source=ROOT/'private_snapshots/1794513876183956200_gnb.json';raw=json.loads(source.read_text(encoding='utf8'))['stdout']
    own=[x for x in raw.splitlines() if '/hardware_migration_20261113/' in x and '{L1_MAX_LDPC_ITERATIONS,' in x]
    assert len(own)==1 and '.defintval=8' in own[0] and 'TYPE_UINT' in own[0]
    conf=ROOT/'private_snapshots/rf_channel_plan/gnb-273-nea2.conf'
    receipt['source_proof']={'own_header_snapshot':str(source.relative_to(ROOT)),'snapshot_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'exact_own_header_line':own[0],
       'native_field':'L1s.[0].max_ldpc_iterations','default':8,'parser':'own gnb_config.c816 -> nr_init.c436 -> nr_ulsch_decoding.c69,210',
       'actual_base_config':str(conf.relative_to(ROOT)),'actual_base_config_sha256':hashlib.sha256(conf.read_bytes()).hexdigest(),'caveat':'Snapshot proves known source default; sealed c797 main and actual -O/config SHA bind the experiment. No invented live decoder marker.'}
    (OUT/'delivery.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf8');print(json.dumps(receipt))
if __name__=='__main__':main()
