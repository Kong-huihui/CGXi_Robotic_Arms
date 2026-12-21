"""Control the AG-105 in CGXi_G6_LB80_AG105_Driven_IsaacSim.usd.

Import command_gripper(stage, position, force_percent) into an Isaac Sim script
or Script Editor. For a standalone demonstration, run this file with Isaac
Sim's python.sh and pass the Modbus-style position and force percentage.
"""
from math import asin, atan2, degrees, hypot, isfinite, sqrt
from pathlib import Path

ARM = "/World/multipleshapes"
GRIPPER = f"{ARM}/LB80_ToolSide/AG105_145"
MOTORS = tuple(f"{ARM}/joints/AG105_{side}Drive" for side in ("Left", "Right"))
PADS = tuple(f"{ARM}/AG105_{side}Pad" for side in ("Left", "Right"))
MODEL = Path(__file__).with_name("CGXi_G6_LB80_AG105_Driven_IsaacSim.usd")


def command_gripper(stage, position, force_percent):
    """Set both simulated drives and return the nominal width, force and torque.

    Position is the integer 0-1000 position command. Force is the integer
    20-100 setpoint percent. The torque cap is computed at the target opening.
    This operates only on the supplied USD stage.
    """
    from pxr import UsdPhysics

    if isinstance(position, bool) or not isfinite(position) or position != int(position) or not 0 <= position <= 1000:
        raise ValueError("position must be an integer from 0 to 1000")
    if (
        isinstance(force_percent, bool)
        or not isfinite(force_percent)
        or force_percent != int(force_percent)
        or not 20 <= force_percent <= 100
    ):
        raise ValueError("force_percent must be an integer from 20 to 100")

    tool = stage.GetPrimAtPath(GRIPPER)
    drives = [
        UsdPhysics.DriveAPI.Get(stage.GetPrimAtPath(path), "angular")
        for path in MOTORS
    ]
    if not tool or not all(drives):
        raise ValueError("stage does not contain the driven AG-105 model")

    def parameter(name):
        return tool.GetAttribute("ag105:" + name).Get()

    a = parameter("positionQuadratic")
    b = parameter("positionLinear")
    c = parameter("positionOffset")
    opening = (-b + sqrt(b * b + 4 * a * (position - c))) / (2 * a)
    opening = max(parameter("minOpeningMm"), min(parameter("maxOpeningMm"), opening))
    open_x = parameter("openLinkXmm")
    open_y = parameter("openLinkYmm")
    radius = hypot(open_x, open_y)
    lateral = opening / 2 - parameter("pivotXmm") + parameter("padOffsetMm")
    angle = degrees(atan2(open_x, open_y) - asin(lateral / radius))
    leverage_m = sqrt(radius * radius - lateral * lateral) / 1000
    nominal_force = force_percent / 100 * parameter("ratedForcePerJawN")
    torque = nominal_force * leverage_m

    for drive in drives:
        drive.GetMaxForceAttr().Set(torque)
        drive.GetTargetPositionAttr().Set(angle)
    return {
        "position": int(position),
        "opening_mm": opening,
        "force_percent": int(force_percent),
        "nominal_force_per_jaw_n": nominal_force,
        "drive_angle_deg": angle,
        "torque_limit_nm": torque,
    }


def _run_demo():
    import argparse
    import json

    parser = argparse.ArgumentParser(description="Drive the simulated AG-105.")
    parser.add_argument("position", type=int, choices=range(1001), metavar="POSITION")
    parser.add_argument("force_percent", type=int, choices=range(20, 101), metavar="FORCE_PERCENT")
    parser.add_argument("--gpu", type=int, help="Isaac Sim renderer GPU index")
    args = parser.parse_args()

    import numpy as np
    from isaacsim import SimulationApp

    app = SimulationApp({
        "headless": True,
        "active_gpu": args.gpu,
        "multi_gpu": False,
        "anti_aliasing": 0,
        "disable_viewport_updates": True,
    })
    try:
        import omni.physics.tensors
        import omni.timeline
        import omni.usd

        context = omni.usd.get_context()
        if not context.open_stage(str(MODEL)):
            raise RuntimeError(f"could not open {MODEL}")
        stage = context.get_stage()
        result = command_gripper(stage, args.position, args.force_percent)
        timeline = omni.timeline.get_timeline_interface()
        timeline.play()
        for _ in range(260):
            app.update()
        physics = omni.physics.tensors.create_simulation_view("numpy")
        robot = physics.create_articulation_view(f"{ARM}/root_joint")
        paths = robot.link_paths[0]
        poses = robot.get_link_transforms()[0]
        left, right = (poses[paths.index(path), :3] for path in PADS)
        result["simulated_opening_mm"] = round(float(np.linalg.norm(right - left)) * 1000 - 15, 3)
        print(json.dumps(result, indent=2), flush=True)
        timeline.stop()
        app.update()
    except Exception:
        import traceback

        traceback.print_exc()
        raise
    finally:
        app.close()


if __name__ == "__main__":
    _run_demo()
