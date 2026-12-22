"""Two-view geometry regressions. No physical devices or model weights."""
from itertools import product
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np
from scipy.spatial.transform import Rotation

import general_task as g
from block_rgb import Cube, fit_cube
from rua_harness.vision.rgbd import _Record


CENTER = np.array([.12, -.36, .84])


def images(center=CENTER, yaw=0., tilt=0., rgb=(230, 155, 40)):
    """Render silhouettes independently from two oblique pinhole cameras."""
    corners = np.array(list(product([-.04, .04], repeat=3)))
    points = Rotation.from_euler("ZY", [yaw, tilt], degrees=True).apply(corners) + center
    pairs = []
    for name, delta in zip(g.CAMERAS, ((.05, .56, .48), (-.22, .01, .38))):
        pose = np.eye(4)
        z = delta/np.linalg.norm(delta)
        x = np.cross([0., 0., 1.], z)
        x /= np.linalg.norm(x)
        pose[:3, :3] = np.column_stack([x, np.cross(z, x), z])
        pose[:3, 3] = CENTER + delta
        cam = g.Camera(name, 420., pose, 400, 320)
        uv, _ = cam.project(points)
        mask = np.zeros((320, 400), np.uint8)
        cv2.fillConvexPoly(mask, cv2.convexHull(np.rint(uv).astype(np.int32)), 1)
        image = np.full((*mask.shape, 3), 90, np.uint8)
        image[mask != 0] = rgb
        v = g.DepthView(name, image, np.zeros_like(mask, float), cam, np.zeros_like(mask, bool),
                        step=1, frame_id=name)
        pairs.append((v, mask.astype(bool)))
    return pairs


