"""Write a deterministic two-grip PICO recording to standard output."""
import json
import math

for i in range(241):
    t = 1_000_000_000 + round(i*1e9/60)
    u = (i%120)/60.
    phase = .5-.5*math.cos(math.pi*min(1.,max(0.,u-.35)))
    z = math.radians(4)*phase
    x = .022*phase if i<120 else -.022*phase
    pose = [x, .016*phase, -.02*phase, 0., math.sin(z), 0., math.cos(z)]
    print(json.dumps([t,t,True,float(.2<=u<1.7),1.,pose]))
