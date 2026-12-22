"""Offline checks. Run python -m unittest r43.test_model with USD, NumPy and SciPy."""
import unittest

import numpy as np
from pxr import Usd, UsdGeom, UsdPhysics
from scipy.spatial import ConvexHull

from g6_clearance import Workcell, ClearanceError
from handoff import plan
from workcell_cameras import CAMERAS, MOUNTS, ROOT, SCENES
from .links import A, B0, D0, FULL, Linkage, SIDES, groups, poses


def point(xf, z=0j):
    x, y = (np.array([z.real, z.imag, 0., 1000.]) @ np.array(xf))[:2]
    return complex(x, y)


class Model(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stage = Usd.Stage.Open(str(ROOT / SCENES[0]))

    def test_embedded_assets(self):
        for filename in (*SCENES, "CGXi_YellowToy_Plush.usda"):
            stage = Usd.Stage.Open(str(ROOT / filename))
            for name, path in CAMERAS.items():
                self.assertTrue(stage.GetPrimAtPath(path).IsA(UsdGeom.Camera))
                if name == "Overhead":
                    continue
                arm = stage.GetPrimAtPath(MOUNTS[name]).GetParent().GetParent()
                parts = [p for p in Usd.PrimRange(arm)
                         if p.GetDocumentation().startswith("R43_SW_Closed.step / ")]
                self.assertEqual(len(set(p.GetDocumentation() for p in parts)), 30)
                self.assertEqual(len(parts), 30)
                self.assertFalse(any(p.HasAPI(UsdPhysics.RigidBodyAPI) for p in parts))
                self.assertFalse(stage.GetPrimAtPath(MOUNTS[name]+"/Rail"))
                cache = UsdGeom.XformCache()
                pose = cache.ComputeRelativeTransform(stage.GetPrimAtPath(path), arm.GetChild("G6_link6"))[0]
                direction = -np.asarray(pose)[2, :3]
                origin = np.asarray(pose)[3, :3]
                self.assertGreater(direction[2], .94)
                self.assertLess(abs((origin + direction*(.28-origin[2])/direction[2])[0]), .02)
                self.assertEqual(origin[0] > 0., name == "Left wrist")

    def test_cad_pins(self):
        # Independent centres from AG-105-145-open.step and R43_SW_Closed.step.
        for a, b, d, e in [(0., 45.610+19.166j, 91.276+95.440j, 21.350-9.705j),
                           (FULL, 53+41.284j, 18.768+123.329j, 28.903+12.277j)]:
            p = poses(a, -a, 1)
            self.assertLess(abs(point(p["Rocker"], B0-A)-b), .004)
            self.assertLess(abs(point(p["Crank"], -24.097-29.007j)-e), .004)
            self.assertLess(abs(A+point(p["OuterLink"], D0-B0)*np.exp(1j*a)-d), .004)

    def test_link_sweep(self):
        arm = "/World/RightArm"
        # Sample the physical limits independently, including pad deflections.
        for side, sign in SIDES:
            angles = [(a, b) for a in np.linspace(-.03, FULL+.03, 71)
                      for b in np.linspace(-1.01, .078, 41)]
            transforms = [poses(a, b, sign) for a, b in angles]
            for key, path in groups(arm, side).items():
                group = self.stage.GetPrimAtPath(path)
                vertices = np.vstack([np.array(UsdGeom.Mesh(p).GetPointsAttr().Get())
                                      for p in group.GetChildren()])
                v = vertices[ConvexHull(vertices[:, :2]).vertices, :2]
                mats = np.stack([np.array(p[key]) for p in transforms])
                xy = v @ mats[:, :2, :2] + mats[:, 3:4, :2]
                guide = group.GetParent().GetChild("Sweep")
                bounds = UsdGeom.BBoxCache(0, ["guide"]).ComputeLocalBound(guide).ComputeAlignedRange()
                lo, hi = np.array(bounds.GetMin()), np.array(bounds.GetMax())
                self.assertTrue((np.r_[xy.min((0, 1)), vertices[:, 2].min()] > lo).all(), path)
                self.assertTrue((np.r_[xy.max((0, 1)), vertices[:, 2].max()] < hi).all(), path)

    def test_runtime_pose(self):
        stage = Usd.Stage.Open(str(ROOT / SCENES[1]))
        arm = "/World/RightArm"
        link = Linkage(stage, arm)
        link.update([FULL, -FULL, 0., 0.])
        for side, sign in SIDES:
            path = groups(arm, side)["OuterLink"]
            local = UsdGeom.Xformable(stage.GetPrimAtPath(path)).GetLocalTransformation()
            target = 22.022 if sign < 0 else 29.609
            self.assertAlmostEqual(sign*point(local).real, target, places=3)
        self.assertFalse(stage.GetRootLayer().dirty)

    def test_elbow_and_cable(self):
        w = Workcell(self.stage)
        angle, gap, _ = plan(26.)
        p = np.column_stack((angle, gap))
        w.segment(p, p)
        frames = w.forward(w.angles(p))
        i = w.labels.index("G6_link6/WristCameraMount/EstimatedCable")
        # A real overlap of the cable with the elbow must still be rejected.
        frames[1, 6, :3, 3] = frames[1, 3, :3, 3] - frames[1, 6, :3, :3] @ w.centres[1, i]
        with self.assertRaises(ClearanceError):
            w.check_self(frames, *w.boxes(frames), None, "elbow overlap")
