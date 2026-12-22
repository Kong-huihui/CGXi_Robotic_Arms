from pathlib import Path
r=Path.home()/'fix_oran/hardware_migration_20261113/ran'
p=r/'radio/CMakeLists.txt'
s=p.read_text()
if 'OAI_DPDKRF' not in s:
 s+='\nadd_boolean_option(OAI_DPDKRF OFF "Activate the isolated DPDKRF backend" OFF)\nif(OAI_DPDKRF)\n  add_subdirectory(DPDKRF)\nendif()\n'
 p.write_text(s)
p=r/'radio/COMMON/common_lib.h'; s=p.read_text()
if 'DPDKRF_DEV' not in s:
 s=s.replace('  MAX_RF_DEV_TYPE','  DPDKRF_DEV,\n  MAX_RF_DEV_TYPE')
 p.write_text(s)
p=r/'radio/COMMON/common_lib.c'; s=p.read_text()
if '"DPDKRF"' not in s:
 s=s.replace('"RFSIMULATOR"};','"RFSIMULATOR", "DPDKRF"};')
 p.write_text(s)
print('Installed explicit DPDKRF build option and device identity')
