"""Device-free checks of the camera, branch and grading contracts."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from closed import AgentRun, disturb, reverse_to_park, LIFT, REVIEW, LIMIT
from evaluate import metrics
from paired_scenes import make
from review import displacement, decision, display, wrist_change, interpret
from test_adapter import tool


class FeedbackTests(unittest.TestCase):
    def test_commands(self):
        self.assertEqual(decision(tool("print(robot.regrasp())")), "regrasp")
        self.assertEqual(decision(tool("robot.place()")), "place")
        for bad in ["robot.place(0)", "robot.move()", "print(robot.place(),robot.regrasp())",
                    "robot.place()\nrobot.regrasp()", "print(robot.place(),end='')"]:
            with self.assertRaises((SyntaxError,ValueError)):
                decision(tool(bad))

    def test_measurement(self):
        empty = np.zeros((480,424,3),np.uint8)
        before,after = empty.copy(),empty.copy()
        before[90:110,190:205] = [210,120,10]
        after[73:93,190:205] = [210,120,10]
        after[96:115,105:139] = [225,120,20]  # tape
        self.assertEqual(displacement(before,after),17)
        self.assertEqual(displacement(after,before),-17)
        self.assertIsNone(displacement(before,empty))
        self.assertEqual(wrist_change(display(before,after)),0)
        after[240:]=17
        self.assertEqual(wrist_change(display(before,after)),17)

    def test_no_teleport(self):
        normal=np.ones((LIFT,7))*np.arange(LIFT)[:,None]
        normal[:,6]=np.interp(np.arange(LIFT),[0,247,478],[145,120,59])
        for fault in ("none","miss","slip"):
            lifted=disturb(normal,fault)
            np.testing.assert_array_equal(lifted[:,:6],normal[:,:6])
            np.testing.assert_array_equal(lifted[:248],normal[:248])
            self.assertEqual(lifted[-1,6],59 if fault=="none" else 120)
            ret=reverse_to_park(lifted)
            np.testing.assert_array_equal(ret[0],lifted[-1])
            np.testing.assert_array_equal(ret[-1],normal[0])
            self.assertTrue((np.diff(ret[:,6])>=0).all())
            high=reverse_to_park(lifted,high_return=True)
            np.testing.assert_allclose(high[0],lifted[-1])
            np.testing.assert_allclose(high[-1],normal[0])
            if fault=="none":
                np.testing.assert_array_equal(ret,high)
            else:
                self.assertEqual(len(high),220)
                np.testing.assert_array_equal(high[-140:],lifted[139::-1])
                self.assertTrue((np.diff(high[:,6])>=-1e-6).all())

    def test_only_model_chooses(self):
        # Intentionally contradict the two reference examples. The tool may
        # inform the model, but must not silently replace its chosen skill.
        picture=np.zeros((672,896,3),np.uint8)
        for shift,act in [(0.,"place"),(17.,"regrasp")]:
            def mock(frame,prompt):
                self.assertIs(frame,picture)
                self.assertIn(f"now: ({shift:.1f}, 0.0)",prompt)
                return dict(raw=tool("robot."+act+"()"))
            self.assertEqual(interpret(mock,picture,shift,assist=True,dual=True)["decision"],act)

    def test_carry_not_sent_before_review(self):
        samples=[dict(phase="grip",joints_deg=[1.]*6,gap_mm=60.) for _ in range(LIFT+1)]
        samples[LIFT-1]["phase"]="lift"
        samples[LIFT].update(phase="carry",joints_deg=[2.]*6)
        plan=dict(simulation_only=True,control_hz=20,physics_hz=240,points=samples)
        run=AgentRun.__new__(AgentRun)
        run.buffer=np.empty((1,LIMIT+16,7))
        run.last,run.active={},[]
        run.start(0,0,plan,"none")
        self.assertTrue((run.buffer[0,:,0]==1.).all())
        run.enqueue(0,REVIEW,run.last[0][1])
        self.assertTrue((run.buffer[0,:REVIEW,0]==1.).all())
        self.assertTrue((run.buffer[0,REVIEW:,0]==2.).all())

    def test_counterfactual(self):
        t=np.zeros((20,11))
        t[2:8,2]=60
        t[2:8,5]=1
        t[8:,4]=1
        t[-1,0]=400
        choice=dict(applied=dict(decision="regrasp"),unaided=dict(decision="place"))
        e=dict(decisions=[dict(step=8,**choice),dict(step=12,**choice)])
        result=metrics(t,np.zeros(2),np.array([400,0]),e,None)
        self.assertEqual([x["correct"] for x in result["checks"]],[False,True])
        self.assertTrue(result["placed"])
        t[-1,6]=1
        self.assertFalse(metrics(t,np.zeros(2),np.array([400,0]),e,None)["placed"])

    def test_pairs(self):
        with TemporaryDirectory() as temp:
            pairs = make(Path(temp))
            self.assertEqual(len(pairs),16)
            self.assertEqual(len(set((p["x_mm"],p["y_mm"]) for p in pairs)),8)
            self.assertEqual([p["fault"] for p in pairs].count("slip"),4)
            for left,right in zip(pairs[:8],pairs[8:]):
                self.assertEqual(left,dict(right,fault="none"))
                self.assertGreater(left["nearest_mm"],0)

    def test_validation(self):
        with TemporaryDirectory() as temp:
            rows=make(Path(temp),validation=True)
            self.assertEqual(len(rows),12)
            self.assertEqual(len({(r["face"],r["head"]) for r in rows}),4)
            for i in range(4):
                self.assertGreater(rows[i]["nearest_mm"],0)
                self.assertEqual(rows[i+4],dict(rows[i],fault="miss"))
                self.assertEqual(rows[i+8],dict(rows[i],fault="slip"))


if __name__=="__main__":
    unittest.main()
