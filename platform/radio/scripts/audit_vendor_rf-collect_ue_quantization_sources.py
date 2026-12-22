"""RF-off only: one read-only own UE SSH/SFTP session for exact source audit."""
from pathlib import Path
import base64,hashlib,json,shlex,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import connect,credentials

root='/home/kong/fix_oran/hardware_migration_20261113/ran'
out=Path(__file__).with_name('quantization_own_ue_source');out.mkdir(exist_ok=True)
paths={
 'openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_demodulation.c',
 'openair1/PHY/NR_UE_ESTIMATION/nr_dl_channel_estimation.c',
 'openair1/PHY/impl_defs_top.h',
 'openair1/PHY/NR_UE_TRANSPORT/nr_dlsch_decoding.c',
 'openair1/PHY/CODING/nrLDPC_coding/nrLDPC_coding_interface.h',
 'openair1/PHY/nr_phy_common/inc/nr_channel_compensation.h',
 'openair1/PHY/sse_intrin.h',
 'common/platform_types.h',
}
client=connect('ue')
manifest={}
try:
 search='''import pathlib,re,json,base64
root=pathlib.Path(ROOT)
paths=set(EXPLICIT)
rx=re.compile(r'nr_pdsch_dmrs_rx|nr_scale_channel|nr_channel_level|nr_[0-9]*qam_llr|log2_approx|oai_mm_cpx_mult_conj|c16mulShift|nr_channel_compensation|struct complex16|c16mulRealShift')
for directory in ['openair1/PHY/NR_REFSIG','openair1/PHY/nr_phy_common','openair1/PHY/TOOLS','common/utils']:
 for p in (root/directory).rglob('*'):
  if p.is_file() and p.suffix in ['.c','.h'] and rx.search(p.read_text(errors='replace')):paths.add(str(p.relative_to(root)))
print(json.dumps({rel:base64.b64encode((root/rel).read_bytes()).decode()for rel in paths}))
'''.replace('ROOT',repr(root)).replace('EXPLICIT',repr(sorted(paths)))
 command="sudo -S -p '' python3 -c 'import base64;exec(base64.b64decode(\""+base64.b64encode(search.encode()).decode()+"\"))'"
 stdin,stdout,stderr=client.exec_command(command,timeout=20)
 stdin.write(credentials()['ue'][2]+'\n');stdin.flush()
 result=stdout.read().decode();err=stderr.read().decode();status=stdout.channel.recv_exit_status()
 assert status==0,(status,err)
 for rel,encoded in sorted(json.loads(result).items()):
  assert not rel.startswith('/') and '..' not in Path(rel).parts
  data=base64.b64decode(encoded)
  target=out/rel;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
  manifest[rel]={'size':len(data),'sha256':hashlib.sha256(data).hexdigest()}
finally:client.close()
(out/'manifest.json').write_text(json.dumps({'remote_root':root,'read_only':True,'files':manifest},indent=2),encoding='utf-8')
print(json.dumps({'files':len(manifest),'bytes':sum(v['size']for v in manifest.values()),'manifest':str(out/'manifest.json')},indent=2))
