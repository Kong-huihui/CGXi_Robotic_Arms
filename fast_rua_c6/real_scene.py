"""RGB-D localization for the two calibrated 80 mm cubes on the C6 workbench."""
import numpy as np
from scipy.ndimage import label

# Workcell Z in metres. PLANE_MM below is the distance in the beam camera frame.
TABLE_Z = .800

# Beam-camera table fit and table axes established with the real workbench.
NORMAL = np.array([.00842, .76904, .63915])
NORMAL /= np.linalg.norm(NORMAL)
PLANE_MM = 534.25
REFERENCE_XY = np.array([-149., -328.])
REFERENCE_PIXEL = (477, 154)
TRAY_XY = np.array([412., -351.])


def rays(intrinsics, u, v):
    x = (u - intrinsics["cx"]) / intrinsics["fx"]
    y = (v - intrinsics["cy"]) / intrinsics["fy"]
    k1, k2, p1, p2, k3 = intrinsics["coefficients"]
    r2 = x*x+y*y
    radial = 1+r2*(k1+r2*(k2+r2*k3))
    return np.stack([x*radial+2*p1*x*y+p2*(r2+2*x*x),
                     y*radial+p1*(r2+2*y*y)+2*p2*x*y, np.ones_like(x)], axis=-1)


def localize(rgb, depth, intrinsics):
    v, u = np.indices(depth.shape)
    ray = rays(intrinsics, u, v)

    def projected(pixel, height):
        r = rays(intrinsics, *pixel)
        return r*((PLANE_MM-height)/(r@NORMAL))

    axis = projected((240,143),0)-projected((610,142),0)
    axis /= np.linalg.norm(axis)
    transverse = np.cross(-NORMAL, axis)
    transform = np.stack([axis, transverse], axis=1)
    anchor = projected(REFERENCE_PIXEL,80)
    point = ray*depth[...,None]
    height = PLANE_MM-point@NORMAL
    r,g,b = rgb.astype(float).transpose(2,0,1)
    region = (v>105)&(v<310)&(u>140)&(u<680)&np.isfinite(depth)
    colors = {"yellow":(r>105)&(g>65)&(b<.65*g)&(r>1.05*g),
              "blue":(b>1.25*r)&(b>1.12*g)&(b>35)}
    result = {}
    for name, color in colors.items():
        valid = region & color & (height > 45) & (height < 200)
        labels, n = label(valid)
        if not n:
            continue
        counts = np.bincount(labels.ravel());counts[0]=0
        component = labels==counts.argmax()
        if component.sum()<12:
            continue
        # Top faces give the horizontal center; use the highest sustained
        # height layer, rejecting the side face and table tape.
        heights=height[component]
        peak=float(np.percentile(heights,90))
        top=component & (height>peak-12) & (height<peak+6)
        nominal=165 if peak>120 else 80
        if peak<=120 and np.mean(u[top])<290:nominal=85
        top_rays=ray[top]
        projected_top=top_rays*((PLANE_MM-nominal)/(top_rays@NORMAL))[:,None]
        coords=REFERENCE_XY+(projected_top-anchor)@transform
        if len(coords)<8:
            continue
        center=(np.percentile(coords,8,axis=0)+np.percentile(coords,92,axis=0))/2
        top_height=85 if np.linalg.norm(center-TRAY_XY)<65 and peak<120 else 80
        if peak>120:
            top_height=165 if np.linalg.norm(center-TRAY_XY)<65 else 160
        result[name]={"xy":center.round(2).tolist(),"top_mm":800+top_height,
                      "height_observed":round(peak,1)}
    return result
