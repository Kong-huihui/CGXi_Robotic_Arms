"""Create a local gallery from measured starts and three recordings per episode."""
import csv
import json
import sys
import cv2
import numpy as np
from check import DATA,RESULTS,ROOT,run

def preview(row):
    folder=DATA/row["directory"]
    with np.load(folder/"signals.npz") as s:
        both=np.flatnonzero(s["touch"].all(axis=(1,2)))
        pad_force=s["force_N"].astype(float).reshape(-1,2,2).mean(axis=2)
        row["forces"]=np.array([b.mean(axis=0) for b in np.array_split(pad_force,144)]).T.round(2).tolist()
        start=np.flatnonzero(s["touch"][:,0].all(axis=1))[0]
        ids=[0,int(start+(both[0]-start)*.37),int(both[len(both)//2]),len(s["time_s"])-1]
    images=np.load(folder/"rgb.npy",mmap_mode="r")
    grid=np.vstack([np.hstack(images[i]) for i in ids])
    output=RESULTS/"previews"/(row["directory"]+".jpg")
    assert cv2.imwrite(str(output),grid[:,:,::-1],[cv2.IMWRITE_JPEG_QUALITY,89])
    row["times"]=[i/20 for i in ids]

def main():
    if "--partial" in sys.argv:
        rows,stats=run(False)
        name="draft.html"
    else:
        with (RESULTS/"index.csv").open() as f: rows=list(csv.DictReader(f))
        for r in rows:
            for key in r.keys()-{"kind","split","directory","smooth"}:
                r[key]=float(r[key])
            r["episode"]=int(r["episode"])
        stats=json.loads((RESULTS/"summary.json").read_text())
        name="report.html"
        assert stats["episodes"]==len(rows)==200
    (RESULTS/"previews").mkdir(exist_ok=True)
    for r in rows:preview(r)
    template=(ROOT/"gallery.html").read_text()
    html=template.replace("__ROWS__",json.dumps(rows,ensure_ascii=False)).replace("__STATS__",json.dumps(stats))
    (RESULTS/name).write_text(html)
    print(RESULTS/name)

if __name__=="__main__": main()
