"""Read one stationary Teach pose from the right C6. No command channel."""
from contextlib import contextmanager
import ctypes as ct
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
from statistics import median
import time


ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / "ROS2-humble-v1.3b/v1.3b/cgx_ros/src/robot_arm_control"
IP = "192.168.6.7"
Vec = ct.c_double * 6
Dh = ct.c_double * 100


class Tool(ct.Structure):
    _fields_ = [("name", ct.c_char * 20), ("offset", Vec)]


def check(func, *args):
    code = func(*args)
    if code:
        raise RuntimeError(f"{func.__name__} returned {code}")


@contextmanager
def connection():
    # Reuse the supplied read-only publisher's connection settings without logging them.
    source = (DRIVER / "src/joint_state_publisher.cpp").read_text()
    cfg = re.search(r'cr_create_robot\(&robotHandle, "[^"]+", (\d+), "([^"]+)"', source)
    if cfg is None:
        raise RuntimeError("Could not read vendor connection settings")
    password = os.environ.get("CGXI_PASSWORD") or cfg[2]
    sdk = ct.CDLL(str(DRIVER / "lib/libcr_sdk.so"))
    handle = ct.c_int()
    check(sdk.cr_create_robot, ct.byref(handle), IP.encode(), int(cfg[1]), password.encode())
    try:
        yield sdk, handle
    finally:
        check(sdk.cr_destroy_robot, handle)


# SerialType in basestruct.h. The old tool profile also mapped 100..102.
# The field wiring is fixed. Never fall back to the tool port.
TOOL_RS485 = 0
CABINET_RS485_1 = 1
CABINET_RS485_2 = 2
INPUT_MAP = [[2, 0x0202, 1, 100], [2, 0x0200, 1, 101], [2, 0x0201, 1, 102]]
POSITION_MAP = [3, 0x0103, 1, 103]


class SerialSettings(ct.Structure):
    _fields_ = [("baudRate", ct.c_int), ("parity", ct.c_int), ("dataBits", ct.c_int),
                ("stopBits", ct.c_double), ("retryNumber", ct.c_int), ("timeout", ct.c_int),
                ("serialCommType", ct.c_int), ("modbusSlaveNo", ct.c_int)]


def _bus(sdk, handle, port):
    raw = (ct.c_int * 9)(*([-1]*9))
    check(sdk.cr_cfg_comm_modbus_slave_get, handle, port, 0, raw)
    return dict(port=port, slave=raw[1], scan_ms=raw[6], operate=raw[7], auto_connect=raw[8])


def gripper_bus(sdk, handle):
    return _bus(sdk, handle, CABINET_RS485_1)


def gripper_wiring(sdk, handle):
    """Read and verify the field wiring without connecting a slave or writing registers."""
    def count(query, *args):
        value = ct.c_int(-1)
        check(query, handle, *args, ct.byref(value))
        return value.value

    counts = [count(sdk.cr_cfg_comm_modbus_slave_count, port)
              for port in (TOOL_RS485, CABINET_RS485_1, CABINET_RS485_2)]
    if counts not in ([0, 1, 0], [1, 1, 0]):
        raise ValueError(f"RS485 slave configuration changed: {counts}")

    serial = SerialSettings()
    check(sdk.cr_cfg_comm_serial_setting_get, handle, CABINET_RS485_1, ct.byref(serial))
    if (serial.serialCommType, serial.baudRate, serial.dataBits, serial.parity,
            serial.stopBits, serial.modbusSlaveNo) != (1, 10, 8, 0, 1., 1):
        raise ValueError("expected cabinet RS485-1 Modbus RTU 115200 8N1 slave 1")

    def mappings(port, expected):
        n = count(sdk.cr_cfg_comm_modbus_addr_map_count, port, 0)
        if n != len(expected):
            raise ValueError(f"RS485 port {port}: unexpected mapping count")
        rows = []
        for i in range(n):
            entry = (ct.c_int * 5)(*([-1]*5))
            check(sdk.cr_cfg_comm_modbus_addr_map_get, handle, port, 0, i, entry)
            rows.append(list(entry[:4]))
        if rows != expected:
            raise ValueError(f"RS485 port {port}: register mapping changed")
        return rows

    # The empty, unused tool profile may also have been deleted entirely.
    # Do not query nonexistent slave 0. Still verify every cabinet mapping.
    if counts[TOOL_RS485] == 0:
        return dict(slave_counts=counts, protocol="Modbus RTU", baud=115200, framing="8N1",
                    inactive_tool=None, tool_map=[],
                    cabinet_map=mappings(CABINET_RS485_1, INPUT_MAP+[POSITION_MAP]))
    other = _bus(sdk, handle, TOOL_RS485)
    if other["operate"] != 1 or other["auto_connect"] != 0 or other["slave"] != 1:
        raise ValueError("conflicting tool RS485 mapping into registers 100..102")
    # 12/19: the unused tool channel was changed to an empty 5 ms profile.
    # The cabinet channel remains the sole source of the AG-105 registers.
    tool_profiles = {100: INPUT_MAP, 5: []}
    if other["scan_ms"] not in tool_profiles:
        raise ValueError("unrecognized inactive tool RS485 profile")
    return dict(slave_counts=counts, protocol="Modbus RTU", baud=115200, framing="8N1",
                inactive_tool=other, tool_map=mappings(TOOL_RS485, tool_profiles[other["scan_ms"]]),
                cabinet_map=mappings(CABINET_RS485_1, INPUT_MAP+[POSITION_MAP]))


