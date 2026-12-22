"""C6 robot proxy with optional in-motion wrench sampling."""
from .robolab_proxy import Robot as BaseRobot, NotExecuted, RobotError


class Robot(BaseRobot):
    def find(self, cam=None, text=None, *, camera=None, at=None, points=None, labels=None, box=None):
        """Accept the C6 model's label-first queries as well as the native camera-first API."""
        cameras = ("over_shoulder", "wrist", "beam", "head")
        if camera is not None:
            if cam is not None:
                if cam in cameras or text is not None:
                    raise TypeError("Use robot.find('over_shoulder', 'gray tray') with one camera")
                text = cam
            cam = camera
        elif isinstance(cam, str) and cam not in cameras:
            if text in cameras:
                cam, text = text, cam
            elif text is None and at is None and points is None and box is None:
                cam, text = "over_shoulder", cam
        return super().find(cam, text, at=at, points=points, labels=labels, box=box)

    def measure(self, target, *, cams="auto", view=None):
        if view is not None:
            if cams != "auto":
                raise TypeError("Use robot.measure(target, cams=['over_shoulder']) with one selector")
            cams = view
        return super().measure(target, cams=cams)

    def place_block(self, source_z, support_z, transit_z=None, *, dry_run=False):
        """Lower a centered cube, confirm support, release and retreat vertically."""
        return self._call("place_block", (source_z, support_z, transit_z), dict(dry_run=dry_run))

    def release_block(self, transit_z):
        """Ease open, lift to an absolute height in metres, then open fully."""
        return self._call("release_block", (transit_z,), {})

    def lower_to_support(self, source_z, support_z, *, force_delta=2.5, dry_run=False):
        """Lower a level rigid object vertically using its post-close height. Keeps the jaws closed."""
        return self._call("lower_to_support", (source_z, support_z),
                          dict(force_delta=force_delta, dry_run=dry_run))

    def goto(self, xyz=None, *, by=None, pitch=None, yaw=None, roll=None, grip=None,
             speed=None, dry_run=False, force_delta=None):
        """Move, optionally ending the requested approach at a measured wrench change."""
        return self._call("goto", (xyz,), dict(by=by, pitch=pitch, yaw=yaw, roll=roll,
                                               grip=grip, speed=speed, dry_run=dry_run,
                                               force_delta=force_delta))
