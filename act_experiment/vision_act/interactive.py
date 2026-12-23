"""Independent Isaac Sim control window for new starts and repeated interactive trials."""
import asyncio
import time
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "live_act"))
import live
import omni.ui as ui
from omni.kit.viewport.utility import get_active_viewport
from positions import TEST


class PositionBench(live.Workbench):
    def __init__(self):
        super().__init__()
        # A cold RTX shader cache can take longer than several hundred idle Kit ticks.
        # Wait on actual rendered frames before creating policy camera products.
        self.change("LOADING", "Waiting for the RTX viewport...")
        ready = asyncio.ensure_future(get_active_viewport().wait_for_rendered_frames(3))
        deadline = time.monotonic()+240
        while not ready.done():
            if not live.sim.app.is_running() or time.monotonic() > deadline:
                ready.cancel()
                raise RuntimeError("RTX viewport did not become ready")
            live.sim.app.update()
            time.sleep(.005)
        ready.result()
        live.log("VIEWPORT_RENDERED")
        self.panel.request = None
        self.change("EDIT","Model loaded. Drag the toy or change the fields.")
        config = json.loads((ROOT / "expanded/training.json").read_text())["config"]
        self.excluded = {(v["x_mm"], v["y_mm"]) for v in config["starts"]}
        self.excluded.update((x,y) for x,y,_ in TEST.values())
        self.rng = random.Random()
        self.positions = ui.Window("Vision ACT  |  New starts", width=384, height=190,
                                   position_x=1480, position_y=648,
                                   raster_policy=ui.RasterPolicy.NEVER)
        def button(label, command):
            b = ui.Button(label, clicked_fn=lambda: self.panel.press("start:" + command))
            self.panel.edits.append(b)
        with self.positions.frame:
            with ui.VStack(height=0, spacing=5):
                ui.Label(f'Fine-tuned ResNet-18   /   {len(config["train_ids"])} demonstrations',
                         height=18, style={"font_size":14,"color":0xffc3e689})
                with ui.HStack(height=30, spacing=5):
                    button("Random upright", "up")
                    button("Random left side", "left")
                ui.Label("Held-out starts    /    X, Y in mm", height=18)
                for side in (False,True):
                    with ui.HStack(height=25, spacing=5):
                        for i, (x,y,lying) in TEST.items():
                            if side == lying:
                                button(f'{"Side" if side else "Up"}    {x}, {y}', str(i))
        if live.VERIFY:
            for i in TEST:
                self.handle(f"start:{i}")
                x,y,side = TEST[i]
                assert self.place.pose == [x,y,0,0,-90 if side else 0,0]
            for name in ("up","left"):
                self.handle("start:"+name)
                assert tuple(self.place.pose[:2]) not in self.excluded
            self.handle("default")
            live.log("POSITION_BUTTONS_OK")

    def handle(self,cmd):
        if not cmd.startswith("start:"):
            return super().handle(cmd)
        if self.state != "EDIT":
            return
        choice = cmd.split(":",1)[1]
        if choice.isdecimal():
            x,y,side = TEST[int(choice)]
        else:
            side = choice == "left"
            xs,ys = ((-177,-120),(-291,-253)) if side else ((-190,-108),(-297,-247))
            while True:
                x,y = self.rng.randint(*xs), self.rng.randint(*ys)
                if (x,y) not in self.excluded and [x,y] != list(self.place.pose[:2]):
                    break
        self.place.apply([x,y,0,0,-90 if side else 0,0])
        self.panel.set_values(self.place.pose)
        self.select()
        live.log("NEW_START",self.place.pose)


if __name__ == "__main__":
    # This module and the live module only exist in the private Kit Python process.
    live.Workbench = PositionBench
    try:
        live.main()
    finally:
        live.sim.app.close()
