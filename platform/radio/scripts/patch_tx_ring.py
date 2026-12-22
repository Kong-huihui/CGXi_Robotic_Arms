"""Use the packet poller's absolute circular-buffer index, including burst prefixes."""
from pathlib import Path
import shutil
r=Path(__file__).resolve().parents[1]
role='gnb' if 'yuzhuo' in r.parts else 'ue'
d=r/('driver-source/OAI_IF' if role=='gnb' else 'driver-source/dpdkrf_v4/linux_drv/OAI_IF')
p=d/'oai_if.c';s=p.read_text()
assert 'dpdkrf_ring_offset' not in s
backup=r/'backup'/f'{role}-oai_if.before-ring.c'
assert not backup.exists();backup.write_text(s)
shutil.copyfile(r/'scripts/dpdkrf_ring.h',d/'dpdkrf_ring.h')
s='#include "dpdkrf_ring.h"\n'+s
start=s.index('\tif (timestamp < slot0_timestamp)',s.index('int32_t trx_dpdkrf_write'))
end=s.index('\n\tif (txaddr_offset + nsamps',start)
s=s[:start]+'''
    if (nsamps <= 0 || nsamps > g_frame_samples_num || cc <= 0 || cc > MAX_CHANNELS)
        return 0;
    txaddr_offset = dpdkrf_ring_offset(timestamp, gloopBackDataDelay, g_frame_samples_num);
'''.replace('MAX_CHANNELS','8' if role=='gnb' else '4')+s[end:]
p.write_text(s)
print(role,'absolute TX ring indexing applied; no change to requested transmit timestamp')
