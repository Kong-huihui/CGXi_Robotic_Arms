"""Minimal preview correction: retain RB272 for common/dedicated PUCCH hopping."""
from pathlib import Path
import difflib,hashlib,json
ROOT=Path(__file__).resolve().parents[1];OUT=Path(__file__).with_name('ul_lower_band_pucch_fix')
def main():
    OUT.mkdir(exist_ok=True);diff=[];r={'scope':'Local preview only. Preserve failed full-blacklist case; this changes allocation experiment, not RF/RRC/CRC.','files':{}}
    for name in ('radio_session.py','platform_control.py','run_link_trial.py'):
        old=(ROOT/name).read_text(encoding='utf8');new=old
        if name=='radio_session.py':
            assert new.count('range(135,273)')==2;new=new.replace('range(135,273)','range(135,272)')
            for a,b in [("'profile':'273prb-block-135-through-272'","'profile':'273prb-block-135-through-271-keep-pucch-edge'"),("'blacklisted_prb_last':272","'blacklisted_prb_last':271"),("'blacklisted_prb_count':138","'blacklisted_prb_count':137"),("'unblocked_prb_last':134,'prach':prach","'unblocked_prb_last':134,'unblocked_edge_prbs':[272],'prach':prach")]:
                assert new.count(a)==1;new=new.replace(a,b)
        if name in ('radio_session.py','platform_control.py'):
            a='allow UL0..134, retain full BWP/PRACH/HARQ';assert new.count(a)==1
            new=new.replace(a,'prefer UL0..134 while retaining RB272 for PUCCH; full BWP/PRACH/HARQ unchanged')
        compile(new,name,'exec');(OUT/name).write_text(new,encoding='utf8',newline='\n')
        if new!=old:diff.extend(difflib.unified_diff(old.splitlines(True),new.splitlines(True),fromfile='a/'+name,tofile='b/'+name))
        r['files'][name]={'before_sha256':hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),'preview_sha256':hashlib.sha256((OUT/name).read_bytes()).hexdigest()}
    p=OUT/'keep-pucch-edge.patch';p.write_text(''.join(diff),encoding='utf8',newline='\n');r['patch_sha256']=hashlib.sha256(p.read_bytes()).hexdigest()
    r['reason']='UL PRB blacklist is shared with PUCCH scheduling: blocking272 prevents Msg4 HARQ second hop; retain that one RB. Upper one-RB interval cannot beat lower123/135-RB PUSCH interval.'
    (OUT/'delivery.json').write_text(json.dumps(r,indent=2)+'\n',encoding='utf8');print(json.dumps(r,indent=2))
if __name__=='__main__':main()
