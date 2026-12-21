"""Right D455 RGB optics for the flat plush task. No device access."""
from functools import lru_cache

import cv2
import numpy as np

# Read from the RGB sensor's 424x240 profile. Pixel (0,0) is the first centre.
SIZE = (424, 240)
FPS = 30
FX, FY = 213.39125061035156, 213.03636169433594
CX, CY = 211.10655212402344, 124.4229736328125
COEFFS = (-0.056089434772729874, 0.06430134177207947, 0.00039063769509084523,
          3.850637949653901e-05, -0.020957905799150467)
# Symmetric pinhole overscan supplies the rays near the shifted image edges.
SOURCE = (448, 264)
SOURCE_F = 213.


def metadata():
    return dict(size_wh=SIZE, fps=FPS, fx=FX, fy=FY, cx=CX, cy=CY,
                model="inverse_brown_conrady", coefficients=COEFFS,
                auto_exposure="estimated", auto_white_balance="estimated",
                pose_source="R43 open/closed pin fit, estimated", training_resize="letterbox")


def render_camera(stage, wrist_path):
    from pxr import Gf, UsdGeom

    # Same optical frame as the nominal USD camera. The acquisition path
    # applies distortion once, after rendering with square pixels.
    path = wrist_path.rsplit('/', 1)[0] + '/D455Overscan'
    camera = UsdGeom.Camera.Define(stage, path)
    camera.CreateFocalLengthAttr(10.)
    camera.CreateHorizontalApertureAttr(10*SOURCE[0]/SOURCE_F)
    camera.CreateVerticalApertureAttr(10*SOURCE[1]/SOURCE_F)
    camera.CreateClippingRangeAttr(Gf.Vec2f(.008, 20.))
    camera.CreateFStopAttr(0.)
    return path


@lru_cache(maxsize=1)
def ray_map():
    # Match librealsense rs2_deproject_pixel_to_point for inverse Brown-Conrady.
    v, u = np.indices(SIZE[::-1], dtype=np.float64)
    x0, y0 = (u-CX)/FX, (v-CY)/FY
    x, y = x0, y0
    k1, k2, p1, p2, k3 = COEFFS
    for _ in range(10):
        r2 = x*x+y*y
        f = 1+r2*(k1+r2*(k2+r2*k3))
        a, b = x*f, y*f
        x = (x0 - 2*p1*a*b - p2*(r2+2*a*a))/f
        y = (y0 - 2*p2*a*b - p1*(r2+2*b*b))/f
    maps = np.stack((x, y), -1)*SOURCE_F + (np.array(SOURCE)-1)/2
    if not (np.isfinite(maps).all() and (maps >= 0).all() and (maps < np.array(SOURCE)-1).all()):
        raise ValueError("D455 overscan does not cover all calibrated rays")
    return maps.astype('f')


class Sensor:
    """Approximate AE and white balance using only the wrist image.

    The 424x240 reference measured 0.183 mean linear luminance and neutral
    midtone R:G:B ratios of 0.863:1:1.104. These are scene estimates, not
    firmware parameters. Meter at 30 Hz, reuse the gains between exposures.
    """
    def __init__(self):
        s = np.arange(256, dtype='f') / 255
        self.linear = np.where(s <= .04045, s/12.92, ((s+.055)/1.055)**2.4)
        self.gain = None
        self.balance = np.ones(3)

    def read(self, rgba, meter=True):
        if rgba.shape != (*SOURCE[::-1], 4) or rgba.dtype != np.uint8:
            raise ValueError(f"Unexpected D455 render {rgba.shape}")
        rgb = cv2.remap(rgba, ray_map(), None, cv2.INTER_LINEAR)[:, :, :3].copy()
        if meter or self.gain is None:
            sample = rgb[::4, ::4].reshape(-1, 3)
            linear = self.linear[sample]
            gray = sample.mean(axis=1)
            neutral = (gray > 64) & (gray < 222) & (np.ptp(sample, axis=1) < .18*gray)
            if neutral.sum() > .05*len(sample):
                mid = linear[neutral].mean(axis=0)
                self.balance = np.clip(np.array([.863, 1., 1.104]) * mid[1] / mid, .8, 1.25)
            level = (linear.mean(axis=0)*self.balance) @ [.2126, .7152, .0722]
            target = self.balance * np.clip(.183 / max(level, 1e-6), .25, 4.)
            # Smooth the response over roughly 0.2 s at 30 Hz.
            self.gain = target if self.gain is None else self.gain + .16*(target-self.gain)
            c = np.clip(self.linear[:, None]*self.gain, 0., 1.)
            srgb = np.where(c <= .0031308, c*12.92, 1.055*c**(1/2.4)-.055)
            self.lut = np.rint(255*srgb).astype('uint8').reshape(256, 1, 3)
        return cv2.LUT(rgb, self.lut)


def training_rgb(rgb, size):
    w, h = size
    rows = round(w*SIZE[1]/SIZE[0])
    top = (h-rows)//2
    frame = cv2.resize(rgb, (w, rows), interpolation=cv2.INTER_AREA)
    return cv2.copyMakeBorder(frame, top, h-top-rows, 0, 0, cv2.BORDER_CONSTANT)
