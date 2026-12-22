"""Read-only sources and selected ELF disassembly; never execute the softmodem."""
from pathlib import Path
import argparse,json,hashlib,sys,base64,shlex
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import connect,credentials
ap=argparse.ArgumentParser();ap.add_argument('role',choices=['vendor_gnb','gnb']);args=ap.parse_args()
roots={'vendor_gnb':'/home/oi/lfq/oiwireless-ran-agent','gnb':'/home/yuzhuo/fix_oran/hardware_migration_20261113/ran'}
root=roots[args.role];binary=root+('/cmake_targets/ran_build/build/nr-softmodem'if args.role=='vendor_gnb'else '/build-dpdkrf/nr-softmodem')
paths=['openair1/PHY/impl_defs_top.h','openair1/PHY/NR_REFSIG/nr_gen_mod_table.c','openair1/PHY/NR_REFSIG/nr_mod_table.h','openair1/PHY/MODULATION/nr_modulation.c','openair1/PHY/MODULATION/nr_modulation.h','openair1/PHY/MODULATION/ofdm_mod.c','openair1/PHY/NR_TRANSPORT/nr_dlsch.c','openair1/PHY/NR_TRANSPORT/nr_pbch.c','openair1/PHY/NR_TRANSPORT/nr_pss.c','openair1/PHY/NR_REFSIG/nr_refsig.h','openair1/PHY/INIT/nr_init.c']
out=Path(__file__).with_name('gnb_amplitude_'+args.role);out.mkdir(exist_ok=True)
c=connect(args.role);manifest={}
try:
 code='''import pathlib,json,base64
root=pathlib.Path(ROOT)
print(json.dumps({p:base64.b64encode((root/p).read_bytes()).decode() if (root/p).exists()else None for p in PATHS}))
'''.replace('ROOT',repr(root)).replace('PATHS',repr(paths))
 cmd="python3 -c 'import base64;exec(base64.b64decode(\""+base64.b64encode(code.encode()).decode()+"\"))'"
 if args.role=='gnb':cmd="sudo -S -p '' "+cmd
 si,so,se=c.exec_command(cmd,timeout=20)
 if args.role=='gnb':si.write(credentials()[args.role][2]+'\n');si.flush()
 raw=so.read().decode();err=se.read().decode();rc=so.channel.recv_exit_status();assert rc==0,(rc,err)
 for rel,b64 in json.loads(raw).items():
  if b64 is None:manifest[rel]={'missing':True};continue
  data=base64.b64decode(b64);p=out/rel;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
  manifest[rel]={'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
 commands={'symbol-filter.txt':"nm -S --defined-only "+shlex.quote(binary)+" | grep -E 'nr_.*mod.*table|nr_generate_modulation|nr_modulation$|init_symbol_rotation|nr_generate_pss|nr_generate_pbch|do_onelayer|do_one_dlsch|nr_pdsch_symbol_processing'",
           'elf-sha256.txt':'sha256sum '+shlex.quote(binary),
           'nr_generate_modulation_table.asm':'objdump -d --disassemble=nr_generate_modulation_table '+shlex.quote(binary),
           'phy_init_nr_gNB.asm':'objdump -d --disassemble=phy_init_nr_gNB '+shlex.quote(binary),
           'nr_layer_mapping.asm':'objdump -d --disassemble=nr_layer_mapping '+shlex.quote(binary),
           'nr_ue_layer_mapping.asm':'objdump -d --disassemble=nr_ue_layer_mapping '+shlex.quote(binary),
           'elf-sha256-after.txt':'sha256sum '+shlex.quote(binary)}
 for name,cmd in commands.items():
  si,so,se=c.exec_command(cmd,timeout=20);stdout=so.read().decode();stderr=se.read().decode();rc=so.channel.recv_exit_status()
  (out/name).write_text(stdout,encoding='utf-8');manifest[name]={'exit':rc,'stderr':stderr,'bytes':len(stdout),'sha256':hashlib.sha256(stdout.encode()).hexdigest()}
finally:c.close()
(out/'manifest.json').write_text(json.dumps({'role':args.role,'source_root':root,'binary':binary,'read_only':True,'files':manifest},indent=2),encoding='utf-8')
print(json.dumps({'role':args.role,'files':len(manifest),'source_AMP_lines':[x for x in(out/'openair1/PHY/impl_defs_top.h').read_text(encoding='utf-8').splitlines()if '#define AMP' in x],'symbols':(out/'symbol-filter.txt').read_text(encoding='utf-8')}))
