"""Create an isolated native gNB channel-estimator launcher preview."""
from pathlib import Path
import difflib, hashlib, json

ROOT=Path(__file__).resolve().parents[1]
OUT=Path(__file__).with_name('gnb_chest_preview')
OUT.mkdir(exist_ok=True)
def repl(t,a,b):
    assert t.count(a)==1,a
    return t.replace(a,b,1)

PURE='''def verify_chest_argument(manifest,actual_argv,prior):
    """Prove the registered receiver's native option, not estimator quality."""
    value=manifest.get('experiment_options',{}).get('gnb_chest_freq')
    if value is None:return None
    assert type(value) is int and value in (0,1)
    assert manifest['role']=='gnb' and manifest['experiment_options'].get('gnb_ul_outcome_diag') is True
    assert prior['state_verified'] is True and prior['executable_sha256']==EXPECTED_MAIN_SHA256
    command=manifest['command']
    assert command[:2]==['taskset','-c'] and command[3]==str(MAIN)
    assert actual_argv==command[3:], 'Actual gNB estimator argv mismatch'
    matches=[i for i,x in enumerate(actual_argv) if x=='--chest-freq' or x.startswith('--chest-freq=')]
    assert len(matches)==1 and actual_argv[matches[0]]=='--chest-freq'
    assert matches[0]+1<len(actual_argv) and actual_argv[matches[0]+1]==str(value)
    return {'state_verified':True,'requested':value,'observed_native_argument':value,
            'implementation':'type1-delay-compensated-interpolation' if value==0 else 'type1-six-pilots-per-PRB-average',
            'proof':'Registered main, strict process binding and actual argv; no invented INIT or RF-quality claim'}


'''

def transform(name,t):
    if name in ('radio_session.py','platform_control.py','run_link_trial.py'):
        anchor=next(l for l in t.splitlines(True) if l.startswith("p.add_argument('--gnb-ul-outcome-diag'"))
        t=repl(t,anchor,anchor+"p.add_argument('--gnb-chest-freq',type=int,choices=[0,1],help='Optional native gNB UL estimator; 0 interpolation, 1 per-PRB average; requires registered UL diagnostic')\n")
        anchor='if a.gnb_ul_outcome_diag:'
        guard="if a.gnb_chest_freq is not None:\n assert a.gnb_ul_outcome_diag, 'gNB estimator comparison requires the registered UL diagnostic'\n"
        if name=='radio_session.py':guard+=" assert a.role=='gnb'\n"
        pos=t.index(anchor)
        t=t[:pos]+guard+t[pos:]
        if name=='radio_session.py':
            a="if a.role=='ue' and a.ue_chest_freq is not None: args+=['--chest-freq',str(a.ue_chest_freq)]\n"
            t=repl(t,a,a+"if a.role=='gnb' and a.gnb_chest_freq is not None: args+=['--chest-freq',str(a.gnb_chest_freq)]\n")
            a="if a.ue_chest_freq is not None:\n manifest['experiment_options']['ue_chest_freq']=a.ue_chest_freq\n"
            t=repl(t,a,a+"if a.gnb_chest_freq is not None:\n manifest['experiment_options']['gnb_chest_freq']=a.gnb_chest_freq\n")
        elif name=='platform_control.py':
            a="   if role=='gnb' and a.gnb_ul_outcome_diag: command=command.replace(' > ',' --gnb-ul-outcome-diag > ',1)\n"
            t=repl(t,a,a+"   if role=='gnb' and a.gnb_chest_freq is not None: command=command.replace(' > ',f' --gnb-chest-freq {a.gnb_chest_freq} > ',1)\n")
        else:
            a="if a.gnb_ul_outcome_diag:args+=['--gnb-ul-outcome-diag']\n"
            t=repl(t,a,a+"if a.gnb_chest_freq is not None:args+=['--gnb-chest-freq',str(a.gnb_chest_freq)]\n")
    elif name=='gnb_ul_outcome_diag.py':
        t=repl(t,'def verify_live(root,work,manifest):\n',PURE+'def verify_live(root,work,manifest):\n')
        a="    actual=[x.split(b'=',1)[1] for x in (proc/'environ').read_bytes().split(b'\\0') if x.startswith((ENV+'=').encode())]\n"
        t=repl(t,a,"    argv=[x.decode() for x in (proc/'cmdline').read_bytes().rstrip(b'\\0').split(b'\\0')]\n    chest=verify_chest_argument(manifest,argv,prior)\n"+a)
        a="            'cleanup_gate':False}\n    return result\n"
        t=repl(t,a,"            'cleanup_gate':False}\n    if chest is not None:result['channel_estimator_verification']=chest\n    return result\n")
    return t

def main():
    receipt={'scope':'Local preview; no RF, SSH, root file edit, binary change, transmit/power/security/CRC/HARQ change','files':{}}
    lines=[]
    for n in ('radio_session.py','platform_control.py','run_link_trial.py','gnb_ul_outcome_diag.py'):
        old=(ROOT/n).read_text(encoding='utf-8');new=transform(n,old)
        compile(new,n,'exec');(OUT/n).write_text(new,encoding='utf-8',newline='\n')
        lines.extend(difflib.unified_diff(old.splitlines(True),new.splitlines(True),fromfile='a/'+n,tofile='b/'+n))
        receipt['files'][n]={'before_sha256':hashlib.sha256((ROOT/n).read_bytes()).hexdigest(),'preview_sha256':hashlib.sha256((OUT/n).read_bytes()).hexdigest()}
    p=OUT/'gnb-chest-frequency.patch';p.write_text(''.join(lines),encoding='utf-8',newline='\n')
    receipt['patch_sha256']=hashlib.sha256(p.read_bytes()).hexdigest()
    (OUT/'delivery.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(receipt))
if __name__=='__main__':main()
