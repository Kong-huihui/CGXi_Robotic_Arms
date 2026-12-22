"""Offline tabletop perception tests. No real cameras, controller or language model."""
import unittest
from unittest.mock import Mock, patch

import numpy as np

import general_task as g
import cube_tracker as ct
from test_block_rgb import CENTER, images


def pair(i=0, xy=(0., 0.), yaw=0., rgb=(230, 155, 40)):
    views = []
    for view, _ in images(CENTER + [*xy, 0.], yaw, rgb=rgb):
        view.captured_at = 1. + i/6
        view.frame_id = f"{view.cam}@{i}"
        views.append(view)
    return views


class CubeTests(unittest.TestCase):
    def test_trial_prompt_preserves_original_and_keeps_vertical_through_release(self):
        default = g.system_with_grasp_skill()
        trial = g.system_with_grasp_skill(track_cubes=True)
        self.assertEqual(default, g.SYSTEM + "\n\n" + (g.BASE/"skills/grasping.md").read_text())
        self.assertIn("robot.lower_to_support", default)
        self.assertIn("抓取到松爪保持 pitch=90°、roll=0°，按方块边缘调整 yaw", trial)
        self.assertIn("pick_yaw = cube.grip_yaw", trial)
        self.assertIn("robot.goto((*pick_xy, robot.state().at[2]), pitch=90, yaw=pick_yaw, roll=0)", trial)
        self.assertIn("current.saved_align_xy", trial)
        self.assertNotIn("60° and 55° respectively", trial)
        self.assertIn("robot.place_block(source_z, support_z)", trial)
        self.assertNotIn("robot.lower_to_support", trial)
        self.assertNotIn("robot.release_block", trial)
        self.assertNotIn('robot.gripper("open")', trial)
        self.assertNotIn("release_z = support_z + below + gap", trial)

    def test_xy_and_yaw_on_independent_projections(self):
        for xy, yaw in [((0., 0.), 0), ((-.042, .023), 17), ((.026, -.032), -14),
                        ((.02, .04), 38), ((-.005, -.035), -43)]:
            with self.subTest(xy=xy, yaw=yaw):
                t = ct.locate(*pair(xy=xy, yaw=yaw))["yellow"]
                self.assertEqual(set(t.masks), set(g.CAMERAS))
                self.assertEqual(t.depth_views, 0)
                self.assertLess(np.linalg.norm(t.xy-CENTER[:2]-xy), .001)
                self.assertAlmostEqual(t.yaw, yaw, delta=1.5)

    def test_no_new_sample_from_repeat_loss_or_jump(self):
        track = ct.CubeTracker()
        a, b = pair()
        first = track.update(a, b)
        self.assertIs(first, track.update(a, b))
        self.assertEqual(track.update(*pair(1))["yellow"].count, 2)
        jumped = track.update(*pair(2, (.03, 0)))["yellow"]
        self.assertEqual(jumped.count, 1)
        self.assertAlmostEqual(jumped.xy[0], .15, delta=.001)
        self.assertEqual(track.update(*pair(3, rgb=(90, 90, 90))), {})
        self.assertEqual(track.update(*pair(4, (.03, 0)))["yellow"].count, 1)
        track.reset()
        self.assertFalse(track.cache or track.history)

    def test_blue_partial_occlusion_and_timing(self):
        beam, wrist = pair(rgb=(25, 72, 182))
        beam.image[:] = 90
        beam.image[90:105, 100:135] = (25, 72, 182)
        track = ct.CubeTracker()
        self.assertEqual(set(track.update(beam, wrist)["blue"].masks), {"wrist"})
        self.assertFalse(track.update(beam))
        wrist.captured_at += .5
        self.assertFalse(track.update(beam, wrist))
        wrist.captured_at = beam.captured_at
        wrist.step += 1
        self.assertFalse(track.update(beam, wrist))

    def test_ambiguous_and_non_tabletop(self):
        beam = pair(xy=(-.067, 0.))[0]
        other = pair(xy=(.067, 0.))[0]
        beam.image[other.image[:, :, 0] > 200] = (230, 155, 40)
        self.assertNotIn("yellow", ct.locate(beam))
        for z in (.8, .96):
            beam = pair()[0]
            with patch.object(beam, "points", return_value=np.tile([.12, -.36, z], (64, 1))):
                self.assertFalse(ct.locate(beam))

    def test_host_routes_and_records_without_hardware(self):
        sam = Mock()
        sam.health.return_value = {"ok":True}
        sam.segment.return_value = []
        host = g.C6Host("test", sam, Mock(), track_cubes=True,
                        initial=dict(at=CENTER.tolist(), angles=[60., 0., 0.], holding=False, width_m=.145))
        scene = host.scene
        self.addCleanup(scene.close)
        frames = {v.cam:v for v in pair(yaw=-14)}
        host.clock = 1
        scene.get_views = lambda cams: frames
        with patch.object(g, "call_primitive", side_effect=AssertionError("unexpected request")):
            block = host._measure("yellow cube")
            self.assertTrue(block.found)
            self.assertEqual(block.size, (.08,)*3)
            self.assertAlmostEqual(block.grip_yaw, -14, delta=1.5)
            self.assertIn(block.id, scene.block_templates)
            self.assertEqual(len(scene.records[block.id].points), 0)
            self.assertEqual(host._measure(block).id, block.id)
            self.assertEqual(host._measure(block.masks["wrist"]).id, block.id)
            beam = host._measure("黄色方块", cams=["over_shoulder"])
            self.assertEqual(beam.views, ["over_shoulder"])
            sam.segment.assert_not_called()
            self.assertFalse(host._measure("yellow tape").found)
            self.assertTrue(sam.segment.called)
            scene.grip_held = True
            self.assertIsNone(scene._tracked_cube("yellow cube", g.CAMERAS))
            scene.grip_held = False
            scene.grasped(host._hand_pose())
            self.assertIn(block.id, scene.carried)
            self.assertIsNone(scene._tracked_cube(block, g.CAMERAS))
            scene.released(host._hand_pose())
            scene.released_colors.add("yellow")
            self.assertIsNone(scene._tracked_cube("yellow cube", g.CAMERAS))

    def test_tabletop_source_survives_bad_model_height_until_release(self):
        h = g.C6Host("test", Mock(), Mock(), track_cubes=True,
                     initial=dict(at=CENTER.tolist(),angles=[90.,5.,0.],holding=False,width_m=.101435))
        self.addCleanup(h.scene.close)
        h.clock = 1
        frames = {v.cam:v for v in pair(rgb=(25,72,182))}
        h.scene.get_views = lambda cams: frames
        block = h._measure("blue cube")
        self.assertEqual(block.source_z, .800)
        at_pick = dict(h.live,at=[*block.top_xy,.834534895],width_m=.07785,holding=True)
        above = dict(at_pick,at=[.02069,-.38297,.94])
        empty = dict(above,width_m=.101435,holding=False)
        with patch.object(g,"emit"), patch.object(g, "call_primitive", side_effect=[
                dict(steps=10,state=at_pick), dict(steps=55,state=above),
                dict(steps=0,state=above), dict(steps=7,state=empty)]) as device:
            h._gripper("close")
            self.assertEqual(h.pick_source_z,.800)
            h._goto(above["at"])
            preview = h._place_block(.840,.8833,dry_run=True)
            self.assertAlmostEqual(preview.seat_z,.917834895)
            self.assertAlmostEqual(device.call_args.args[0]["xyz"][2],.917834895)
            self.assertEqual(device.call_args.args[1],"preview")
            h._gripper(.70)
            self.assertIsNone(h.pick_source_z)

    def test_background_uses_wrist_only_after_pose_update(self):
        host = Mock()
        host.live = {"holding":False}
        host.clock = 1
        host.frame_after = 3.
        host.in_motion = False
        def frames():
            yield {"time":2.}, {"time":2.}
            yield {"time":4.}, {"time":4.}
            host.in_motion = True
            yield {"time":5.}, {"time":5.}
        with patch.object(g, "camera_pairs", frames), patch.object(g, "camera_view",
                    side_effect=lambda name, *args:name):
            g.C6Host.track_frames(host)
        self.assertEqual([c.args[1] for c in host.scene.tracker.update.call_args_list],
                         [None, "wrist", None])
