"""Interactive view of the simulation-only differential IK comparison."""
import os
import time

import numpy as np
import omni.ui as ui
from isaacsim.core.utils.viewports import set_camera_view
from omni.kit.viewport.utility import get_active_viewport
from pxr import UsdGeom

import g6_live as sim

COLORS = {"Target": (.08, .38, .98), "Original": (1., .22, .015), "Damped": (.015, .84, .36)}
TEXT = {"Target": 0xffffb777, "Original": 0xff669bff, "Damped": 0xff9de863}


def trail(stage, name, points, mark=False):
    if len(points) < 2:
        return
    path = "/Comparison/" + name
    curve = UsdGeom.BasisCurves.Define(stage, path)
    curve.CreateTypeAttr("linear")
    curve.CreateWidthsAttr([.004])
    curve.SetWidthsInterpolation("constant")
    curve.CreateDisplayColorAttr([COLORS[name]])
    curve.CreatePointsAttr().Set(np.asarray(points).tolist())
    curve.CreateCurveVertexCountsAttr().Set([len(points)])
    if mark:
        ball = UsdGeom.Sphere.Define(stage, path+"End")
        ball.CreateRadiusAttr(.007)
        ball.CreateDisplayColorAttr([COLORS[name]])
        ball.AddTranslateOp().Set(tuple(float(x) for x in points[-1]))


def plot_y(demo):
    with ui.ZStack(height=145):
        ui.Rectangle(style={"background_color": 0xff262321})
        with ui.Placer(offset_y=20):
            ui.Line(height=1, style={"color": 0xff67605b})
        with ui.Placer(offset_x=ui.Percent(100*demo.end/(len(demo.targets)-1))):
            ui.Line(width=1, height=145, alignment=ui.Alignment.LEFT, style={"color": 0xff67605b})
        for key in COLORS:
            if key == "Target":
                ys = [(p[1]-demo.home[1])*1000 for p, _ in demo.targets]
            else:
                ys = [r["tip_mm"][1] for r in demo.results[key]]
            prev = None
            for i, y in enumerate(ys):
                with ui.Placer(offset_x=ui.Percent(99*i/(len(demo.targets)-1)), offset_y=float(20-y)):
                    dot = ui.Circle(width=2, height=2, style={"color": TEXT[key]})
                if prev is not None:
                    ui.FreeLine(prev, dot, alignment=ui.Alignment.UNDEFINED,
                                style={"color": TEXT[key], "border_width": 2})
                prev = dot


