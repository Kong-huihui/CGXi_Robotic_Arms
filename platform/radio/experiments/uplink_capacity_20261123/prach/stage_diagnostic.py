"""Reuse the isolated one-object build/transaction procedure for PRACH logging."""
import hashlib
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
TEMPLATE=HERE.parent/'pusch_energy'
PATCH='prach-rx-observation.patch'
assert hashlib.sha256((HERE/PATCH).read_bytes()).hexdigest()=='4b4e6a9ccdd8c7d118f1e343d1cb60ae271c109528c557beb5447559100361e9'
transforms = {
    'ulcap_pusch_energy_':'ulcap_prach_diag_',
    'openair1/PHY/NR_TRANSPORT/nr_ulsch_demodulation.c':'openair1/SCHED_NR/nr_prach_procedures.c',
    'nr_ulsch_demodulation.c':'nr_prach_procedures.c',
    'libPHY_NR.a':'libSCHED_NR_LIB.a',
    'CMakeFiles/PHY_NR.dir':'CMakeFiles/SCHED_NR_LIB.dir',
    'same-symbol-fft-energy.patch':PATCH,
    '3d974a2147214cf620c9492177c802e6ab8e20f6ec79f3cc676c2de97e28485e':'d5671610611c5c647dd83e8c298b273c07a61346b16df91eadfef22f76a78c8a',
    '672858b633050ba5ee59d2ca212ed46d662ee98553fa33a84ffa216cbba368a0':'50e831626f74b1745c792c13c482f61e7a03ae21a6a75ac0288d54da7bdd3428',
    'ea0386bbdbe2ab599226b2c8b2839e663fc39a1a9a37d2855bf457a0267b70e9':'245507a1b4a500f756387a38b9df0904c58ea79065f8ce388e12d95b5819df5d',
    '0b38644e582e9e655ccdea491864fa046bae9301a26bcc452268c9604bd2c6df':'59ca43a1f2b9688f316123478e9b7c830949bf66d34520ad2ed1626b09a97cc1',
    '20c6e67634e487ead7ac77bd2f39190ba303e02d8f18f783c833b7a07b7ad7d1':'4b4e6a9ccdd8c7d118f1e343d1cb60ae271c109528c557beb5447559100361e9',
    'phy_energy_build_receipt':'prach_diagnostic_build_receipt',
}

def convert(name):
    text=(TEMPLATE/name).read_text(encoding='utf-8')
    for before,after in transforms.items():text=text.replace(before,after)
    return text

def write(name,text):
    compile(text,name,'exec')
    (HERE/name).write_text(text,encoding='utf-8',newline='\n')

write('build_isolated.py',convert('build_isolated.py'))
text=convert('remote_build.py')
start=text.index('    verified=run(')
end=text.index('    try:\n',start)
text=text[:start]+text[end:]
text=text.replace("files=[patch,'build_isolated.py','verify.py','energy_harness.c']", "files=[patch,'build_isolated.py']")
write('remote_build.py',text)
subprocess.run([sys.executable,'-u','-X','utf8',str(HERE/'remote_build.py')],check=True)

receipt=hashlib.sha256((HERE/'built-manifest.json').read_bytes()).hexdigest()
write('switch.py',convert('switch.py').replace('4de5c4181b6133311a301e3a8fce15be671b3ea4a0b734a3e49fcac21c25df69',receipt))
write('remote_switch.py',convert('remote_switch.py'))
