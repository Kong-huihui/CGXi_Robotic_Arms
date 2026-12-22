"""Validate completed private build/install and rewrite its manifest; no builds.

python3 validate_dpdk_haswell.py gnb|ue [--check-only]
Only two audited source files may override the baseline -march=haswell.
This validator is specific to the owned CPUs without AVX512F and DPDK20.11.10.
"""
from pathlib import Path
import argparse
import hashlib
import json
import re
import subprocess

p = argparse.ArgumentParser()
p.add_argument('role', choices=['gnb', 'ue'])
p.add_argument('--check-only', action='store_true')
a = p.parse_args()
r = Path('/home/yuzhuo' if a.role == 'gnb' else '/home/kong')/'fix_oran/hardware_migration_20261113'
s, b, prefix, log = r/'dpdk-source', r/'build-dpdk-haswell', r/'deps-haswell', r/'private/dpdk-haswell-build'
assert (s/'VERSION').read_text().strip() == '20.11.10'
cpu_flags = set(re.search(r'^flags\s*:\s*(.*)$', Path('/proc/cpuinfo').read_text(), re.M).group(1).split())
assert 'avx2' in cpu_flags and 'avx512f' not in cpu_flags, 'Only audited AVX2/no-AVX512F owned CPUs are supported'

audited_hashes = {
 'drivers/net/iavf/iavf_rxtx.c': '8017a0d2e09816cdd5e0003c2a3d4a03ea56998d7036cabb548fd3935476d92f',
 'drivers/net/iavf/meson.build': '69f4f706f5d97fda6309a844dbfe5840c58c5204106b102da8b2b1d57b002444',
 'drivers/net/ice/ice_rxtx.c': '63c84fcf355ad3fea75a88d9424301d93eb3270da6c80ca175a8da53ad720e2f',
 'drivers/net/ice/meson.build': '76e1fe7798e3ce62313ec51c5820228fd253ffc3e8b5f94b077c6649026371c8',
 'lib/librte_net/rte_net_crc.c': 'afa3b02cef4c7c87d2966cc2b6427d2a24944b1e73341137b09fd24afb6a1c2c',
 'lib/librte_acl/rte_acl.c': '0624f05985a50698c801c508f4f15732450d4ac5845574b3d8f563ff08d807f1',
 'lib/librte_fib/dir24_8.c': '831032ac0ebddddf59d259f7d2ca9391fd332da883b3229c55ecf62bad38cb50',
 'lib/librte_fib/trie.c': '0a399ba6d183ceef17f7b97a96587e84462eee664960b4db8b8fe68adcb9813a',
 'drivers/net/virtio/virtio_ethdev.c': '0eb2d64011c3b93a04e70319f48e77b8f70a6ff1ac6c0d39edb269ee801949e3'
}
for file, expected in audited_hashes.items():
    assert hashlib.sha256((s/file).read_bytes()).hexdigest() == expected, ('Audited dispatch source changed', file)

