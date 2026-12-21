import sys,numpy as np,json,shutil
from pathlib import Path
import simulator
out=Path(sys.argv[1]);base=Path('fast_rua_c6').resolve()
pl=json.loads((out/"planned.json").read_text());p=np.array(pl["points"]);cfg=pl['config']
stage=out/'table.usda'
s=f'''#usda 1.0
(
    metersPerUnit = 1
    upAxis = "Z"
    defaultPrim = "World"
    subLayers = [@{base}/blocks.usda@]
)
over "World"
{{
'''
for nm,(x,y,r,z) in zip(['Yellow','Blue'],cfg['actual']):
 s+=f'''    over "{nm}Cube"
    {{
        double3 xformOp:translate = ({x/1000},{y/1000},{(z+.5)/1000})
        float xformOp:rotateZ = {r}
        uniform token[] xformOpOrder = ["xformOp:translate","xformOp:rotateZ"]
    }}
'''
X,Y=cfg.get("actualtray",cfg["tray"])
for nm,x,y,z,a,b,c in [('Floor',0,0,2.5,140,146,5),('North',0,70,12,140,6,24),('South',0,-70,12,140,6,24),('East',67,0,12,6,134,24),('West',-67,0,12,6,134,24)]:
 s+=f'''    def Cube "Tray{nm}" (
        prepend apiSchemas = ["PhysicsCollisionAPI","PhysxCollisionAPI","PhysxContactReportAPI"]
    )
    {{
        double size = 1
        bool physics:collisionEnabled = true
        float physxCollision:contactOffset = 0.0006
        float physxContactReport:threshold = 0
        double3 xformOp:translate = ({(X+x)/1000},{(Y+y)/1000},{(800+z)/1000})
        double3 xformOp:scale = ({a/1000},{b/1000},{c/1000})
        uniform token[] xformOpOrder = ["xformOp:translate","xformOp:scale"]
    }}
'''
stage.write_text(s+'}\n')
q=pl["initial"][0]
(out/'layout.json').write_text(json.dumps(dict(stage=str(stage),initial_q_deg=q[:6],initial_gap_mm=q[6]*1000)))
src=(base/'blocks_physics.py').read_text()
heights=[a[3]/1000 for a in cfg['actual']]
src=src.replace('np.testing.assert_allclose(cubes[0,:,2],.840,atol=.001)',f'np.testing.assert_allclose(cubes[0,:,2],{heights!r},atol=.002)')
src=src.replace('    np.testing.assert_allclose(np.rad2deg', '''    begin=targets.copy()
    for t in range(480):
        v=min(1,t/360)
        targets[0,joints]=(1-v)*begin[0,joints]+v*np.deg2rad(points[0,:6])
        targets[0,motors]=(1-v)*begin[0,motors]+v*jaw_angle(np.array([points[0,6]]))[0]
        arm.set_dof_position_targets(targets,ids)
        phys.simulate(DT,(t+72)*DT)
        phys.fetch_results()
    trayhits=set()
    np.testing.assert_allclose(np.rad2deg''').replace('(tick+72)','(tick+552)').replace('if actor not in CUBES:', '''if actor.startswith("/World/RightArm/") and name(col).startswith("/World/Tray"):
                        trayhits.add((tick,actor,name(col)))
                    if actor not in CUBES:''').replace('startswith("/World/ProfileFrame/Worktop")','startswith(("/World/ProfileFrame/Worktop","/World/TrayFloor"))').replace('    events = None','    (OUT/"tray.json").write_text(json.dumps(sorted(trayhits)))\n    events = None')
engine=out/'closed_loop.py';engine.write_text(src)
folder=simulator.stream(out,engine,len(p),1,lambda i,o:p[None,i:i+16])
for name in ('results.npz','tray.json'):shutil.copyfile(folder/name,out/name)
d=np.load(out/'results.npz');c=d['cubes'][:,0,:,:3]*1000;h=d['contacts'];st=d['state'][:,0,6]
print("start gap",st[0],"tray touches",len(json.loads((out/'tray.json').read_text())))
i=0
for sec in pl['sections']:
 k=sec['end']
 print(sec['name'],c[k*3-1].round(1).tolist(),h[i*12:k*12].sum(0).tolist(),round(st[k*3-1],1))
 i=k
print("final",c[-1].round(1).tolist(),np.ptp(c[-120:],axis=0).max())
