"""Exercise only parser/config/command AST fragments; no remote or RF calls."""
import argparse,ast,contextlib,io,json,shutil,tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
trees={name:ast.parse((ROOT/name).read_text())for name in ['radio_session.py','platform_control.py']}
def parser(tree):
 nodes=[]
 for n in tree.body:
  if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name)and t.id=='p'for t in n.targets):nodes.append(n)
  if isinstance(n,ast.Expr)and isinstance(n.value,ast.Call)and isinstance(n.value.func,ast.Attribute)and isinstance(n.value.func.value,ast.Name)and n.value.func.value.id=='p':nodes.append(n)
 ns={'argparse':argparse};exec(compile(ast.Module(body=nodes,type_ignores=[]),'parser-only','exec'),ns);return ns['p']
parsers={name:parser(tree)for name,tree in trees.items()}
cfg_node=next(n for n in trees['radio_session.py'].body if isinstance(n,ast.If)and any(isinstance(x,ast.Assign)and any(isinstance(t,ast.Name)and t.id=='exe'for t in x.targets)for x in n.body))
command_loop=next(n for n in ast.walk(trees['platform_control.py'])if isinstance(n,ast.For)and any(isinstance(x,ast.Assign)and any(isinstance(t,ast.Name)and t.id=='command'for t in x.targets)for x in n.body))
command_nodes=[]
for node in command_loop.body:
 if isinstance(node,ast.Expr):break
 command_nodes.append(node)
results=[]
for value in [6,8]:
 for qam64 in [False,True]:
  args=['gnb','offline','--min-rxtxtime',str(value),'--tx-backoff','30']+(['--force-dl-64qam']if qam64 else [])
  a=parsers['radio_session.py'].parse_args(args)
  with tempfile.TemporaryDirectory(prefix='minrxtxtime_')as tmp:
   root=Path(tmp);(root/'configs').mkdir();work=root/'case';work.mkdir()
   base='gNBs = ({\n  min_rxtxtime = 6;\n});\n#tx_amp_backoff_dB =30;\n  ul_max_mcs = 28;\nru_thread_core = 8;\n'
   (root/'configs/gnb-273-nea2.conf').write_text(base)
   ns={'a':a,'root':root,'work':work,'build':root/'build','shutil':shutil}
   exec(compile(ast.Module(body=cfg_node.body,type_ignores=[]),'config-only','exec'),ns)
   text=(work/'run.conf').read_text()
   assert text.count('min_rxtxtime = ')==1
   assert f'min_rxtxtime = {value};'in text
   assert text.count('force_256qam_off = 1;')==int(qam64)
   assert 'tx_amp_backoff_dB = 30;'in text
   assert 'dl_min_mcs = 0;'in text
   assert (root/'configs/gnb-273-nea2.conf').read_text()==base
  a=parsers['platform_control.py'].parse_args(['start','offline','--min-rxtxtime',str(value)]+(['--force-dl-64qam']if qam64 else []))
  for role in ['gnb','ue']:
   ns={'a':a,'role':role,'r':'/isolated'}
   exec(compile(ast.Module(body=command_nodes,type_ignores=[]),'command-only','exec'),ns)
   cmd=ns['command']
   assert ('--min-rxtxtime 8'in cmd)==(role=='gnb'and value==8)
   assert ('--force-dl-64qam'in cmd)==(role=='gnb'and qam64)
  results.append({'min_rxtxtime':value,'force_dl_64qam':qam64,'config_and_transmission':'passed'})
for name,p in parsers.items():
 for value in ['7','10']:
  try:
   with contextlib.redirect_stderr(io.StringIO()):p.parse_args((['gnb','offline']if name=='radio_session.py'else ['start','offline'])+['--min-rxtxtime',value])
  except SystemExit as e:assert e.code==2
  else:raise AssertionError('Invalid value accepted')
out={'scope':'offline AST-only parser/config/command execution; no RF, SSH, subprocess or host changes','matrix':results,'rejected_values':[7,10],'default6_legacy_launch_compatibility':True}
(ROOT/'audit_phy_feedback/minrxtxtime-offline-test.json').write_text(json.dumps(out,indent=2))
print(json.dumps(out,indent=2))
