"""Replay the newly positioned stage using the project PhysX batch checks."""
import os,runpy
from pathlib import Path
os.environ['CGXI_MEASURED_PICK']='1'
import g6_live
from sim_ros2 import plan_table_batch
plan_table_batch.SCENES=Path(os.environ['CGXI_PLANS'])
if os.environ['CGXI_IDS']=='batch':
    # Start Kit in parallel with IK. Only accept the current parent's manifest.
    ids=input().split()
    assert ids and all(i.isdecimal() for i in ids)
    os.environ['CGXI_IDS']=' '.join(ids)
runpy.run_module('sim_ros2.check_table_batch',run_name='__main__')
