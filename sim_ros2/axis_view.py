"""Isaac viewport for a series of independent XYZ translation tests."""
import os
import time

import numpy as np
import omni.ui as ui
from isaacsim.core.utils.viewports import set_camera_view
from omni.kit.viewport.utility import get_active_viewport
from pxr import UsdGeom

import g6_live as sim
from sim_ros2.axis_demo import AXES, CENTER, DIRECTIONS

COLORS = (0xffa6ed70, 0xffffb474, 0xff61bbff)
RGB = ((.035, .77, .36), (.05, .36, 1.), (1., .32, .035))


def guides(stage, i):
    path = "/AxisGuide/" + AXES[i]
    ends = [CENTER + np.eye(3)[i]*d for d in (-.100, .100)]
    guide = UsdGeom.BasisCurves.Define(stage, path)
    guide.CreateTypeAttr("linear")
    guide.CreateWidthsAttr([.002])
    guide.SetWidthsInterpolation("constant")
    guide.CreateDisplayColorAttr([RGB[i]])
    guide.CreatePointsAttr([p.tolist() for p in ends])
    guide.CreateCurveVertexCountsAttr([2])
    for sign, point in zip(("Minus", "Plus"), ends):
        dot = UsdGeom.Sphere.Define(stage, path+"/"+sign)
        dot.CreateRadiusAttr(.005)
        dot.CreateDisplayColorAttr([RGB[i]])
        dot.AddTranslateOp().Set(tuple(point.tolist()))
    guide.MakeInvisible()
    return guide


def show(demo, context, timeline, loop, out):
    stage = context.get_stage()
    ctrl = demo.ctrl
    lines = [guides(stage, i) for i in range(3)]
    active, requested, finished = None, None, False
    last_tick = -1
    markers, readings, rows, play_buttons = [], [], [], []

    def view(eye):
        vp = get_active_viewport()
        vp.camera_path = "/OmniverseKit_Persp"
        focus = CENTER + [0., 0., .055]
        set_camera_view((focus+eye).tolist(), focus.tolist(), viewport_api=vp)

    def select(i):
        for j, guide in enumerate(lines):
            if i == j:
                guide.MakeVisible()
            else:
                guide.MakeInvisible()
        # Look straight at each motion plane. Change view only while centred.
        view([.60, 0., .015] if i == 1 else [0., -.60, .015])

    def repeat(axes):
        nonlocal requested
        if finished:
            requested = axes

    def pause():
        if not finished:
            if timeline.is_playing():
                timeline.pause()
            else:
                timeline.play()

    def close():
        panel.visible = False

    panel = ui.Window("CGXi    /    Cartesian axes", width=440, height=500,
                      position_x=1420, position_y=168, raster_policy=ui.RasterPolicy.NEVER)
    with panel.frame:
        with ui.VStack(height=0, spacing=8):
            title = ui.Label("SIM ONLY     /     Center", height=30, style={"font_size": 20})
            note = ui.Label("Fixed tool orientation    /    Closed gripper", height=22)
            ui.Separator(height=2)
            ui.Label("Fingertip midpoint     /     mm from center", height=20)
            for i, (pos, neg) in enumerate(DIRECTIONS):
                with ui.HStack(height=29, spacing=4):
                    ui.Label(AXES[i], width=20, style={"color": COLORS[i], "font_size": 18})
                    ui.Label(neg, width=50)
                    with ui.ZStack(width=200, height=22):
                        ui.Rectangle(style={"background_color": 0xff322b26})
                        with ui.Placer(offset_x=99):
                            ui.Rectangle(width=2, height=22, style={"background_color": 0xff807870})
                        marker = ui.Placer(offset_x=94, offset_y=5)
                        markers.append(marker)
                        with marker:
                            ui.Circle(width=12, height=12, style={"color": COLORS[i]})
                    ui.Label(pos, width=61)
                    readings.append(ui.Label("0.00", style={"font_size": 16, "color": COLORS[i]}))
            ui.Separator(height=2)
            ui.Label("Measured travel     /     mm", height=21)
            with ui.HStack(height=20):
                for name in ("Axis", "Min", "Max", "Off-axis peak"):
                    ui.Label(name, style={"color": 0xffb6b2af})
            for i, name in enumerate(AXES):
                with ui.HStack(height=22):
                    ui.Label(name, style={"color": COLORS[i], "font_size": 16})
                    rows.append([ui.Label("--") for _ in range(3)])
            ui.Separator(height=2)
            with ui.HStack(height=32, spacing=5):
                for label, axes in (("All axes", (0, 1, 2)), ("X only", (0,)),
                                    ("Y only", (1,)), ("Z only", (2,))):
                    play_buttons.append(ui.Button(label, enabled=False, clicked_fn=lambda a=axes: repeat(a)))
            with ui.HStack(height=30, spacing=5):
                toggle = ui.Button("Pause", clicked_fn=pause)
                ui.Button("Front", clicked_fn=lambda: view([0., -.60, .015]))
                ui.Button("Side", clicked_fn=lambda: view([.60, 0., .015]))
                ui.Button("Overview", clicked_fn=lambda: view([-.48, -1.1, .45]))
                ui.Button("End", clicked_fn=close)
    timer = time.monotonic()
    try:
        while (sim.app.is_running() and panel.visible and not timeline.is_stopped()
               and context.get_stage() == stage):
            if requested is not None:
                demo.play(requested)
                finished, active, requested = False, None, None
                for b in play_buttons:
                    b.enabled = False
                toggle.enabled = True
                timeline.play()
            if finished or not timeline.is_playing():
                if finished and timeline.is_playing():
                    timeline.pause()
                toggle.text = "Finished" if finished else "Resume"
                sim.app.update()
                time.sleep(.02)
                continue
            toggle.text = "Pause"
            time.sleep(max(0., timer-time.monotonic()))
            timer = max(timer+1./sim.RENDER_HZ, time.monotonic())
            loop.update()
            if not ctrl.control_points or ctrl.control_points == last_tick:
                continue
            last_tick = ctrl.control_points
            info = ctrl.pico
            axis = info["axis"]
            i = AXES.index(axis)
            if i != active:
                select(i)
                active = i
                note.text = ("Side view    /    Forward is screen right" if i == 1 else
                             "Front view    /    100 mm each way")
            title.text = f"SIM ONLY     /     {axis}     {info['direction']}     {info['target_mm'][i]:+.0f} mm"
            for marker, val, txt in zip(markers, info["tip_mm"], readings):
                marker.offset_x = ui.Pixel(94 + .92*val)
                txt.text = f"{val:+.2f}"
            pts = np.array(demo.samples[axis])
            peak = np.abs(np.delete(pts, i, axis=1)).max()
            for cell, value in zip(rows[i], (pts[:, i].min(), pts[:, i].max(), peak)):
                cell.text = f"{value:.2f}"
            if demo.done:
                demo.report(stage, out)
                finished = True
                timeline.pause()
                toggle.enabled = False
                for b in play_buttons:
                    b.enabled = True
                title.text = "SIM ONLY     /     Centered"
                note.text = "Replay all three or select one axis below."
                for guide in lines:
                    guide.MakeVisible()
                view([-.44, -.76, .38])
                if os.getenv("CGXI_PREVIEW") == "1" and demo.number == 1:
                    import omni.kit.renderer_capture as capture
                    capture.acquire_renderer_capture_interface().capture_next_frame_swapchain(
                        str(out/"axes.png"))
    finally:
        panel.destroy()

