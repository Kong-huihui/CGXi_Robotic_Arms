"""Protocol and feedback tests. No device, simulator or network required."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

import numpy as np
from rua_harness.runtime.conversation import Conversation
from rua_harness.real.franka.robolab_proxy import Robot

import harness_sim as hs
from harness_model import normalize
from test_adapter import tool


class HarnessTests(unittest.TestCase):
    def test_simulation_ssh_uses_matching_data_root_and_gpu(self):
        from contextlib import ExitStack
        from inference_hosts import RTX, H100
        for target in (RTX, H100):
            with ExitStack() as stack, patch.object(hs.subprocess, "Popen") as proc, \
                 patch.object(hs.RemoteModel, "read", return_value={"ready":"offline"}), \
                 patch("builtins.print"):
                hs.RemoteModel(stack, target.host, None)
                host, script = proc.call_args.args[0][-2:]
                self.assertEqual(host, target.host)
                self.assertIn(f"cd {target.root} &&", script)
                self.assertIn(f"nvidia-smi -i {target.gpu} ", script)
                self.assertIn(f"CUDA_VISIBLE_DEVICES={target.gpu} ", script)

    def test_dflash_tool_and_usage(self):
        from time import monotonic
        session = SimpleNamespace(step=16)
        fn = dict(name="python",arguments=json.dumps({"code":"print(1)"}))
        answer = {"choices":[{"message":{"content":None,"tool_calls":[
            {"id":"one","type":"function","function":fn}]},"finish_reason":"tool_calls"}],
            "usage":{"prompt_tokens":500,"completion_tokens":11,
                     "prompt_tokens_details":{"cached_tokens":128}}}
        with patch.dict(hs.os.environ,VLLM_API_KEY="test"):
            gateway = hs.DFlashGateway(session,18727)
        self.addCleanup(gateway.close)
        with patch.object(gateway,"_post",return_value=(200,answer,None)) as post, \
             patch.object(hs,"record_turn") as record, patch("builtins.print"):
            reply = gateway.ask([],["tool"],deadline=monotonic()+30)
        body = json.loads(post.call_args.args[0])
        self.assertEqual(body["temperature"],0)
        self.assertEqual(body["max_tokens"],1024)
        self.assertFalse(body["chat_template_kwargs"]["enable_thinking"])
        self.assertEqual(body["tool_choice"],"auto")
        self.assertEqual(reply.calls[0]["function"],fn)
        self.assertEqual(record.call_args.args[1]["cached_tokens"],128)

    def test_roundtrip(self):
        cell = "x = robot.state().at\nprint(np.array(x) + 1)"
        text,calls = hs.parse("Checking the pose.\n"+tool(cell)+"<|im_end|>")
        self.assertEqual(text,"Checking the pose.")
        c = Conversation("Simulation only")
        c.user("test",[c.picture(np.zeros((64,64,3),"u1"),"beam",pinned=True)])
        calls[0].update(id="one",type="function")
        c.assistant(text,calls)
        c.tool("one","ok")
        wire = normalize(c.wire())
        self.assertEqual(wire[2]["tool_calls"][0]["function"]["arguments"]["code"],cell)
        self.assertEqual(wire[1]["content"][-1]["image"].size,(64,64))
        self.assertIsInstance(c.wire()[2]["tool_calls"][0]["function"]["arguments"],str)
        self.assertFalse(hs.parse("robot.gripper('open')")[1])

    def test_finish(self):
        text,calls = hs.parse("<tool_call><function=finish><parameter=status>done</parameter>"
                              "<parameter=summary>ok</parameter></function></tool_call>")
        self.assertEqual(json.loads(calls[0]["function"]["arguments"]),dict(status="done",summary="ok"))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = [-.03,-.33,1.02]
        opts = SimpleNamespace(scene=1,model="dry",steps=1600,turns=20)
        with patch.object(hs.motion_sim,"receive",return_value={"home":home}):
            s = hs.C6(Path(tmp.name),None,None,opts,dict(name="test",task="test"))
        self.s = s
        s.state = dict(xyz=home,angles=[90.,0.,0.],gap_mm=145.)
        s.host = hs.Host(s,dict(start=dict(tcp=np.eye(4))))
        self.robot = Robot(s.dispatch)
        self.res = dict(points=[s.last]*13,angles=s.angles,at=[-.03,-.33,.90])

    def test_preview_and_error_do_not_consume_steps(self):
        with patch.object(hs.motion_sim,"compile_one",side_effect=[self.res,dict(error="unreachable")]):
            self.assertTrue(self.robot.goto(np.array(self.res["at"]),dry_run=True).ok)
            self.assertFalse(self.robot.goto(self.res["at"]).ok)
        self.assertEqual(self.s.step,0)
        self.assertTrue(self.s.qin.empty())

    def test_actual_endpoint_and_grip(self):
        s = self.s
        def advance(packet):
            self.assertEqual(packet.shape,(16,7))
            s.clock += 16
        self.res["points"] = [[*s.last[:6],.05]]*13
        with patch.object(hs.motion_sim,"compile_one",return_value=self.res),patch.object(s,"advance",advance):
            out = self.robot.goto(self.res["at"],grip="close")
        self.assertFalse(out.reached)
        self.assertAlmostEqual(out.err_mm,120.)
        self.assertEqual(s.step,32)
        s.state.update(gap_mm=62.)
        self.assertTrue(self.robot.state().holding)
        s.state.update(gap_mm=.055)
        self.assertFalse(self.robot.state().holding)


if __name__=="__main__":
    unittest.main()
