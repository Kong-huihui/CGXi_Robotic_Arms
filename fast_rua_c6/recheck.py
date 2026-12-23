"""Offline prompt check from saved RGB inputs and the original RGB-based measurement."""
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image

import infer
from review import interpret


def run(control):
    _, query = infer.load_agent()
    answers = {}
    for row in json.loads((control/"events.json").read_text()):
        for event in row["decisions"]:
            name = event["image"]
            picture = np.asarray(Image.open(control/name).convert("RGB"))
            rise = event["applied"]["beam_up_px"]
            # Run the other prompt on this exact frame, with no action sent.
            dual = "wrist_change" not in event["applied"]
            result = interpret(query,picture,rise,assist=True,dual=dual)
            answers[name] = result
            print(name, rise, result.get("wrist_change"), result["decision"],flush=True)
    (control/"recheck.json").write_text(json.dumps(answers,indent=2,allow_nan=False))


if __name__=="__main__":
    run(Path(sys.argv[1])/"control")
