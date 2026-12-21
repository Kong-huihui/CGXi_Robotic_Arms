"""Directional manipulability regularization for recorded C6 simulation inputs."""
import numpy as np

# Metres per radian, the same angular scale as the diagnostic plots.
LENGTH = 0.20
ONSET = 0.085
GAIN = 0.95


def scaled(jac):
    j = jac.copy()
    j[3:] *= LENGTH
    return j


def adjust(kin, tip, q, proposed):
    """Damp the least effective joint direction when it reduces manipulability.

    Input and output are radians. The slope uses a centred difference of J,
    with singular vectors fixed. The product of slope and projection is
    invariant to SVD sign changes. No displacement is added at rest.
    """
    u, s, vt = np.linalg.svd(scaled(kin.jacobian(q, tip)))
    if s[-1] >= ONSET:
        return proposed
    weak = vt[-1]
    delta = proposed - q
    along = weak @ delta
    # Smooth the onset. Fade out when the weakest direction is ambiguous.
    x = 1. - s[-1] / ONSET
    weight = GAIN * x*x*(3.-2.*x) * min(1., (s[-2]-s[-1])/.008)
    eps = 1e-5
    dj = scaled(kin.jacobian(q+eps*weak, tip) - kin.jacobian(q-eps*weak, tip))
    slope = u[:, -1] @ dj @ weak / (2.*eps)
    weight *= np.clip(-slope*np.sign(along)/.012, 0., 1.)
    # Emphasize joint modes shared by base and wrist. Only remove a component
    # that contributes to the requested J1 step, never drive J1 in reverse.
    weight *= 2.*abs(weak[0]*weak[4])
    base = weak[0]*along
    weight *= np.clip(delta[0]*base/(base**2 + 1e-10), 0., 1.)
    return proposed - weight*along*weak
