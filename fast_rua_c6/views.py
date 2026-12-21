"""Project USD rasterizer interface, independent of scene and task annotations."""
import os
from pathlib import Path
import subprocess

import numpy as np
from scipy.spatial.transform import Rotation

ASSETS = Path(__file__).resolve().parents[1]/".isaacsim-local/check/duo.fDMXwInr"


def calibration(face):
    with np.load(ASSETS/f"{face}.npz") as info:
        return {key: info[key] for key in ("beam","wrist","links")}


cache = {face: calibration(face) for face in ("up","down")}


def draw(face):
    assert face in cache
    return subprocess.Popen(["stdbuf","-o0","./draw",f"{face}.bin"], cwd=ASSETS,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        env=dict(os.environ, __GL_SHADER_DISK_CACHE="0",
                 __EGL_VENDOR_LIBRARY_FILENAMES="/usr/share/glvnd/egl_vendor.d/10_nvidia.json"))


def matrices(face, arms, plush, compression, expansion):
    """Pack 267 floats for draw.cpp as in the project's dual RGB renderer."""
    state = np.concatenate([arms,plush[:,None]], axis=1)
    n = len(state)
    frames = np.tile(np.eye(4), (n,14,1,1))
    frames[:,:13,:3,3] = state[:,:,:3]
    frames[:,:13,:3,:3] = Rotation.from_quat(
        state[:,:,3:].reshape(-1,4)).as_matrix().reshape(n,13,3,3)
    pair = np.stack([np.broadcast_to(cache[face]["beam"],(n,4,4)),
                     frames[:,6] @ cache[face]["wrist"]], axis=1)
    packet = np.c_[frames.reshape(n,-1), np.linalg.inv(pair).reshape(n,-1),
                   np.maximum(compression,0), expansion, pair[:,:,:3,3].reshape(n,6)].astype("f")
    assert packet.shape == (n,267) and np.isfinite(packet).all()
    return packet
