"""Tests for the model-facing Robot contract and independent physical scoring."""
import unittest
import numpy as np
from scipy.spatial.transform import Rotation

from motion_api import decode
from motion_score import assess
from motion_sim import read_tcp
from test_adapter import tool


class MotionTests(unittest.TestCase):
    def test_phase(self):
        cell=tool("""print(robot.state())
robot.goto(xyz=(-.030,-.338,1.020),pitch=90,yaw=15,grip=0.7)
robot.goto(by=(.01,0,-.02))
robot.wait(12)
robot.gripper('close')
robot.arc((0,0,1),30,axis='z')
robot.home()
robot.look()""")
        actions=decode(cell)
        self.assertEqual([c["name"] for c in actions],
                         ["state","goto","goto","wait","gripper","arc","home","look"])
        self.assertEqual(actions[1]["pitch"],90)
        self.assertEqual(actions[1]["grip"],.7)
        self.assertIsNone(actions[2]["pitch"])
        self.assertEqual(actions[2]["by"],(.01,0,-.02))
        self.assertEqual(actions[5]["center"],(0,0,1))
        self.assertEqual(actions[5]["angle"],30)

    def test_anchors(self):
        for key in ("head","paper"):
            refs={key:[-.015,.05,.908]}
            result=decode(tool(f"robot.goto({key}, by=(.1,0,0), dry_run=True)"),refs)
            self.assertEqual(result[0]["xyz"],refs[key])
            self.assertTrue(result[0]["dry_run"])

    def test_no_generated_code(self):
        for s in ("import os","robot.__class__()","robot.goto(xyz=world.secret)",
                  "robot.goto((0,0,float('nan')))","robot.gripper(__import__('os'))",
                  "robot.goto(**kwargs)","robot.home(); print(open('private'))",
                  "robot.gripper('open'); robot.goto((1,2,3),pitch=20,pitch=90)",
                  "robot.pick_place()","robot.look();robot.home()","robot.regrasp()",
                  "robot.goto((1,0,1e999))","robot.goto(xyz=robot.state())",
                  "robot.goto(by=(0,0,0),not_a_field=3)","while True: robot.home()"):
            with self.subTest(s=s),self.assertRaises((SyntaxError,ValueError,TypeError)):
                decode(tool(s))
        with self.assertRaises(ValueError):
            decode(tool("robot.home()")+tool("robot.home()"))

    def test_independent_tip_readout(self):
        arms=np.zeros((8,12,7))
        arms[:,:,-1]=1
        arms[:,10,1]=-.050
        arms[:,11,1]=.050
        tips=[[.02,0,0,1],[.02,0,0,1]]
        np.testing.assert_allclose(read_tcp(arms,tips),np.tile([.02,0,0],(8,1)))
        arms[:,10:12,3:]=Rotation.from_euler("z",90,degrees=True).as_quat()
        np.testing.assert_allclose(read_tcp(arms,tips),np.tile([0,.02,0],(8,1)),atol=1e-12)

    def test_geometry_beats_endpoints(self):
        def verdict(name,p):
            return assess(name,p,np.full(len(p),145.),np.tile(np.eye(3),(len(p),1,1)),
                          np.zeros((len(p),11)),np.zeros(2),np.zeros(2))[0]
        trace=np.array([[0.,0,0],[80,0,0],[80,50,0],[0,50,0],[0,0,0]])
        self.assertTrue(verdict("rectangle",trace))
        self.assertFalse(verdict("rectangle",trace*0))
        self.assertFalse(verdict("rectangle",trace[::-1]))
        self.assertFalse(verdict("grip",trace))
        self.assertFalse(verdict("transfer",trace))


if __name__=="__main__":
    unittest.main()
