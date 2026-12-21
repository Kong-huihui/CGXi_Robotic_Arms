"""Language goals, random starts and visual-only floor markings for the C6 table."""
from dataclasses import dataclass
from pathlib import Path
import os
import re

import numpy as np

COLORS = ("黄","蓝")
ZONES = {"A":(.085,-.210),"B":(-.145,-.210)}
PROMPTS = (
    "在A区叠放，黄色在上，蓝色在下。",
    "在B区叠放，蓝色在上，黄色在下。",
    "黄色方块放到A区，蓝色方块放到B区。",
    "黄色方块放到B区，蓝色方块放到A区。",
    "在A区叠放，蓝色在上，黄色在下。",
    "在B区叠放，黄色在上，蓝色在下。",
)


@dataclass(frozen=True)
class Goal:
    zones: tuple[str,str]  # yellow, blue
    top: str = ""

    @property
    def key(self):
        if self.top:
            return "stack-"+self.zones[0]+"-"+("yellow" if self.top=="黄" else "blue")
        return "split-"+''.join(self.zones)

    @property
    def centers(self):
        return np.array([ZONES[z] for z in self.zones])


def goal_of(text):
    """Parse only the expected outcome. Never translate the instruction for the model."""
    from_text = re.sub(r"[\s,，。.!！、：:；;]","",text.upper())
    t = re.sub("颜色|色|方块|积木|立方体|目标|终点|位置|区域|区|点|请|把|将","",from_text)
    t = t.removeprefix("两个")
    for top,bottom in (COLORS,COLORS[::-1]):
        for z in ZONES:
            placement = fr"(?:放置|放)?(?:在|到)?{z}(?:上)?"
            action = "(?:叠放|堆叠|叠起来|叠在一起|堆在一起)?"
            stack = (fr"(?:{top}在?上[面层]?{bottom}在?下[面层]?|{bottom}在?下[面层]?{top}在?上[面层]?"
                     fr"|从下到上{bottom}{top}|从上到下{top}{bottom}"
                     fr"|{top}(?:叠放|堆叠|放置|放|叠|堆|摞)(?:到|在){bottom}的?上[面方]?)")
            if (re.fullmatch(action+placement+action+stack,t)
                    or re.fullmatch(stack+action+placement,t)
                    or re.fullmatch(fr"先?{bottom}放[到在]{z}再{top}叠[到在]{bottom}上[面方]?",t)):
                return Goal((z,z),top)
    move = r"(?:放置|放|移)?(?:到|在|去|进)?"
    match = re.fullmatch(fr"([黄蓝]){move}([AB])(?:和|再)?([黄蓝]){move}([AB])",t)
    if match:
        c,z,d,w = match.groups()
    else:
        match = re.fullmatch(fr"([黄蓝])和?([黄蓝])分别{move}([AB])和?([AB])",t)
        if match:
            c,d,z,w = match.groups()
    if match and c!=d and z!=w:
        return Goal((z,w) if c=="黄" else (w,z))
    raise ValueError(f"指令未明确两个方块的位置或上下顺序。可用「{PROMPTS[0]}」或「{PROMPTS[2]}」")


def starts(seed):
    rng = np.random.default_rng(seed)
    positions = rng.uniform([[-.190,-.475],[.045,-.475]],[[-.105,-.390],[.130,-.390]])
    return rng.permutation(positions).round(4).tolist()


def stripes():
    """Same rectangles for USD and the RGB-D renderer. Image right is world -X."""
    letters = {"A":["01110","11011","11011","11111","11011","11011"],
               "B":["11110","11011","11110","11011","11011","11110"]}
    for key,(x,y) in ZONES.items():
        tint = (.02,.75,.40) if key=="A" else (.72,.09,.62)
        for sign in (-1,1):
            yield key,x+sign*.055,y,.007,.117,tint
            yield key,x,y+sign*.055,.103,.007,tint
        for j,row in enumerate(letters[key]):
            for m in re.finditer("1+",row):
                yield key,x+(.5*(5-m.start()-m.end()))*.009,y+(j-2.5)*.010,len(m[0])*.009,.010,tint


def write_stage(path,positions):
    """Compose a per-episode layer. Markers are visual meshes without collision APIs."""
    base = os.path.relpath(Path(__file__).with_name("blocks.usda"),path.parent)
    lines = ['#usda 1.0','(','    defaultPrim = "World"','    metersPerUnit = 1','    upAxis = "Z"',
             f'    subLayers = [@{base}@]',')','over "World"','{']
    for name,(x,y) in zip(("YellowCube","BlueCube"),positions):
        lines += [f'    over "{name}"','    {',f'        double3 xformOp:translate = ({x}, {y}, 0.8405)','    }']
    for k,(z,x,y,w,h,color) in enumerate(stripes()):
        lines += [f'    def Cube "Zone{z}_{k}"','    {','        double size = 1',
                  f'        double3 xformOp:translate = ({x}, {y}, 0.80012)',
                  f'        double3 xformOp:scale = ({w}, {h}, 0.00012)',
                  '        uniform token[] xformOpOrder = ["xformOp:translate", "xformOp:scale"]',
                  f'        color3f[] primvars:displayColor = [{color}]','    }']
    path.write_text("\n".join(lines+['}', '']))
