"""GR00T fast loader with two real and ten simulation windows per microbatch."""
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from torch.utils.data import get_worker_info
from gr00t.data.dataset.fast_sharded_dataset import FastShardedMixtureDataset

N_REAL=21955
EPOCHS=4
MICRO=12
ACCUM=2
UPDATES=EPOCHS*N_REAL*6//(MICRO*ACCUM)
assert UPDATES*MICRO*ACCUM==EPOCHS*N_REAL*6


def one_epoch(lengths, n, epoch, seed, real):
    """Uniform without replacement. Rotate the sim subset between epochs."""
    sizes=np.asarray(lengths,dtype=np.int64)-15
    if real:
        assert sum(sizes)==n
        take=sizes
    else:
        assert len(sizes)==135 and np.all(sizes==1429)
        q,r=divmod(n,len(sizes))
        take=np.full(len(sizes),q,dtype=int)
        take[np.random.default_rng(seed+epoch).permutation(len(sizes))[:r]]+=1
    rng=np.random.default_rng(seed+1009*epoch)
    pieces=[]
    for i,length in enumerate(sizes):
        order=np.random.default_rng(seed+7*i).permutation(length)
        start=epoch*(n//len(sizes)) if not real else 0
        selected=order[(np.arange(take[i])+start)%length]
        rng.shuffle(selected)
        pairs=np.column_stack([np.full(len(selected),i),selected])
        pieces.extend(np.array_split(pairs,8))
    rng.shuffle(pieces)
    return np.concatenate(pieces)


def plan(datasets,seed):
    lengths=[d.episode_loader.episode_lengths for d in datasets]
    result=[]
    for epoch in range(EPOCHS):
        real=one_epoch(lengths[0],N_REAL,epoch,seed,True)
        sim=one_epoch(lengths[1],5*N_REAL,epoch,seed+999,False)
        result.append(np.concatenate([real[:,None],sim.reshape(N_REAL,5,2)],axis=1))
    return np.concatenate(result).reshape(UPDATES*ACCUM,2,6,2)


def decode(ds, pairs):
    rows=[None]*len(pairs)
    for ep in np.unique(pairs[:,0]):
        at=np.flatnonzero(pairs[:,0]==ep)
        items=ds.load_split((int(ep),pairs[at,1]))
        for pos,item in zip(at,items,strict=True):rows[pos]=item
    return rows


def fetch(ds,block):
    return [decode(ds[0],block[:,:,0].reshape(-1,2)),decode(ds[1],block[:,:,1:].reshape(-1,2))]


class Balanced(FastShardedMixtureDataset):
    def __init__(self,**kwargs):
        assert len(kwargs["datasets"])==2
        kwargs["weights"]=[1.,5.]
        # Merge the two training statistics with the very same weights.
        super().__init__(**kwargs)
        assert self.world_size==1 and [sum(d.shard_lengths) for d in self.datasets]==[N_REAL,135*1429]
        assert all(d.action_horizon==16 for d in self.datasets)
        self.start_step=0

    def __iter__(self):
        info=get_worker_info()
        worker,workers=(info.id,info.num_workers) if info else (0,1)
        ds=self.datasets
        # The loader above the dataset consumes complete 12-sample batches
        # round-robin. Partition batches, never independent source draws.
        batches=plan(ds,self.seed)[self.start_step*ACCUM+worker::workers]
        rng=np.random.default_rng(self.seed+worker)
        print("C6_MIX worker",worker,"batches",len(batches),"per batch 2 real 10 sim",flush=True)
        def chunks():
            while True:
                for i in range(0,len(batches),128):
                    yield batches[i:i+128]
        pending=chunks()
        with ThreadPoolExecutor(1) as pool:
            future=pool.submit(fetch,ds,next(pending))
            while True:
                items=future.result()
                future=pool.submit(fetch,ds,next(pending))
                assert len(items[0])*5==len(items[1])
                for buf in items:rng.shuffle(buf)
                for _ in range(len(items[0])//2):
                    for domain in rng.permutation([0]*2+[1]*10):
                        yield ds[domain].process_split_item(items[domain].pop())
