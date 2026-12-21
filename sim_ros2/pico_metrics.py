"""Display-only pose comparison in the workcell frame, per grip."""
import numpy as np
from scipy.spatial.transform import Rotation


def comparison(anchor, hand, target, actual, stamp):
    ref, origin, attitude, basis = anchor
    pos, rot = target
    measured, orientation = actual[:2]
    raw_rotation = Rotation.from_quat(hand[3:]) * Rotation.from_quat(ref[3:]).inv()
    return dict(
        grip_id=stamp,
        raw_mm=(1000 * (basis @ np.subtract(hand[:3], ref[:3]))).tolist(),
        raw_deg=(basis @ raw_rotation.as_rotvec(degrees=True)).tolist(),
        target_mm=(1000 * (pos-origin)).tolist(),
        target_deg=(rot * attitude.inv()).as_rotvec(degrees=True).tolist(),
        actual_mm=(1000 * (measured-origin)).tolist(),
        actual_deg=(orientation * attitude.inv()).as_rotvec(degrees=True).tolist(),
        distance_mm=float(1000*np.linalg.norm(pos-measured)),
        error_deg=float(np.degrees((rot * orientation.inv()).magnitude())))
