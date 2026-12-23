"""Time law for a single vertical, force-monitored placement. SI units."""
import numpy as np


SLOW_DISTANCE = .020
RAMP_TIME = 1.
MAX_SEARCH = .005  # Depth agreement and fallback for uncalibrated objects.
SEARCH_SPEED = .002


def min_jerk(u):
    return u**3 * (10 - 15*u + 6*u*u)


def seating_step(distance, approach_speed, seat_speed, period, count, search=0.):
    """First one-based arm command in the slow finish, excluding the stream seed."""
    _, progress = placement_profile(distance, approach_speed, seat_speed, period, search)
    travel = distance * progress(np.arange(1, count+1) / count)
    if np.max(np.diff(travel, prepend=0.)) <= seat_speed * period + 1e-12:
        return 1
    # Include the step entering the window. The approach pulse has already
    # ended by this step, even when the joint planner stretches the timing.
    return 1 + int(np.searchsorted(travel, distance - search - SLOW_DISTANCE))


def placement_profile(distance, approach_speed, seat_speed, period, search=0.):
    """The probe is a slow suffix of an already bounded vertical path."""
    if not (0 <= search <= distance and 0 < distance < np.inf):
        raise ValueError("invalid placement search interval")
    probe = min(SEARCH_SPEED, seat_speed) if search else 0.
    # Leave room for the final braking ramp and the sample entering the search.
    tail = max(search + probe * period, .5 * probe * RAMP_TIME)
    # Short approach: reduce the cruise peak so both ramps fit. Only a
    # start already very near the search window needs probe speed throughout.
    if probe:
        seat_speed = min(seat_speed, (distance - tail) / RAMP_TIME - .5 * probe)
    if seat_speed <= probe or distance <= seat_speed * RAMP_TIME:
        return 1.875 * distance / (probe or seat_speed), min_jerk

    # Start with a slow cruise with smooth acceleration and braking. Superimpose
    # a minimum-jerk displacement that finishes before the last SLOW_DISTANCE.
    # Its peak speed is 1.875 * extra / fast_time. Both velocity and acceleration
    # of that extra component vanish at the join, so there is no intermediate stop.
    # Finish the pulse one slow sample early. Even the step straddling the
    # boundary then lies fully within the slow part of the trajectory.
    fast_length = distance - search - (SLOW_DISTANCE + seat_speed*period) + .5 * seat_speed * RAMP_TIME
    fast_time = max(RAMP_TIME, fast_length / (seat_speed + (approach_speed-seat_speed)/1.875))
    extra = max(0., fast_length - seat_speed * fast_time)
    # The two smooth decelerations blend 10 -> 2 -> 0 mm/s without stopping
    # to re-tare at the nominal seat. With no extension this is the old ramp.
    brake = (distance - extra - tail - .5 * probe * RAMP_TIME) / seat_speed
    final = brake + .5 * RAMP_TIME + tail / probe if probe else brake
    duration = final + RAMP_TIME

    def ramp(t):
        # Integral of a cubic smoothstep from speed zero to unit speed.
        u = np.clip(t / RAMP_TIME, 0., 1.)
        return RAMP_TIME * u**3 * (1 - .5*u) + np.maximum(0., t - RAMP_TIME)

    def progress(u):
        t = duration * u
        cruise = seat_speed * (ramp(t) - ramp(t - brake))
        if probe:
            cruise += probe * (ramp(t - brake) - ramp(t - final))
        return (cruise + extra * min_jerk(np.minimum(t / fast_time, 1.))) / distance

    return duration, progress
