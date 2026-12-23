"""Stationary C6 inspection. Read controller status and force channels without zeroing or enabling."""
import ctypes as ct
import json
import math
import time

from read_pose import Vec, sample


class ForceData(ct.Structure):
    _fields_ = [("raw", Vec), ("control", Vec), ("mode", ct.c_int)]


class Sensor(ct.Structure):
    _fields_ = [("vendor", ct.c_int), ("product", ct.c_int), ("sequence", ct.c_int)]


class ForceTCP(ct.Structure):
    _fields_ = [("name", ct.c_char * 20), ("id", ct.c_int), ("offset", Vec)]


class ForcePayload(ct.Structure):
    _fields_ = [("name", ct.c_char * 20), ("id", ct.c_int), ("mass", ct.c_double),
                ("center", ct.c_double * 3)]


class MotionPayload(ct.Structure):
    _fields_ = [("name", ct.c_char * 20), ("mass", ct.c_double), ("center", ct.c_double * 3)]


class ForceTools(ct.Structure):
    _fields_ = [("tcp", ct.c_char * 20), ("payload", ct.c_char * 20),
                ("tcps", ForceTCP * 20), ("tcp_count", ct.c_int),
                ("payloads", ForcePayload * 20), ("payload_count", ct.c_int)]


class ForceConfig(ct.Structure):
    _fields_ = [("sensor", Sensor), ("tools", ForceTools), ("communication", ct.c_int * 3)]


class ForceParameters(ct.Structure):
    _fields_ = [("frame", Vec), ("wrench", Vec), ("limits", Vec), ("limits_len", ct.c_int),
                ("mass", Vec), ("mass_len", ct.c_int), ("damping", Vec), ("damping_len", ct.c_int),
                ("stiffness", Vec), ("stiffness_len", ct.c_int)]


UNREAD_NAME = b"\xff"


def tool_selection(tools):
    """Only match explicit, unique active names. An empty name is ambiguous."""
    def selected(items, count, name):
        if not name or name == UNREAD_NAME or not 0 <= count <= len(items):
            return None
        matches = [v for v in items[:count] if v.name == name]
        return matches[0] if len(matches) == 1 else None

    def label(name):
        return None if name == UNREAD_NAME else name.decode(errors="replace")

    tcp = selected(tools.tcps, tools.tcp_count, tools.tcp)
    load = selected(tools.payloads, tools.payload_count, tools.payload)
    return dict(tcp_name=label(tools.tcp), tcp_count=tools.tcp_count,
                tcp_offset=list(tcp.offset) if tcp is not None else None,
                payload_name=label(tools.payload), payload_count=tools.payload_count,
                mass=load.mass if load is not None else None,
                center=list(load.center) if load is not None else None)


def inspect(sdk, handle):
    from c6_ros2.feedback import Version

    status = {}
    version = ct.create_string_buffer(256)
    versions = (Version * 11)()
    if not sdk.cr_get_sdk_version(version):
        status["sdk"] = version.value.decode(errors="replace")
    if not sdk.cr_get_sysVersion(handle, ct.byref(versions)):
        status["firmware"] = versions[1].number.decode(errors="replace")
        status["bugfix"] = versions[1].bugfix
    for name, call in (("mode", sdk.cr_get_robotMode), ("moving", sdk.cr_get_robotMoveStatus),
                       ("cabinet", sdk.cr_get_controlMode),
                       ("safety_type", sdk.cr_cfg_safety_limit_type_get)):
        value = ct.c_int(-1)
        rc = call(handle, ct.byref(value))
        status[name] = dict(rc=rc, value=None if rc else value.value)
    motion = MotionPayload()
    status["motion_payload_rc"] = sdk.cr_get_currentPayloadmsg(handle, ct.byref(motion))
    if not status["motion_payload_rc"]:
        status["motion_payload"] = dict(name=motion.name.decode(errors="replace"),
                                        kg=motion.mass, center_mm=list(motion.center))
    config = ct.create_string_buffer(16384)
    cfg = ForceConfig.from_buffer(config)
    # v2.20c can leave the output name untouched even when the getter succeeds.
    cfg.tools.tcp = cfg.tools.payload = UNREAD_NAME
    cfg.tools.tcp_count = cfg.tools.payload_count = -1
    sensor = cfg.sensor
    sensor.vendor = sensor.product = sensor.sequence = -1
    rc = sdk.cr_force_cfg_get(handle, ct.byref(config))
    status["config_rc"] = rc
    if not rc:
        status["sensor"] = [sensor.vendor, sensor.product, sensor.sequence]
        status["force_tools"] = tool_selection(cfg.tools)
    params = ForceParameters()
    params.limits_len = params.mass_len = params.damping_len = params.stiffness_len = -1
    rc = sdk.cr_force_para_get(handle, ct.byref(params))
    status["force_limits_rc"] = rc
    if not rc:
        status["force_frame"] = list(params.frame)
        status["force_setpoint"] = list(params.wrench)
        for key in ("mass", "damping", "stiffness"):
            length = getattr(params, key + "_len")
            status["virtual_" + key + "_len"] = length
            status["virtual_" + key] = getattr(params, key)[:length] if length in (1, 6) else None
        status["force_limits_len"] = params.limits_len
        if params.limits_len == 6:
            status["force_limits"] = list(params.limits)
    rows = []
    for _ in range(21):
        data = ForceData()
        t = time.monotonic()
        rc = sdk.cr_force_data_get(handle, ct.byref(data))
        elapsed = time.monotonic() - t
        row = dict(t=t, duration=elapsed, rc=rc)
        if not rc and all(math.isfinite(v) for v in [*data.raw, *data.control]):
            row.update(raw=list(data.raw), control=list(data.control), mode=data.mode)
        rows.append(row)
        if rc:
            break
        time.sleep(max(0., .05 - elapsed))
    status["wrench"] = rows
    end = Vec()
    if not sdk.cr_get_jointActualPos(handle, end):
        status["end_q_deg"] = list(end)
    return status


if __name__ == "__main__":
    print("CGXI_FORCE="+json.dumps(sample(inspect), allow_nan=False), flush=True)
