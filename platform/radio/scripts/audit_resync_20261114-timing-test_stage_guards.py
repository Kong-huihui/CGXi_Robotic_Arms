"""Local-only guard/argv regression tests; never SSH, compiler, RF or apply."""
from pathlib import Path,PurePosixPath
import contextlib,io,json,shlex,sys,unittest
from unittest.mock import patch
import stage_resync_candidate as m

PLAN=json.loads((Path(__file__).parent/'ninja-readonly-plan.json').read_text())
class Guards(unittest.TestCase):
 def setUp(self):
  for name,value in [('ROOT','/home/kong/fix_oran/hardware_migration_20261113'),
   ('SOURCE','/home/kong/fix_oran/hardware_migration_20261113/ran/executables/nr-ue.c')]:
   context=patch.object(m,name,PurePosixPath(value));context.start();self.addCleanup(context.stop)
 def test_exact_redirects_only(self):
  stage=m.ROOT/'backups/ue-cell-search-TEST/stage'
  c,l=m.commands_for_stage(PLAN['compile'],PLAN['link'],stage)
  originalc=shlex.split(PLAN['compile']);originall=shlex.split(PLAN['link'])[2:-2]
  self.assertEqual(sum(x!=y for x,y in zip(c,originalc)),4)
  self.assertEqual(sum(x!=y for x,y in zip(l,originall)),2)
  self.assertEqual(len(c),len(originalc));self.assertEqual(len(l),len(originall))
  self.assertEqual(c[c.index('-c')+1],str(stage/'nr-ue.c'))
  self.assertEqual(l[l.index('-o')+1],str(stage/'nr-uesoftmodem'))
 def test_unknown_commands_rejected(self):
  pairs=[(PLAN['compile']+' && touch /tmp/not-allowed',PLAN['link']),
   (PLAN['compile'].replace('/usr/bin/cc ','/tmp/cc ',1),PLAN['link']),
   (PLAN['compile'].replace('-DNR_UE_CAPABILITY_SLOT_RX_TO_TX=3','-DNR_UE_CAPABILITY_SLOT_RX_TO_TX=5'),PLAN['link']),
   (PLAN['compile'],PLAN['link'].replace('-o nr-uesoftmodem ','-o other ',1)),
   (PLAN['compile'],PLAN['link']+' && true'),
   (PLAN['compile'].replace('-MF ','-INVALID ',1),PLAN['link'])]
  for c,l in pairs:
   with self.subTest(c=c[:50],l=l[-50:]):
    with self.assertRaises(AssertionError):m.commands_for_stage(c,l,m.ROOT/'backups/ue-cell-search-TEST/stage')
 def test_default_only_inspects(self):
  with patch.object(sys,'argv',['helper']),patch.object(m,'inspect',return_value={'status':'inspect'}) as inspect,patch.object(m,'apply') as apply,contextlib.redirect_stdout(io.StringIO()):
   m.main();inspect.assert_called_once();apply.assert_not_called()
 def test_rollback_needs_execute(self):
  with patch.object(sys,'argv',['helper','--rollback','/tmp/no']),patch.object(m,'rollback') as rollback:
   with self.assertRaises(AssertionError):m.main()
   rollback.assert_not_called()
 def test_inline_never_executes(self):
  with patch.dict(m.__dict__,{'INLINE_ASSETS':{}}),patch.object(m,'inspect') as inspect:
   with self.assertRaises(AssertionError):m.apply()
   inspect.assert_not_called()
 def test_production_patch_not_nominal_bound(self):
  patchtext=(Path(__file__).parent/'cell-search-context.patch').read_text()
  for f in ('3349380000','3350820000'):self.assertNotIn(f,patchtext)
if __name__=='__main__':unittest.main()
