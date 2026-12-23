"""Counterfactual J6 readings in otherwise identical recorded ACT observations."""
from ranking import results,folder,OUT,ROOT
from infer import load,act,torch,cv2,np,HEIGHT,WIDTH
import json

@torch.inference_mode()
def probe(epoch):
    p=load(folder(epoch)/'pretrained_model')
    trials=results(epoch,[24,25,56,57])
    rows=[]
    for item in trials:
        i=item['episode']
        src=folder(epoch)/f'simulation/episode_{i:03d}/rollout.npz'
        ts=np.array([6,7,8,9,10,11,12,14,16,18])
        with np.load(src) as f:
            rgb=f['images_1hz'][ts]
            x=f['state'][20*ts].astype(np.float32)
            target=f['predicted'][20*ts,12]
        frames=np.stack([np.stack([cv2.resize(im,(WIDTH,HEIGHT),interpolation=cv2.INTER_AREA)
                               for im in group]) for group in rgb])
        # First three variants use identical images and the same other 13 states.
        # Last two substitute the matching demonstration's right camera at the same time.
        data=ROOT.parent/f'sticker200/data/episode_{i:03d}'
        ref=np.load(data/'rgb.npy',mmap_mode='r')[ts*20,2]
        rw=np.stack([cv2.resize(im,(WIDTH,HEIGHT),interpolation=cv2.INTER_AREA) for im in ref])
        states=np.tile(x,(5,1,1))
        states[[1,4],:,12]=0.
        states[2,:,12]=-1.
        states=states.reshape(-1,14)
        images=np.tile(frames,(5,1,1,1,1,1))
        images[3:,:,2]=rw
        images=images.reshape(-1,3,HEIGHT,WIDTH,3)
        obs=act.observation(torch.from_numpy(images),torch.from_numpy(states))
        y=p.predict_action_chunk(obs)[:,:,12].numpy().reshape(5,len(ts),40)
        assert np.isfinite(y).all()
        for j,t in enumerate(ts):
            row=dict(epoch=epoch,episode=i,time_s=int(t),actual_j6=float(x[j,12]),
                     original_ensemble=float(target[j]))
            for k,name in enumerate(['observed','zero','minus_one','demo_wrist_rgb','demo_wrist_rgb_zero']):
                row[name]=[round(float(a),4) for a in y[k,j,[0,10,20,39]]]
            rows.append(row)
    return rows

if __name__=='__main__':
    torch.set_num_threads(2)
    cv2.setNumThreads(1)
    dest=OUT/'diagnostics'
    dest.mkdir(exist_ok=True)
    rows=[]
    for epoch in (5,10,15,20):
        if not all((folder(epoch)/f'simulation/episode_{i:03d}/score.json').is_file()
                   for i in [24,25,56,57]):continue
        rows.extend(probe(epoch))
    (dest/'feedback.json').write_text(json.dumps(dict(lags=[0,10,20,39],rows=rows),indent=2)+'\n')
    for row in rows:
        if row['episode']==24 and row['time_s'] in (8,10,12):
            print(row['epoch'],row['time_s'],round(row['actual_j6'],2),
                  *[row[k][0] for k in ('observed','zero','demo_wrist_rgb','demo_wrist_rgb_zero')])
