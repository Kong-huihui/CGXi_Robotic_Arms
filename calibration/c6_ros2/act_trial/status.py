from pathlib import Path
import os,json,time,numpy as np
from pxr import Usd
from pico_device import ReadOnly
from read_pose import connection
from sim_ros2.pico_right import midpoint,metal_tips
stage=Usd.Stage.Open('sim_ros2/flat_d455.usda')
out=Path(os.environ['OUT'])
with connection() as link:
    d=ReadOnly(stage,*link,grasp=True,manual_recovery=True)
    g=d.guard
    m=g.models[0]
    for i in range(8):
        d.sample_bus()
        row=d.read()
        d.idle(np.array(row['q_deg']))
        g.feedback(row,running=False)
        time.sleep(.05)
    d.free_slot()
    tip=midpoint(m.forward(m.angles(g.actual))[0],metal_tips(stage))*1000
    print('8 FRAMES',row['mode'],row['moving'],d.status['queue'],row['path_status'],row['gripper'],g.width,tip,flush=True)
    (out/'state.json').write_text(json.dumps([d.record,d.status,row,tip.tolist()]))

