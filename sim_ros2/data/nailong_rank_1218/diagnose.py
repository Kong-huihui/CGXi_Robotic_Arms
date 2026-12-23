from pathlib import Path
import numpy as np,json,sys
for n in sys.argv[1:]:
    p=Path(n)
    d=np.load(p/'results.npz')
    l=d['links'].tolist()
    fingers=[l.index('RightArm/AG105_'+k+'Pad') for k in ('Left','Right')]
    for j in range(4):
        log=d['log'][:,j]
        arm=d['arm'][::3,j]
        midpoint=(arm[:,fingers[0],:3]+arm[:,fingers[1],:3])*500
        root=d['pose'][::3,j,:3]*1000
        offset=midpoint-root
        first=lambda mask:int(np.flatnonzero(mask)[0]) if mask.any() else None
        print(n,j+1,'either',first(log[:,6]>0),'both',first(log[:,5]>0),'up',first(log[:,2]>=15),'minGap',d['state'][:,j,6].min().round(2))
        if j==3:
            for a in [160,240,320,400,480,560,720,880,1120,1440]:
                print(a,'gap',d['state'][a,j,6].round(1),'midpoint-toy',offset[a].round(1),'root',root[a].round(1),'contact',log[a,4:7])
