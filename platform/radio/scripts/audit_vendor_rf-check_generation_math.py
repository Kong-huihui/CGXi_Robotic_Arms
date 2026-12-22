"""Independent boundary model for diagnostic probe placement, no RF/remote access.

This checks arithmetic only. It does not compile the C header or validate atomics,
instrumentation overhead, actual driver timing, or RF signal correctness.
"""
import random

FRAME, STEP, PACKET = 1228800, 256, 2048

def header_model(offset, count, timestamp):
    first = (STEP - offset % STEP) % STEP
    return {
        ((offset + rel) % FRAME) // STEP: timestamp + rel + 1
        for rel in range(first, count, STEP)
    }

def independent_reference(offset, count, timestamp):
    # Consider every fixed physical probe. A sample belongs to the circular
    # write iff its forward distance from the destination start is < count.
    result = {}
    for physical in range(0, FRAME, STEP):
        forward = (physical - offset) % FRAME
        if forward < count:
            result[physical // STEP] = timestamp + forward + 1
    return result

rng = random.Random(20261113)
offsets = [0, 1, 255, 256, 257, FRAME - 257, FRAME - 256, FRAME - 1, FRAME]
counts = [0, 1, 255, 256, 257, 2047, 2048, 61440, FRAME - 1, FRAME]
cases = [(o, n) for o in offsets for n in counts]
cases += [(rng.randrange(FRAME + 1), rng.randrange(FRAME + 1)) for _ in range(1000)]
for offset, count in cases:
    timestamp = 1000000000000 + rng.randrange(FRAME)
    assert header_model(offset, count, timestamp) == independent_reference(offset, count, timestamp)

# Deliberate wrong ring address stays observable: the absolute tag value is
# associated with actual destination, not silently relocated by timestamp.
assert header_model(256, PACKET, 0)[1] == 1
assert header_model(256, PACKET, 0)[1] != 257

# Sequential arbitrary blocks crossing a frame populate the correct time tags.
tags = {}
position = 0
while position < 3 * FRAME:
    count = min(rng.randrange(1, 100000), 3 * FRAME - position)
    tags.update(header_model(position % FRAME, count, position))
    position += count
for packet_start in range(2 * FRAME, 3 * FRAME, PACKET):
    base = (packet_start % FRAME) // STEP
    for probe in range(PACKET // STEP):
        assert tags[(base + probe) % (FRAME // STEP)] == packet_start + probe * STEP + 1

# Actual gNB delay is assigned to 93 after startup's initial zero print.
# Timestamp-tag payload must therefore be compared with packet time + 93.
tags = {}
position = 0
delay = 93
while position < 3 * FRAME:
    count = min(rng.randrange(1, 100000), 3 * FRAME - position)
    tags.update(header_model((position - delay) % FRAME, count, position))
    position += count
for packet_start in range(2 * FRAME, 3 * FRAME, PACKET):
    base = (packet_start % FRAME) // STEP
    for probe in range(PACKET // STEP):
        actual = tags[(base + probe) % (FRAME // STEP)]
        expected = packet_start + delay + probe * STEP + 1
        assert actual == expected
        assert actual - (packet_start + probe * STEP + 1) == 93
print(f"PASS: {len(cases)} independent circular-coverage cases, deliberate misaddress, and 3-frame arbitrary block sequence")
print("PASS: real gNB delay 93 correctly classifies fresh; old zero-delay expectation produces +93 future")
print("Arithmetic model only; C build, runtime concurrency, and RF validation remain separate.")
