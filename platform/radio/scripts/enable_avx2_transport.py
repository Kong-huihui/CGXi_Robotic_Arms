"""Keep generic DPDK ABI but compile host hot paths for verified AVX2 Intel CPUs."""
from pathlib import Path
import subprocess
r=Path(__file__).resolve().parents[1]
role='gnb' if 'yuzhuo' in r.parts else 'ue'
assert 'avx2' in Path('/proc/cpuinfo').read_text()
assert not subprocess.run(['pgrep','-x','nr-softmodem'],capture_output=True).stdout
assert not subprocess.run(['pgrep','-x','nr-uesoftmodem'],capture_output=True).stdout
p=r/'ran/radio/DPDKRF/CMakeLists.txt'
s=p.read_text()
assert 'Host-specific AVX2' not in s
s+='''
# Host-specific AVX2: DPDK's pkg-config -march=corei7 otherwise overrides OAI's architecture.
# Source options follow imported dependency options in the generated compiler command.
set_source_files_properties(dpdkrf_oai.c PROPERTIES COMPILE_OPTIONS "-march=haswell")
'''
p.write_text(s)
d=r/('driver-source/OAI_IF' if role=='gnb' else 'driver-source/dpdkrf_v4/linux_drv/OAI_IF')
p=d/'Makefile'
s=p.read_text()
backup=r/'backup'/f'{role}-driver-Makefile.before-avx2'
assert not backup.exists()
backup.write_text(s)
s+='\n# Verified AVX2 migration hosts; appended after generic pkg-config CPU selection.\nCFLAGS_app += -march=haswell -O3\n'
p.write_text(s)
print(role,'AVX2 transport compilation configured; signal math unchanged')
