"""AG-105 passive linkage poses from the two driven bodies on each jaw."""
from math import atan2, cos, sin, sqrt

from pxr import Gf, Sdf, Usd, UsdGeom

# CAD pin centres in mm, in the positive half of the AG105_145 frame.
# A--C drives the jaw. B is the intersection of the AB rocker and BD link.
# F--G is the telescoping member. C, D, G move with the finger carrier.
A, B0, C0 = complex(16, 41.353), complex(53, 41.284), complex(7.492, 127.434)
D0, F, G0 = complex(18.768, 123.329), complex(36.666, 33.828), complex(28.165, 119.909)
AC = complex(64, 58.191)
SIDES = (("Left", -1), ("Right", 1))


def phase(z):
    return atan2(z.imag, z.real)


FULL = phase((C0-A)/AC)
CRANK_OPEN = phase(complex(-24.260, -28.871) / complex(-24.097, -29.007))


def matrix(p, angle, sign):
    c, s = cos(angle), sign*sin(angle)
    return Gf.Matrix4d(c, s, 0, 0, -s, c, 0, 0, 0, 0, 1, 0,
                       sign*p.real*.001, p.imag*.001, 0, 1)


def poses(drive, parallel, sign):
    """Motor coordinates in radians. Mirror only the motion, never the CAD mesh."""
    r = complex(cos(drive), sin(drive))
    q = complex(cos(drive+parallel), sin(drive+parallel))
    c = A + AC*r
    d, g = c+(D0-C0)*q, c+(G0-C0)*q
    v = d-A
    length = abs(v)
    along = (37**2 - 88.9**2 + length**2) / (2*length)
    b = A + v/length * complex(along, -sqrt(37**2-along**2))
    tube = phase((g-F)/(G0-F))
    # Only the two end poses of the short lower crank are available in CAD.
    # Its rotation changes by 0.32 degrees. Keep its upper pin exactly on B.
    return {
        "Rocker": matrix(A, phase((b-A)/(B0-A)), sign),
        "Crank": matrix(b, (1-drive/FULL)*CRANK_OPEN, sign),
        "OuterLink": matrix((b-A)/r, phase((d-b)/(D0-B0))-drive, sign),
        "Tube": matrix((F-A)/r, tube-drive, sign),
        "Rod": matrix((g-A)/r, tube-drive, sign),
    }


def groups(arm, side):
    fixed = arm + "/LB80_ToolSide/AG105_145/R43" + side
    swing = arm + "/AG105_" + side + "Swing/R43"
    return {key: (fixed if key in ("Rocker", "Crank") else swing) + "/" + key
            for key in ("Rocker", "Crank", "OuterLink", "Tube", "Rod")}


class Linkage:
    """Write only to the session layer. No extra PhysX joints or drive targets."""
    def __init__(self, stage, arm):
        self.stage = stage
        self.jaws = []
        self.previous = None
        for side, sign in SIDES:
            attrs = {k: stage.GetAttributeAtPath(path + ".xformOp:transform")
                     for k, path in groups(arm, side).items()}
            if not all(attrs.values()):
                raise ValueError(f"Missing R43 linkage on {arm}/{side}")
            self.jaws.append((sign, attrs))

    def update(self, angles):
        angles = tuple(map(float, angles))
        if self.previous and all(abs(x-y) < 1e-6 for x, y in zip(self.previous, angles)):
            return
        with Usd.EditContext(self.stage, self.stage.GetSessionLayer()), Sdf.ChangeBlock():
            for i, (sign, attrs) in enumerate(self.jaws):
                for key, xf in poses(*angles[2*i:2*i+2], sign).items():
                    attrs[key].Set(xf)
        self.previous = angles


def pose_snapshot(stage, arm):
    """Recover the two joint coordinates per jaw in an already posed USD."""
    cache = UsdGeom.XformCache()

    def frame(path):
        return cache.GetLocalToWorldTransform(stage.GetPrimAtPath(arm+"/"+path))

    tool = frame("LB80_ToolSide/AG105_145")
    angles = []
    for side, sign in SIDES:
        swing, pad = (frame("AG105_"+side+k) for k in ("Swing", "Pad"))
        for rot in (swing*tool.GetInverse(), pad*swing.GetInverse()):
            angles.append(atan2(sign*rot[0][1], rot[0][0]))
    Linkage(stage, arm).update(angles)
