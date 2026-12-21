"""ACT timing shared by the local inference, replay and C6 processes."""
import math

CHUNK = 40
LIMIT = 1000
PROFILE = "act_temporal_109"


class Endpoint:
    """Latch the first prediction in the end head's existing 20-step horizon."""
    def __init__(self):
        self.stop = LIMIT
        self.predicted_end = None

    def observe(self, step, remaining):
        if not math.isfinite(remaining) or not 0 <= step < self.stop:
            raise ValueError("invalid ACT endpoint")
        if self.predicted_end is None and remaining <= 20:
            end = step + max(1, round(remaining))
            if end <= LIMIT:
                self.predicted_end = self.stop = end
