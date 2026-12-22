"""CPU checks for model output parsing, command timing and PhysX scoring."""
import json
from pathlib import Path
import tempfile
import unittest
import numpy as np

from infer import decode_call
from simulator import CASES, LAYOUT, commands, score


def tool(code):
    return f"<tool_call><function=python><parameter=code>\n{code}\n</parameter></function></tool_call>"


class AdapterTests(unittest.TestCase):
    command = "robot.pick_place(head=(408,246),face='down',end='bottom',yaw=-7)"

    def test_literal(self):
        self.assertEqual(decode_call(tool(self.command))["yaw"], -7)
        self.assertEqual(decode_call(tool(f"print({self.command})")), decode_call(tool(self.command)))
        self.assertEqual(decode_call(tool(self.command))["head"], (408,246))
        self.assertEqual(decode_call(tool("robot.mark_paper((250,229))"),"beam")["paper"], (250,229))
        for bad in [self.command.replace("408","848"), self.command.replace("408","1/0"),
                    self.command.replace("robot.","other."), self.command+"\nrobot.home()",
                    self.command.replace("-7","float('nan')"), self.command.replace("yaw=", "face=")]:
            with self.assertRaises((ValueError,SyntaxError)):
                decode_call(tool(bad))
        with self.assertRaises(ValueError):
            decode_call(tool(self.command)*2)

    def test_packets(self):
        plan = dict(simulation_only=True, control_hz=20, physics_hz=240,
                    points=[dict(joints_deg=[i]*6,gap_mm=90-i) for i in range(23)])
        seq,n = commands([plan,{}])
        self.assertEqual(n,23)
        self.assertEqual(seq[0,16:32].shape, (16,7))
        self.assertEqual(seq[0,22,6],68)
        np.testing.assert_array_equal(seq[0,22],seq[0,31])
        self.assertEqual(seq[1,0,-1],LAYOUT["initial_gap_mm"])

    def test_placed_requires_hold_and_release(self):
        log = np.zeros((8,4,11))
        plans = []
        for j,c in enumerate(CASES):
            pos=[c["x_mm"],c["y_mm"]]
            log[-1,j,:2]=np.subtract(LAYOUT["goal_mm"],pos)
            log[-1,j,4]=1
            plans.append(dict(points=[],start_mm=pos,goal_mm=LAYOUT["goal_mm"]))
        log[:5,:,2]=20
        log[:5,:,5]=1
        log[4,1,5]=0  # only four consecutive held ticks
        log[-1,2,6]=1  # not released
        log[-1,3,0]+=80  # outside paper
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)
            np.savez(p/"results.npz",log=log)
            (p/"contacts.json").write_text(json.dumps([None]*4))
            score(p,plans)
            rows=json.loads((p/"scores.json").read_text())
            self.assertEqual([r["placed"] for r in rows],[True,False,False,False])


if __name__=="__main__":
    unittest.main()
