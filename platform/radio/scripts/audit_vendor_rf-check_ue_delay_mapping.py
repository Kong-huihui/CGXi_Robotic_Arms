"""Validate intended UE-only delay/probe/wrap math, with no RF access."""
import json
from pathlib import Path

F, P, STEP = 1228800, 960, 240
count = 0
result = {}
for delay in (1460, 1473):
    crossings = []
    # Large absolute packet index exercises logical generation beyond32bits.
    for frame in (0, 1, 2, 2_965_600):
        for slot in range(F // P):
            q = frame * (F // P) + slot
            old_offset = slot * P + delay
            if old_offset > F:
                old_offset -= F
            assert old_offset == (q * P + delay) % F
            if old_offset + P > F:
                crossings.append((F - old_offset, old_offset + P - F))
            first = (-old_offset) % STEP
            probes = [first + STEP * k for k in range(P // STEP)]
            assert len(probes) == 4 and 0 <= probes[0] <= probes[-1] < P
            for relative in probes:
                label = q * P + delay + relative
                assert label % F == (old_offset + relative) % F
                assert label % STEP == 0
                # UE writer T%F, reader(t+D)%F: same label transmits at T-D.
                assert label - delay == q * P + relative
            count += 1
    result[str(delay)] = {'crossing_tail_prefix_samples': sorted(set(crossings)),
                           'first_probe_relative': (-delay) % STEP}
assert (123456789 - 1460) - (123456789 - 1473) == 13
output = {'cases': count, 'status': 'passed', 'delay_cases': result,
          'waveform_shift_1460_vs_1473_samples': 13,
          'waveform_shift_us': 13 / 122.88,
          'scope': 'Pure addressing/probe model, not runtime packet-content proof or C compilation'}
Path(__file__).with_name('ue_delay_mapping_result.json').write_text(json.dumps(output, indent=2))
print(json.dumps(output, indent=2))
