"""Offline C6 regressions. Cameras, SAM, inference and device I/O are simulated."""
from io import StringIO
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

import cv2
import httpx
import numpy as np

import general_task as g


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.stamp = time.monotonic()
        self.centre = [.05, -.15, .85]
        self.events = []
        self.images = []
        self.device = Mock(side_effect=AssertionError("unexpected device request"))
        for name, value in (("snapshot", self.snapshot), ("camera_view", self.camera_view),
                            ("call_primitive", self.device), ("emit", lambda **e: self.events.append(e))):
            replacement = patch.object(g, name, value)
            replacement.start()
            self.addCleanup(replacement.stop)
        sam = Obj(health=lambda: {"ok":True}, close=lambda: None, segment=Mock(return_value=[]))
        initial = dict(at=self.centre.copy(), angles=[60.,0.,0.], holding=False, width_m=.145)
        self.host = g.C6Host("test", sam, lambda _, image, name: self.images.append((name,image)),
                             initial=initial)
        self.host.attachments = self.images
        self.scene = self.host.scene
        self.addCleanup(self.scene.close)

    def snapshot(self, after=0.):
        self.assertGreaterEqual(self.stamp, after)
        return {n: {"time": self.stamp} for n in ("beam","wrist")}

    def camera_view(self, name, frame, state, step):
        pose = np.eye(4)
        pose[:3,3] = np.array(self.centre) + [0,0,.5]
        return g.DepthView(name, np.full((120,160,3), step % 256, "u1"),
                           np.full((120,160), .5, "f"), g.Camera(name,500,pose,160,120),
                           np.zeros((120,160), bool), step=step, frame_id=str(frame["time"]))

    def outline(self, x=40, width=80, height=80):
        pixels = np.zeros((120,160),bool)
        pixels[20:20+height,x:x+width] = True
        return self.scene.register(self.host.views()["over_shoulder"], pixels, "yellow cube", .99,
                                   {"text":"yellow cube"})

    def test_tracking_release_old_mask_and_new_observation(self):
        mask = self.outline()
        item = self.scene.measure(mask, cams="over_shoulder")
        self.scene.grasped(self.host._hand_pose())
        self.host.live["at"] = [.42,-.33,.93]
        self.host._advance(80)
        self.stamp = time.monotonic()
        held, = self.host._things()
        np.testing.assert_allclose(held.center, self.host.live["at"])
        self.assertAlmostEqual(held.top, .93)
        self.assertEqual(held.on, "held")
        self.assertIsNone(held.top_xy)
        self.assertNotIn("top face XY", self.scene.current_measurements())
        self.scene.released(self.host._hand_pose())
        self.host.live["at"] = [0.,0.,1.]
        released, = self.host._things()
        self.assertEqual(released.center, held.center)
        self.assertEqual(released.on, "released")
        self.assertFalse(released.masks)
        self.device.side_effect = lambda req, mode: {"steps":5, "state":self.host.live}
        self.assertEqual(self.host._goto(item,dry_run=True).target, released.center)
        self.centre = [.423,-.332,.93]
        self.scene.sam.segment.return_value = [Obj(mask=mask.pixels, score=.99)]
        measured = self.scene.measure([mask], cams="over_shoulder")
        self.assertEqual(measured.id, item.id)
        self.assertEqual(measured.step, 80)
        np.testing.assert_allclose(measured.center, self.centre)
        np.testing.assert_allclose(measured.top_xy, self.centre[:2], atol=.001)
        self.assertIn("top face XY", self.scene.current_measurements())
        self.assertNotIn("0.05,", self.scene.current_measurements())
        self.assertEqual(len(self.host._things()),1)

    def test_distinct_nearby_objects_with_same_label(self):
        for x in (30,75):
            self.scene.measure(self.outline(x,30,30), cams="over_shoulder")
        left, right = self.host._things()
        self.assertNotEqual(left.id, right.id)
        self.assertLess(left.center[0], right.center[0])

    def test_incomplete_face_does_not_retain_pca_yaw(self):
        item = self.scene.measure(self.outline(width=28), cams="over_shoulder")
        self.assertIsNone(item.grip_yaw)
        self.assertIsNone(item.top_xy)
        self.assertIn("grip_yaw unknown", repr(item))
        self.assertFalse(item.round)
        full = self.scene.measure(self.outline(), cams="over_shoulder")
        self.assertIsNotNone(full.grip_yaw)

    def test_top_face_is_independent_of_displaced_low_depth_points(self):
        grid = np.linspace(-.04,.04,41)
        xy = np.stack(np.meshgrid(grid,grid),axis=-1).reshape(-1,2)
        rot = g.Rotation.from_euler("z",24,degrees=True).as_matrix()[:2,:2]
        xy = xy @ rot.T + [.063,-.336]
        top = np.column_stack((xy,np.full(len(xy),.88)))
        low = top + [.052,.078,-.164]
        cloud = np.vstack((top,low))
        face = g.square_top_face(cloud,self.scene.closing_yaw)
        np.testing.assert_allclose(face.xy,[.063,-.336],atol=.001)
        self.assertAlmostEqual(face.yaws[0],24,delta=2)
        self.assertGreater(np.linalg.norm(cloud[:,:2].mean(axis=0)-face.xy),.04)

    def test_fresh_frame_without_motion(self):
        first = self.host.views()["wrist"]
        self.stamp += .2
        self.assertNotEqual(self.host.views()["wrist"].frame_id, first.frame_id)

    def test_snapshot_waits_for_both_post_motion_frames(self):
        live = g.real_task
        seen = dict(beam=dict(time=self.stamp-.3), wrist=dict(time=self.stamp-.4))
        requested = set()
        def arrive(_):
            self.assertTrue(requested)
            name = requested.pop()
            seen[name] = dict(time=self.stamp)
        with patch.object(live, "frames", seen), patch.object(live, "requested_frames", requested), \
             patch.object(live.frame_ready, "wait", side_effect=arrive) as wait:
            result = live.snapshot(self.stamp)
        self.assertEqual(wait.call_count, 2)
        self.assertEqual([v["time"] for v in result.values()], [self.stamp]*2)

    def block_pair(self):
        views = self.host.views()
        beam, wrist = views["over_shoulder"], views["wrist"]
        mask = np.zeros_like(beam.depth, bool)
        mask[20:100,40:120] = True
        wrist.depth[mask] = 0
        # A small patch of spurious background depth remains in the wrist mask.
        wrist.depth[35:45,55:75] = .72
        self.scene.sam.segment.return_value = [Obj(mask=mask, score=.95, area=int(mask.sum()))]
        return beam, wrist, mask

    def test_projection_keeps_raw_and_does_not_duplicate_geometry(self):
        beam, wrist, mask = self.block_pair()
        before = wrist.depth.copy()
        result = self.host._measure("blue cube")
        self.assertEqual(self.scene.sam.segment.call_count, 2)
        self.assertEqual(set(result.views), set(g.CAMERAS))
        self.assertEqual(result.wrist_depth["geometry"], "over_shoulder")
        self.assertAlmostEqual(result.top, .85)
        self.assertAlmostEqual(result.on_z, .85)
        self.assertAlmostEqual(result.wrist_estimates_m[60,80], .5)
        self.assertEqual(result.wrist_estimates_m[40,60], 0)
        self.assertFalse(result.wrist_estimates_m[~mask].any())
        self.assertIn("estimated", str(result))
        self.assertNotIn("Missing pixel", str(result))
        self.assertNotIn("other 'blue cube'", str(result))
        self.assertIn("dimensions from over_shoulder", self.scene.current_measurements())
        np.testing.assert_array_equal(wrist.depth, before)
        np.testing.assert_allclose(self.scene.records[result.id].points, beam.points(mask))
        self.assertIsNone(self.host._to_world("wrist", (80,60)).xyz)
        spot = self.host._to_world("wrist", (80,60), z=result.wrist_depth["top_z"])
        self.assertAlmostEqual(spot.xyz[2], .85)
        self.assertEqual(self.scene.measure(result).id, result.id)

    def test_sparse_wrist_keeps_matched_points_on_either_side_of_half(self):
        beam, wrist, mask = self.block_pair()
        baseline = beam.points(mask)
        counts = []
        for rows in (30, 39, 41):
            with self.subTest(rows=rows):
                wrist.depth[mask] = 0
                wrist.depth[20:20+rows, 40:120] = .509
                t = self.scene.measure("yellow cube")
                self.assertEqual(t.wrist_depth["raw_fraction"], rows / 80)
                self.assertEqual(t.wrist_depth["median_gap_mm"], 9.)
                self.assertEqual(t.wrist_depth["geometry"], "both")
                cloud = self.scene.records[t.id].points
                np.testing.assert_array_equal(cloud[:len(baseline)], baseline)
                added = cloud[len(baseline):]
                counts.append(len(added))
                self.assertGreater(len(added), 0)
                self.assertTrue(set(map(tuple, added)) <= set(map(tuple, wrist.points(mask))))
                np.testing.assert_allclose(t.top_xy, self.centre[:2], atol=.001)
                self.assertAlmostEqual(t.grip_yaw, 0., delta=1)
                self.assertIn("grip_yaw", self.scene.current_measurements())
        self.assertLess(counts[0], counts[1])
        self.assertLess(counts[1], counts[2])
        self.assertLess(counts[2] - counts[1], counts[1] - counts[0])

    def test_sparse_inconsistent_wrist_does_not_inflate_block_height(self):
        _, wrist, mask = self.block_pair()
        wrist.depth[mask] = 0
        wrist.depth[20:32,40:120] = .540
        t = self.scene.measure("blue cube")
        self.assertEqual(t.wrist_depth["median_gap_mm"], 40)
        self.assertAlmostEqual(t.on_z, .85)
        self.assertAlmostEqual(t.top, .85)

    def test_implausible_depth_is_reported_without_changing_the_reading(self):
        self.host.views()["over_shoulder"].depth[:] = .630
        t = self.scene.measure(self.outline(), cams="over_shoulder")
        self.assertAlmostEqual(t.top, .720)
        self.assertIn("over_shoulder puts the top 80 mm below the table", str(t))
        self.assertIn(t.depth_note, self.scene.current_measurements())
        self.assertFalse(self.host.failed)
        self.device.assert_not_called()

    def test_oblique_square_recovered_from_current_outlines_only(self):
        beam, wrist, _ = self.block_pair()
        y, x = np.indices(beam.depth.shape)
        xy = np.stack((x-79.5, 59.5-y), axis=-1)
        local = xy @ g.Rotation.from_euler("z", 23, degrees=True).as_matrix()[:2,:2]
        mask = (np.abs(local) < 36).all(axis=2)
        beam.depth[local[:,:,0] > 6] = 0
        wrist.camera.pose[0,3] += .010
        wrist.depth.fill(0)
        a = self.scene.register(beam, mask, "yellow cube", .95, {})
        b = self.scene.register(wrist, np.roll(mask,-10,axis=1), "yellow cube", .95, {})
        self.assertIsNone(g.square_top_face(beam.points(mask), self.scene.closing_yaw))
        t = self.scene.measure([a,b])
        self.assertEqual(t.face_source, "estimated from both outlines")
        np.testing.assert_allclose(t.top_xy, self.centre[:2], atol=.001)
        self.assertAlmostEqual(t.grip_yaw, 23, delta=1)
        np.testing.assert_array_equal(self.scene.records[t.id].points, beam.points(mask))
        self.assertFalse(wrist.depth.any())
        self.assertIn(t.face_source, self.scene.current_measurements())

    def test_look_object_mask_and_find_results_in_kernel(self):
        self.block_pair()
        turns = self.run_cells('gray = robot.measure("gray box")\nrobot.look(gray)',
                               'ym = robot.find("over_shoulder", "yellow cube")\nrobot.look(ym)',
                               'robot.look(ym[0], grid=True)',
                               'robot.look("all", masks=gray)',
                               'robot.look(["wrist", "over_shoulder"])')
        results = [e["text"] for e in self.logs if e["event"] == "tool_result"]
        self.assertEqual(len(results), 5)
        for text in results:
            self.assertIn("picture attached", text)
            self.assertNotIn("Error", text)
        for text in results[:4]:
            self.assertIn("outlines", text)
        self.assertIn("grid", results[2])
        self.assertEqual([sum(p["type"] == "image_url" for p in turn) for turn in turns[1:]],
                         [2,1,1,2,2])
        self.device.assert_not_called()

    def test_look_old_mask_never_draws_it_on_a_new_frame(self):
        old = self.outline()
        self.stamp += .2
        picture = self.host._look(old)
        self.assertIn("stale", str(picture))
        self.assertNotIn("outlines", picture.what)
        self.assertEqual(len(self.images), 1)
        self.host._look("over_shoulder")  # Same live frame with only the camera title.
        np.testing.assert_array_equal(self.images[0][1], self.images[1][1])
        self.device.assert_not_called()

    def test_goto_keyword_error_explains_separate_tools_without_actuation(self):
        self.run_cells('robot.goto((.04,-.39,.93),gripper=.85)')
        result, = [e["text"] for e in self.logs if e["event"] == "tool_result"]
        self.assertIn("robot.gripper(opening)", result)
        self.device.assert_not_called()

    def test_empty_depth_and_mask_entry_points(self):
        _, wrist, mask = self.block_pair()
        wrist.depth[mask] = 0
        a = self.scene.find("wrist", "blue cube")[0]
        b = self.scene.find("over_shoulder", "blue cube")[0]
        for target in ("blue cube", a, b, [a,b]):
            item = self.scene.measure(target)
            self.assertTrue(item.found)
            self.assertEqual(item.wrist_depth["raw_fraction"], 0.)
            self.assertIsNone(item.wrist_depth["median_gap_mm"])
            self.assertGreater(item.wrist_depth["coverage"], .85)

    def test_projection_roundtrip_in_model_kernel(self):
        self.block_pair()
        self.run_cells('t = robot.measure("blue cube")\nprint(t)',
                       'x, y = t.wrist_depth["pixel"]\n'
                       'print("estimate", float(t.wrist_estimates_m[y, x]))\n'
                       'print("raw", robot.to_world("wrist", (x, y)).xyz)\n'
                       'print("same", robot.measure(t).id == t.id)')
        output = "\n".join(e["text"] for e in self.logs if e["event"] == "tool_result")
        for token in ("Dimensions from over_shoulder", "estimate 0.5", "raw None", "same True"):
            self.assertIn(token, output)
        self.device.assert_not_called()

    def test_single_camera_other_labels_and_held_objects_are_unmodified(self):
        self.block_pair()
        for cam in g.CAMERAS:
            single = self.scene.measure("blue cube", cams=[cam])
            self.assertEqual(single.views, [cam])
            self.assertFalse(hasattr(single, "wrist_depth"))
        self.assertFalse(hasattr(self.scene.measure("blue mug"), "wrist_depth"))
        held = self.scene.measure("blue cube")
        self.scene.grasped(self.host._hand_pose(), thing=held.id)
        self.assertIn(held.id, self.scene.carried)
        self.assertFalse(hasattr(self.scene.current(held), "wrist_depth"))
        self.assertFalse(hasattr(self.scene.measure(held), "wrist_depth"))

    def test_projection_rejects_unmatched_outlines_and_unsynchronised_frames(self):
        beam, wrist, mask = self.block_pair()
        a = self.scene.register(beam, mask, "blue cube", .99, {"text":"blue cube"})
        other = np.zeros_like(mask)
        other[20:100,125:155] = True
        b = self.scene.register(wrist, other, "blue cube", .99, {"text":"blue cube"})
        self.assertFalse(hasattr(self.scene.measure([a,b]), "wrist_depth"))
        beam.captured_at, wrist.captured_at = 1., 1.5
        self.assertFalse(hasattr(self.scene.measure("blue cube"), "wrist_depth"))
        beam.captured_at = wrist.captured_at
        self.assertTrue(hasattr(self.scene.measure("blue cube"), "wrist_depth"))
        self.stamp += 1
        self.assertFalse(hasattr(self.scene.measure("blue cube"), "wrist_depth"))

    def test_stale_mask_without_prior_measurement_uses_new_pixels(self):
        old = self.outline(10,40,40)
        self.stamp += .2
        new = self.outline(100,40,40)
        self.scene.sam.segment.return_value = [Obj(mask=new.pixels,score=.99)]
        measured = self.scene.measure(old, cams="over_shoulder")
        self.assertEqual(measured.frame_ids["over_shoulder"], new.frame_id)
        self.assertGreater(measured.center[0], self.centre[0])

    def test_force_feedback_failure(self):
        for count in (0,1,3):
            self.device.side_effect = lambda req, mode: dict(
                state=self.host.live, steps=count, contact=dict(status="feedback_unavailable",
                    arm_steps=max(0,count-1),sample=dict(reason="invalid wrench")))
            move = self.host._goto(by=(0,0,-.005), force_delta=2.5)
            self.assertFalse(move.ok)
            self.assertFalse(move.reached)
            self.assertEqual(move.moved, count>1)
            self.assertIn("invalid wrench", move.why)

    def test_exposed_floor_relative_to_local_table_excludes_rim_and_camera_bias(self):
        beam, wrist, mask = self.block_pair()
        for v, bias in [(beam, .005), (wrist, -.004)]:
            v.depth[:] = .55 - bias  # nominal tabletop z=.800
            v.depth[mask] -= .019
            v.depth[27:93,47:113] += .016  # interior 3 mm above the table
        tray = self.host._measure("gray box")
        self.assertEqual(tray.floor_z, .803)
        self.assertIn("floor_z=0.803", repr(tray))
        self.assertIn("floor_z=0.803", self.scene.current_measurements())
        self.assertNotEqual(tray.floor_z, tray.top)
        # With a block in hand avoid estimating a new floor through occlusion.
        self.host.live["holding"] = True
        fresh = self.host._measure(tray)
        self.assertIsNone(fresh.floor_z)
        self.assertEqual(tray.floor_z, .803)
        self.device.assert_not_called()

    def test_no_inferred_floor_for_covered_center_depth_holes_or_disagreement(self):
        beam, wrist, mask = self.block_pair()
        for v in (beam, wrist):
            v.depth[:] = .55
            v.depth[mask] -= .020
        for depth in (0., .47, .53):
            beam.depth[27:93,47:113] = depth
            self.assertIsNone(g.tray_floor(beam, mask))
        beam.depth[27:93,47:113] = .548
        wrist.depth[27:93,47:113] = .539
        tray = self.host._measure("gray box")
        self.assertIsNone(tray.floor_z)
        self.assertIn("floor unresolved", repr(tray))
        self.device.assert_not_called()

    def test_model_saves_floor_before_grasp_and_reuses_it_after_remeasurement(self):
        beam, wrist, mask = self.block_pair()
        for v in (beam, wrist):
            v.depth[:] = .55
            v.depth[mask] -= .018
            v.depth[27:93,47:113] = .548
        example = g.system_with_grasp_skill().split("## Measure the destination before each pickup", 1)[1]
        example = example.split("```python\n", 1)[1].split("```", 1)[0]
        held = dict(self.host.live, at=[.081,-.377,.841], holding=True, width_m=.0774)
        high = dict(held, at=[.4,-.341,.931])
        self.device.side_effect = [dict(steps=10,state=held),dict(steps=10,state=high),
                                   dict(steps=90,state=high,dry_run=True)]
        with patch.object(g, "snapshot", lambda after: {n:dict(time=max(self.stamp,after)) for n in ("beam","wrist")}):
            self.run_cells("destination='gray box'\n"+example, "robot.gripper('close')\nrobot.goto((.4,-.341,.931))",
                           "tray=robot.measure(target)\nprint(support_z, tray.floor_z)",
                           "print(robot.lower_to_support(.800,support_z,dry_run=True))")
        outputs = [r["text"] for r in self.logs if r["event"] == "tool_result"]
        self.assertIn("0.802 None", outputs[2])
        req, mode = self.device.call_args.args
        self.assertEqual(mode, "preview")
        np.testing.assert_allclose(req["xyz"], [.4,-.341,.843])

    def test_tray_remeasurement_reports_change_without_moving(self):
        _, _, mask = self.block_pair()
        first = self.host._measure("gray box")
        self.host._advance(1)
        self.stamp = time.monotonic()
        shifted = np.roll(mask, 12, axis=1)
        self.scene.sam.segment.return_value = [Obj(mask=shifted, score=.95, area=int(mask.sum()))]
        second = self.host._measure("gray box")
        self.assertEqual(first.id, second.id)
        self.assertIn("Center estimate changed", repr(second))
        self.assertIn(second.center_update, self.scene.current_measurements())
        self.assertFalse(hasattr(second, "align_xy"))
        self.device.assert_not_called()

    def test_high_alignment_uses_fresh_tray_and_held_face_before_vertical_release(self):
        cube = self.scene.measure(self.outline(), cams="over_shoulder")
        # An oblique pickup moves the fingertip midpoint relative to the block.
        cube.top_xy = (.0391, -.3864)
        cube.center_xyz = (.038, -.372, .850)
        self.host.live.update(at=[.04533,-.38522,.839], angles=[60.,7.,0.],
                              width_m=.07757, holding=True)
        self.host.pick_at = tuple(self.host.live["at"])
        self.host.pick_angles = tuple(self.host.live["angles"])
        self.scene.grasped(self.host._hand_pose())
        self.host.live["at"] = [.410,-.345,.930]
        self.centre = [.410,-.345,.811]
        self.host._advance(1)
        self.stamp = time.monotonic()
        self.block_pair()
        first = self.host._measure("gray box")
        self.centre = [.398,-.342,.805]
        self.host._advance(1)
        self.stamp = time.monotonic()
        self.device.assert_not_called()
        def move(req, mode):
            self.stamp = time.monotonic()
            if mode == "state":
                return dict(state=dict(self.host.live,force={"available":False}),steps=0)
            return dict(state=dict(self.host.live, at=req["xyz"]),steps=20,
                        contact=dict(status="target_reached",arm_steps=20) if "force_delta" in req else None)
        self.device.side_effect = move
        skill = g.system_with_grasp_skill().split("## Center over the destination", 1)[1]
        measure, align = [s.split("```",1)[0] for s in skill.split("```python\n")[1:3]]
        with patch.object(g, "snapshot", lambda after: {n:dict(time=time.monotonic()) for n in ("beam","wrist")}):
            turns = self.run_cells("target=robot.things[-1]\n" + measure, align,
                                   "print(robot.lower_to_support(.800,.805))")
        self.assertIn("XY correction", str(turns[1]))
        self.assertNotIn("XY correction", str(turns[2]))
        self.assertNotIn("Center estimate changed", str(turns[2]))
        self.assertNotIn("lower_to_support", str(turns[1]))
        self.assertIn("lower_to_support", str(turns[2]))
        self.assertIn("Center estimate changed", self.logs[2]["text"])
        self.assertFalse(hasattr(self.scene.records[first.id].thing, "align_xy"))
        horizontal, vertical = [c.args[0] for c in self.device.call_args_list if c.args[1]=="move"]
        np.testing.assert_allclose(horizontal["xyz"], [.40423,-.34082,.930], atol=.0006)
        self.assertEqual(horizontal["angles"], [60.,7.,0.])
        np.testing.assert_allclose(vertical["xyz"], [*horizontal["xyz"][:2],.844])
        self.assertEqual(vertical["angles"], horizontal["angles"])
        np.testing.assert_allclose(self.scene.held_block_xy(), self.scene.records[first.id].thing.center[:2],
                                   atol=.00001)
        np.testing.assert_allclose(self.scene.current(cube).center[:2], self.scene.held_block_xy(), atol=.0001)

    def test_held_alignment_rotates_grasp_offset_and_requires_measured_face(self):
        item = self.scene.measure(self.outline(), cams="over_shoulder")
        item.top_xy = (.06, -.15)
        self.scene.grasped(self.host._hand_pose())
        self.host.live.update(at=[.4,-.32,.92], angles=[60.,90.,0.], holding=True)
        np.testing.assert_allclose(self.scene.held_block_xy(), [.4,-.31], atol=1e-6)
        item.top_xy = None
        self.assertIsNone(self.scene.held_block_xy())
        self.device.assert_not_called()

    def test_pickup_skill_distinguishes_short_lift_from_empty_retreat(self):
        example = g.system_with_grasp_skill().split("## 2. Align and grasp", 1)[1]
        pick = example.split("```python\n", 1)[1].split("```", 1)[0]
        setup = ("x,y,transit_z,pick_z=.041,-.386,.975,.85\n"
                 "opening,pitch,yaw,lift_distance=.8,60,25,.04\n")
        initial = self.host.live.copy()
        above = dict(initial, at=[.041,-.386,.975], angles=[60.,25.,0.])
        down = dict(above, at=[.041,-.386,.85])
        for holding in (False, True):
            self.host.live = initial.copy()
            self.device.reset_mock()
            # Finger extension when closing changes both X and Z.
            closed = dict(down, at=[.046,-.386,.84], width_m=.078 if holding else 0., holding=holding)
            target = [.046,-.386,.88 if holding else .975]
            sequence = [initial, above, down, closed]
            if not holding:
                sequence.append(dict(closed, force={"available":False}))  # state() after closing
            sequence.append(dict(closed, at=target))
            self.device.side_effect = [dict(state=s,steps=10) for s in sequence]
            with patch.object(g,"snapshot",lambda after: {n:dict(time=time.monotonic()) for n in ("beam","wrist")}):
                self.run_cells(setup + pick)
            req = [c.args[0] for c in self.device.call_args_list if c.args[1]=="move"]
            self.assertEqual([r["action"] for r in req], ["gripper","goto","goto","gripper","goto"])
            np.testing.assert_allclose(req[2]["xyz"], down["at"])
            np.testing.assert_allclose(req[-1]["xyz"], target)
            self.assertEqual(req[-1]["angles"], above["angles"])

    def test_placement_yaw_example_turns_at_clearance_and_keeps_tilt(self):
        example = g.system_with_grasp_skill().split("**Yaw for placement.**", 1)[1]
        turn = example.split("```python\n", 1)[1].split("```", 1)[0]
        held = dict(self.host.live, at=[.41,-.345,.97], holding=True, width_m=.078,
                    angles=[60.,-65.,0.])
        self.host.live = held
        self.host.pick_at, self.host.pick_angles = [.05,-.32,.83], held["angles"]
        turned = dict(held, angles=[60.,-80.,0.])
        self.device.side_effect = [dict(state=dict(held,force={"available":False}),steps=0),dict(state=turned,steps=18),
                                   dict(state=turned,steps=0,dry_run=True)]
        with patch.object(g,"snapshot",lambda after: {n:dict(time=time.monotonic()) for n in ("beam","wrist")}):
            self.run_cells("held_edge,target_edge=25,10\n" + turn,
                           "print(robot.lower_to_support(.8,.88,dry_run=True))")
        self.assertEqual([c.args[1] for c in self.device.call_args_list], ["state","move","preview"])
        req = self.device.call_args_list[1].args[0]
        np.testing.assert_allclose(req["xyz"], held["at"])
        np.testing.assert_allclose(req["angles"], turned["angles"])
        np.testing.assert_allclose(self.device.call_args.args[0]["xyz"], [.41,-.345,.91])

    def test_support_tool_in_model_kernel(self):
        # Pre-close z=.850, actual held z=.830, table to tray floor +.005.
        held = dict(self.host.live, at=[.061,-.15,.830], width_m=.079, holding=True)
        above = dict(held, at=[.409,-.346,.843])
        limit = dict(held, at=[.409,-.346,.835])
        contact = dict(status="target_reached", arm_steps=30, peak_force_change_norm=1.64,
                       threshold=2.5, settled_force_change_norm=.32, settled_torque_change_norm=.02)
        self.device.side_effect = [dict(state=held,steps=16), dict(state=above,steps=80),
                                   dict(state=above,steps=30,dry_run=True),
                                   dict(state=limit,steps=43,contact=contact),
                                   dict(state=dict(limit, holding=False, width_m=.145),steps=13)]
        with patch.object(g,"snapshot",lambda after: {n:dict(time=time.monotonic()) for n in ("beam","wrist")}):
            turns = self.run_cells("g=robot.gripper('close')\nprint(g.pick_at)\nrobot.goto((.409,-.346,.843))",
                                   "print(robot.lower_to_support(.800,.805,dry_run=True))",
                                   "m=robot.lower_to_support(.800,.805)\nprint(m.contact['status'],m.ok)",
                                   "robot.gripper('open')")
        self.assertIn("Post-close fingertips z=0.83000",str(turns[1]))
        self.assertIn("travel limit only",str(turns[3]))
        self.assertIn("after halt 0.320",str(turns[3]))
        self.assertIn("target_reached True",self.logs[-4]["text"])
        self.assertEqual([c.args[1] for c in self.device.call_args_list],["move","move","preview","move","move"])
        for call in self.device.call_args_list[2:4]:
            req = call.args[0]
            self.assertEqual((req["action"],req["force_delta"],req["speed"]),("goto",2.5,.01))
            self.assertEqual(req["approach_speed"],.08)
            np.testing.assert_allclose(req["xyz"],[.409,-.346,.835])
        self.assertIsNone(self.host.pick_at)
        self.assertAlmostEqual(contact["above_seat_mm"],0.)
        self.assertAlmostEqual(contact["seat_z"],.835)
        self.assertIn("support unconfirmed", str(turns[3]))

    def test_low_release_uses_post_close_reference_once(self):
        self.host.live.update(holding=True, at=[.041,-.386,.975])
        self.host.pick_at=(.041,-.386,.827)
        self.host.pick_angles=self.host.live["angles"]
        self.device.side_effect = lambda req,mode: dict(state=self.host.live,steps=0,dry_run=True)
        for source,support,expected in ((.8,.8,.827),(.8,.805,.832),(.8,.885,.912),(.805,.8,.822)):
            with self.subTest(source=source,support=support):
                m=self.host._lower_to_support(source,support,dry_run=True)
                np.testing.assert_allclose(m.target,[.041,-.386,expected])
                self.assertEqual(self.device.call_args.args[1],"preview")
        self.assertTrue(self.host.live["holding"])

    def test_tray_contact_search_stops_on_contact_before_limit(self):
        beam, wrist, _ = self.block_pair()
        wrist.depth[:] = beam.depth
        readings = {"wrist":.8044, "over_shoulder":.8084}
        with patch.object(g, "tray_floor", side_effect=lambda view, mask:readings[view.cam]):
            tray = self.host._measure("gray box")
            readings["over_shoulder"] = .8094
            tray = self.host._measure(tray, cams=["over_shoulder"])
        self.assertEqual(tray.floor_z,.8094)
        x,y = tray.center[:2]
        self.host.live.update(holding=True, at=[x,y,.935], width_m=.078)
        self.host.pick_at=(.111,-.325,.84526)
        self.host.pick_angles=(60.,0.,0.)
        held = self.host.live.copy()
        contact = self.placement_contact("contact_detected",2.8,2.7)
        self.device.side_effect = [dict(state=held,steps=138,dry_run=True),
                                   dict(state=dict(held,at=[x,y,.8526]),steps=93,contact=contact)]
        preview = self.host._lower_to_support(.8,.8094,dry_run=True)
        self.assertTrue(preview.dry_run)
        self.assertAlmostEqual(preview.seat_z,.85466)
        self.assertAlmostEqual(preview.search_limit_z,.84966)
        move = self.host._lower_to_support(.8,.8094)
        self.assertEqual([c.args[1] for c in self.device.call_args_list],["preview","move"])
        for call in self.device.call_args_list:
            req = call.args[0]
            np.testing.assert_allclose(req["xyz"],[x,y,.84966])
            self.assertAlmostEqual(req["search_m"],.005)
            self.assertEqual(req["force_delta"],2.5)
        self.assertAlmostEqual(move.contact["above_seat_mm"],-2.06)
        self.assertEqual(move.contact["placement_force"]["evidence"],"persistent_change")
        self.assertTrue(self.host.live["holding"])
        self.device.reset_mock()
        with self.assertRaises(g.Refused):
            self.host._lower_to_support(.8,.8094)
        self.device.assert_not_called()

    def test_matching_tray_views_probe_past_estimate_only_to_table_or_search_limit(self):
        beam, wrist, _ = self.block_pair()
        wrist.depth[:] = beam.depth
        self.host.pick_at=(.10,-.30,.843225)
        self.host.pick_angles=(60.,0.,0.)
        self.device.side_effect=lambda req,mode:dict(state=self.host.live,steps=1,dry_run=True)
        for floor,limit in ((.8039,.843225),(.8077,.845925)):
            with self.subTest(floor=floor), patch.object(g,"tray_floor",return_value=floor):
                self.host.live["holding"]=False
                tray=self.host._measure("gray box")
                self.host.live.update(holding=True,at=[*tray.center[:2],.95])
                move=self.host._lower_to_support(.8,tray.floor_z,dry_run=True)
                request,mode=self.device.call_args.args
                self.assertEqual(mode,"preview")
                self.assertAlmostEqual(move.seat_z,floor+.043225)
                self.assertAlmostEqual(move.search_limit_z,limit)
                self.assertAlmostEqual(move.table_tip_z,.843225)
                self.assertAlmostEqual(request["xyz"][2],limit)
                self.assertAlmostEqual(request["search_m"],move.seat_z-limit)
                self.assertEqual(request["force_delta"],2.5)

    def test_tray_search_requires_same_surface_and_repeated_measurements(self):
        host=self.host
        target=Obj(id=1,center=(.05,-.15,.81),size=(.14,.14,.02))
        host._remember_support(target,.808,dict(wrist=.808),tray=True)
        self.assertEqual(host._search_distance(.808),0.)
        host._remember_support(target,.808,dict(over_shoulder=.808),tray=True)
        self.assertAlmostEqual(host._search_distance(.808),.005)
        host.live["at"]=[.40,-.15,.95]
        self.assertEqual(host._search_distance(.808),0.)
        host.live["at"]=[.05,-.15,.95]
        # Even if a tracker reuses an ID, never merge a floor with a block top.
        host._remember_support(target,.811,dict(over_shoulder=.811))
        self.assertEqual(host._search_distance(.811),0.)
        host._remember_support(target,.888,dict(over_shoulder=.888,wrist=.888))
        self.assertEqual(host._search_distance(.888),0.)

    def test_supported_release_transfers_floor_to_same_cube_and_guides_stack(self):
        host=self.host
        lower=self.scene.measure(self.outline(),cams="over_shoulder")
        lower.top_xy=(.05,-.15)
        host.live.update(holding=True,at=[.05,-.15,.945],width_m=.078)
        host.pick_at=(.05,-.15,.85495)
        host.pick_angles=host.live["angles"]
        self.scene.carried[lower.id]=host._hand_pose()
        self.scene.by_hand[lower.id]="hand"
        tray=Obj(id=99,center=(.05,-.15,.805),size=(.145,.135,.016))
        host._remember_support(tray,.8039,dict(wrist=.803,over_shoulder=.8048),tray=True)
        landed=dict(host.live,at=[.05,-.15,.85639])
        opened=dict(landed,holding=False,width_m=.102)
        self.device.side_effect=[
            dict(state=landed,steps=108,contact=self.placement_contact("contact_detected",3.46,3.25)),
            *(dict(state=dict(opened,width_m=w/1000),steps=6) for w in (81,85,90,102))]
        host._lower_to_support(.8,.8039)
        grip=host._gripper("open")
        self.assertEqual((grip.width_m,grip.steps),(.102,24))
        self.assertEqual([c.args[0]["width_mm"] for c in self.device.call_args_list[1:]],
                         [81,85,90,102])
        self.assertEqual(host.tray_release.key,lower.id)
        self.assertFalse(host.supports)
        lower.cube_top_z=.8855
        lower.cube_side=.0788
        lower.top=.8921
        lower.step=host.clock
        with patch.object(self.scene, "measure",return_value=lower):
            measured=host._measure("yellow cube")
        self.assertEqual(measured.support_z,.8855)
        self.assertAlmostEqual(lower.stack_limit_z,.8805)
        self.assertIn("support_z=",str(lower))
        host.live.update(at=[.05,-.15,.96],holding=True)
        host.pick_at=(.1,-.19,.83013)
        host.pick_angles=host.live["angles"]
        self.device.side_effect=[dict(state=host.live,steps=90,dry_run=True)]
        with patch.object(self.scene,"held_block_xy",return_value=np.array([.044,-.15])):
            self.assertIn("0.05600",host.placement_hint())
            move=host._lower_to_support(.800,measured.support_z,dry_run=True)
        self.assertAlmostEqual(move.seat_z,.91563)
        self.assertAlmostEqual(move.search_limit_z,.91063)
        self.assertAlmostEqual(self.device.call_args.args[0]["search_m"],.005)
        self.assertEqual(self.device.call_args.args[1],"preview")

    def test_same_destination_skill_measures_and_aligns_to_lower_cube(self):
        lower=self.scene.measure(self.outline(),cams="over_shoulder")
        lower.top_xy=(.05,-.15)
        lower.top=.8921
        lower.cube_top_z=.8855
        lower.cube_side=.0788
        self.host.tray_release=Obj(key=lower.id,xy=(.05,-.15),radius=.07,floor=.8039,limit=.8)
        skill=g.system_with_grasp_skill()
        save=skill.split("### Measure the destination")[1].split("```python\n")[1].split("```")[0]
        fresh,align=[s.split("```",1)[0] for s in skill.split("### Center over the destination")[1].split("```python\n")[1:3]]
        high=dict(self.host.live,at=[.05,-.15,.96],holding=True,width_m=.078)
        def move(req,mode):
            if mode=="state":
                return dict(state=dict(high,force={"available":False}),steps=0)
            return dict(state=dict(high,at=req.get("xyz",high["at"])),steps=10)
        self.device.side_effect=move
        def measure(*args,**kwargs):
            lower.step=self.host.clock
            return lower
        with patch.object(self.scene,"measure",side_effect=measure), \
             patch.object(self.scene,"held_block_xy",return_value=np.array([.044,-.15])), \
             patch.object(g,"snapshot",lambda after:{n:dict(time=time.monotonic()) for n in ("beam","wrist")}):
            self.run_cells("destination='yellow cube'\n"+save, "robot.gripper('close')",
                           fresh, align, "print(support_z)")
        self.assertIn("0.8855", self.logs[-2]["text"])
        self.assertEqual([c.args[1] for c in self.device.call_args_list], ["move","state","move"])
        np.testing.assert_allclose(self.device.call_args.args[0]["xyz"],[.056,-.15,.96])
        self.assertFalse(hasattr(lower,"align_xy"))

    def exposed_base(self, label="blue cube"):
        base = Obj(id=21, label=label, center=(.3939,-.3443,.846), size=(.079,.079,.079),
                   top_xy=(.3939,-.3443), face_source="two-view RGB edges + depth",
                   face_span=(.079,.079), top=.8921, cube_top_z=.8855, cube_side=.0788, notes=[])
        self.host.tray_release=Obj(key=base.id,xy=base.top_xy,radius=.07,floor=.8039,limit=.8)
        self.host._stack_surface(base)
        self.host._remember_support(base,base.top,dict(wrist=base.top))
        return base

    def test_recenter_upper_keeps_only_matched_base_and_its_search_interval(self):
        h=self.host
        base=self.exposed_base()
        other=Obj(id=22,label="yellow cube",center=(.08,-.19,.84),size=base.size)
        h._remember_support(other,.88,dict(wrist=.88))
        h.pick_at=(.08,-.19,.83013)
        h.pick_angles=h.live["angles"]
        h.live.update(holding=True,width_m=.078,at=[*base.top_xy,.965])
        placed=dict(h.live,at=[*base.top_xy,.915])
        empty=dict(placed,holding=False,width_m=.145)
        picked=dict(placed,at=[*base.top_xy,.92382])
        self.device.side_effect=[
            dict(steps=50,state=placed,contact=self.placement_contact("contact_detected",3,3)),
            dict(steps=14,state=empty),dict(steps=14,state=picked),
            dict(steps=30,state=h.live),dict(steps=60,state=h.live)]
        first=h._lower_to_support(.800,base.stack_z)
        h._gripper("open")
        self.assertEqual(set(h.supports),{base.id})
        self.assertEqual(h.tray_release.key,base.id)
        # An occluded base can still be reported in a post-release check.
        partial=Obj(id=base.id,label=base.label,found=True,step=h.clock,top_xy=(.3928,-.3385),
                    top=.891,notes=[],masks={},center=base.center,size=base.size)
        with patch.object(self.scene,"measure",return_value=partial):
            seen=h._measure(base.label)
        self.assertEqual(seen.support_z,base.stack_z)
        self.assertEqual(h.supports[base.id].xy,base.top_xy)
        h._gripper("close")
        h._goto([*base.top_xy,.965])
        again=h._lower_to_support(base.stack_z,base.stack_z,dry_run=True)
        for m in (first,again):
            self.assertAlmostEqual(m.seat_z-m.search_limit_z,.005)
        self.assertAlmostEqual(again.seat_z,.92382)
        self.assertEqual(self.device.call_args.args[1],"preview")
        h.live["at"]=[.08,-.19,.965]
        self.assertEqual(h._search_distance(base.stack_z),0.)

    def test_carrying_base_or_observing_it_elsewhere_invalidates_old_stack(self):
        h=self.host
        base=self.exposed_base()
        moved=Obj(id=base.id,label=base.label,found=True,step=h.clock,top_xy=(.1,-.15),
                  top=.88,notes=[],masks={},center=(.1,-.15,.84),size=base.size)
        with patch.object(self.scene,"measure",return_value=moved):
            self.assertEqual(h._measure(base.label).support_z,.88)
        self.assertNotIn(base.id,h.supports)
        self.assertIsNone(h.tray_release)
        base=self.exposed_base()
        self.device.side_effect=[dict(steps=10,state=dict(h.live,holding=True,width_m=.078))]
        def take_base(hand):
            self.scene.carried[base.id]=hand
        with patch.object(self.scene,"grasped",side_effect=take_base):
            h._gripper("close")
        self.assertNotIn(base.id,h.supports)
        self.assertIsNone(h.tray_release)

    def test_partial_face_compares_centers_and_retreat_changes_alignment_height(self):
        h=self.host
        base=self.exposed_base("yellow cube")
        low=dict(h.live,holding=True,width_m=.078,at=[.3939,-.3443,.916])
        high=dict(low,at=[.3939,-.3443,.96],force=dict(available=False))
        h.live=low
        h.pick_at=(.08,-.19,.83013)
        h.pick_angles=low["angles"]
        partial=g.RR.Thing(base.id,base.label,True,center_xyz=base.center,top=.891,
                           size=base.size,step=h.clock)
        partial.top_xy=(.3928,-.3385)
        partial.face_source="depth"
        partial.face_span=(.057,.073)
        self.device.side_effect=[dict(steps=15,state=high),dict(steps=0,state=high),
                                 dict(steps=5,state=dict(high,at=[.3999,-.3443,.96]))]
        skill=g.system_with_grasp_skill().split("### Center over the destination")[1]
        measure,align=[s.split("```",1)[0] for s in skill.split("```python\n")[1:3]]
        with patch.object(self.scene,"measure",return_value=partial), \
             patch.object(self.scene,"held_block_xy",return_value=np.array([.3879,-.3443])), \
             patch.object(g,"snapshot",lambda after:{n:dict(time=time.monotonic()) for n in ("beam","wrist")}):
            turns=self.run_cells("target='yellow cube'\n"+measure,
                                 "robot.goto(by=(0,0,.044))",align)
        hint=str(turns[1])
        for text in ("79 × 79","57 × 73","5.9 mm","saved_align_xy=(0.3999, -0.3443)",
                     "observed_align_xy=(0.3988, -0.3385)"):
            self.assertIn(text,hint)
        self.assertNotIn("align_at",hint)
        np.testing.assert_allclose(self.device.call_args.args[0]["xyz"],[.3999,-.3443,.96])
        self.assertFalse(hasattr(partial,"align_xy"))

    def test_stack_estimate_needs_confirmed_release_identity_location_and_geometry(self):
        host=self.host
        lower=Obj(id=2,top_xy=(.05,-.15),cube_side=.079,cube_top_z=.8855,notes=[])
        host._stack_surface(lower)
        self.assertFalse(hasattr(lower,"stack_z"))
        host.tray_release=Obj(key=2,xy=(.05,-.15),radius=.07,floor=.8039,limit=.8)
        for change in (dict(id=3),dict(top_xy=(.3,-.15)),dict(cube_side=None),dict(cube_top_z=.899)):
            item=Obj(**{**vars(lower),**change})
            host._stack_surface(item)
            self.assertFalse(hasattr(item,"stack_z"))
        self.device.assert_not_called()

    def test_same_pose_stack_alignment_uses_faces_and_expires_after_motion(self):
        lower=self.scene.measure(self.outline(),cams="over_shoulder")
        upper=self.scene.measure(self.outline(x=0,width=25),cams="over_shoulder")
        self.assertNotEqual(lower.id,upper.id)
        lower.top,lower.top_xy=.878,(.393,-.3416)
        upper.top,upper.top_xy=.973,(.394,-.3338)
        text=self.scene.current_measurements(self.host.clock)
        self.assertIn("center difference 7.9 mm",text)
        self.assertNotIn("center difference",self.scene.current_measurements(self.host.clock+1))
        self.device.assert_not_called()

    def test_separate_cubes_receive_geometry_without_stack_or_completion_advice(self):
        a=self.scene.measure(self.outline(),cams="over_shoulder")
        b=self.scene.measure(self.outline(x=0,width=25),cams="over_shoulder")
        a.top,a.top_xy=.88,(.0879,-.3507)
        b.label,b.top,b.top_xy="blue cube",.88,(.0877,-.1925)
        summary=self.scene.current_measurements(self.host.clock)
        self.assertIn("158.2 mm",summary)
        self.assertIn("height difference +0.0 mm",summary)
        self.assertNotRegex(summary,r"stack|finish|regrasp")
        self.device.assert_not_called()

    def test_single_view_tray_uses_table_relative_median_and_closed_finger_offset(self):
        beam, _, mask = self.block_pair()
        beam.captured_at = self.stamp
        def frame(offset, rise, bias):
            view = self.camera_view("over_shoulder", {"time": self.stamp+offset}, None, 0)
            view.depth[:] = .55 - bias
            view.depth[mask] -= .019
            view.depth[27:93,47:113] = .55 - bias - rise
            return view
        beam.depth[:] = frame(0.,.0077,.002).depth
        frames = [{"beam":dict(time=self.stamp+i)} for i in (1,2)]
        with patch.object(self.scene, "get_views", return_value={beam.cam:beam}), \
             patch.object(g, "snapshot", side_effect=frames), \
             patch.object(g, "camera_view", side_effect=[frame(1,.005,-.004),frame(2,.0048,.003)]):
            tray = self.host._measure("gray box", cams=beam.cam)
        self.assertEqual(tray.floor_z,.8077)
        self.assertIn("Same-view",str(tray))
        self.assertAlmostEqual(self.host._search_distance(tray.floor_z),.005)
        self.host.live.update(holding=True,at=[*tray.center[:2],.950])
        self.host.pick_at=(.10,-.30,.843295)
        self.host.pick_angles=(60.,0.,0.)
        result=dict(self.host.live,at=[*tray.center[:2],.845995])
        contact=self.placement_contact("search_exhausted",.04,.04)
        self.device.side_effect=[dict(state=self.host.live,steps=1,dry_run=True),
                                 dict(state=result,steps=1,contact=contact)]
        for preview in (True,False):
            move = self.host._lower_to_support(g.TABLE_Z,tray.floor_z,dry_run=preview)
            self.assertAlmostEqual(move.table_tip_z,.843295)
            self.assertAlmostEqual(move.seat_z,.850995)
            self.assertAlmostEqual(move.search_limit_z,.845995)
            req,mode=self.device.call_args.args
            self.assertEqual(mode,"preview" if preview else "move")
            self.assertAlmostEqual(req["search_m"],.005)
            self.assertEqual(req["action"],"goto")
        self.assertTrue(self.host.live["holding"])
        self.assertEqual(self.device.call_count,2)

    def test_repeated_tray_median_sets_seat_and_inconsistent_frames_disable_search(self):
        beam, _, mask = self.block_pair()
        beam.captured_at = self.stamp
        frames = [{"beam":dict(time=self.stamp+i)} for i in (1,2)]
        for levels, expected in [([.8077]*3,.8077),([.8077,.804,.8077],.8077),([.804,.8077,.8077],.8077),
                                 ([.8077,.801,.801],None)]:
            with patch.object(self.scene,"get_views",return_value={beam.cam:beam}), \
                 patch.object(g,"snapshot",side_effect=frames), \
                 patch.object(g,"tray_floor",side_effect=levels):
                tray = self.host._measure("gray box",cams=beam.cam)
            self.assertEqual(tray.floor_z, expected)
            self.assertAlmostEqual(self.host._search_distance(.8077),.005 if expected else 0.)
        with patch.object(g,"snapshot",return_value=frames[0]), \
             patch.object(self.scene,"segment",return_value=[Obj(mask=np.roll(mask,40,axis=1),score=.99)]):
            self.assertEqual(self.host._tray_series(tray,beam.cam,.8077),())
        with patch.object(g,"snapshot",return_value={"beam":dict(time=self.stamp)}):
            self.assertEqual(self.host._tray_series(tray,beam.cam,.8077),())
        self.device.assert_not_called()

    def test_table_is_in_object_coordinates_not_an_absolute_fingertip_target(self):
        self.host.live.update(holding=True,at=[.41,-.34,.94])
        self.host.pick_at=(.42,-.34,.848)
        self.host.pick_angles=(60.,0.,0.)
        self.device.side_effect=lambda req,mode:dict(state=self.host.live,steps=1,dry_run=True)
        m=self.host._lower_to_support(.805,g.TABLE_Z,dry_run=True)
        self.assertAlmostEqual(m.table_tip_z,.843)
        self.assertEqual(m.search_limit_z,m.table_tip_z)
        with self.assertRaises(g.Refused):
            self.host._lower_to_support(.8,.799,dry_run=True)
        self.assertEqual(self.device.call_count,1)

    def test_search_boundary_is_not_confirmation_or_an_open_command(self):
        self.host.live.update(holding=True, at=[.41,-.34,.94])
        self.host.pick_at=(.1,-.31,.83)
        self.host.pick_angles=self.host.live["angles"]
        surface = Obj(id=9, center=(.41,-.34,.89), size=(.08,.08,.08))
        self.host._remember_support(surface,.889,dict(wrist=.886,over_shoulder=.89))
        c = self.placement_contact("search_exhausted",.1,.1)
        limit = dict(self.host.live,at=[.41,-.34,.916])
        self.device.return_value = dict(state=limit,steps=57,contact=c)
        self.device.side_effect = None
        move = self.host._lower_to_support(.8,.889)
        self.assertAlmostEqual(move.seat_z,.919)
        self.assertAlmostEqual(move.search_limit_z,.916)
        self.assertIn("search_exhausted",str(move))
        self.assertIn("support unconfirmed",self.host.placement_hint())
        self.assertEqual(c["placement_force"]["evidence"],"no_crossing")
        self.assertTrue(self.host.live["holding"])
        self.device.assert_called_once()
        self.assertEqual(self.device.call_args.args[0]["action"],"goto")

    def test_search_does_not_borrow_height_from_another_object_or_grasp(self):
        host=self.host
        a=Obj(id=1,center=(.05,-.15,.81),size=(.14,.14,.02))
        b=Obj(id=2,center=(.05,-.15,.81),size=a.size)
        host._remember_support(a,.808,dict(wrist=.804))
        host._remember_support(b,.808,dict(over_shoulder=.808))
        self.assertEqual(host._search_distance(.808),0.)
        b.center=(.40,-.15,.81)
        host._remember_support(b,.808,dict(wrist=.804,over_shoulder=.808))
        self.assertEqual(host._search_distance(.808),0.)
        host._remember_support(a,.808,dict(over_shoulder=.808))
        self.assertAlmostEqual(host._search_distance(.808),.004)
        self.assertEqual(host._search_distance(.8),0.)
        host._remember_support(a,.808,dict(wrist=.802))
        self.assertEqual(host._search_distance(.808),0.)
        host.live["holding"]=True
        self.device.side_effect = [dict(state=dict(host.live,holding=False),steps=12)]
        host._gripper("open")
        self.assertFalse(host.supports)

    @staticmethod
    def placement_contact(status, first, second):
        def reading(x):
            return dict(samples=5,mode=0,available=True,raw=[x,0,0,0,0,0])
        return dict(status=status, arm_steps=89, threshold=2.5, baseline=reading(10),
                    raw_delta=[3,0,0,0,0,0], settled=reading(10+first), recheck=reading(10+second))

    def test_placement_without_seating_samples_is_unconfirmed(self):
        c = self.placement_contact("target_reached", 3, 3)
        self.assertEqual(g.placement_force(dict(c, seat_step=8))["evidence"], "unavailable")
        self.assertEqual(g.placement_force(dict(c, seat_step=8, seat_samples=1))["evidence"], "no_crossing")

    def test_placement_force_compares_direction_and_both_windows(self):
        for a,b,expected in [(3,2.6,"persistent_change"), (3,.1,"crossing_not_sustained"),
                             (-3,-3,"crossing_not_sustained"), (.1,3,"crossing_not_sustained")]:
            c = self.placement_contact("contact_detected", a, b)
            self.assertEqual(g.placement_force(c)["evidence"],expected)
        c["recheck"]["mode"] = 1
        self.assertEqual(g.placement_force(c)["evidence"],"unavailable")
        c["recheck"] = dict(available=False)
        self.assertEqual(g.placement_force(c)["evidence"],"unavailable")
        c = self.placement_contact("contact_detected", 3, 3)
        c["raw_delta"] = [0]*6
        self.assertEqual(g.placement_force(c)["evidence"], "unavailable")
        c = self.placement_contact("contact_detected", 3, 3)
        c["recheck"]["raw"][1] = float("nan")
        self.assertEqual(g.placement_force(c)["evidence"], "unavailable")

    def test_force_skill_inspects_before_opening(self):
        skill = g.system_with_grasp_skill().split("## Release a level block", 1)[1]
        inspect, recheck, release = [s.split("```",1)[0] for s in skill.split("```python\n")[1:4]]
        held = dict(self.host.live, at=[.041,-.386,.827], width_m=.077, holding=True)
        above = dict(held, at=[.041,-.386,.975])
        opened = dict(held, at=[.038,-.386,.832], holding=False, width_m=.102,
                      force={"available":False})
        start = "robot.gripper('close')\nrobot.goto((.041,-.386,.975))"
        approach = "source_z=support_z=.800\ntransit_z=.975\n" + inspect
        for status, expected in (("target_reached","no_crossing"), ("contact_detected","persistent_change")):
            self.device.reset_mock()
            self.host.live = dict(above,holding=False,width_m=.145)
            c = self.placement_contact(status,3,2.9) if status=="contact_detected" else self.placement_contact(status,.3,.2)
            responses = [
                dict(state=held,steps=16),dict(state=above,steps=74),
                dict(state=held,steps=90,contact=c)]
            cells = [start, approach]
            if status == "contact_detected":
                cells.append("visually_seated=True\n" + release)
                responses.extend(dict(state=dict(opened,width_m=w/1000),steps=6)
                                 for w in (81,85,90,102))
                responses.extend([dict(state=dict(opened,at=[.038,-.386,.975]),steps=65),
                                  dict(state=dict(opened,at=[.029,-.386,.990],width_m=.145),steps=14)])
            else:
                cells.append(recheck)
                force = dict(available=True,mode=0,raw=[11,0,0,0,0,0])
                responses.append(dict(state=dict(held,force=force),steps=0))
            self.device.side_effect = responses
            with patch.object(g,"snapshot",lambda after: {n:dict(time=time.monotonic()) for n in ("beam","wrist")}):
                turns = self.run_cells(*cells)
            self.assertIn(expected, str(turns[2]))
            req = [c.args[0] for c in self.device.call_args_list if c.args[1]=="move"]
            np.testing.assert_allclose(req[2]["xyz"],held["at"])
            self.assertEqual([r["action"] for r in req[:3]],["gripper","goto","goto"])
            if status == "target_reached":
                self.assertEqual(len(req),3)
                self.assertTrue(self.host.live["holding"])
                self.assertIn("no_crossing", str(turns[3]))
                self.assertIn("Placement unresolved", str(turns[3]))
                self.assertIn("raw_delta_from_before_descent", self.logs[-2]["text"])
                self.assertEqual(self.host.force_observation()["raw_delta_from_before_descent"][0],1)
            else:
                self.assertEqual([r.get("width_mm") for r in req[3:]],[81,85,90,102,None,145])
                np.testing.assert_allclose(req[7]["xyz"],[.038,-.386,.975])
                self.assertEqual(req[7]["angles"],held["angles"])
                self.assertIn("Already lifted",str(turns[3]))
                self.assertIn("+143 mm",str(turns[3]))  # 975 - 832, excluding jaw retraction.
                self.assertIn("Grip:",self.logs[-2]["text"])
                self.assertIsNone(self.host.pick_at)

    def test_release_aborts_remaining_commands_on_device_error(self):
        h=self.host
        h.live.update(at=[.370,-.350,.910],holding=True,width_m=.0767)
        h.last_contact=dict(placement_force=dict(evidence="persistent_change"),support_z=.88566)
        partial=dict(h.live,holding=False,width_m=.081)
        self.device.side_effect=[dict(state=partial,steps=6),RuntimeError("feedback lost")]
        with self.assertRaises(g.Stop):
            h.dispatch("release_block",(.98,),{})
        self.assertTrue(h.failed)
        self.assertEqual([c.args[0]["width_mm"] for c in self.device.call_args_list],[81,85])
        self.assertEqual(h.live,partial)

    def test_release_skips_smaller_gaps_and_never_recloses(self):
        h=self.host
        h.live.update(at=[.370,-.350,.910],holding=True,width_m=.0855)
        h.last_contact=dict(placement_force=dict(evidence="persistent_change"),support_z=.88566)
        empty=dict(h.live,holding=False)
        self.device.side_effect=[
            dict(state=dict(empty,width_m=.090),steps=5),
            dict(state=dict(empty,width_m=.102),steps=6),
            dict(state=dict(empty,width_m=.102,at=[.370,-.350,.980]),steps=32),
            dict(state=dict(empty,width_m=.145,at=[.361,-.350,.995]),steps=9)]
        opened,lift,full=h._release_block(.980)
        self.assertEqual([c.args[0].get("width_mm") for c in self.device.call_args_list],
                         [90,102,None,145])
        self.assertEqual(opened.steps,11)
        self.assertTrue(lift.ok)
        self.assertEqual(full.width_m,.145)

    def test_block_release_does_not_finish_opening_after_short_retreat(self):
        h=self.host
        h.live.update(at=[.370,-.350,.910],holding=True,width_m=.0767)
        h.last_contact=dict(placement_force=dict(evidence="persistent_change"),support_z=.88566)
        with self.assertRaises(g.Refused):
            h._release_block(.95)
        self.device.assert_not_called()
        empty=dict(h.live,at=[.367,-.350,.915],holding=False)
        self.device.side_effect=[
            *(dict(state=dict(empty,width_m=w/1000),steps=5) for w in (81,85,90,102)),
            dict(state=dict(empty,width_m=.102,at=[.367,-.350,.962]),steps=28)]
        opened,lift=h._release_block(.970)
        self.assertTrue(lift.ok)  # Within goto tolerance, but still beside the cube.
        self.assertFalse(opened.holding)
        self.assertEqual(h.release_z,.915)
        self.assertEqual(self.device.call_count,5)
        self.assertEqual(self.device.call_args.args[0]["action"],"goto")
        with self.assertRaises(g.Refused):
            h._release_block(.990)
        self.assertEqual(self.device.call_count,5)

    def test_block_release_requires_current_load_and_preserves_explicit_jaw_target(self):
        h=self.host
        h.live.update(at=[.370,-.350,.910],holding=True,width_m=.077)
        h.last_contact=dict(placement_force=dict(evidence="no_crossing"),support_z=.88566)
        with self.assertRaises(g.Refused):
            h._release_block(.990)
        self.device.assert_not_called()
        h.last_contact["placement_force"]["evidence"]="persistent_change"
        self.device.side_effect=[dict(state=dict(h.live,width_m=.090,holding=False),steps=8)]
        h._gripper(90/145)
        self.device.assert_called_once_with(dict(action="gripper",width_mm=90.),"move")

    def test_release_example_needs_current_visual_decision_and_persistent_force(self):
        skill=g.system_with_grasp_skill().split("### Release a level block")[1]
        lower,_,release=[s.split("```",1)[0] for s in skill.split("```python\n")[1:4]]
        # Run the exact release cell even on the negative cases. The input
        # includes a stale True left behind by the preceding placement.
        for status,second,vision in (("target_reached",.1,True),("contact_detected",.1,True),
                                     ("contact_detected",3.,False)):
            with self.subTest(status=status,second=second,vision=vision):
                self.host.live.update(holding=True,width_m=.078,at=[.05,-.15,.96])
                self.host.pick_at=(.05,-.15,.84)
                self.host.pick_angles=self.host.live["angles"]
                c=self.placement_contact(status,3.,second)
                self.device.reset_mock()
                self.device.side_effect=[dict(steps=50,state=dict(self.host.live,at=[.05,-.15,.84]),contact=c)]
                with patch.object(g,"snapshot",lambda after:{n:dict(time=time.monotonic()) for n in ("beam","wrist")}):
                    self.run_cells("visually_seated=True\nsource_z=support_z=.8\n"+lower,
                                   ("visually_seated=True\n" if vision else "")+release)
                self.assertIn("Still holding",self.logs[-2]["text"])
                self.assertTrue(self.host.live["holding"])
                self.device.assert_called_once()
                self.assertEqual(self.device.call_args.args[0]["action"],"goto")

    def setup_vertical_trial(self, support=.8043):
        h = self.host
        h.cube_trial = True
        h.live = dict(at=[.015,-.3894,.98], angles=[90.,2.7,0.], width_m=.0774,
                      holding=True, force={"available":False})
        h.pick_at, h.pick_angles = (-.076,-.225,.83445), h.live["angles"]
        h.last_contact = h.last_released = h.unconfirmed_placement = None
        h.supports.clear()
        dest = Obj(id=99, label="gray tray" if support < .88 else "yellow cube",
                   center=(.015,-.3894,support), size=(.14,.14,.02))
        if support < .88:
            h._remember_support(dest,support,dict(wrist=support),tray=True,repeated_floor=support)
        else:
            dest.stack_z, dest.stack_limit_z = support,.88
            h._remember_support(dest,support,dict(wrist=support))
        return h

    def vertical_contact(self, status="contact_detected"):
        contact = self.placement_contact(status, 4., 4.)
        contact["raw_delta"] = [0,0,-3,0,0,0]
        for field in ("settled","recheck"):
            contact[field]["raw"] = [10,0,-4,0,0,0]
        return contact

    def test_vertical_force_skill_for_tray_and_stack(self):
        skill = g.system_with_grasp_skill(track_cubes=True)
        self.assertIn("“放进盒子”默认就是放到盒内中央", skill)
        cell = skill.split("```python\n")[-1].split("```")[0]
        self.assertEqual(cell.count("robot.place_block("),1)
        # Include the two previously refused stack heights, a short descent
        # within the slow finish, and a start exactly level with the future top.
        for support, start, retreat in ((.8043,.980,.980), (.8843,.980,.980),
                                        (.8843,.940,.9843), (.8843,.960,.9843),
                                        (.8843,.925,.9843), (.8043,.8843,.9043)):
            with self.subTest(support=support, start=start):
                h = self.setup_vertical_trial(support)
                h.live["at"][2] = start
                contact = self.vertical_contact()
                down = dict(h.live, at=[.015,-.3894,support+.033])
                opened = dict(down, at=[.015,-.3894,support+.039], holding=False)
                high = dict(opened,at=[.015,-.3894,retreat],width_m=.102)
                self.device.reset_mock()
                self.device.side_effect = [
                    dict(state=down, steps=80, contact=contact),
                    dict(state=dict(down,force=contact["recheck"]),steps=0),
                    *(dict(state=dict(opened,width_m=w/1000),steps=6) for w in (81,85,90,102)),
                    dict(state=high,steps=65),dict(state=dict(high,width_m=.10143537),steps=3)]
                with patch.object(g,"snapshot",lambda after:{n:dict(time=time.monotonic()) for n in ("beam","wrist")}):
                    turns = self.run_cells(f"source_z,support_z=.800,{support}\n"+cell)
                self.assertEqual(self.logs[0]["skill"],"cube_vertical_force")
                self.assertIn("'status': 'placed'",self.logs[-2]["text"])
                self.assertIn("Already lifted",str(turns[-1]))
                self.assertNotIn("robot.release_block",str(turns[-1]))
                self.assertEqual([c.args[1] for c in self.device.call_args_list],["move","state"]+["move"]*6)
                req = [c.args[0] for c in self.device.call_args_list if c.args[1]=="move"]
                np.testing.assert_allclose(req[0]["xyz"],[.015,-.3894,support+.03445-.0043])
                self.assertLess(req[0]["xyz"][2], start)
                self.assertEqual(req[0]["angles"],down["angles"])
                self.assertEqual(req[0]["force_delta"],2.5)
                self.assertEqual(req[0]["speed"],.01)
                self.assertAlmostEqual(req[0]["search_m"],.0043)
                self.assertEqual([r.get("width_mm") for r in req[1:]],[81,85,90,102,None,101.5])
                np.testing.assert_allclose(req[-2]["xyz"],high["at"])
                self.assertFalse(h.live["holding"])
                self.assertIsNone(h.prepare_gripper())

    def test_automatic_placement_failure_stays_at_rest_and_preserves_diagnosis(self):
        for case in ("target_reached","search_exhausted","feedback_unavailable","early","side","lost_load","brief"):
            with self.subTest(case=case):
                h = self.setup_vertical_trial()
                contact = self.vertical_contact(case if case in ("target_reached","search_exhausted","feedback_unavailable") else "contact_detected")
                down = dict(h.live,at=[.015,-.3894,.857 if case=="early" else .8365])
                if case=="side":
                    contact = self.placement_contact("contact_detected",3.,3.)
                if case=="brief":
                    contact["recheck"] = contact["baseline"]
                fresh = contact["baseline"] if case=="lost_load" else contact["recheck"]
                self.device.reset_mock()
                self.device.side_effect = [dict(state=down,steps=80,contact=contact),
                                           dict(state=dict(down,force=fresh),steps=0)]
                result = h._place_block(.8,.8043)
                self.assertEqual(result["status"],"unconfirmed")
                self.assertTrue(h.live["holding"])
                self.assertFalse(h._has_placement_force())
                self.assertEqual([c.args[0]["action"] for c in self.device.call_args_list if c.args[1]=="move"],["goto"])
                h._advance(1)
                self.assertIn("Do not lift",h.placement_hint())
                self.assertNotIn("robot.place_block",h.placement_hint())

    def test_vertical_tool_preview_only_and_bad_retreat_rejected_before_motion(self):
        h = self.setup_vertical_trial()
        h.live["at"][2] = .855
        with self.assertRaises(g.Refused):
            h._place_block(.8,.8043,.850)
        self.device.assert_not_called()
        self.device.side_effect = [dict(state=h.live,steps=125,dry_run=True)]
        self.assertTrue(h._place_block(.8,.8043,dry_run=True).dry_run)
        self.assertEqual([c.args[1] for c in self.device.call_args_list],["preview"])
        self.assertEqual(h.clock,0)

    def test_near_start_still_requires_a_downward_seat(self):
        h = self.setup_vertical_trial(.881)
        h.live["at"][2] = .910
        with self.assertRaisesRegex(g.Refused, "lower probe endpoint"):
            h._place_block(.800,.881)
        self.device.assert_not_called()

    def test_confirmed_cube_stack_continues_below_high_visual_estimate(self):
        h = self.setup_vertical_trial(.8943)
        h.live.update(holding=False, at=[.0216,-.3888,.930])
        h.supports.clear()
        h.tray_release = Obj(key=1,xy=(.0209,-.3938),radius=.0725,floor=.8046,limit=.800)
        block = Obj(id=1,label="blue cube",found=True,step=h.clock,top=.8943,top_xy=(.0216,-.3888),
                    center=(.019,-.379,.858),size=(.074,.069,.072),masks={},notes=[])
        with patch.object(self.scene,"measure",return_value=block):
            seen=h._measure("blue cube")
        self.assertEqual(seen.top,.8943)
        self.assertAlmostEqual(seen.support_z,.8846)
        h.live.update(holding=True,at=[.0216,-.3888,.950])
        h.pick_at=(-.0429,-.2502,.8344804)
        self.device.side_effect = lambda req,mode:dict(state=h.live,steps=0,dry_run=True)
        for requested in (seen.top,seen.support_z):
            move=h._place_block(.800,requested,dry_run=True)
            self.assertAlmostEqual(move.probe_start_z,.9287804)
            self.assertAlmostEqual(move.seat_z,.9190804)
            self.assertAlmostEqual(move.search_limit_z,.9144804)
            req,mode = self.device.call_args.args
            self.assertEqual(mode,"preview")
            self.assertAlmostEqual(req["search_m"],.0143)
            self.assertAlmostEqual(req["seat_z"],.9190804)
            np.testing.assert_allclose(req["xyz"],[.0216,-.3888,.9144804])
        # A lower hover starts immediately in the slow portion, never by lifting.
        h.live["at"][2]=.922
        move=h._place_block(.8,seen.top,dry_run=True)
        self.assertEqual(move.probe_start_z,.922)
        self.assertAlmostEqual(self.device.call_args.args[0]["search_m"],.0075196)
        h.live["at"][0]=.20
        h.live["at"][2]=.950
        h._place_block(.8,seen.top,dry_run=True)
        self.assertEqual(self.device.call_args.args[0]["search_m"],0.)

        # Simulate a sustained vertical load after passing the old visual stop.
        h.live["at"]=[.0216,-.3888,.950]
        contact=self.vertical_contact()
        contact.update(seat_step=1,seat_samples=120)
        down=dict(h.live,at=[.0216,-.3888,.9182])
        opened=dict(down,at=[.0216,-.3888,.924],holding=False)
        self.device.reset_mock()
        self.device.side_effect=[
            dict(steps=167,state=down,contact=contact),
            dict(steps=0,state=dict(down,force=contact["recheck"])),
            *(dict(steps=6,state=dict(opened,width_m=w/1000)) for w in (81,85,90,102)),
            dict(steps=43,state=dict(opened,at=[.0216,-.3888,.9943],width_m=.102)),
            dict(steps=4,state=dict(opened,at=[.0216,-.3888,.99415],width_m=.101435))]
        result=h._place_block(.800,seen.top)
        self.assertEqual(result["status"],"placed")
        self.assertTrue(result["released"] and result["retreated"])
        self.assertAlmostEqual(result["search_m"],.0143)
        self.assertAlmostEqual(result["search_limit_z"],.9144804)
        self.assertEqual([c.args[0].get("width_mm") for c in self.device.call_args_list],
                         [None,None,81,85,90,102,None,101.5])

    def test_verified_cube_tray_probes_to_table_plane_only(self):
        h=self.setup_vertical_trial(.8077)
        self.device.side_effect=[dict(state=h.live,steps=0,dry_run=True)]
        move=h._place_block(.800,.8077,dry_run=True)
        self.assertAlmostEqual(move.search_limit_z,move.table_tip_z)
        self.assertAlmostEqual(self.device.call_args.args[0]["search_m"],.0077)

    def test_missing_floor_uses_rim_for_slowdown_and_contact_for_stack(self):
        h = self.host
        h.cube_trial = True
        beam, wrist, mask = self.block_pair()
        for view in (beam, wrist):
            view.depth[:] = .55
            view.depth[mask] -= .0093
        with patch.object(g,"tray_floor",return_value=None):
            tray = h._measure("gray box")
        self.assertIsNone(tray.floor_z)
        self.assertAlmostEqual(tray.support_z, .8093)
        xy = tray.center[:2]
        h.live.update(at=[*xy,.940], angles=[90.,-2.,0.], width_m=.077854, holding=True)
        h.pick_at, h.pick_angles = (.0778,-.1704,.834529), h.live["angles"]
        self.device.side_effect = lambda req, mode: dict(state=h.live,steps=50,dry_run=True)
        for start in (.940, .843829, .841):
            h.live["at"][2] = start
            move = h._place_block(.800,tray.support_z,dry_run=True)
            req, mode = self.device.call_args.args
            self.assertEqual(mode,"preview")
            self.assertAlmostEqual(move.seat_z,.843829)
            self.assertAlmostEqual(req["search_m"],min(start,.843829)-.834529)
            np.testing.assert_allclose(req["xyz"],[*xy,.834529])
        down = dict(h.live, at=[*xy,.837715])
        self.device.side_effect = [dict(state=down,steps=80,contact=self.vertical_contact())]
        move = h._lower_to_support(.800,tray.support_z)
        seated = move.contact["tray_floor"]
        self.assertAlmostEqual(seated["floor"],.803186)
        self.assertAlmostEqual(seated["limit"],.800)
        h.tray_release = Obj(key=1,**seated)
        base = Obj(id=1, label="blue cube", top_xy=xy, notes=[])
        h._stack_surface(base)
        self.assertAlmostEqual(base.stack_z,.88319)
        self.assertAlmostEqual(base.stack_limit_z,.880)

    def test_no_motion_for_impossible_source_without_tabletop_record(self):
        h = self.setup_vertical_trial(.8833)
        with self.assertRaisesRegex(g.Refused, "source_z"):
            h._place_block(.840,.8833)
        self.device.assert_not_called()

    def test_early_force_never_releases_even_with_persistent_vertical_load(self):
        h = self.setup_vertical_trial(.8833)
        contact = self.vertical_contact("early_contact")
        contact.update(seat_step=22,arm_steps=15)
        self.device.side_effect = [dict(steps=16,contact=contact,state=dict(h.live,at=[.015,-.3894,.918]))]
        result = h._place_block(.800,.8833)
        self.assertEqual(result["evidence"],"early_contact")
        self.assertEqual(result["status"],"unconfirmed")
        self.assertTrue(result["holding"])
        self.assertFalse(result["released"] or result["retreated"])
        self.assertFalse(h._has_placement_force())
        self.device.assert_called_once()

    def test_cube_startup_presets_empty_jaw_from_either_direction_once(self):
        h = self.host
        h.cube_trial = True
        h.live["at"] = [.05,-.15,.937]
        for width, held, readonly in ((.10143537,False,False),(.0774,True,False),(.00005,False,True),(.145,False,True)):
            h.live.update(width_m=width,holding=held)
            h.read_only = readonly
            self.assertIsNone(h.prepare_gripper())
        self.device.assert_not_called()
        h.read_only = False
        for width in (.00005,.120,.1449988345):
            with self.subTest(width=width):
                h.live.update(width_m=width,fully_open=width>.144,at=[.05,-.15,.937])
                preset = dict(h.live,width_m=.10143537,fully_open=False,at=[.05,-.15,.920])
                self.device.reset_mock()
                self.device.side_effect = [dict(steps=8,state=preset)]
                h.prepare_gripper()
                self.assertIsNone(h.prepare_gripper())
                self.device.assert_called_once_with(dict(action="gripper",width_mm=101.5),"move")
                self.assertEqual(h._state().home_mm,0.)
                np.testing.assert_allclose(h.start_tcp[:3,3],preset["at"])

    def test_full_cube_jaw_preset_precedes_observation_and_preview(self):
        h = self.host
        h.cube_trial = True
        h.live.update(width_m=.1449988345,fully_open=True,at=[.05,-.15,.937])
        ready = dict(h.live,width_m=.10143537,fully_open=False,at=[.05,-.15,.920])
        self.device.side_effect = [dict(steps=8,state=ready),dict(steps=0,state=ready)]
        with patch.object(g,"snapshot",lambda after:{n:dict(time=time.monotonic()) for n in ("beam","wrist")}):
            turns=self.run_cells("print(robot.goto(by=(0,0,-.08),dry_run=True))")
        self.assertIn("open 0.70",str(turns[0]))
        self.assertEqual(self.logs[1]["event"],"initial_preset")
        self.assertEqual([c.args[1] for c in self.device.call_args_list],["move","preview"])
        np.testing.assert_allclose(self.device.call_args_list[1].args[0]["xyz"],[.05,-.15,.840])

    def test_low_wide_jaw_waits_for_empty_hover_and_preserves_arm_result(self):
        h = self.host
        h.cube_trial = True
        h.live.update(width_m=.1449988345,fully_open=True,at=[.05,-.15,.890])
        self.assertIsNone(h.prepare_gripper())
        self.device.assert_not_called()
        high = dict(h.live,at=[.05,-.15,.936])
        ready = dict(high,at=[.05,-.15,.919],width_m=.10143537,fully_open=False)
        self.device.side_effect = [dict(steps=0,state=h.live),dict(steps=16,state=high),dict(steps=6,state=ready)]
        h._goto((.05,-.15,.937),dry_run=True)
        self.assertEqual(self.device.call_count,1)
        move=h._goto((.05,-.15,.937))
        self.assertTrue(move.ok)
        self.assertAlmostEqual(move.err_mm,1.)
        self.assertEqual(move.steps,22)
        np.testing.assert_allclose(move.at,ready["at"])
        self.device.assert_called_with(dict(action="gripper",width_mm=101.5),"move")

    def test_empty_miss_resets_on_withdrawal_only(self):
        h = self.host
        h.cube_trial = True
        h.live.update(width_m=.10143537,at=[.05,-.15,.84])
        miss = dict(h.live,width_m=.00005)
        high = dict(miss,at=[.05,-.15,.92])
        self.device.side_effect = [dict(steps=6,state=miss),dict(steps=16,state=high),
                                   dict(steps=6,state=dict(high,width_m=.10143537))]
        self.assertFalse(h._gripper("close").holding)
        self.assertEqual(self.device.call_count,1)
        h._goto((.05,-.15,.92))
        self.assertEqual([c.args[0].get("width_mm") for c in self.device.call_args_list],
                         [.05,None,101.5])

    def test_observation_preset_leaves_even_a_closed_jaw_untouched(self):
        h = g.C6Host("只观察，不移动机械臂。识别桌面上的方块。", self.scene.sam, Mock(),
                     initial=dict(self.host.live,width_m=.00005),track_cubes=True)
        self.addCleanup(h.scene.close)
        self.assertTrue(h.read_only)
        self.assertIsNone(h.prepare_gripper())
        self.device.assert_not_called()

    def test_place_block_failure_hint_survives_new_look_in_kernel(self):
        h = self.setup_vertical_trial()
        down = dict(h.live,at=[.015,-.3894,.83445])
        self.device.side_effect = [dict(state=down,steps=80,contact=self.vertical_contact("search_exhausted"))]
        with patch.object(g,"snapshot",lambda after:{n:dict(time=time.monotonic()) for n in ("beam","wrist")}):
            turns = self.run_cells("print(robot.place_block(.800,.8043))",'robot.look("all")')
        for turn in turns[1:]:
            text = " ".join(p["text"] for p in turn if p["type"]=="text")
            self.assertIn("Placement unresolved",text)
            self.assertIn("Do not lift",text)
            self.assertNotIn("robot.place_block",text)
            self.assertNotIn("lower_to_support",text)
        self.device.assert_called_once()

    def test_trial_rechecks_an_isolated_missing_floor_frame(self):
        self.host.cube_trial = True
        beam, _, _ = self.block_pair()
        beam.captured_at = self.stamp
        frames = [{"beam":dict(time=self.stamp+i)} for i in (1,2,3)]
        for levels, distance in [([.8043,None,.8041,.804],.0043),([.8043,None,None,None],.0043),
                                 ([.8043,.812,None,.804],0.)]:
            with patch.object(self.scene,"get_views",return_value={beam.cam:beam}), \
                 patch.object(g,"snapshot",side_effect=frames), \
                 patch.object(g,"tray_floor",side_effect=levels):
                tray = self.host._measure("gray box",cams=beam.cam)
            self.assertAlmostEqual(self.host._search_distance(.8043),distance)
            if levels[2:] == [None,None]:
                self.assertIn("Single-frame",tray.floor_note)
        self.device.assert_not_called()

    def test_placement_probe_only_displays_code(self):
        import placement_probe as probe
        code = "raise AssertionError('probe code must never run')"
        reply = Obj(text="",seconds=.1,calls=[dict(function=dict(
            name="python",arguments=json.dumps(dict(code=code))))])
        client = Mock()
        client.ask.return_value = reply
        with patch.object(probe, "emit", lambda **e:self.events.append(e)), \
             patch.object(g, "Kernel", side_effect=AssertionError("no live sandbox")):
            probe.probe(client, lambda:False)
        self.assertEqual([e["text"] for e in self.events if e["event"]=="decision"], ["python\n"+code]*8)
        self.assertIn("search_exhausted",client.ask.call_args_list[2].args[0][1]["content"])
        self.assertIn("persistent_change",client.ask.call_args_list[3].args[0][1]["content"])
        for call in client.ask.call_args_list:
            messages, tools = call.args
            self.assertEqual([m["role"] for m in messages], ["system","user"])
            self.assertTrue(all(isinstance(m["content"],str) for m in messages))
            self.assertIn("robot.lower_to_support", messages[0]["content"])
            self.assertNotIn("lower_to_support", messages[1]["content"])
            self.assertEqual(tools, g.TOOLS)
        self.device.assert_not_called()

    def test_support_tool_no_implicit_open_or_deeper_search(self):
        with self.assertRaises(g.Refused):
            self.host._lower_to_support(.805,.800)
        self.host.live.update(holding=True,at=[.20,-.42,.833])
        self.host.pick_at=(.436,-.349,.830)
        self.host.pick_angles=(60.,4.,0.)
        for source, support in ((.8,.88), (.8,float("nan"))):
            with self.assertRaises(g.Refused):
                self.host._lower_to_support(source,support)
        self.device.assert_not_called()
        self.device.side_effect = lambda req,mode: dict(state=self.host.live,steps=3,contact=dict(
            status="contact_detected",arm_steps=2,peak_force_change_norm=2.88,
            settled_force_change_norm=.35,threshold=2.5))
        move=self.host._lower_to_support(.805,.800)
        self.assertAlmostEqual(move.target[2],.825)
        self.assertAlmostEqual(move.contact["above_seat_mm"],8.)
        self.assertIn("check for side contact",str(move))
        self.assertNotIn("open here",self.host.placement_hint())
        self.assertTrue(self.host.live["holding"])
        self.assertEqual(self.device.call_count,1)

    def test_measured_contact_keeps_actual_pose(self):
        self.device.side_effect = lambda req, mode: dict(
            state=self.host.live, steps=8, contact=dict(status="contact_detected",arm_steps=7,
                                                      force_change_norm=2.87))
        move = self.host._goto(by=(0,0,-.004),force_delta=2.5)
        self.assertNotIn("approach_speed", self.device.call_args.args[0])
        self.assertTrue(move.ok and move.moved)
        self.assertEqual(move.contact["status"], "contact_detected")
        self.assertEqual(move.at, tuple(self.centre))

    def test_recorded_contact_and_travel_limit(self):
        session = g.WORK/"rua-primitive.ub42nmc1/session"
        if not session.is_dir():
            self.skipTest("local contact recordings unavailable")
        for name, expected in (("call-0009","target_reached"), ("call-0020","contact_detected")):
            folder = session/name
            request = json.loads((folder/"request.json").read_text())["request"]
            result = json.loads((folder/"result.json").read_text())
            rows = json.loads((folder/"trace.json").read_text())
            contact = result["contact"]
            raw = np.array([r["wrench"]["raw"] for r in rows])
            delta = np.linalg.norm((raw-contact["baseline"]["raw"])[:,:3],axis=1)
            crossings = np.flatnonzero(delta >= request["force_delta"]).tolist()
            self.assertEqual(crossings, [len(rows)-1] if expected=="contact_detected" else [])
            self.device.side_effect = None
            self.device.return_value = result
            pitch,yaw,roll = request["angles"]
            move = self.host._goto(request["xyz"],pitch=pitch,yaw=yaw,roll=roll,
                                   speed=request["speed"],force_delta=request["force_delta"])
            self.assertEqual(move.contact["status"],expected)
            self.assertAlmostEqual(move.contact["force_change_norm"],delta[-1])
            self.assertTrue(move.moved)

    def run_cells(self, *cells):
        cells = iter(cells)
        turns = []
        self.requests = []
        def reply(messages, *args, **kwargs):
            self.requests.append(messages)
            turns.append(messages[-1]["content"].copy())
            code = next(cells, None)
            fn = dict(name="python",arguments=json.dumps(dict(code=code))) if code else dict(
                name="finish",arguments='{"status":"done"}')
            return Obj(raw_message={}, seconds=0, text=None,
                       calls=[dict(id=str(len(turns)),type="function",function=fn)])
        with tempfile.TemporaryDirectory(dir=g.WORK) as d:
            kernel = g.Kernel(Path(d)/"sandbox", self.host.dispatch, proxy="rua_harness.real.franka.c6_proxy")
            try:
                kernel.start()
                with patch.object(g, "primitive_session", Obj(job=Path(d))):
                    g.conversation("test", self.host, kernel, Obj(ask=reply))
                self.logs = list(map(json.loads, (Path(d)/"agent-events.jsonl").read_text().splitlines()))
            finally:
                kernel.close()
        return turns

    def test_tray_query_aliases_in_model_kernel(self):
        self.host.cube_trial = True
        self.scene.tracker = g.CubeTracker()
        _, wrist, mask = self.block_pair()
        wrist.depth[mask] = .5
        self.run_cells(
            'print(robot.find("gray box")[0].cam)',
            'print(robot.find("gray box", camera="wrist")[0].cam)',
            'print(robot.find("gray box", "over_shoulder")[0].cam)',
            'print(robot.find("wrist", "gray box")[0].cam)',
            'print(robot.measure("gray box", view="over_shoulder").views)',
            'print(robot.measure("gray box", cams=["over_shoulder"]).views)')
        outputs = [r["text"].strip() for r in self.logs if r["event"] == "tool_result"]
        self.assertEqual(outputs, ["over_shoulder", "wrist", "over_shoulder", "wrist",
                                   "['over_shoulder']", "['over_shoulder']"])
        self.device.assert_not_called()

    def test_trial_recovers_tray_field_without_replaying_failed_motion_cells(self):
        self.host.cube_trial = True
        beam, wrist, mask = self.block_pair()
        for v in (beam, wrist):
            v.depth[:] = .55
            v.depth[mask] -= .018
            v.depth[27:93,47:113] = .5455
        failed = ['target_xy = tuple(gray.center[:2])\nsupport_z = gray.' + field +
                  '\nrobot.goto((*target_xy, .820))' for field in ("bottom_z", "top_z", "top_z")]
        turns = self.run_cells('gray = robot.measure("gray box")\nprint(gray)', *failed,
                               'print(gray.support_z, gray.floor_z, gray.top)')
        hints = [e["text"] for e in self.logs if e["event"] == "support_field_hint"]
        self.assertEqual(len(hints), 3)
        self.assertTrue(all("print(gray.support_z)" in h for h in hints))
        self.assertIn(".support_z=0.8045", str(turns[1]))
        self.assertIn("print(gray.support_z)", str(turns[-2]))
        self.assertNotIn("gray.top_z", str(self.requests[-2]))
        results = [e["text"] for e in self.logs if e["event"] == "tool_result"]
        self.assertEqual(results[-1].strip(), "0.8045 0.8045 0.818")
        self.device.assert_not_called()

    def test_field_error_keeps_executed_calls_in_history(self):
        self.host.cube_trial = True
        self.block_pair()
        self.run_cells('gray = robot.measure("gray box")\nprint(gray.top_z)')
        self.assertIn("robot.measure", str(self.requests[-1]))
        self.assertIn("print(gray.support_z)", str(self.requests[-1]))
        self.device.assert_not_called()

    def test_bad_measure_box_after_state_or_look_preserves_observation(self):
        self.host.cube_trial = True
        self.host.live.update(holding=True, width_m=.07757, at=[.0216,-.3888,.92878])
        self.device.side_effect = lambda req, mode: dict(
            steps=0, state=dict(self.host.live, force={"available":False}))
        bad = 'print(robot.measure("blue cube", view="wrist", box=(200,170,280,215)))'
        turns = self.run_cells(bad, 'print(robot.state())\nrobot.look("all")\n'+bad, bad)
        self.assertTrue(any("缺少闭爪" in e.get("text","") for e in self.events))
        self.assertEqual(sum(r["event"]=="measure_box_hint" for r in self.logs), 3)
        self.assertEqual(sum("unexpected keyword" in r.get("text","") for r in self.logs), 3)
        for request in self.requests[1:]:
            self.assertNotIn(bad, str(request))
            self.assertNotIn("unexpected keyword", str(request))
            self.assertIn("robot.find('wrist', box=", str(request[-1]))
            self.assertIn("pick_at and pick_angles are missing", str(request[-1]))
        self.assertIn("Output before the rejected measurement", str(turns[2]))
        self.assertTrue(any(item["type"]=="image_url" for item in turns[2]))
        self.assertEqual([c.args[1] for c in self.device.call_args_list], ["state"])

    def test_bad_measure_box_never_replays_or_hides_a_prior_action(self):
        self.device.side_effect = lambda req, mode: dict(steps=1, state=self.host.live)
        with patch.object(g, "snapshot", lambda after: {n: dict(time=time.monotonic()) for n in ("beam","wrist")}):
            self.run_cells('print(robot.goto(by=(0,0,.01)))\nrobot.measure("blue cube", box=(2,3,5,7))')
        self.assertEqual(self.device.call_count, 1)
        self.assertIn("robot.goto", str(self.requests[-1][2]))
        self.assertIn("unexpected keyword", self.requests[-1][3]["content"])
        self.assertIn("measurement failed", str(self.requests[-1][-1]))

    def test_trial_excludes_below_table_tray_before_ranking(self):
        self.scene.tracker = g.CubeTracker()
        beam, _, mask = self.block_pair()
        background = np.zeros_like(mask)
        background[15:60,3:31] = True
        beam.depth[background] = 1.45
        self.scene.sam.segment.return_value.insert(0, Obj(mask=background, score=.99, area=int(background.sum())))
        target = self.host._measure("gray tray", cams="over_shoulder")
        self.assertTrue(target.found)
        self.assertAlmostEqual(target.top, .85)
        self.assertEqual(len(self.scene.find("over_shoulder", "gray tray")), 1)
        self.assertEqual(len(self.scene.find("over_shoulder", "blue cube")), 2)
        beam.depth[background] = 0.
        self.assertEqual(len(self.scene.find("over_shoulder", "gray tray")), 2)
        self.device.assert_not_called()

    def test_missing_depth_repeats_keep_latest_pair_and_evidence(self):
        self.block_pair()
        sweep = 'print(robot.to_world("wrist", (80, 60)))\nrobot.look(cube)'
        turns = self.run_cells('cube = robot.measure("yellow cube")\nprint(cube)',
                               *([sweep]*7), sweep.replace("80, 60", "90, 60"))
        self.assertEqual(sum(e["event"] == "tool_result" for e in self.logs), 9)
        self.assertEqual([e["attempts"] for e in self.logs if e["event"] == "depth_hint"],
                         [1,2,3,4,5,6,7,1])
        history = self.requests[-2][2:-1]
        self.assertEqual([m["role"] for m in history], ["assistant","tool"]*2)
        self.assertIn("yellow cube", history[1]["content"])
        self.assertEqual(history[-1]["tool_call_id"], "8")
        self.assertIn("NONE", history[-1]["content"])
        self.assertIn("7 consecutive attempts", str(turns[-2]))
        self.assertEqual(len(self.requests[-1][2:-1]), 6)
        self.device.assert_not_called()

    def test_missing_probe_never_collapses_motion_or_valid_depth(self):
        self.block_pair()
        self.device.side_effect = lambda req, mode: dict(steps=1, state=self.host.live)
        sample = 'print(robot.to_world("wrist", (80, 60)))'
        motion = sample + '\nprint(robot.goto(by=(.01,0,0),dry_run=True))'
        valid = sample.replace('wrist', 'over_shoulder')
        self.run_cells(sample, motion, motion, valid, valid)
        self.assertEqual(self.device.call_count, 2)
        self.assertEqual(len(self.requests[-1][2:-1]), 10)
        self.assertEqual(sum(e["event"] == "depth_hint" for e in self.logs), 1)

    def test_same_code_uses_current_python_variables(self):
        self.device.side_effect = lambda req, mode: {"steps":5,"state":self.host.live}
        check = "print(robot.goto(by=dest,dry_run=True))"
        self.run_cells("dest=(.01,0,0)", check, "dest=(.24,0,0)", check)
        xs = [c.args[0]["xyz"][0] for c in self.device.call_args_list]
        np.testing.assert_allclose(xs, [.06,.29])

    def test_unreachable_preview_continues_pitch_search_in_one_cell(self):
        self.device.side_effect = [
            dict(steps=0,error="PICO singular arm pose"),
            dict(steps=0,error="planned primitive: Right self clearance"),
            dict(steps=38,dry_run=True,state=self.host.live)]
        self.run_cells(
            "for pitch in (60,55,50,45):\n"
            "    trial = robot.goto((.44,-.367,1.025),pitch=pitch,yaw=-35,roll=0,dry_run=True)\n"
            "    print(trial)\n"
            "    if trial.ok: break")
        self.assertEqual([(c.args[1],c.args[0]["angles"][0]) for c in self.device.call_args_list],
                         [("preview",60),("preview",55),("preview",50)])
        output = self.logs[-2]["text"]
        self.assertIn("NOT reachable: PICO singular arm pose",output)
        self.assertIn("NOT reachable: planned primitive: Right self clearance",output)
        self.assertIn("reachable  target (0.440, -0.367, 1.025) pitch 50",output)
        self.assertEqual(self.host.clock,0)
        self.assertEqual(self.host.live["at"],self.centre)

    def test_rejected_arc_preview_keeps_measured_pose_and_contact(self):
        self.host.last_contact = {"status":"contact_detected"}
        self.device.side_effect = [dict(steps=0,error="PICO pose outside IK range")]
        trial = self.host._arc([0,0,0],10,dry_run=True)
        self.assertTrue(trial.dry_run)
        self.assertFalse(trial.ok or trial.moved or trial.steps)
        self.assertEqual(trial.at,tuple(self.centre))
        self.assertEqual(trial.why,"PICO pose outside IK range")
        self.assertIsNone(trial.contact)
        self.assertEqual(self.host.last_contact,{"status":"contact_detected"})

    def test_rejected_real_move_still_aborts_following_gripper_call(self):
        self.device.side_effect = [dict(steps=0,error="PICO singular arm pose")]
        self.run_cells("robot.goto((.44,-.367,1.025))\nrobot.gripper('close')")
        self.assertEqual(self.device.call_count,1)
        self.assertEqual(self.device.call_args.args[1],"move")
        self.assertIn("Plan not executed: PICO singular arm pose",self.logs[-2]["text"])

    def run_inference(self, responses):
        with patch.dict(g.os.environ, VLLM_API_KEY="test"):
            client = g.DFlashClient(18727)
        self.addCleanup(client.close)
        kernel = Mock()
        kernel.run.return_value = Obj(output="ok",error=None,calls=[],stopped=False)
        with patch.object(client._http, "send", side_effect=responses) as send, \
             patch.object(client, "_sleep"), tempfile.TemporaryDirectory(dir=g.WORK) as d, \
             patch.object(g, "primitive_session", Obj(job=Path(d))):
            g.conversation("test",self.host,kernel,client)
            self.logs = list(map(json.loads, (Path(d)/"agent-events.jsonl").read_text().splitlines()))
        self.device.assert_not_called()
        return [call.args[0] for call in send.call_args_list], kernel

    def test_disconnect_retries_inference_without_replaying_tools(self):
        def reply(name, **args):
            fn = dict(name=name,arguments=json.dumps(args))
            message = dict(tool_calls=[dict(id=name,type="function",function=fn)])
            return httpx.Response(200,json=dict(choices=[dict(message=message)]))
        requests, kernel = self.run_inference([
            reply("python",code="print(1)"),
            httpx.RemoteProtocolError("Server disconnected without sending a response."),
            reply("finish",status="done",summary="ok")])
        self.assertEqual(len(requests),3)
        self.assertTrue(all(r.headers["Connection"] == "close" for r in requests))
        self.assertEqual(requests[1].content,requests[2].content)
        kernel.run.assert_called_once_with("print(1)")
        self.assertEqual(self.logs[-1]["attempts"],2)
        self.assertEqual(self.events[-1],dict(event="done",text="ok"))

    def test_persistent_disconnect_logs_error_without_tool_call(self):
        requests,kernel = self.run_inference([httpx.RemoteProtocolError("disconnected")]*2)
        self.assertEqual(len(requests),2)
        kernel.run.assert_not_called()
        self.assertEqual(self.logs[-1]["event"],"inference_error")
        self.assertEqual(self.events[-1]["event"],"error")

    @staticmethod
    def tool_response(*items, reason="tool_calls"):
        calls = [dict(id=str(i), type="function", function=dict(name=name, arguments=args))
                 for i,(name,args) in enumerate(items)]
        choice = dict(message=dict(tool_calls=calls), finish_reason=reason)
        return httpx.Response(200,json=dict(choices=[choice],usage=dict(completion_tokens=1024)))

    def test_empty_python_call_is_regenerated_without_replaying_history(self):
        requests,kernel = self.run_inference([
            self.tool_response(("python",'{"code":"print(1)"}')),
            self.tool_response(("python",'{}')),
            self.tool_response(("python",'{"code":"print(2)"}')),
            self.tool_response(("finish",'{"status":"done","summary":"ok"}'))])
        self.assertEqual([c.args[0] for c in kernel.run.call_args_list],["print(1)","print(2)"])
        turns = [json.loads(r.content)["messages"] for r in requests]
        self.assertEqual(turns[1][:-1],turns[2][:-1])
        self.assertEqual(turns[1][-1]["content"],turns[2][-1]["content"][:-1])
        self.assertIn("incomplete",turns[2][-1]["content"][-1]["text"])
        self.assertNotIn("incomplete",str(turns[3][-3:]))
        self.assertEqual(self.events[-1],dict(event="done",text="ok"))

    def test_long_conversation_has_one_summary_and_only_the_latest_scene(self):
        # Include two tool calls per turn so compaction cannot split a pair.
        responses = [self.tool_response(*[("python",json.dumps({"code":f"print({2*i+j})"}))
                                         for j in range(2)]) for i in range(12)]
        responses.append(self.tool_response(("finish",'{"status":"done","summary":"ok"}')))
        with patch.object(self.scene, "current_measurements", side_effect=[f"view-{i}!" for i in range(12)]):
            requests, kernel = self.run_inference(responses)
        self.assertEqual(kernel.run.call_count,24)
        for i, req in enumerate(requests):
            messages = json.loads(req.content)["messages"]
            self.assertEqual(messages[1]["content"][0]["text"],"Task: test")
            text = json.dumps(messages,ensure_ascii=False)
            self.assertEqual(text.count("Current robot state:"),1)
            self.assertEqual(text.count("view-"),int(i>0))
            self.assertEqual(text.count("Earlier tool results"),int(i>5))
            self.assertEqual(text.count('"type": "image_url"'),2)
            if i:
                self.assertIn(f"view-{i-1}!", text)
                self.assertEqual([m["role"] for m in messages[2:-1]],["assistant","tool","tool"]*min(i,5))
        self.assertEqual(messages[1]["content"][1]["text"],g.HISTORY_HEADER+"ok\nok")
        self.assertEqual(json.loads(messages[2]["tool_calls"][0]["function"]["arguments"])["code"],"print(14)")

    def test_cutoff_and_broken_second_call_never_execute_partial_response(self):
        first = ("python",'{"code":"robot.gripper(\\"close\\")"}')
        requests,kernel = self.run_inference([
            self.tool_response(first,reason="length"),
            self.tool_response(first,("python",'{"code":'))])
        kernel.run.assert_not_called()
        self.assertEqual(len(requests),2)
        self.assertEqual(self.logs[1]["finish_reason"],"length")
        self.assertEqual(self.logs[1]["output_tokens"],1024)
        self.assertEqual([e["retry"] for e in self.logs if e["event"]=="invalid_reply"],[True,False])
        self.assertEqual(self.events[-1]["event"],"error")

    def test_start_opens_empty_gripper_before_first_observation(self):
        self.host.live.update(width_m=.00005, fully_open=False)
        self.host.pictures()  # Cached before opening.
        opened = dict(self.host.live, width_m=.1449988345, fully_open=True, at=[.045,-.15,.86])
        self.device.side_effect = lambda req, mode: dict(steps=21,state=opened)
        def snapshot(after):
            self.stamp = time.monotonic()
            return self.snapshot(after)
        with patch.object(g, "snapshot", snapshot), \
             patch.object(g, "image_part", lambda n,img: [dict(type="pixel",value=int(img[0,0,0]))]):
            turns = self.run_cells()
        self.assertEqual([p["value"] for p in turns[0] if p["type"]=="pixel"],[21,21])
        self.assertEqual(self.logs[1]["event"],"initial_open")
        self.assertIsNone(self.host.release_z)
        self.assertIsNone(self.host.last_released)
        self.assertNotIn("Last release", str(turns[0]))
        self.assertEqual(self.host._state().home_mm,0)
        np.testing.assert_allclose(self.host.start_tcp[:3,3],opened["at"])
        self.assertIsNone(self.host.prepare_gripper())
        self.device.assert_called_once_with({"action":"gripper","width_mm":145.}, "move")

    def test_initial_gripper_skips_full_held_and_readonly(self):
        for width,held,readonly in ((.145,False,False),(.08,True,False),(.04,False,True)):
            self.host.live.update(width_m=width,holding=held)
            self.host.read_only = readonly
            self.assertIsNone(self.host.prepare_gripper())
        self.device.assert_not_called()

    def test_held_restart_explains_missing_grasp_without_inventing_a_height(self):
        self.host.live.update(width_m=.078,holding=True,at=[.4,-.34,1.025])
        turns=self.run_cells("print(robot.lower_to_support(.8855,.800,dry_run=True))")
        self.assertIn("pick_at and pick_angles are missing",str(turns[0]))
        self.assertIn("No post-close pickup reference",self.logs[-2]["text"])
        self.assertIsNone(self.host.pick_at)
        self.device.assert_not_called()

    def test_release_skill_once_per_release_even_when_retreat_is_in_same_cell(self):
        self.host.live.update(width_m=.08, holding=True)
        opened = dict(self.host.live, width_m=.145, holding=False, at=[.05,-.15,.87])
        lifted = dict(opened, at=[.05,-.15,.92])
        held = dict(lifted, width_m=.08, holding=True)
        self.device.side_effect = [dict(steps=n, state=s) for n,s in
                                   [(15,opened),(37,lifted),(0,lifted),(15,held),(15,opened),(37,lifted)]]
        with patch.object(g,"snapshot",lambda after: {n:dict(time=time.monotonic()) for n in ("beam","wrist")}):
            turns = self.run_cells("robot.gripper('open')", "robot.goto(by=(0,0,.05))",
                                   "robot.gripper('open')", "robot.gripper('close')",
                                   "robot.gripper('open')\nrobot.goto(by=(0,0,.05))")
        self.assertEqual(self.device.call_count,6)
        self.assertEqual(len(turns),6)
        guidance = (g.BASE/"skills/after_release.md").read_text().strip()
        for turn, dz in ((turns[1], "+0"), (turns[5], "+50")):
            self.assertEqual(turn[-3]["type"],"image_url")
            self.assertIn(guidance,turn[-2]["text"])
            self.assertNotIn("<function=finish>",turn[-2]["text"])
            self.assertIn(f"{dz} mm",turn[-2]["text"])
            self.assertIn("User goal: test",turn[-1]["text"])
        self.assertIn("withdraw vertically",turns[1][-2]["text"])
        self.assertIn("Already lifted",turns[5][-2]["text"])
        self.assertNotIn("withdraw vertically",turns[5][-2]["text"])
        self.assertIsNone(self.host.release_z)
        for turn in (turns[0], *turns[2:5]):
            self.assertNotIn(guidance, str(turn))
        self.assertIn("Leave completed placements untouched", str(turns[2]))
        self.assertNotIn("Last release", str(turns[4]))
        self.assertIn("Last release", str(turns[5]))

    def test_final_release_advice_survives_looks_and_history_compaction(self):
        item=self.scene.measure(self.outline(),cams="over_shoulder")
        self.host.live.update(width_m=.078,holding=True)
        self.scene.grasped(self.host._hand_pose())
        opened=dict(self.host.live,holding=False,width_m=.145)
        clear=dict(opened,at=[.05,-.15,.95])
        self.device.side_effect=[dict(steps=15,state=opened),dict(steps=40,state=clear)]
        with patch.object(g,"snapshot",lambda after:{n:dict(time=time.monotonic()) for n in ("beam","wrist")}):
            turns=self.run_cells("robot.gripper('open')\nrobot.goto(by=(0,0,.1))",
                                 *["robot.look('all')"]*7)
        self.assertEqual(self.device.call_count,2)
        self.assertIn("After placing the base, leave it in place",str(turns[1]))
        self.assertIn("finish without touching either cube again",str(turns[1]))
        for turn in turns[1:]:
            self.assertIn(f"Last release ({item.label} #{item.id})",str(turn))
            self.assertIn("without a corrective pickup",str(turn))
            self.assertIn("finish now",str(turn))
        self.assertIn("Make one placement per requested destination",g.system_with_grasp_skill())

    def test_repeated_cells_with_identical_output_keep_side_effects(self):
        self.run_cells("i=0", *(["i+=1; print('ok')"]*6), "print(i)")
        self.assertEqual(self.logs[-2]["text"].strip(), "6")

    def test_cell_does_not_send_pre_move_image_with_post_move_pose(self):
        self.device.side_effect = lambda req, mode: dict(steps=20,state=dict(self.host.live,at=req["xyz"]))
        with patch.object(g,"snapshot",lambda after: {n:dict(time=time.monotonic()) for n in ("beam","wrist")}), \
             patch.object(g,"image_part",lambda n,img: [dict(type="pixel",value=int(img[0,0,0]))]):
            turns = self.run_cells("robot.look('all')\nprint(robot.goto(by=(.1,0,0)))")
        self.assertEqual([p["value"] for p in turns[-1] if p["type"]=="pixel"], [20,20])

    def test_cabinet_fault_reaches_ui_and_log(self):
        self.device.side_effect = RuntimeError("synthetic cabinet fault")
        self.run_cells("print(robot.state())")
        self.assertIn("synthetic cabinet fault", self.events[-1]["text"])
        self.assertEqual(self.logs[-1]["reason"], "synthetic cabinet fault")

    def test_video_timebase_and_pairing(self):
        rgb = np.zeros((24,32,3),"u1")
        pairs = [(dict(time=a,rgb=rgb),dict(time=b,rgb=rgb))
                 for a,b in [(0,.01),(.16,.01),(.16,.17),(.16,.34),(.5,.51)]]
        with tempfile.TemporaryDirectory(dir=g.WORK) as d, patch.object(g,"camera_pairs",return_value=pairs):
            g.record_views(Path(d))
            rows = list(map(json.loads,(Path(d)/"camera-times.jsonl").read_text().splitlines()))
            self.assertEqual([r["repeated"] for r in rows],[False,False,True,False])
            self.assertEqual(rows[-1]["video_s"],.5)
            video = cv2.VideoCapture(str(Path(d)/"dual-rgb.mp4"))
            try:
                self.assertEqual(video.get(cv2.CAP_PROP_FRAME_COUNT),len(rows))
                self.assertEqual(video.get(cv2.CAP_PROP_FPS),g.RECORD_FPS)
            finally:
                video.release()


