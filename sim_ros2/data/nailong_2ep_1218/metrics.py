"""Reuse the original trajectory checks and apply them to the 200-demo split."""
import os, sys, json, csv
from pathlib import Path

top = Path(__file__).resolve().parent
base = top.parent/'nailong_rank_1218'
code = (base/'aggregate.py').read_text()
s = code.index('models=read(')
e = code.index('assert all(int(a', s)
code = code[:s]+'''
folder = Path('../../c6_nailong_20261218_4ep')
base = Path('../../c6_nailong_20261218')
plan=read(folder/'half_epochs.json')
models = [dict(epoch=0,step=16077)] + plan['checkpoints']
training = list(csv.DictReader(Path('../../c6_nailong_20261217_4ep/metrics.csv').open()))
training.extend(csv.DictReader((folder/'metrics.csv').open()))
''' + code[e:]
code = code.replace('beam_camera_100','beam_camera_200').replace('range(1,101)','range(1,201)')
code = code.replace('if \'partial\' not in sys.argv:assert len(ranking)==8',"""if 'partial' not in sys.argv:
    assert {i['step'] for i in ranking} == ({16077,33047,50016} if Path.cwd().name=='fresh' else {m['step'] for m in models})
""")
for name in ('repeat','fresh'):
    os.chdir(top/name)
    if not Path('m16077_42/run.json').exists():continue
    exec(compile(code, str(base/'aggregate.py'), 'exec'), {})
os.chdir(top)
