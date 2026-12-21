"""C6 read path. Never enable, change mode, initialize the tool or write registers."""
import ctypes as ct
import math
import time

from read_pose import Vec, check, gripper_bus, gripper_reader, gripper_wiring


class State(ct.Structure):
    # RobotStateData in robot_arm_control/include/cgx_driver/basestruct.h
    _fields_ = [("tcp", Vec), ("q", Vec), ("mode", ct.c_int), ("moving", ct.c_int),
                ("speed", ct.c_uint), ("digital_outputs", ct.c_int * 8)]


class Version(ct.Structure):
    _fields_ = [("device", ct.c_char * 50), ("number", ct.c_char * 50),
                ("bugfix", ct.c_int), ("build", ct.c_longlong),
                ("hardware", ct.c_char * 50), ("boot", ct.c_char * 50)]


class Feedback:
    def __init__(self, sdk, handle, *, trial=False):
        self.sdk, self.handle = sdk, handle
        self._pending = None
        self.grip = gripper_reader(sdk, handle, require_closed_target=trial)
        name = ct.create_string_buffer(256)
        check(sdk.cr_sys_robotModel_get, handle, name, len(name))
        self.model = name.value.decode()
        if self.model != "C6":
            raise ValueError("not a C6")
        version = ct.create_string_buffer(256)
        check(sdk.cr_get_sdk_version, version)
        versions = (Version * 11)()
        check(sdk.cr_get_sysVersion, handle, ct.byref(versions))
        self.versions = dict(sdk=version.value.decode(), controller=versions[1].device.decode(),
                             firmware=versions[1].number.decode(), bugfix=versions[1].bugfix)

    def status(self):
        sdk, handle = self.sdk, self.handle
        info = {"model": self.model}
        for key, call in (("cabinet", sdk.cr_get_controlMode), ("mode", sdk.cr_get_robotMode),
                          ("moving", sdk.cr_get_robotMoveStatus), ("speed", sdk.cr_get_robotSpeedPercent),
                          ("lua", sdk.cr_get_lua_scriptstatus), ("queue", sdk.cr_move_cache_num_get)):
            n = ct.c_int(-1)
            check(call, handle, ct.byref(n))
            info[key] = n.value
        info["wiring"] = gripper_wiring(sdk, handle)
        info["bus"] = gripper_bus(sdk, handle)
        info["limits"] = []
        for mode in (1, 2):
            values = []
            for j in range(6):
                limit = (ct.c_double * 3)()
                check(sdk.cr_cfg_safety_joint_limit_get, handle, mode, j, limit)
                values.append(list(limit))
            info["limits"].append(values)
        return info

    def state(self):
        data = State()
        check(self.sdk.cr_get_robotStateData, self.handle, ct.byref(data))
        if not all(map(math.isfinite, [*data.tcp, *data.q])) or data.moving not in (0, 1):
            raise ValueError("invalid cabinet feedback")
        return dict(q_deg=list(data.q), tcp_mm_deg=list(data.tcp), mode=data.mode,
                    moving=data.moving, speed=data.speed)

    def sample_bus(self):
        """Single-use configuration sample, taken just ahead of the submission tick."""
        if self._pending is not None:
            raise ValueError("pending configuration has not been consumed")
        started = time.monotonic()
        bus = gripper_bus(self.sdk, self.handle)
        self._pending = dict(bus=bus, bus_requested=started, bus_received=time.monotonic())

    def read(self, *, watch_bus=False):
        pending, self._pending = self._pending, None
        row = self.state()
        row["gripper"] = self.grip()
        if watch_bus:
            if pending is None:
                row["bus"] = gripper_bus(self.sdk, self.handle)
            else:
                row.update(pending)
        else:
            if pending is not None:
                raise ValueError("unexpected pending RS485 configuration")
            target = Vec()
            check(self.sdk.cr_get_jointTargetPos, self.handle, target)
            if not all(map(math.isfinite, target)):
                raise ValueError("invalid controller target")
            row["target_deg"] = list(target)
        return row
