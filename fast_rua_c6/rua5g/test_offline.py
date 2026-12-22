"""Run under the UE's system Python. No camera, model, radio or cabinet access."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import start
import transport

class TestAdapter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        start.configure()

    def test_management(self):
        argv=start.management(start.LABEL)
        self.assertNotIn('-L',argv)
        self.assertIn('-oClearAllForwardings=yes',argv)
        self.assertIn('wait "$relay_pid"',argv[-1])
        self.assertIn('serve_vllm_27b.sh',argv[-1])
        self.assertIn('transport.py --edge',argv[-1])
        subprocess.run(['bash','-n'],input=argv[-1],text=True,check=True)
        with self.assertRaises(ValueError):start.management('H100')

    def test_model(self):
        for data in [b'',b'null',b'{"data":[]}',b'{"data":[{"id":"wrong"}]}']:
            self.assertFalse(start.expected_model(data))
        self.assertTrue(start.expected_model(json.dumps({'data':[{'id':transport.MODEL}]})))

    def test_no_management_fallback(self):
        for dev,addr in [('Meta','198.18.0.1'),('wlan0','10.45.0.35'),('enx111','192.168.1.4')]:
            fake=json.dumps([dict(dev=dev,prefsrc=addr)])
            with patch.object(transport.subprocess,'check_output',return_value=fake):
                with self.assertRaises(RuntimeError):transport.route()

    def test_observation(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'observation.log'
            for status in ('stuck','keep_partial','done'):
                fn=dict(name='finish',arguments=json.dumps(dict(status=status)))
                text=json.dumps(dict(tool_calls=[{'function':fn}]))
                p.write_text(json.dumps(dict(event='decision',text=text))+'\n')
                self.assertEqual(start.observation_ok(p),status=='done')
            with p.open('a') as log:log.write('{"event":"error"}\n')
            self.assertFalse(start.observation_ok(p))
            p.write_text('{"event":"decision","text":"incomplete"}\n')
            self.assertFalse(start.observation_ok(p))

if __name__=='__main__':unittest.main()
