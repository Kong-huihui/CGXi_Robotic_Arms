"""Direct trials only. All lengths in mm and both angles in degrees."""
import math

# Existing supine trials, ordered as head, pitch, head offset, height.
# Keep the lower right-hand grasp explicit. Angle alone doesn't determine it.
PROFILES = {
    "up-left": ("left", 24, 14, 11),
    "up-right": ("right", 30, 30, 11),
    "up-right-low": ("right", 30, 28, 8),
}


def settings(profile, edge_deg):
    if not math.isfinite(edge_deg) or abs(edge_deg) > 15:
        raise ValueError("angle relative to the front table edge must be within ±15°")
    head, pitch, offset, height = PROFILES[profile]
    return dict(face="up", head=head, edge_deg=edge_deg, pitch=pitch,
                offset_mm=offset, height_mm=height)
