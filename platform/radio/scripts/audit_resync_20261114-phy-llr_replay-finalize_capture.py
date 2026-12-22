"""Finalize private capture drafts AFTER the radio has stopped, with no SSH.

This binds files to a separate launcher provenance file; it never invents source
or library identity and never prints the LLR or decoded data.
"""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
from metadata import validate_metadata


def finalize(directory, synthetic=False):
    directory=Path(directory).resolve(strict=True)
    provenance=directory/'provenance.json'
    if not provenance.is_file() or provenance.is_symlink():
        raise ValueError('Missing local launcher provenance')
    provenance_raw=provenance.read_bytes()
    p=json.loads(provenance_raw)
    if p.get('synthetic') is not bool(synthetic):
        raise ValueError('Synthetic/real provenance disagreement')
    for field in ('exe_sha256','decoder_library_sha256','source_sha256'):
        if not isinstance(p.get(field),str) or not re.fullmatch('[0-9a-f]{64}',p[field]):
            raise ValueError('Missing verified provenance '+field)
    if not synthetic and (p.get('identity_gate_passed') is not True or p.get('radio_stopped') is not True):
        raise ValueError('Real capture needs identity gate and stopped-radio confirmation')
    result=[]
    for draft in sorted(directory.glob('record-*.raw.json')):
        if draft.is_symlink():raise ValueError('Draft symlink')
        raw=draft.read_bytes();m=json.loads(raw)
        if m.get('format')!='oai-llr-rv0-draft-v1':raise ValueError('Unexpected draft format')
        leaf=m.get('llr_file')
        if not isinstance(leaf,str) or not re.fullmatch(r'record-\d{3}\.llr16',leaf):raise ValueError('Invalid LLR filename')
        payload=directory/leaf
        if payload.is_symlink():raise ValueError('LLR symlink')
        data=payload.read_bytes()
        if len(data)!=m.get('llr_bytes') or len(data)>800000:raise ValueError('Incomplete LLR file')
        m.update(format='oai-llr-rv0-v1',llr_sha256=hashlib.sha256(data).hexdigest(),
                 draft_sha256=hashlib.sha256(raw).hexdigest(),provenance_sha256=hashlib.sha256(provenance_raw).hexdigest(),
                 synthetic=synthetic,copy_duration_ns=m['copy_end_monotonic_ns']-m['copy_start_monotonic_ns'])
        validate_metadata(m)
        target=directory/(m['record_id']+'.json')
        fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w',encoding='utf-8') as f:json.dump(m,f,indent=2);f.write('\n')
        result.append({'record_id':m['record_id'],'G':m['G'],'mcs':m['mcs'],'online_accepted':m['online_accepted'],
                       'llr_sha256':m['llr_sha256'],'copy_duration_ns':m['copy_duration_ns']})
    if len(result)>12:raise ValueError('Exceeded record quota')
    return {'synthetic':synthetic,'finalized':len(result),'records':result}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('directory');parser.add_argument('--synthetic',action='store_true')
    a=parser.parse_args();print(json.dumps(finalize(a.directory,a.synthetic)))
