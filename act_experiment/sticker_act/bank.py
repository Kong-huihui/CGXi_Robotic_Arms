"""Resize RGB once. Keep uint8 images, never frozen features. Split storage over host and GPU."""
from pathlib import Path
import sys, json, hashlib, csv, os, time
import concurrent.futures as cf
import numpy as np
import torch
import cv2

ROOT=Path(__file__).resolve().parent
OUT=ROOT/"run"
OLD=ROOT.parent/"vision_act"/"expanded"
DATA=ROOT.parent/"sticker200"
sys.path[:0]=[str(ROOT.parent),str(DATA)]
import experiment as act
from dataset import StickerDataset

HEIGHT, WIDTH = 120,192
SEED=20261213

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def write(path,value):
    tmp=path.with_suffix(path.suffix+".part")
    tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+"\n")
    tmp.replace(path)

def get_split(split):
    ds=StickerDataset(split,image_size=(WIDTH,HEIGHT))
    records=[]
    for folder in ds.episodes:
        m=json.loads((folder/"episode.json").read_text())
        assert m['standing'] and m['success'] and m['fps']==20 and m['physics_hz']==240
        assert m['cameras']==['Overhead','Left wrist','Right wrist']
        records.append(m)
    return ds,records

class Bank:
    def __init__(self,split,device_count):
        t=time.monotonic()
        ds,self.meta=get_split(split)
        n=len(ds)
        self.offsets=ds.offsets
        self.n=n
        self.ids=[r['case']['idx'] for r in self.meta]
        self.states=torch.empty(n,14)
        self.actions=torch.empty_like(self.states)
        self.ends=torch.empty(n,dtype=torch.long)
        self.g=device_count
        shape=(3,HEIGHT,WIDTH,3)
        self.gpu=torch.empty((device_count,*shape),device='cuda',dtype=torch.uint8)
        self.cpu=torch.empty((n-device_count,*shape),dtype=torch.uint8)
        host=self.cpu.numpy()
        def episode(i):
            folder=ds.episodes[i]
            a,b=ds.offsets[i:i+2]
            with np.load(folder/'signals.npz') as f:
                self.states[a:b]=torch.from_numpy(f['state'])
                self.actions[a:b]=torch.from_numpy(f['action'])
            self.ends[a:b]=b
            rgb=np.load(folder/'rgb.npy',mmap_mode='r')
            assert rgb.shape==(b-a,3,160,256,3) and rgb.dtype==np.uint8
            tmp=host[a-device_count:b-device_count] if a>=device_count else np.empty((b-a,*shape),np.uint8)
            for v,out in zip(rgb.reshape(-1,160,256,3),tmp.reshape(-1,HEIGHT,WIDTH,3)):
                cv2.resize(v,(WIDTH,HEIGHT),dst=out,interpolation=cv2.INTER_AREA)
            if a<device_count:
                take=min(device_count,b)-a
                self.gpu[a:a+take].copy_(torch.from_numpy(tmp[:take]))
                if b>device_count: host[:b-device_count]=tmp[take:]
        cv2.setNumThreads(1)
        with cf.ThreadPoolExecutor(max_workers=6) as pool:
            for i,_ in enumerate(pool.map(episode,range(len(self.ids))),1):
                if i%40==0: print("READ",split,i,round(time.monotonic()-t,1))
        self.states,self.actions,self.ends=[a.cuda() for a in (self.states,self.actions,self.ends)]
        assert torch.isfinite(self.states).all() and torch.isfinite(self.actions).all()
        print("READY",split,len(ds.episodes),n,round(time.monotonic()-t,1))
    def fetch(self,index):
        if self.g==0: return self.cpu.index_select(0,index).to('cuda',non_blocking=True)
        on_gpu=index<self.g
        local=index[on_gpu]
        rest=index[~on_gpu]-self.g
        # Images and continuous signals use the same episode-aware ordering.
        out=torch.empty((len(index),*self.cpu.shape[1:]),device='cuda',dtype=torch.uint8)
        j=torch.where(on_gpu)[0]
        k=torch.where(~on_gpu)[0]
        out.index_copy_(0,j.cuda(non_blocking=True),self.gpu.index_select(0,local.cuda(non_blocking=True)))
        out.index_copy_(0,k.cuda(non_blocking=True),self.cpu.index_select(0,rest).cuda(non_blocking=True))
        return out
