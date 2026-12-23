from gather import *
while Path('/proc/1618420').exists(): time.sleep(2)
for j in range(4):
 gather()
 ids=[i for i in range(1,101) if not (D/'baked'/('%02d.npz'%i)).exists()]
 print('missing',ids,flush=True)
 if not ids:break
 chunks=[ids[::2],ids[1::2]]
 if not chunks[1]:chunks[1]=[2]+ids
 if j>0:chunks=[[3,2,12,1][:j]+c for c in chunks]
 args=[]
 for n,c in enumerate(chunks):args+=['gfix%d_%d'%(j,n),' '.join(map(str,c)),str(plans.resolve())]
 subprocess.run(['bash',str(D/'pair.sh'),*args],check=True)
gather()