def gripper_reader(sdk, handle, *, require_closed_target=False):
    gripper_wiring(sdk, handle)

    def gripper():
        # 103 is the cabinet's outgoing position register. Read its shadow only.
        count = 4 if require_closed_target else 3
        data = (ct.c_int * count)(*([-1]*count))
        check(sdk.cr_get_int16RegValue, handle, 100, count, data)
        if require_closed_target and data[3] != 0:
            raise ValueError("cabinet jaw position command changed or missing")
        return dict(zip(("0x0202", "0x0200", "0x0201"), data))
    return gripper


def sample(extra_readings=None, *, observe=None):
    with connection() as (sdk, handle):
        return capture(sdk, handle, extra_readings, observe=observe)


def capture(sdk, handle, extra_readings=None, *, observe=None):
    tool = Tool()
    check(sdk.cr_get_currentTCPmsg, handle, ct.byref(tool))
    dh, nominal = Dh(), Dh()
    check(sdk.cr_get_DhParmeter, handle, dh)
    check(sdk.cr_get_stdDhParmeter, handle, nominal)
    rows = []
    gripper = gripper_reader(sdk, handle)
    bus_start = gripper_bus(sdk, handle)
    grip_start = gripper()
    start = time.monotonic()
    stamp = datetime.now(timezone.utc).astimezone().isoformat()
    observed = Vec()
    for i in range(11):
        time.sleep(max(0, start + 0.05*i - time.monotonic()))
        now = time.monotonic()
        q = Vec()
        check(sdk.cr_get_jointActualPos, handle, q)
        if not all(math.isfinite(x) for x in q):
            raise ValueError("invalid joint reading")
        rows.append(dict(t_s=now-start, received_s=time.monotonic()-start, q_deg=list(q)))
        if i == 5:
            check(sdk.cr_get_AssignTCP_Pose, handle, Vec(), observed)
    axes = list(zip(*(r["q_deg"] for r in rows)))
    span = [max(a)-min(a) for a in axes]
    if max(span) > 0.02:
        raise ValueError(f"Pose changed during capture, ranges (deg): {span}")
    grip_end = gripper()
    q = Vec(*(median(a) for a in axes))
    flange = Vec()
    check(sdk.cr_kineForward, handle, q, flange)
    # Use the SDK's local pose composition instead of assuming an Euler convention.
    axes_xyz = []
    for k in range(3):
        offset, end = Vec(), Vec()
        offset[k] = 100
        check(sdk.cr_poseTrans, flange, offset, end)
        axes_xyz.append([(end[i]-flange[i])/100 for i in range(3)])
    if (not all(map(math.isfinite, [*flange, *observed, *tool.offset, *dh[:30]]))
            or math.dist(observed[:3], flange[:3]) > 0.5):
        raise ValueError("Actual flange position disagrees with stationary FK")
    result = dict(ip=IP, time=stamp, arm="Right", samples=rows, q_deg=list(q),
                span_deg=span, tool=tool.name.decode(errors="replace"), offset=list(tool.offset),
                gripper=[grip_start, grip_end], gripper_bus=[bus_start, gripper_bus(sdk, handle)],
                dh=list(dh)[:30], nominal_dh=list(nominal)[:30], flange_mm_deg=list(flange),
                observed_mm_deg=list(observed), flange_axes_xyz=axes_xyz)
    if extra_readings is not None:
        result["diagnostics"] = extra_readings(sdk, handle)
    if observe is not None:
        # Restrict observers to read-only samples from this same connection.
        def read_frame():
            joints = Vec()
            check(sdk.cr_get_jointActualPos, handle, joints)
            return list(joints), gripper()
        observe(result, read_frame)
    return result


if __name__ == "__main__":
    print("CGXI_SAMPLE="+json.dumps(sample(), allow_nan=False), flush=True)
