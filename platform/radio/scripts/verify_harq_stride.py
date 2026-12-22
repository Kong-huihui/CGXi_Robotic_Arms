"""Read-only confirmation of the actual HARQ collector sampling configuration."""
import argparse, hashlib, json, os, re
from pathlib import Path

SITES={'gnb':{'GNB_PHY','GNB_MAC'},'ue':{'UE_CRC','UE_MAC','UE_GEN'}}
def verify(text,role,expected,allow_legacy128=False):
    assert role in SITES and expected in (31,128)
    ready={};errors=[]
    for line in text.splitlines():
        if 'HARQ_LINK_STATUS ' not in line:continue
        fields=dict(re.findall(r'(\w+)=([^\s]+)',line.split('HARQ_LINK_STATUS ',1)[1]))
        site=fields.get('site')
        if site not in SITES[role]:continue
        state=fields.get('state','')
        if state.startswith('disabled'):errors.append(site+':'+state)
        if state not in ('ready','running'):continue
        stride=fields.get('sample_stride')
        legacy=stride is None
        if legacy and allow_legacy128 and expected==128:stride='128'
        if stride!=str(expected):errors.append(site+': actual stride '+str(stride)+' differs from '+str(expected))
        if not legacy and fields.get('sample_offset')!='0':errors.append(site+': unexpected sample offset')
        if (fields.get('policy'),fields.get('affinity_rc'),fields.get('nice_rc'),fields.get('nice'),fields.get('cpu'))!=('0','0','0','19','6' if role=='gnb' else '12'):
            errors.append(site+': collector scheduling setup differs')
        if state=='ready':ready[site]={'stride':int(stride) if stride in ('31','128') else None,'legacy128':legacy}
    missing=sorted(SITES[role]-ready.keys())
    return {'role':role,'expected_stride':expected,'verified':not errors and not missing,
            'ready_sites':ready,'missing_ready_sites':missing,'errors':sorted(set(errors))}

def inspect(root,role,case,expected):
    assert re.fullmatch('[A-Za-z0-9_-]+',case)
    work=root/'private'/case;manifest=json.loads((work/'manifest.json').read_text())
    assert manifest['role']==role and manifest['env'].get('OAI_HARQ_LINK_DIAG')=='1'
    assert int(manifest['env'].get('OAI_HARQ_LINK_STRIDE','128'))==expected,'Manifest stride differs'
    pid=int((work/'radio.pid').read_text());proc=Path('/proc')/str(pid)
    def identity():
        stat=(proc/'stat').read_text();return stat[stat.rfind(')')+2:].split()[19]
    start=identity()
    assert (proc/'cwd').resolve()==work.resolve()
    assert (proc/'cmdline').read_bytes().rstrip(b'\0').split(b'\0')==[x.encode() for x in manifest['command'][3:]]
    exe=(proc/'exe').resolve();assert str(exe)==manifest['command'][3]
    assert hashlib.sha256(exe.read_bytes()).hexdigest()==manifest['files'][str(exe)]
    # Constructor ready records precede RF work; bounded read avoids scanning a growing hot log.
    with (work/'radio.log').open('rb') as stream:text=stream.read(262144).decode(errors='replace')
    result=verify(text,role,expected,allow_legacy128=bool(manifest.get('ue_pipeline_variant')))
    assert identity()==start,'Radio process changed during read'
    result.update(pid=pid,start_ticks=int(start),log_prefix_limit=262144)
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('role',choices=SITES);p.add_argument('case');p.add_argument('stride',type=int,choices=[31,128]);a=p.parse_args()
    result=inspect(Path(__file__).resolve().parents[1],a.role,a.case,a.stride)
    print(json.dumps(result));raise SystemExit(0 if result['verified'] else 2)
