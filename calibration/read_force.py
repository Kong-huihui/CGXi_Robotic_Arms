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


class ForceParameters(ct.Structure):
    _fields_ = [("frame", Vec), ("wrench", Vec), ("limits", Vec), ("limits_len", ct.c_int),
                ("mass", Vec), ("mass_len", ct.c_int), ("damping", Vec), ("damping_len", ct.c_int),
                ("stiffness", Vec), ("stiffness_len", ct.c_int)]


def inspect(sdk, handle):
    status = {}
    for name, call in (("mode", sdk.cr_get_robotMode), ("moving", sdk.cr_get_robotMoveStatus),
                       ("cabinet", sdk.cr_get_controlMode),
                       ("safety_type", sdk.cr_cfg_safety_limit_type_get)):
        value = ct.c_int(-1)
        rc = call(handle, ct.byref(value))
        status[name] = dict(rc=rc, value=None if rc else value.value)
    # Only decode the first SensorMessage of ForceConfig from the supplied SDK.
    config = ct.create_string_buffer(16384)
    sensor = Sensor.from_buffer(config)
    sensor.vendor = sensor.product = sensor.sequence = -1
    rc = sdk.cr_force_cfg_get(handle, ct.byref(config))
    status["config_rc"] = rc
    if not rc:
        status["sensor"] = [sensor.vendor, sensor.product, sensor.sequence]
    params = ForceParameters()
    params.limits_len = -1
    rc = sdk.cr_force_para_get(handle, ct.byref(params))
    status["force_limits_rc"] = rc
    if not rc:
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
