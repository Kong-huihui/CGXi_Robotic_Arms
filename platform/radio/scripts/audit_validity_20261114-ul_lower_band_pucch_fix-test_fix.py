import ast,hashlib,json,re,sys,tempfile,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1];sys.path.insert(0,str(ROOT))
from rf_channel_plan import NAME,configure_gnb,values
class Tests(unittest.TestCase):
 def test_actual_config_and_pucch_preservation(self):
  t=ast.parse((HERE/'radio_session.py').read_text(encoding='utf8'));e={'re':re,'hashlib':hashlib}
  nodes=[n for n in t.body if isinstance(n,ast.FunctionDef) and 'ul_lower_band' in n.name]
  exec(compile(ast.Module(nodes,type_ignores=[]),'fixture','exec'),e)
  old=configure_gnb((ROOT/'private_snapshots/rf_channel_plan/gnb-273-nea2.conf').read_text(encoding='utf8'),NAME)
  new=e['configure_ul_lower_band_only'](old,True,NAME);mask=','.join(str(x) for x in range(135,272))
  self.assertEqual(new.replace('"'+mask+'"','"135,136,137,138"',1),old)
  blocked=set(range(135,272));self.assertEqual(len(blocked),137);self.assertNotIn(0,blocked);self.assertNotIn(272,blocked)
  def longest(block):
   spans=[];start=None
   for x in range(274):
    if x<273 and x not in block:
     if start is None:start=x
    elif start is not None:spans.append((start,x-start));start=None
   return max(spans,key=lambda p:p[1])
  self.assertEqual(longest(blocked),(0,135));self.assertEqual(longest(blocked|set(range(12))),(12,123))
  with tempfile.TemporaryDirectory() as td:
   config=Path(td)/'run.conf';config.write_text(new,encoding='utf8')
   m={'role':'gnb','command':['taskset','-c','8-15','main','-O',str(config)],'files':{str(config):hashlib.sha256(config.read_bytes()).hexdigest()},'experiment_options':{},'rf_channel_plan':values(NAME)}
   e['bind_ul_lower_band_only'](m,config,True,NAME)
   d=m['ul_lower_band_diagnostic'];self.assertEqual((d['blacklisted_prb_count'],d['blacklisted_prb_last'],d['unblocked_edge_prbs']),(137,271,[272]))
   config.write_text(new.replace('"'+mask+'"','"'+mask+',272"'),encoding='utf8');m['files'][str(config)]=hashlib.sha256(config.read_bytes()).hexdigest()
   with self.assertRaises(AssertionError):e['bind_ul_lower_band_only'](m,config,True,NAME)
 def test_no_code_changes_outside_explicit_fix(self):
  before=(ROOT/'radio_session.py').read_text(encoding='utf8');after=(HERE/'radio_session.py').read_text(encoding='utf8')
  restored=after.replace('range(135,272)','range(135,273)').replace('273prb-block-135-through-271-keep-pucch-edge','273prb-block-135-through-272').replace("'blacklisted_prb_last':271","'blacklisted_prb_last':272").replace("'blacklisted_prb_count':137","'blacklisted_prb_count':138").replace("'unblocked_edge_prbs':[272],",'').replace('prefer UL0..134 while retaining RB272 for PUCCH; full BWP/PRACH/HARQ unchanged','allow UL0..134, retain full BWP/PRACH/HARQ')
  self.assertEqual(restored,before)
  self.assertEqual((HERE/'run_link_trial.py').read_text(encoding='utf8'),(ROOT/'run_link_trial.py').read_text(encoding='utf8'))
if __name__=='__main__':
 r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (HERE/'test-results.json').write_text(json.dumps({'groups':r.testsRun,'passed':r.wasSuccessful(),'scope':'Actual config one-field delta; common PUCCH0/272 preserved; future scheduler max interval model; binding rejects old unsafe full mask; local only'},indent=2)+'\n')
 raise SystemExit(0 if r.wasSuccessful() else 1)
