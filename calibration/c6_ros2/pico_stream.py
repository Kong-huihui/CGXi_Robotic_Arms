"""C6 path ABI. No SDK loading, handles, replay or motion side effects."""
import ctypes as ct
from enum import IntEnum

from read_pose import Vec
from trial import vector


class PathAction(IntEnum):
    """cr_path_action runControl per cgx_driver/robotapi.h:1915."""
    STOP = 0
    START = 1
    PAUSE = 2


class PathPoint(ct.Structure):
    _fields_ = [("pose", Vec), ("jointpos", Vec)]


class PathPara(ct.Structure):
    _fields_ = [("index", ct.c_int), ("moveType", ct.c_int)]


class PathData(ct.Structure):
    _fields_ = [("pathPoints", ct.POINTER(PathPoint)), ("pathPointsNum", ct.c_int),
                ("moveTime", ct.c_int)]


class PathDownloadData(ct.Structure):
    _fields_ = [("pathData", PathData), ("pathPara", PathPara)]


class PathRunMsg(ct.Structure):
    _fields_ = [("pathrunstatus", ct.c_int), ("pointIndex", ct.c_int)]


def packet(index, joints, flange):
    """One joint target and its calibrated base-frame flange pose."""
    if type(index) is not int or not 0 <= index <= 9:
        raise ValueError("invalid download index")
    point = PathPoint()
    point.jointpos[:] = vector(joints)
    point.pose[:] = vector(flange)
    # The working online stream uses moveTime=2 even though the C header says
    # this field takes effect only for moveType=1. RPC pacing remains 20 Hz.
    return PathDownloadData(PathData(ct.pointer(point), 1, 2), PathPara(index, 0))
