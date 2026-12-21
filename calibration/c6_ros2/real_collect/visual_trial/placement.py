"""Local placement diagnostics. A stable toy is not a personnel sensor."""
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage as nd

from locate import measure_pair
from perception import park_cloud
from prepare import CALIBRATION, read
from profiles import settings
from tracker import silhouette


def saved(folder):
    return (np.asarray(Image.open(folder/'beam_site.png')),
            np.asarray(Image.open(folder/'right_wrist_site.png')),
            np.load(folder/'depth_mm.npy', allow_pickle=False),
            read(folder/'right_wrist_lens.json'))


def marks(image, roi, area):
    """Two disconnected tape patches, in the empty pickup zone only."""
    y, x = roi
    r,g,b = image[y,x].astype('f').transpose(2,0,1)
    labels, n = nd.label((r>115)&(g>52)&(r>1.18*g)&(g>1.48*b))
    sizes = np.bincount(labels.ravel(), minlength=n+1)
    indices = [i for i in range(1,n+1) if area[0] <= sizes[i] <= area[1]]
    if len(indices) != 2:
        raise ValueError('需要两块完整可见的起点胶带作为空台参考')
    # Sort by horizontal image coordinate. The cameras view opposite axes.
    return np.array(sorted((np.argwhere(labels==i).mean(0)[::-1] + [x.start,y.start]).tolist()
                           for i in indices))


@dataclass
class Zone:
    beam: np.ndarray
    wrist: np.ndarray
    xyz: np.ndarray
    lens: dict

    @classmethod
    def calibrate(cls, empty):
        beam, hand, depth, lens = saved(Path(empty))
        b = marks(beam, np.s_[125:240,340:510], (70,230))
        w = marks(hand, np.s_[90:275,305:545], (650,2000))
        cloud = park_cloud(depth, lens, CALIBRATION)
        xyz = np.array([np.nanmedian(cloud[v-6:v+7,u-6:u+7],axis=(0,1))
                        for u,v in w.round().astype(int)])
        if not np.isfinite(xyz).all() or not np.all((xyz[:,2]>770)&(xyz[:,2]<820)):
            raise ValueError('胶带参考高度与桌面不符')
        return cls(b, w, xyz, lens)

    def observe(self, beam, hand, depth, lens):
        if lens['sn'] != self.lens['sn']:
            raise ValueError('腕部相机序列号改变')
        # The paper and its yellow corners are outside the pickup region.
        # Require a toy-sized beam component straddling the vicinity of the
        # reference marks, even when one or both are covered in the new view.
        try:
            mask = silhouette(beam)
        except ValueError:
            return None
        y,x = np.nonzero(mask)
        if not x.size or np.ptp(x)<np.ptp(self.beam[:,0]) or np.ptp(y)<np.ptp(self.beam[:,1]):
            return None
        if (x.max()<self.beam[:,0].min() or x.min()>self.beam[:,0].max()
                or y.max()<self.beam[:,1].min() or y.min()>self.beam[:,1].max()):
            return None
        observation = measure_pair(beam, hand, depth, lens, CALIBRATION, review=True)
        angle=observation.get('edge_deg')
        if angle is not None and abs(angle)>15:
            raise ValueError(f'头脚连线约 {angle:+.1f}°，请摆到与桌前沿夹角 ±15° 内。')
        if (observation['notes'] or observation['face']!='up' or
                observation['wrist_head']!=observation['beam_head']):
            raise ValueError('、'.join(observation['notes']) or '双视角朝向待确认')
        profile = 'up-'+observation['beam_head']
        site = settings(profile, observation['edge_deg'])
        site.update(uv=observation['uv'],depth_mm=observation['depth_mm'])
        return site


def agrees(a,b):
    # Visual repeatability only, not a controller threshold. Approximately
    # one wrist pixel per mm. Compare against the first sample to catch drift.
    return (a is not None and b is not None and a['head']==b['head']
            and np.linalg.norm(np.subtract(a['uv'],b['uv']))<=3
            and abs(a['depth_mm']-b['depth_mm'])<=4
            and abs(a['edge_deg']-b['edge_deg'])<=2)


class Placement:
    """Require two distinct windows. Invalidate on a change or missing view."""
    def __init__(self):
        self.first = self.last_seq = self.plan = None

    def update(self, seq, site, solve):
        if self.last_seq is not None and any(x<=y for x,y in zip(seq,self.last_seq)):
            self.first = self.plan = None
            raise ValueError('重复或倒退的相机帧')
        self.last_seq = seq
        if not agrees(self.first,site):
            self.first, self.plan = site, None
            return None
        if self.plan is None:
            self.plan = solve(site)
            return self.plan
        return None
