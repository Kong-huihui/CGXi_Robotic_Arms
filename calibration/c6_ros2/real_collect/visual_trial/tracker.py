"""Local registration against the two stationary regions of this workcell."""
import numpy as np
from scipy.signal import fftconvolve
from scipy.ndimage import label, binary_closing, binary_fill_holes, find_objects
from pathlib import Path
from PIL import Image
here=Path(__file__).resolve().parent

def chroma(a):
    return a[...,0].astype('f')-a[...,2]
def sums(a,h,w):
    c=np.pad(a.astype('d').cumsum(0).cumsum(1),((1,0),(1,0)))
    return c[h:,w:]-c[:-h,w:]-c[h:,:-w]+c[:-h,:-w]
class Patch:
    def __init__(self,a,x,y,w,h,r=16):
        self.roi=(slice(y-r,y+h+r),slice(x-r,x+w+r))
        self.r=r
        t=a[y:y+h,x:x+w]
        if a[self.roi].shape!=(h+2*r,w+2*r) or not np.ptp(t):
            raise ValueError("unusable registration window")
        t=t-t.mean()
        self.kernel=(t/np.linalg.norm(t))[::-1,::-1].copy()
    def locate(self,a):
        part=a[self.roi]
        k=self.kernel
        norm2=sums(part*part,*k.shape)-sums(part,*k.shape)**2/k.size
        sim=fftconvolve(part,k,mode='valid')/np.sqrt(np.maximum(norm2,1))
        j,i=np.unravel_index(np.argmax(sim),sim.shape)
        def peak(x,y,z):
            return (x-z)*.5/(x-2*y+z) if x+z<2*y else 0.
        if j in (0,2*self.r) or i in (0,2*self.r):return [0.,0.,-1.]
        return [i-self.r+peak(*sim[j,i-1:i+2]),j-self.r+peak(*sim[j-1:j+2,i]),float(sim[j,i])]
def silhouette(img):
    r,g,b=img.astype('f').transpose(2,0,1)
    orange=(r>115)&(g>52)&(r>1.18*g)&(g>1.48*b)
    mask,n=label(binary_closing(orange,iterations=3))
    if not n:
        raise ValueError("no orange component")
    return binary_fill_holes(mask==1+np.argmax(np.bincount(mask.ravel())[1:]))


def regions(img, *, approaching=False):
    # Translate the three toy windows with the current silhouette. The three
    # paper windows stay on the tape, as the paper and beam camera are fixed.
    (ys,xs),=find_objects(silhouette(img).astype('uint8'))
    x,y=xs.start,ys.start
    w,h=xs.stop-x,ys.stop-y
    # During descent the fingers enter the beam view from above. Follow
    # the two exposed ends. Stopped grasp review still uses the whole toy.
    top = 2*h//5 if approaching else -3
    return [(x-4,y+top,w//2+6,h-top+3), (x+w//2-2,y+top,w//2+6,h-top+3),
            (x-3,y+h//2,w+6,h//2+5),
            (171,190,43,32),(232,188,54,32),(198,149,49,28)]


class Tracker:
    def __init__(self,ref=None):
        if ref is None:ref=np.asarray(Image.open(here/'beam_site.png'))
        c=chroma(ref)
        self.boxes=regions(ref,approaching=True)
        self.patches=[Patch(c,*p) for p in self.boxes]
    def track(self,img):
        c=chroma(img)
        return np.array([p.locate(c) for p in self.patches])
def wrist(img, *, fingers=False):
    r,g,b=img[:340,230:645].astype('f').transpose(2,0,1)
    seg=(r>115)&(g>52)&(r>1.18*g)&(g>1.48*b)
    a,n=label(seg)
    if n==0:return None
    toy=a==1+np.argmax(np.bincount(a.ravel())[1:])
    y,x=np.where(toy)
    feature=[float(x.mean()+230),float(y.mean()),int(y.min()),int(len(x))]
    if fingers:
        # At the measured grasp, the head fills the space between both pads.
        feature.append(bool(toy[290:305,145:205].mean()>.5))
    return feature


class HeldView:
    """Check continuity with the post-stop scene. No classification of personnel."""
    def __init__(self,name,reference):
        self.hand=name=='right_wrist'
        boxes=([(310,85,120,180),(430,85,120,180)] if self.hand
               else regions(reference)[:3])
        c=chroma(reference)
        self.patches=[Patch(c,*p) for p in boxes]

    def matches(self,image):
        if self.hand:
            feature=wrist(image)
            if not (feature and feature[3]>5000 and 290<feature[0]<570 and feature[2]<225):
                return False
        c=chroma(image)
        p=np.asarray([patch.locate(c) for patch in self.patches])
        # Reuse the visual registration tolerances with the stopped reference.
        return bool(np.isfinite(p).all() and np.all(p[:,2]>.90)
                    and np.all(np.linalg.norm(p[:,:2],axis=1)<=1.5))
