import json,os,time
from pathlib import Path
from pico_guard import require,Q_TOL
import numpy as np
class Start:
    def __init__(self,job,out,panel):
        self.job,self.out,self.panel=job,out,panel
        self.events={}
        self.token=(job/'token').read_text().strip()
        self.file=panel/('start-'+self.token)
    def event(self,k,t=None):
        if k not in self.events:
            self.events[k]=time.time() if t is None else t
            p=self.out/'times.tmp'
            p.write_text(json.dumps(self.events))
            p.replace(self.out/'times.json')
            print('TIMING',k,self.events[k],flush=True)
    def wait(self,d):
        require(not self.file.exists(),'old start')
        self.event('ready')
        while True:
            require(not any((p/'stop.request').exists() for p in (self.job,self.out,self.panel)) and not (self.panel/'panel.closed').exists(),'stopped before start')
            require((self.job/'camera.ready').exists() and not (self.job/'camera.failed').exists(),'camera unavailable')
            for p in (self.job/'camera.ready',self.panel/'panel.pid'):os.kill(int(p.read_text()),0)
            if self.file.exists():
                st=json.loads((self.panel/'panel.json').read_text())
                require(st['nonce']==self.token and st['folder']==str(self.job) and st['mode']=='waiting','different job')
                self.event('click',self.file.stat().st_mtime_ns/1e9)
                require(self.events['click']>=self.events['ready'],'old click')
                d.idle(d.guard.actual[0,:6])
                d.free_slot()
                return
            time.sleep(.012)
    def measured(self,g):
        if max(abs(g.actual[0,:6]-g.origin[0,:6]))>Q_TOL:self.event('joint_motion')
