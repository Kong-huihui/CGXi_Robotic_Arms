from feed import *
import csv,shutil
trial=sys.argv[1]
out=Path(Path(trial+'.log').read_text().splitlines()[0].split()[1])
p=Path(trial)
p.mkdir(exist_ok=True)
for f in ['results.npz','contacts.json']:
    shutil.copyfile(out/f,p/f)
data=dict(np.load(p/'results.npz'))
logs=data['log']
poses=data['pose']
hits=json.loads((p/'contacts.json').read_text())
rows=[]
def longest(mask):
    bounds=np.flatnonzero(np.diff(np.r_[0,mask.astype(int),0]))
    return int(max(bounds[1::2]-bounds[::2],default=0))
for j,c in enumerate(cases):
    t=logs[:,j]
    delta=t[:,:3]
    z=delta[:,2]
    goal=np.array([422.,-335.])
    xy=delta[:,:2]+[c['x_mm'],c['y_mm']]
    err=np.linalg.norm(xy-goal,axis=1)
    final_err=err[-1]
    contact=t[:,5]>0
    table=t[:,4]>0
    one=t[:,6]>0
    lifted=(z>=15)&contact&~table
    on_paper=(np.abs(xy[-1]-goal)<[77.5,95.]).all() and table[-1] and not one[-1]
    held=longest(lifted)>=5
    released=bool(held and on_paper)
    row=dict(id=j+1,face=c['face'],head=c['head'],edge_deg=c['edge_deg'],dx_mm=c['dx_mm'],inward_mm=c['inward_mm'],
        max_lift_mm=round(float(z.max()),3),max_held_lift_mm=round(float(z[contact].max()),3) if contact.any() else None,
        longest_both_s=round(longest(contact)/20,2),longest_held_lift_s=round(longest(lifted)/20,2),
        held=held,closest_xy_mm=round(float(err.min()),3),final_xy_error_mm=round(float(final_err),3),
        final_x_mm=round(float(xy[-1,0]),2),final_y_mm=round(float(xy[-1,1]),2),
        final_rotation_deg=round(float(t[-1,3]),2),final_gap_mm=round(float(data['state'][-1,j,6]),2),
        final_both=bool(contact[-1]),final_table=bool(table[-1]),center_on_paper_and_released=released,
        within_5mm_2deg=bool(released and final_err<=5 and t[-1,3]<=2),unexpected=hits[j])
    rows.append(row)
    print(row,flush=True)
    np.savetxt(p/f'scene_{j+1}.csv',np.c_[np.arange(len(t))/20,xy,z,t[:,3:7],data['state'][:,j],data['points'][j,1:,:6],1000*data['points'][j,1:,6]],fmt='%.6f',delimiter=',',comments='',header='t_s,x_mm,y_mm,dz_mm,rotation_deg,table,both,either,q1,q2,q3,q4,q5,q6,gap_mm,u1,u2,u3,u4,u5,u6,u_gap_mm')
with (p/'summary.csv').open('w') as f:
    writer=csv.DictWriter(f,fieldnames=rows[0].keys());writer.writeheader();writer.writerows(rows)
(p/'summary.json').write_text(json.dumps(rows,indent=2))
print('commands',data['pred'].shape,'clip travel',np.sum((data['pred'][:,:,:,6]<.05)|(data['pred'][:,:,:,6]>145)))