# Explicit compiler AVX512 object variants are recorded, not globally permitted.
variant_guards = {
 'lib/librte_net/net_crc_avx512.c': 'rte_net_crc.c:167-193 CPU AVX512F/BW/DQ/VL/PCLMUL/VPCLMUL checks; handler additionally needs width512. Constructor initialization checks CPU flags even before EAL args.',
 'lib/librte_acl/acl_run_avx512.c': 'rte_acl.c:151-180 CPU AVX512F/VL/CD/BW checks. X32 requires width512; X16 requires width256 AND AVX512 CPU flags. Width256 alone is not an ISA ban.',
 'lib/librte_fib/dir24_8_avx512.c': 'dir24_8.c:69-71 CPU AVX512F and width512 guard.',
 'lib/librte_fib/trie_avx512.c': 'trie.c:53-55 CPU AVX512F and width512 guard.',
 'drivers/net/iavf/iavf_rxtx_vec_avx512.c': 'iavf_rxtx.c:2444-2447 and2545-2548 require CPU AVX512F/BW and width512 for RX/TX. Unused hardware PMD.',
 'drivers/net/ice/ice_rxtx_vec_avx512.c': 'ice_rxtx.c:3059-3063 and3315-3319 require CPU AVX512F/BW and width512 for RX/TX. Unused hardware PMD.',
 'drivers/net/virtio/virtio_rxtx_packed_avx.c': 'virtio_ethdev.c:2420-2425 requires CPU AVX512F and width512. Unused hardware PMD.'
}
march_exceptions = {'drivers/net/iavf/iavf_rxtx_vec_avx512.c', 'drivers/net/ice/ice_rxtx_vec_avx512.c'}
commands = json.loads((b/'compile_commands.json').read_text())
variants, pmd_commands = [], []
for c in commands:
    command = c.get('command', ' '.join(c.get('arguments', [])))
    assert '-march=native' not in command, c['file']
    source = (Path(c['directory'])/c['file']).resolve()
    try:
        relative = source.relative_to(s.resolve()).as_posix()
    except ValueError:
        relative = str(source)
    march = re.findall(r'(?<!\S)-march=([^\s]+)', command)
    assert march, c['file']
    if march[-1] != 'haswell':
        assert relative in march_exceptions and march[-1] == 'skylake-avx512', (relative, march)
        assert all(x == 'haswell' for x in march[:-1]), (relative, march)
    explicit_avx512 = bool(re.search(r'(?<!\S)-mavx512', command)) or march[-1] == 'skylake-avx512'
    if explicit_avx512:
        assert relative in variant_guards, ('Unexpected AVX512 object', relative)
        variants.append({'file': relative, 'march': march, 'dispatch_guard': variant_guards[relative]})
    if relative.startswith(('drivers/net/mlx5/', 'drivers/net/ixgbe/')):
        assert not explicit_avx512 and march[-1] == 'haswell', ('Active PMD unexpectedly AVX512', relative)
        pmd_commands.append({'file': relative, 'march': march})
active_pmd = 'mlx5' if a.role == 'gnb' else 'ixgbe'
assert any(c['file'].startswith(f'drivers/net/{active_pmd}/') for c in pmd_commands), active_pmd
libraries = {}
for name in ['librte_eal.so.21', 'librte_ethdev.so.21', f'librte_net_{active_pmd}.so.21']:
    matches = list((prefix/'lib').rglob(name))
    assert matches, name
    for file in matches:
        assert file.resolve().is_relative_to(prefix.resolve()), file
        libraries[str(file)] = {'sha256': hashlib.sha256(file.read_bytes()).hexdigest(),
                               'dynamic': subprocess.check_output(['readelf', '-d', str(file)], text=True)}
ealdata = (prefix/'lib/librte_eal.so.21').read_bytes()
marker = b'DPDK_PLUGIN_PATH='
at = ealdata.find(marker)
assert at >= 0
pmd_path = Path(ealdata[at+len(marker):].split(b'\0', 1)[0].decode())
assert pmd_path.is_dir() and pmd_path.resolve().is_relative_to(prefix.resolve()), pmd_path
record = {'validation_revision': 2, 'prefix': str(prefix), 'dpdk_version': '20.11.10',
          'baseline_machine': 'haswell', 'cpu_avx2': True, 'cpu_avx512f': False,
          'required_eal_argument': '--force-max-simd-bitwidth=256',
          'compile_commands_checked': len(commands), 'audited_dispatch_source_hashes': audited_hashes,
          'audited_variant_objects': variants, 'active_pmd_commands': pmd_commands,
          'embedded_pmd_path': str(pmd_path), 'libraries': libraries,
          'runtime_note': 'New prefix/lib must precede old deps/lib, including driverdir=olddeps. Verify live mapped EAL and role PMD using verify_owned_runtime.py. 256 limits vector width; CPU flags independently prevent all AVX512 ISA variants on these owned CPUs.'}
if not a.check_only:
    assert log.is_dir()
    temporary = log/'manifest.json.pending'
    temporary.write_text(json.dumps(record, indent=2)+'\n')
    temporary.replace(log/'manifest.json')
print('ISOLATED_HASWELL_VALIDATED_V2', a.role, len(commands), 'audited_avx512_objects', len(variants), str(prefix))
