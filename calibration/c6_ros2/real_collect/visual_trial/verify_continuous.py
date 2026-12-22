"""Offline checks of the warm preview against local saved dual-camera inputs."""
import argparse
import os
from pathlib import Path
import time

import numpy as np

from continuous import planner
from placement import Placement, Zone, saved
from prepare import CHECK, new_job, write


def verify(reference):
    zone = Zone.calibrate(reference)
    job = new_job()
    empty, left, again, right, tilted = [
        saved(path) for path in (reference, CHECK/'trial.q0184or0',
                                  CHECK/'trial.4n76qnxl',CHECK/'live_start.uYUqjT9w',
                                  CHECK/'vision.BPyOlMrM')]
    assert zone.observe(*empty) is None
    try:
        zone.observe(*tilted)
    except ValueError as exc:
        assert '15°' in str(exc), exc
    else:
        raise AssertionError('out-of-range view accepted')
    # Distinct arrival numbers model windows. Reuse a still to test duplicate
    # suppression, then switch sides, then return to the original pose.
    tracker = Placement()
    results = []
    with planner(job,reference) as solve:
        for i,frame in enumerate([empty,left,again,left,empty,right,left,right,right,empty,left,again]):
            t = time.monotonic()
            site = zone.observe(*frame)
            new = tracker.update((i,i+2),site,lambda s:solve(s,frame[3]))
            duration = round(1000*(time.monotonic()-t),2)
            if i not in (2,3,8,11):
                assert tracker.plan is None
            if i in (2,8,11):
                assert new and new.get('anchors')==13, new
                results.append(dict(index=i,site=site,plan=new,compute_ms=duration))
            else:
                assert new is None
        try:
            tracker.update((11,13),site,lambda s:None)
        except ValueError:
            assert tracker.plan is None
        else:
            raise AssertionError('stale frame accepted')
    assert results[0]['plan']['pick_mm']==results[-1]['plan']['pick_mm']
    assert results[0]['plan']['pick_mm']!=results[1]['plan']['pick_mm']
    assert not any((job/k).exists() for k in
                   ('move','token','verified','live-scan.json','plan/direct.json','check'))
    write(job/'verification.json',results)
    print('PASS',[(r['site']['head'],r['compute_ms'],r['plan']['ik_ms']) for r in results])


if __name__=='__main__':
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference',type=Path)
    verify(parser.parse_args().reference.resolve(strict=True))
