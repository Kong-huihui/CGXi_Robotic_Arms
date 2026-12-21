"""Visual feedback for the C6 sim. No simulator state is supplied to the model."""
import ast

import cv2
import numpy as np
from PIL import Image

from infer import parse_tool

PROMPT = """You control a C6 robot. Pick up the orange plush and put it on the paper.
The top row is just before lifting and the bottom row is NOW, after lifting.
Left column = fixed camera. Right column = wrist. The gray table has stripes.
Check if the TOY went up with the gripper. When held, the toy moves UP in the
fixed view AND stays snug between the narrow fingers in the wrist view.
When missed or dropped, the toy stays on the table in the fixed view and the
fingers look empty or wide apart. Just seeing orange is insufficient.
Make exactly one python tool call:
robot.place() to carry a held toy onto the paper.
robot.regrasp() to return, look again, and try another grasp if the toy is on the table.
Use no arguments. Act based on the bottom row."""


def display(before, after):
    """Fixed crops and identical scales across both times. No target coordinates."""
    rows = []
    for frame, label in ((before, "BEFORE"), (after, "NOW")):
        assert frame.shape == (480,424,3)
        beam, wrist = np.split(frame,2)
        left = cv2.resize(beam[36:168,120:296], (448,336))
        right = cv2.resize(wrist[26:206,86:326], (448,336))
        row = np.hstack([left,right])
        for x,view in [(0, "FIXED"),(448, "WRIST")]:
            cv2.rectangle(row,(x,0),(x+447,24),(15,28,41),-1)
            cv2.putText(row,f"{label}   /   {view}",(x+12,18),
                        cv2.FONT_HERSHEY_SIMPLEX, .54, (245,245,245),1,cv2.LINE_AA)
        rows.append(row)
    return np.vstack(rows)


def decision(text):
    call = parse_tool(text)
    if isinstance(call,ast.Call) and not call.args and not call.keywords:
        method = ast.unparse(call.func)
        if method in ("robot.place","robot.regrasp"):
            return method.split(".")[1]
    raise ValueError("Expected place() or regrasp()")


def displacement(before, after):
    """Vertical centroid displacement, in native beam pixels. No depth or task state."""
    centers = []
    for frame in (before,after):
        # Fixed crop excludes the four tape tabs on the left-hand side.
        r,g,b = frame[45:168,165:296].astype(float).transpose(2,0,1)
        mask = (r>130) & (r>1.15*g) & (g>b*1.5) & (g>65)
        if not mask.any():
            return None
        centers.append(float(np.where(mask)[0].mean()))
    return round(centers[0]-centers[1],1)


def wrist_change(picture):
    """Mean absolute change in an aligned wrist crop, 8-bit RGB channel units."""
    earlier,now = np.split(picture[:,448:],2)
    change = cv2.absdiff(earlier,now)
    return round(float(change[38:240,95:-95].mean()),1)


def interpret(query, picture, shift, *, assist, dual=False):
    prompt = PROMPT
    if dual and shift is not None:
        # Reference values from the earlier four calibration poses. Do not
        # classify in Python or expose the physics measurements to the model.
        change = wrist_change(picture)
        prompt = f"""C6 lifted its gripper. Select one skill based on the measured motion of the orange toy.
Images: top before, bottom after; left fixed camera, right wrist camera.
RGB tool calibration examples (fixed camera toy rise in pixels, wrist image change):
  toy follows gripper: (17, 11). It goes up but looks nearly unchanged at the wrist.
  toy left on table: (0, 39). It doesn't go up and the wrist view changes a lot.
RGB tool measurement now: ({shift:.1f}, {change:.1f}).
Which example matches the measurement? Call robot.place() if the toy followed the gripper,
or robot.regrasp() if left on the table. Make one Python tool call with no arguments."""
    elif assist and shift is not None:
        prompt += (f"\nRGB tool: fixed camera orange toy centroid moved UP {shift:.1f} pixels. "
                   "For this camera, a full lift moves the toy up about 17 pixels. "
                   "A toy left on the table moves about 0 pixels. Use this measurement.")
    result = query(picture, prompt)
    result["beam_up_px"] = shift if assist else None
    if dual:
        result["wrist_change"] = wrist_change(picture)
    try:
        result["decision"] = decision(result["raw"])
    except (SyntaxError,ValueError) as exc:
        result.update(decision="invalid",error=str(exc))
    return result


def review(query, before, after, path, *, assist, dual=False):
    picture = display(before,after)
    Image.fromarray(picture).save(path)
    return interpret(query,picture,displacement(before,after),assist=assist,dual=dual)
