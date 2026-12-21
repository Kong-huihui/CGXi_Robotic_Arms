"""Short stationary feedback test. Only read joints and existing gripper registers."""
import json
import time

from read_pose import sample


def observe(record, read_frame):
    # Keep the vendor library's connection text out of the JSON stream.
    print("\nPOSE_REF=" + json.dumps(record, allow_nan=False), flush=True)
    first = time.monotonic() + .5
    for i in range(40):
        time.sleep(max(0., first + i * .05 - time.monotonic()))
        started = time.monotonic()
        q, grip = read_frame()
        frame = dict(index=i, started=started, received=time.monotonic(), q_deg=q, gripper=grip)
        print("POSE_FRAME=" + json.dumps(frame, allow_nan=False), flush=True)


if __name__ == "__main__":
    sample(observe=observe)
