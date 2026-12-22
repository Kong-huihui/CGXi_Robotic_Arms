"""Local channel/launcher/nominal gate review; no imports of launch entrypoint."""
from pathlib import Path,PurePosixPath
from types import SimpleNamespace
import ast,copy,json,re,sys,unittest
BASE=Path(__file__).resolve().parent;ROOT=BASE.parents[1];sys.path.insert(0,str(ROOT))
import rf_channel_plan as plan
import ue_software_fo as fo
from verify_ue_control import verify

def synthetic_log(nominal):
 state={'rx_hz':nominal,'tx_hz':nominal,'rate':1,'rx_gain':[30]*4,'tx_att':[0]*4,'trigger':31}
 row={'phase':'startup','expected':state,'observed':state,'state_verified':True,'mismatch_mask':0,'queued_target':1,'completed':1}
 return 'DPDKRF_UE_CONTROL_STATE '+json.dumps(row)+'\nDPDKRF_RX_SCALE shift=1\nGot synch: hw_slot_offset 0, carrier off -400 Hz\n'
class ChannelReview(unittest.TestCase):
 def test_frequency_geometry(self):
  x=plan.values()
  self.assertEqual(x['nominal_hz'],3350820000);self.assertEqual(x['translation_from_legacy_hz'],1440000)
  self.assertEqual(x['point_a_hz'],3301680000);self.assertEqual(x['ssb_hz'],3349920000)
  self.assertEqual(x['channel_lower_hz'],3300820000);self.assertEqual(x['channel_upper_hz'],3400820000)
  self.assertEqual(x['ssb_start_subcarrier'],1488);self.assertEqual(x['prbs'],273)
  self.assertEqual((x['point_a_arfcn']-620016,x['ssb_arfcn']-623232),(96,96))
 def test_real_cached_configs_only_two_numeric_anchors_change(self):
  paths=list((ROOT/'private_snapshots/bearer_audit').glob('*gnb*.conf'));self.assertGreaterEqual(len(paths),2)
  rx=re.compile(r'^\s*([A-Za-z_]\w*)\s*=\s*([^;]+);',re.M)
  for p in paths:
   with self.subTest(path=p.name):
    old=p.read_text(encoding='utf-8');new=plan.configure_gnb(old)
    a=dict(rx.findall(old));b=dict(rx.findall(new));self.assertEqual(a.keys(),b.keys())
    changed={k:(a[k],b[k]) for k in a if a[k]!=b[k]}
    self.assertEqual(changed,{'absoluteFrequencySSB':('623232','623328'),'dl_absoluteFrequencyPointA':('620016','620112')})
    self.assertEqual(plan.validate_gnb(new),plan.values())
 def test_mismatched_legacy_inputs_fail(self):
  old=(ROOT/'private_snapshots/bearer_audit/gnb-config.conf').read_text(encoding='utf-8')
  cases=[old+'\nul_absoluteFrequencyPointA = 620016;\n',old+'\nabsoluteFrequencySSB = 623232;\n',
   old.replace('dl_carrierBandwidth  = 273','dl_carrierBandwidth  = 217')]
  # Match actual formatting rather than assuming spaces in cached source.
  cases[-1]=re.sub(r'(dl_carrierBandwidth\s*=\s*)273',r'\g<1>217',old)
  self.assertNotEqual(cases[-1],old)
  for text in cases:
   with self.assertRaises(AssertionError):plan.configure_gnb(text)
 def test_binding_rejects_changed_plan_or_sha(self):
  binding=plan.manifest_binding();self.assertEqual(plan.verify_binding(binding),3350820000)
  for key in ('nominal_hz','ssb_arfcn','prbs','helper_sha256'):
   changed=copy.deepcopy(binding);changed[key]='bad'
   with self.assertRaises(AssertionError):plan.verify_binding(changed)
 def test_actual_ue_args_ast(self):
  tree=ast.parse((ROOT/'radio_session.py').read_text(encoding='utf-8'))
  nodes=[n.value for n in ast.walk(tree) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='args' for t in n.targets)
         and isinstance(n.value,ast.List) and any(isinstance(e,ast.Constant) and e.value=='--band' for e in n.value.elts)]
  self.assertEqual(len(nodes),1)
  for profile in (None,'e4','e6'):
   a=SimpleNamespace(rxgain=30,txgain=0,ue_worker_profile=profile,pcore_workers=False,ue_wide_cpus=False)
   argv=eval(compile(ast.Expression(nodes[0]),'<UE argv AST>','eval'),{'a':a,'root':PurePosixPath('/root/fixture'),'NOMINAL':plan.NOMINAL,'SSB_START':plan.SSB_START})
   for key,value in {'-C':'3350820000','-r':'273','--numerology':'1','--band':'78','--ssb':'1488','--ue-nb-ant-rx':'1','--ue-nb-ant-tx':'1'}.items():
    self.assertEqual(argv.count(key),1);self.assertEqual(argv[argv.index(key)+1],value)
 def test_new_live_log_and_legacy_offline_boundary(self):
  new=synthetic_log(plan.NOMINAL);old=synthetic_log(plan.LEGACY_NOMINAL)
  self.assertTrue(fo.verify_nominal_log(new,verify,nominal_hz=plan.NOMINAL)['state_verified'])
  self.assertFalse(fo.verify_nominal_log(old,verify,nominal_hz=plan.NOMINAL)['state_verified'])
  self.assertFalse(fo.verify_nominal_log(synthetic_log(49140000),verify,nominal_hz=plan.NOMINAL)['state_verified'])
  self.assertTrue(fo.verify_nominal_log(old,verify)['state_verified']) # historical evidence only
if __name__=='__main__':unittest.main()
