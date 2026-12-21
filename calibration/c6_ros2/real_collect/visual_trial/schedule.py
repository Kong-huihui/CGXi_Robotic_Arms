"""The existing 2x phase timings, evaluated on demand at 20 Hz."""
from bisect import bisect_right
from functools import lru_cache


# Exclusive frame ends. Holding at a boundary for a bus ACK does not advance i.
PHASES = (
    (20, "settle"), (80, "approach"), (134, "descend"), (249, "close"),
    (273, "grip"), (360, "lift"), (560, "carry"), (626, "lower"),
    (706, "open"), (760, "retreat"), (996, "recover"), (1028, "rest"),
)
ENDS = tuple(end for end, _ in PHASES)
BOUNDARIES = {end - 1 for end, name in PHASES if name in ("descend", "close", "open", "retreat")}
CONTACT, RELEASE = 248, 626


def smooth(i, a, b):
    t = min(1., max(0., (i + 1 - a) / (b - a)))
    return t*t*t*(10 + t*(-15 + 6*t))


class Schedule:
    """No joint array. Only the jaw opening and phase of a requested frame."""
    def __init__(self, curve):
        self.curve = curve
        self.opened = curve.mm(995) * .001
        self.hold = curve.mm(345) * .001
        self.sample = lru_cache(maxsize=3)(self._sample)

    def __len__(self):
        return ENDS[-1]

    def __getitem__(self, i):
        return self.sample(i)

    def _sample(self, i):
        if not 0 <= i < len(self):
            raise IndexError(i)
        phase = PHASES[bisect_right(ENDS, i)][1]
        if i < 80 or i >= 760:
            gap = self.opened
        elif i < 134:
            gap = self.opened + (.120 - self.opened)*smooth(i, 80, 134)
        elif i < 174:
            gap = .120 + (.088 - .120)*smooth(i, 134, 174)
        elif i < 249:
            gap = .088 + (self.hold - .088)*smooth(i, 174, 249)
        elif i < RELEASE:
            gap = self.hold
        elif i < 666:
            gap = self.hold + (.088 - self.hold)*smooth(i, RELEASE, 666)
        elif i < 706:
            gap = .088 + (.120 - .088)*smooth(i, 666, 706)
        else:
            gap = .120 + (self.opened - .120)*smooth(i, 706, 760)
        mm = gap * 1000
        reg = 339 if CONTACT <= i < RELEASE else self.curve.register(mm)
        return dict(phase=phase, gap_mm=mm, reg=reg, issue_ms=(i+1)*50)
