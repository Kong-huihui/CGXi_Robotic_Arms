"""Approximate repulsion geometry for Lula in simulation only."""
import numpy as np


def environment(guard):
    # Cover each local shape with a row of spheres in the nearest moving URDF
    # frame. Sample both extents of the moving jaw. Exact gap is checked by
    # the independent USD swept-volume and per-step feedback checks.
    groups = {}
    for gap in (.00005, .145):
        frames = guard.forward(guard.angles(np.array([[0.]*6+[gap]])))[0]
        for owner, centre, half in zip(guard.owners, guard.centres[0], guard.half[0]):
            if owner == 0 or (owner < 8 and gap > .001):
                continue
            link = min(owner, 6)
            spheres = groups.setdefault(f'G6_link{link}', [])
            t = guard.post[0,link] @ np.linalg.inv(frames[link]) @ frames[owner]
            axis = int(np.argmax(half))
            count = max(1, int(np.ceil(half[axis]/.035)))
            h = half.copy()
            h[axis] /= count
            for i in range(count):
                pt = centre.copy()
                pt[axis] += (2*i + 1 - count)*h[axis]
                spheres.append(dict(center=(t[:3,:3]@pt+t[:3,3]).tolist(),
                                    radius=float(np.linalg.norm(h))))
    table = np.eye(4)
    table[2,3] = guard.table-.05
    return dict(table=(np.linalg.inv(guard.pre[0,0])@table).tolist(),
                spheres=[{name: rows} for name,rows in groups.items()])
