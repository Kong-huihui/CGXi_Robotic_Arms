"""Local argv/protection checks on actual cached Ninja graph; no compiler/network."""
from pathlib import Path,PurePosixPath
import importlib.util,json,shlex,unittest
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('fo_builder',HERE/'build_isolated.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
inv=json.loads((HERE/'build-inventory.json').read_text(encoding='utf-8'))['result']
m.SOURCE=PurePosixPath('/home/kong/fix_oran/hardware_migration_20261113/ran/openair1/PHY/nr_phy_common/src/nr_phy_common.c')
m.A=PurePosixPath('/sealed-assets')
stage=PurePosixPath('/isolated/stage')
class Recipe(unittest.TestCase):
    def test_only_three_link_inputs_and_output_change(self):
        old=shlex.split(inv['link'])[2:-2]
        new=m.link_args(inv,stage,stage/'libnr_phy_common.a',stage/'candidate')
        expected={m.NRUE_CACHE:str(stage/'nr-ue.c.o'),'libPHY_NR_UE.a':str(stage/'libPHY_NR_UE.a'),m.COMMON_LINK:str(stage/'libnr_phy_common.a')}
        positions={old.index(k):v for k,v in expected.items()};positions[old.index('-o')+1]=str(stage/'candidate')
        self.assertEqual(len(old),len(new))
        for i,(a,b) in enumerate(zip(old,new)):self.assertEqual(b,positions.get(i,a))
    def test_baseline_uses_original_common_but_preserves_active_phy(self):
        common=PurePosixPath('/original/libnr_phy_common.a')
        argv=m.link_args(inv,stage,common,stage/'baseline')
        self.assertIn(str(common),argv);self.assertIn(str(stage/'libPHY_NR_UE.a'),argv)
        self.assertNotIn('libPHY_NR_UE.a',argv);self.assertNotIn(m.NRUE_CACHE,argv)
    def test_compile_has_exact_original_flags(self):
        old=shlex.split(inv['compile']);src=stage/'nr_phy_common.c';obj=stage/'nr_phy_common.c.o'
        argv=m.compile_args(inv,src,obj)
        self.assertEqual(argv[1:5],['-iquote',str(m.SOURCE.parent),'-I','/sealed-assets/include'])
        stripped=argv[:1]+argv[5:]
        replacements={'-c':str(src),'-o':str(obj),'-MF':str(obj)+'.d','-MT':str(obj)}
        expected=list(old)
        for key,value in replacements.items():expected[expected.index(key)+1]=value
        self.assertEqual(stripped,expected)
    def test_archive_exact_members(self):
        self.assertEqual(inv['archive_members'],['nr_phy_common.c.o','nr_channel_compensation.c.o','nr_compute_llr.c.o'])
    def test_preserved_inputs_are_in_protected_inventory(self):
        p='/home/kong/fix_oran/hardware_migration_20261113/'
        for name in ('backups/ue-cell-search-20261114T081852/stage/nr-ue.c.o','private/ue-prach-linear-amp-20261114T103421/stage/libPHY_NR_UE.a','ran/openair1/PHY/NR_UE_TRANSPORT/nr_initial_sync.c','ran/openair1/PHY/NR_UE_TRANSPORT/nr_prach.c','ran/common/utils/oai_prach_linear_amp.h'):
            self.assertIn(p+name,inv['protected'])
if __name__=='__main__':unittest.main(verbosity=2)