class BlockVisionTests(unittest.TestCase):
    def test_lowest_corner_matches_turned_grasp_for_different_sizes(self):
        lift = np.eye(4)
        lift[:3, :3] = g.rotation_of(60, -30, 0)
        lift[:3, 3] = [.14, -.32, .93]
        hand = lift.copy()
        hand[:3, :3] = g.rotation_of(60, 75, 0)
        hand[:3, 3] = [.41, -.35, .96]
        for side, tilt in ((.080, 0), (.080, 16), (.060, -12)):
            r = Rotation.from_euler("ZY", [-30, tilt], degrees=True).as_matrix()
            cube = Cube(lift[:3, 3]+[.008, -.004, -.0033], side, r)
            corners = np.asarray(list(product([-.5*side, .5*side], repeat=3))) @ r.T + cube.center
            moved = hand @ np.linalg.inv(lift) @ np.column_stack([corners, np.ones(8)]).T
            self.assertAlmostEqual(cube.below_fingers(lift, hand), hand[2,3]-moved[2].min())
            if tilt == 0:
                self.assertAlmostEqual(cube.below_fingers(lift, hand), .0433)

    def test_placement_counts_grasped_and_supporting_block_heights_once(self):
        sam = Obj(health=lambda: {"ok": True}, close=Mock())
        live = dict(at=[.41,-.34,.96], angles=[60., 15., 0.], width_m=.078, holding=True)
        host = g.C6Host("test", sam, Mock(), initial=live)
        self.addCleanup(host.scene.close)
        host.pick_at, host.pick_angles = [.10,-.32,.8433], [60.,0.,0.]
        lift = host._hand_pose()
        host.scene.carried[1] = lift
        cube = Cube(lift[:3,3]+[0.,0.,-.0033], .08, np.eye(3))
        host.scene.lift_fit = (1, cube)
        with patch.object(g, "call_primitive", side_effect=AssertionError), \
             patch.object(host, "_preview", side_effect=lambda req:Obj(notes=[],target=req["xyz"],contact=None)):
            for support in (.800, .8077, .8877):
                move = host._lower_to_support(.800,support,dry_run=True)
                self.assertAlmostEqual(move.target[2],support+.0433)
            cube.rotation = Rotation.from_euler("y", 15, degrees=True).as_matrix()
            move = host._lower_to_support(.8,.8077,dry_run=True)
            self.assertAlmostEqual(move.target[2],.8077+.0033+.04*(np.cos(np.pi/12)+np.sin(np.pi/12)))
            cube.center[2] += .025
            self.assertAlmostEqual(host._lower_to_support(.8,.8077,dry_run=True).target[2],.851)
            host.scene.carried.clear()
            self.assertIsNone(host._lower_to_support(.8,.8077,dry_run=True).lift_bottom_offset)

    def test_square_symmetry_and_shifted_depth(self):
        for yaw in (-38, -18, 0, 23, 44, 65):
            with self.subTest(yaw=yaw):
                data = images(yaw=yaw)
                cube = fit_cube(data, CENTER+[.004, -.013, .003], .077)
                self.assertIsNotNone(cube)
                self.assertLess(abs((cube.yaw-yaw+45) % 90-45), 2)
                np.testing.assert_allclose(cube.center, CENTER, atol=.003)
                self.assertAlmostEqual(cube.side, .080, delta=.003)

    def test_flat_rgb_or_unpaired_views_leave_depth_alone(self):
        data = images()
        data[1][0].step += 1
        self.assertIsNone(fit_cube(data, CENTER, .08))
        data[1][0].step -= 1
        data[0][0].image.fill(70)
        self.assertIsNone(fit_cube(data, CENTER, .08))
        self.assertFalse(data[0][0].depth.any())

    def test_single_beam_can_locate_an_upright_cube_but_not_rebase_a_grasp(self):
        beam = images(yaw=29.)[:1]
        cube = fit_cube(beam, CENTER, .08)
        self.assertAlmostEqual(cube.yaw, 29., delta=2.)
        np.testing.assert_allclose(cube.center, CENTER, atol=.003)
        self.assertIsNone(fit_cube(beam, CENTER, .08, hand=np.eye(4)))

    def test_inconsistent_beam_depth_rechecks_only_a_new_frame(self):
        def frame(stamp, z):
            v, mask = images()[0]
            v.frame_id = stamp
            y, x = np.nonzero(mask)
            points = v.camera.on_plane(np.column_stack([x, y]), z)
            v.depth[y, x] = v.camera.project(points)[1]
            return {v.cam: v}

        mask = images()[0][1]
        sam = Obj(health=lambda: {"ok": True}, close=Mock(),
                  segment=Mock(return_value=[Obj(mask=mask, score=.94)]))
        live = dict(at=CENTER.tolist(), angles=[60., 0., 0.], width_m=.145, holding=False)
        host = g.C6Host("test", sam, Mock(), initial=live)
        scene = host.scene
        self.addCleanup(scene.close)
        first = frame("a", .809)
        for second in (first, frame("b", .809), frame("c", .88)):
            sam.segment.reset_mock()
            with patch.object(scene, "get_views", side_effect=[first, second]), \
                 patch.object(g, "call_primitive", side_effect=AssertionError):
                t = host._measure("yellow cube", cams=["over_shoulder"])
            self.assertEqual(sam.segment.call_count, 1 if second is first else 2)
            self.assertEqual(t.frame_ids["over_shoulder"], second["over_shoulder"].frame_id)
            if t.frame_ids["over_shoulder"] != "c":
                self.assertIsNone(t.top_xy)
                self.assertIsNone(t.grip_yaw)
                self.assertIn("below the tabletop", str(t))
                self.assertEqual(t.top, .809)
        np.testing.assert_allclose(t.top_xy, CENTER[:2], atol=.004)
        self.assertIn("Rechecked", str(t))
        self.assertIn("projected top center", scene.current_measurements(t.step))
        self.assertNotIn("projected top center", scene.current_measurements(t.step+1))
        self.assertFalse(host.failed)

    def test_lift_and_rotated_tray_offset(self):
        sam = Obj(health=lambda: {"ok": True}, close=Mock(), segment=Mock(side_effect=AssertionError))
        live = dict(at=CENTER.tolist(), angles=[60., 0., 0.], width_m=.145, holding=False)
        host = g.C6Host("test", sam, Mock(), initial=live)
        scene = host.scene
        self.addCleanup(scene.close)
        masks = {v.cam: scene.register(v, mask, "blue cube", .9, {}) for v, mask in
                 images(rgb=(25, 70, 205))}
        # The depth patch alone is offset and points along the wrong diagonal.
        grid = np.linspace(-.027, .027, 20)
        pts = np.column_stack([np.stack(np.meshgrid(grid,grid), -1).reshape(-1, 2), np.zeros(400)])
        pts = Rotation.from_euler("z", -35, degrees=True).apply(pts)+CENTER+[0., -.018, .04]
        thing = g.RR.Thing(1, "blue cube", True, center_xyz=tuple(CENTER), top=.88,
                           size=(.084, .077, .075), masks=masks, step=1)
        scene.records[1] = _Record(thing, pts.copy(), "blue cube")
        scene.latest_measurements[1] = thing
        scene._block_face(thing)
        self.assertIn("RGB", thing.face_source)
        self.assertAlmostEqual(thing.grip_yaw, 0., delta=2)
        np.testing.assert_allclose(thing.top_xy, CENTER[:2], atol=.003)
        np.testing.assert_array_equal(scene.records[1].points, pts)
        live.update(holding=True, width_m=.079)
        host.pick_at = live["at"]
        scene.grasped(host._hand_pose())
        live["at"] = (CENTER+[0., 0., .055]).tolist()
        held = np.array(live["at"])+[.019, 0., .003]
        views = {v.cam:v for v, _ in images(held, tilt=18., rgb=(25, 70, 205))}
        with patch.object(g, "snapshot", return_value={n: dict(time=1.) for n in ("wrist", "beam")}), \
             patch.object(g, "camera_view", side_effect=lambda name, *_:views[name]), \
             patch.object(g, "call_primitive", side_effect=AssertionError):
            host.views()
        self.assertIsNotNone(scene.lift_fit)
        np.testing.assert_allclose(scene.held_block_xy(), held[:2], atol=.004)
        self.assertAlmostEqual(scene.lift_fit[1].tilt, 18., delta=3.)
        self.assertIn("two-view RGB", scene.current_measurements())
        live.update(at=[.41, -.35, .93], angles=[60., 90., 0.])
        rotated = scene.held_block_xy()
        np.testing.assert_allclose(rotated, [.41, -.331], atol=.004)
        tray = Obj(id=3, found=True, step=host.clock, label="gray tray",
                   center=(.41, -.35, .80), notes=[])
        with patch.object(scene, "measure", return_value=tray):
            result = host._measure("gray tray")
        np.testing.assert_allclose(result.align_xy, [.41, -.369], atol=.004)
        self.assertFalse(hasattr(result, "align_at"))
        self.assertFalse(hasattr(tray, "align_xy"))
        with patch.object(host, "_execute", side_effect=lambda req: live.update(holding=False, width_m=.145)):
            host._gripper("open")
        self.assertIsNone(scene.lift_fit)
        self.assertIsNone(scene.held_block_xy())
        np.testing.assert_allclose(scene.current(thing).center[:2], rotated, atol=.0001)
        sam.segment.assert_not_called()
