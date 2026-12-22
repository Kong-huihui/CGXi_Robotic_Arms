"""Exercise GR00T video loading, per-domain statistics and the two-worker schedule on CPU."""
import json
import shutil
import numpy as np
from c6_config import c6_config, EmbodimentTag
from gr00t.data.dataset.fast_sharded_dataset import FastShardedSingleStepDataset
from gr00t.data.stats import generate_rel_stats, generate_stats
from balanced import Balanced, N_REAL, EPOCHS, UPDATES, plan
from mix_data import DST, read, write


class Inspect:
    def set_statistics(self,stats,override):
        self.stats=stats

    def __call__(self,messages):
        step=messages[0]["content"]
        assert "plush" in step.text
        for k,n in [("single_arm",6),("gripper",1)]:
            assert step.states[k].shape==(1,n) and step.actions[k].shape==(16,n)
            assert np.isfinite(step.actions[k]).all()
        return step.text


def check():
    tag=EmbodimentTag.NEW_EMBODIMENT
    datasets=[]
    for kind in ["real","sim"]:
        path=DST/kind/"train"
        generate_stats(path)
        generate_rel_stats(path,tag)
        for name in ("stats.json","relative_stats.json"):
            shutil.copyfile(path/"meta"/name,path.parent/"validation/meta"/name)
        for split in ("train","validation"):
            ds=FastShardedSingleStepDataset(dataset_path=DST/kind/split,embodiment_tag=tag,
                   modality_configs=c6_config,shard_size=512,episode_sampling_rate=.1,ffmpeg_threads=1)
            if split=="train":datasets.append(ds)
            inspect=Inspect()
            ds.set_processor(inspect)
            for i,n in enumerate(ds.episode_loader.episode_lengths):
                indices=np.array([0,n//2,n-16])
                frame=ds.episode_loader.load_episode(i,select_frames=lambda _:indices)
                for key in ("beam","right_wrist"):
                    for t in indices:
                        a=np.asarray(frame["video."+key].iloc[t])
                        assert a.shape==(256,256,3) and a.dtype==np.uint8 and np.ptp(a)>32
                for t in indices:ds.get_datapoint(frame,int(t))
            print("LOADER OK",kind,split,i+1)
    mix=Balanced(datasets=datasets,weights=[1,5],processor=Inspect(),seed=42,
                 num_shards_per_epoch=20,override_pretraining_statistics=True)
    schedule=plan(datasets,42)
    assert schedule.shape==(UPDATES*2,2,6,2)
    for epoch in schedule.reshape(EPOCHS,N_REAL,6,2):
        for k,idx in enumerate([epoch[:,0],epoch[:,1:].reshape(-1,2)]):
            lengths=np.asarray(datasets[k].episode_loader.episode_lengths)
            assert len(np.unique(idx[:,0]))==len(lengths)
            assert np.all(idx[:,1]>=0) and np.all(idx[:,1]<(lengths[idx[:,0]]-15))
            assert len(np.unique(idx,axis=0))==len(idx)
    examples=iter(mix)
    for _ in range(24):
        assert "plush" in next(examples)
    examples.close()
    report=dict(real=N_REAL*4,sim=N_REAL*4*5,train_episodes=[27,135],
                validation_episodes=[3,15],epochs=EPOCHS,steps=UPDATES,batch=12,
                gradient_accumulation=2,windows_per_batch=[2,10],all_checks_passed=True)
    write(DST/"checked.json",report)
    print("MIX_OK",json.dumps(report))


if __name__=="__main__":check()