class PrimitiveSessionTests(unittest.TestCase):
    def test_failure_before_ready_preserves_reason_and_log(self):
        for output, expected in [
            ("Connecting... Traceback (most recent call last):\n"
             "    check(sdk.cr_create_robot, ...)\nRuntimeError: cr_create_robot returned 3\n"
             "There was an error running python\n", "连接右臂控制柜 192.168.6.7 超时"),
            ("RUA_ERROR 本机已有控制会话\n", "本机已有控制会话"),
            ("ModuleNotFoundError: No module named 'pxr'\n", "ModuleNotFoundError"),
            ("", "退出码 1"),
        ]:
            with self.subTest(expected=expected), tempfile.TemporaryDirectory(dir=g.WORK) as folder:
                process = Mock(stdout=StringIO(output), stdin=StringIO())
                process.poll.return_value = 1
                with patch.object(g, "WORK", Path(folder)), patch.object(g, "emit"), \
                     patch.object(g.subprocess, "Popen", return_value=process):
                    client = g.PrimitiveClient("session_mock")
                    try:
                        with self.assertRaises(RuntimeError) as exc:
                            client.call({"action":"state"}, "state")
                        self.assertIn(expected, str(exc.exception))
                        self.assertIn(str(client.job/"process.log"), str(exc.exception))
                        self.assertEqual(process.stdin.getvalue(), "")
                    finally:
                        client.close()

    def test_protocol_and_speed_in_network_isolated_mock(self):
        fixture = next(g.WORK.glob("rua-primitive.*/session_mock/call-0000/result.json"), None)
        if not fixture or not shutil.which("bwrap"):
            self.skipTest("local mock cabinet fixture unavailable")
        pose = json.loads(fixture.read_text())["state"]
        target = dict(action="goto",xyz=pose["at"],angles=pose["angles"])
        state = dict(action="state")
        calls = [("state",state), ("state",target), ("state",dict(action="gripper",width_mm=20)),
                 ("move",state), ("preview",dict(target,speed=0)), ("preview",target),
                 ("state",state), ("move",target), ("move",dict(action="gripper",width_mm=145.))]
        lines = [json.dumps(dict(id=i,mode=m,request=r)) for i,(m,r) in enumerate(calls)]
        with tempfile.TemporaryDirectory(dir=g.WORK,prefix="rua-primitive.") as d:
            shutil.copyfile(fixture.parents[2]/"snapshot.json",Path(d)/"snapshot.json")
            run = subprocess.run(["bash",str(g.BASE/"primitive.sh"),d,"session_mock"],
                                 input="\n".join(lines+['{"close":true}',""]),cwd=g.ROOT,
                                 text=True,capture_output=True,timeout=60)
            self.assertEqual(run.returncode,0,run.stderr[-1000:])
            results = [json.loads(s.split("RUA_RESPONSE ",1)[1])["result"]
                       for s in run.stdout.splitlines() if "RUA_RESPONSE " in s]
            self.assertEqual(len(results),len(calls))
            for result in results[1:5]:
                self.assertTrue(result["error"])
                self.assertEqual(result["steps"],0)
            self.assertIn("speed",results[4]["error"])
            self.assertTrue(results[5]["dry_run"])
            self.assertEqual(results[6]["state"],results[0]["state"])
            # The mock tracks exactly. Keep every planned point and the seed,
            # then send just one hold while waiting for the second matching read.
            self.assertEqual(results[7]["steps"], results[5]["steps"] + 2)
            trace = json.loads((Path(d)/"session_mock/call-0007/trace.json").read_text())
            self.assertEqual(sum(row.get("hold", False) for row in trace), 2)
            self.assertTrue(all(row["checked_segments"] == 0 for row in trace[1:-2]))
            self.assertIn("readback", results[7]["timing_ms"])
            self.assertTrue(results[8]["state"]["fully_open"])
            np.testing.assert_allclose(results[8]["state"]["q_deg"],results[7]["state"]["q_deg"])
            traces = sorted(p.parent.name for p in Path(d).glob("session_mock/call-*/trace.json"))
            self.assertEqual(traces,["call-0007"] + (["call-0008"] if results[8]["steps"] else []))


if __name__ == "__main__":
    unittest.main()
