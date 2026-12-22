"""Record the portable reference gNB source patch and output hashes."""
from pathlib import Path
import hashlib,json,subprocess
r=Path(__file__).resolve().parents[1]
repo=r/'reference-gnb'
b=repo/'build-reference'
patch=subprocess.check_output(['git','-C',str(repo),'diff'])
(r/'patches/reference-gnb-source.patch').write_bytes(patch)
data={'source_head':subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'],text=True).strip(),
 'portable_arch':'haswell; AVX512 off','source_patch_sha256':hashlib.sha256(patch).hexdigest(),
 'files':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in b.iterdir() if p.name=='nr-softmodem' or p.name.endswith('.so')}}
(r/'evidence/reference-gnb-source-manifest.json').write_text(json.dumps(data,indent=2)+'\n')
print('Recorded',len(data['files']),'artifacts',data['source_head'])
