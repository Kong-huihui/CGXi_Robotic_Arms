"""Fast-RUA with separate beam and wrist tool calls. No generated code is executed."""
import ast
import json
import os
from pathlib import Path
import re
import time

import cv2
import numpy as np
from PIL import Image
from rua_harness.vision.overlay import render

TASKS = {
    "beam": """Select the target sheet for a C6 pick-and-place task. Use exactly one python
tool call: robot.mark_paper((u,v)) with literal coordinates of the center of the white
paper between the four yellow tape tabs, in this 848x480 image. Grid spacing 80 pixels.""",
    "wrist": """The target paper is already selected. Pick the orange dinosaur by its
round head and put it on the target. Use one python tool call, with literal arguments:
robot.pick_place(head, face, end, yaw)
head is a pixel tuple (u,v) at the middle of the rounded head in this 848x480 wrist view.
Use the grid (80 px spacing). Horizontal u increases right, vertical v down.
face is 'up' for eyes and a white belly, 'down' for green spots on the back.
end is 'bottom' if the eyes or green spots are below its arms, next to the gripper,
'top' if they are above its arms, away from the gripper. Look for the two little feet
opposite the head. yaw is the angle from vertical in degrees between -15 and 15,
positive when leaning left at the top. Use the current picture."""
}
TOOLS = [dict(type="function", function=dict(name="python",
    description="Call the requested C6 simulator skill.",
    parameters=dict(type="object", properties=dict(code=dict(type="string")), required=["code"])))]


def parse_tool(text):
    params = re.findall(r"<parameter=code>(.*?)</parameter>", text, re.S)
    if len(params) != 1 or text.count("<function=") != 1 or "<function=python>" not in text:
        raise ValueError("Expected one python tool call")
    call = ast.parse(params[0].strip(), mode="eval").body
    # Fast-RUA often requests the result with print(robot.pick_place(...)).
    if (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
            and call.func.id == "print" and len(call.args) == 1 and not call.keywords):
        call = call.args[0]
    return call


def decode_call(text, cam="wrist"):
    call = parse_tool(text)
    method = "robot.mark_paper" if cam=="beam" else "robot.pick_place"
    if not isinstance(call, ast.Call) or ast.unparse(call.func) != method:
        raise ValueError("Expected " + method)
    keys = ["paper"] if cam=="beam" else ["head", "face", "end", "yaw"]
    pairs = list(zip(keys, call.args)) + [(kw.arg, kw.value) for kw in call.keywords]
    if len(call.args) + len(call.keywords) != len(keys) or set(k for k, _ in pairs) != set(keys):
        raise ValueError("Bad arguments")
    args = {k: ast.literal_eval(v) for k, v in pairs}
    xy = args[keys[0]]
    if not isinstance(xy, (tuple, list)) or len(xy) != 2 or not all(
            type(n) in (int, float) and 0 <= n < size for n, size in zip(xy, (848, 480))):
        raise ValueError("Bad pixel coordinates")
    if cam=="beam":
        return args
    if (args["face"] not in ("up", "down") or args["end"] not in ("top", "bottom")
            or type(args["yaw"]) not in (int, float) or not -15 <= args["yaw"] <= 15):
        raise ValueError("Bad orientation")
    return args


def load_agent():
    import torch
    from transformers import AutoProcessor, Qwen3_5ForConditionalGeneration
    model_dir = Path(os.environ["FAST_RUA_WORK"]) / "model"
    t = time.perf_counter()
    processor = AutoProcessor.from_pretrained(model_dir, local_files_only=True)
    model = Qwen3_5ForConditionalGeneration.from_pretrained(
        model_dir, local_files_only=True, dtype=torch.bfloat16,
        device_map={"": "cuda:0"}, attn_implementation="sdpa").eval()
    torch.cuda.synchronize()
    info = dict(model="Fast-RUA-4B-SFT", device=torch.cuda.get_device_name(),
                load_s=round(time.perf_counter() - t, 3))
    print(info, flush=True)

    def query(img, prompt, *, max_new_tokens=160):
        content = [dict(type="text", text=prompt),dict(type="image", image=Image.fromarray(img))]
        start = time.perf_counter()
        inputs = processor.apply_chat_template(
            [{"role":"system", "content":"You operate a simulated robot through python(code)."},
             {"role":"user", "content":content}],
            tools=TOOLS, tokenize=True, add_generation_prompt=True, return_dict=True,
            return_tensors="pt", enable_thinking=False).to(model.device)
        with torch.inference_mode():
            pred = model.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False, use_cache=True)
        tail = pred[0, inputs.input_ids.shape[1]:]
        raw = processor.decode(tail, skip_special_tokens=False)
        return dict(raw=raw, tokens=len(tail), seconds=round(time.perf_counter()-start,3))
    return info, query


def main(out, agent=None):
    import torch
    info, query = agent if agent else load_agent()
    stats = dict(info, results=[])

    for frame in sorted(out.glob("rgb_*.png"), key=lambda x:int(x.stem.split("_")[1])):
        rgb = np.asarray(Image.open(frame).convert("RGB"))
        assert rgb.shape == (480,424,3)
        observations = []
        for img,cam in zip(np.split(rgb,2),TASKS):
            grid, _ = render(cv2.resize(img, (848,480)), cam=cam, grid=True)
            Image.fromarray(grid).save(out/(cam+"_"+frame.name))
            observations.append(dict(camera=cam, **query(grid,TASKS[cam])))
        item = dict(frame=frame.name, observations=observations,
                    seconds=round(sum(x["seconds"] for x in observations),3))
        try:
            item["call"] = {k:v for obs in observations
                            for k,v in decode_call(obs["raw"],obs["camera"]).items()}
        except (SyntaxError, ValueError, TypeError) as exc:
            item["error"] = str(exc)
        stats["results"].append(item)
        stats["peak_allocated_GiB"] = round(torch.cuda.max_memory_allocated()/2**30, 3)
        print(item, flush=True)
        (out/"actions.json").write_text(json.dumps(stats, indent=2))
    return stats["results"]


if __name__ == "__main__":
    import sys
    main(Path(sys.argv[1]))
