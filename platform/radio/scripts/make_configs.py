from pathlib import Path
import re
r=Path.home()/'fix_oran/hardware_migration_20261113'
s=Path('/home/yuzhuo/fix_oran/wang_gnb/ran/targets/PROJECTS/GENERIC-NR-5GC/CONF/oiwireless.gnb.sa.band78.273PRB.dpdk.conf').read_text()
s=s.replace('gNB-OI-Wireless','gNB-Own-DPDKRF')
s=re.sub(r'do_SRS\s*=\s*1;', 'do_SRS = "periodic";', s)
s=s.replace('mcc = 466; mnc = 92;', 'mcc = 001; mnc = 01;')
s=s.replace('sst = 1;', 'sst = 1; sd = 0x000001;')
s=s.replace('tracking_area_code = 100;', 'tracking_area_code = 1;')
s=s.replace('172.11.200.14','127.0.0.5').replace('172.11.200.1/24','127.0.0.1')
s=re.sub(r'^\s*ai_rx_port\s*=.*$', '',s,flags=re.M)
s=s.replace('dev=pciex:0,auxdac1=1508','dpdkrf:explicit-pci-environment')
s=s.replace('#  ru_thread_core = 2;','ru_thread_core = 8;')
s=s.replace('prach_dtx_threshold = 120;', 'prach_dtx_threshold = 120;\n  L1_rx_thread_core = 10;\n  L1_tx_thread_core = 12;')
s+='\n# Explicit isolated backend selection; no UHD/NI-RIO initialization.\n'
for security in ('nea0','nea2'):
 text=s.replace('ciphering_algorithms = ( "nea0" )','ciphering_algorithms = ( "'+security+'" )')
 (r/'configs'/('gnb-273-'+security+'.conf')).write_text(text)
print('Generated local-core 100MHz/SISO profiles, NEA0 and NEA2 separately')
