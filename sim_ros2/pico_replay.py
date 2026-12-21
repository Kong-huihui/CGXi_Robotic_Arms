"""Interactive Isaac playback of a recorded clip, without a PICO receiver."""
import time

import numpy as np
import omni.ui as ui
from isaacsim.core.utils.viewports import set_camera_view
from omni.kit.viewport.utility import get_active_viewport
from pxr import UsdGeom

import g6_live as sim
from sim_ros2.pico_right import verify_links


def playback(session, context, timeline, loop):
    stage = context.get_stage()
    ctrl = session.ctrl
    home, _ = session.motion.home[0]
    focus = home + [.10, .08, .02]
    duration = (session.clip[-1][1]-session.origin)/1e9
    requested = None
    done = False

    def view(offset):
        vp = get_active_viewport()
        vp.camera_path = "/OmniverseKit_Persp"
        set_camera_view((focus+offset).tolist(), focus.tolist(), viewport_api=vp)

    def replay():
        nonlocal requested
        requested = "reset"

    def pause():
        if done:
            return
        if timeline.is_playing():
            timeline.pause()
        else:
            timeline.play()

    def close():
        panel.visible = False

    view([0., -.74, .49])
    panel = ui.Window("CGXi   |   C6   /   PICO replay", width=390, height=216,
                      position_x=1440, position_y=160, raster_policy=ui.RasterPolicy.NEVER)
    with panel.frame:
        with ui.VStack(spacing=7, height=0):
            status = ui.Label("SIM ONLY   |   Preparing", height=28,
                              style={"color": 0xffbbef72, "font_size": 18})
            progress = ui.Label("ROS 2    /    20 Hz     +     PhysX    /    240 Hz", height=21)
            offset = ui.Label("Fingertip from start   /   mm", height=22)
            ui.Label("X   right       Y   forward       Z   up", height=18)
            with ui.HStack(height=28, spacing=5):
                ui.Button("Front", clicked_fn=lambda: view([0., -.74, .49]))
                ui.Button("High", clicked_fn=lambda: view([0., -.28, .82]))
                ui.Button("Workcell", clicked_fn=lambda: view([.45, -1.43, .75]))
            with ui.HStack(height=30, spacing=5):
                toggle = ui.Button("Pause", clicked_fn=pause)
                ui.Button("Replay", clicked_fn=replay)
                ui.Button("End", clicked_fn=close)
    deadline = time.monotonic()
    stroke = 0
    curve = None
    points = []
    colors = [(.03, .72, .44), (.06, .32, .98), (1., .40, .01), (.82, .08, .47)]
    try:
        while (sim.app.is_running() and panel.visible and context.get_stage() == stage
               and requested is None and not timeline.is_stopped()):
            time.sleep(max(0., deadline-time.monotonic()))
            deadline = max(deadline+1./sim.RENDER_HZ, time.monotonic())
            if done and timeline.is_playing():
                timeline.pause()
            if done or not timeline.is_playing():
                toggle.text = "Finished" if done else "Resume"
                sim.app.update()
                time.sleep(.02)
                continue
            toggle.text = "Pause"
            loop.update()
            if ctrl.physics_steps < session.warm_steps or not sim.app.is_running():
                continue
            if ctrl.physics_steps % sim.STEPS_PER_POINT:
                continue
            tip = session.motion.tool(0, ctrl.actual[0])[0]
            if session.motion.anchors[0] is None:
                curve = None
            else:
                if curve is None:
                    stroke += 1
                    points = []
                    curve = UsdGeom.BasisCurves.Define(stage, f"/Replay/Stroke{stroke}")
                    curve.CreateTypeAttr("linear")
                    curve.CreateWidthsAttr([.003])
                    curve.SetWidthsInterpolation("constant")
                    curve.CreateDisplayColorAttr([colors[(stroke-1) % len(colors)]])
                if not points or np.linalg.norm(tip-points[-1]) > .001:
                    points.append(tip.tolist())
                    if len(points) >= 2:
                        curve.GetPointsAttr().Set(points)
                        curve.GetCurveVertexCountsAttr().Set([len(points)])
            seconds = (ctrl.physics_steps-session.warm_steps)*sim.PHYSICS_DT
            status.text = f"SIM ONLY     /     Stroke {stroke}     /     {session.hands[0].mode}"
            progress.text = f"{seconds:5.1f}  /  {duration:.1f} s       ROS 2   20 Hz       PhysX   240 Hz"
            x, y, z = (tip-home)*1000
            offset.text = f"X  {x:+6.1f}       Y  {y:+6.1f}       Z  {z:+6.1f}   mm"
            if session.index == len(session.clip):
                verify_links(ctrl, stage)
                done = True
                status.text = "SIM ONLY     /     Replay complete"
                toggle.enabled = False
                timeline.pause()
                print("PICO_VIEW_COMPLETE", session.index, ctrl.control_points, flush=True)
        return requested
    finally:
        panel.destroy()