def show(demo, context, timeline, loop, out):
    stage = context.get_stage()
    focus = demo.home + [0., -.045, .145]
    requested = None
    finished = False
    ctrl = demo.ctrl

    def view(delta):
        vp = get_active_viewport()
        vp.camera_path = "/OmniverseKit_Persp"
        set_camera_view((focus+delta).tolist(), focus.tolist(), viewport_api=vp)

    def replay():
        nonlocal requested
        requested = "reset"

    def pause():
        if not finished:
            if timeline.is_playing():
                timeline.pause()
            else:
                timeline.play()

    def close():
        panel.visible = False

    view([-.55, -1.14, .46] if demo.show_ready else [-.46, -.23, .16])
    panel = ui.Window("CGXi    /    Right C6    /    IK comparison", width=438, height=600,
                      position_x=1420, position_y=175, raster_policy=ui.RasterPolicy.NEVER)
    values = {}
    with panel.frame:
        with ui.VStack(spacing=7, height=0):
            title = ui.Label("SIM ONLY    /    Approach", height=30,
                             style={"font_size": 19, "color": 0xffe6eee8})
            detail = ui.Label("20 Hz targets     /     240 Hz physics", height=20)
            ui.Separator(height=3)
            ui.Label("Displacement at end of input   /   mm", height=21)
            with ui.HStack(height=20):
                for text in ["Trace", "X   right", "Y   forward", "Z   up"]:
                    ui.Label(text, style={"color": 0xffb6b2af})
            for key in COLORS:
                with ui.HStack(height=22):
                    ui.Label(key, style={"color": TEXT[key], "font_size": 16})
                    values[key] = [ui.Label("--", style={"font_size": 16}) for _ in range(3)]
            ui.Label("Dots mark input end. Trails continue for 1 s of hold.", height=21)
            ui.Label(f"Y displacement  /  mm      Start J5   {demo.ready[4]:.2f} deg", height=20)
            chart = ui.Frame(height=145)
            with chart:
                plot_y(demo)
            with ui.HStack(height=18):
                ui.Label("0 s")
                ui.Label("1.55 s     |     Hold", width=145)
                ui.Label("2.55 s", width=48)
            with ui.HStack(height=29, spacing=6):
                ui.Button("Side", clicked_fn=lambda: view([-.46, -.23, .16]))
                ui.Button("High", clicked_fn=lambda: view([.02, -.25, .88]))
                ui.Button("Workcell", clicked_fn=lambda: view([.62, -1.44, .83]))
            with ui.HStack(height=30, spacing=6):
                toggle = ui.Button("Pause", clicked_fn=pause)
                ui.Button("Replay", clicked_fn=replay)
                ui.Button("End", clicked_fn=close)

    def update_row(name, xyz):
        for widget, x in zip(values[name], xyz):
            widget.text = f"{x:+.1f}"

    if demo.show_ready:
        focus[:] = demo.home + [0., 0., .11]
    trail(stage, "Target", [p for p, _ in demo.targets[:demo.end+1]], True)
    update_row("Target", (demo.targets[-1][0]-demo.home)*1000)
    timer = time.monotonic()
    last_tick = -1
    try:
        while (sim.app.is_running() and panel.visible and not timeline.is_stopped()
               and context.get_stage() == stage and requested is None):
            if finished or not timeline.is_playing():
                if finished and timeline.is_playing():
                    timeline.pause()
                toggle.text = "Finished" if finished else "Resume"
                sim.app.update()
                time.sleep(.025)
                continue
            toggle.text = "Pause"
            # Slow down presentation during the two short excerpts only.
            time.sleep(max(0., timer-time.monotonic()))
            timer = max(timer+(2.5 if demo.phase in demo.results else 1.)/sim.RENDER_HZ,
                        time.monotonic())
            loop.update()
            if ctrl.control_points == last_tick or not ctrl.control_points:
                continue
            last_tick = ctrl.control_points
            info = ctrl.pico
            phase = info["phase"]
            title.text = "SIM ONLY    /    " + phase
            if phase in demo.results:
                k = info["frame"]
                curve = [demo.home + np.asarray(row["tip_mm"])/1000 for row in demo.results[phase]]
                trail(stage, phase, curve, k == demo.end)
                if k == demo.end:
                    update_row(phase, info["tip_mm"])
                if k % 5 == 0 or k == len(demo.targets)-1:
                    chart.set_build_fn(lambda: plot_y(demo))
                    chart.rebuild()
                state = "Input" if k <= demo.end else "Hold"
                detail.text = (f"{state}    {k*sim.CONTROL_PERIOD:.2f} s      "
                               f"Y error  {abs(info['error_mm'][1]):.1f} mm     "
                               f"J5  {info['q_deg'][4]:.1f} deg")
            else:
                detail.text = "Moving to the same start pose" if phase != "Settle" else "Settling"
            if demo.complete:
                demo.report(stage, out)
                finished = True
                toggle.enabled = False
                timeline.pause()
                title.text = "SIM ONLY    /    Comparison complete"
                err = [abs(rows[demo.end]["error_mm"][1]) for rows in demo.results.values()]
                detail.text = f"Y error at input end      {err[0]:.1f} mm    to    {err[1]:.1f} mm"
                if demo.show_ready:
                    title.text = "SIM ONLY    /    Reference pose"
                    detail.text = "TCP   X +100    Y -400    Z +1000 mm     /     J5 36.25 deg"
                    stage.GetPrimAtPath("/Comparison").SetActive(False)
                if os.getenv("CGXI_PREVIEW") == "1":
                    import omni.kit.renderer_capture as capture
                    capture.acquire_renderer_capture_interface().capture_next_frame_swapchain(
                        str(out/"comparison.png"))
        return requested
    finally:
        panel.destroy()

