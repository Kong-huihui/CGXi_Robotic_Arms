"""Recover grip at rest during grasp or lift. Never restart a stopped path.

The CLI records the acting agent's visual assessment of this job's two fresh
frames. It has no device interface and cannot create a trial or a start event.
"""
import json
import os
from pathlib import Path
import secrets
import sys
import time

CAMERAS = ('beam', 'right_wrist')


def read(p):
    return json.loads(p.read_text())


def publish(p, value):
    tmp = p.with_suffix('.part')
    tmp.write_text(json.dumps(value, allow_nan=False, indent=2))
    tmp.replace(p)


def candidate(phase, had_contact, opening, reason):
    return (phase in ('grip', 'lift') and had_contact and not opening and
            reason in ('lost grasp without release', 'gripper object dropped'))


def target(row, command, planned):
    jaw = row['gripper']
    if (jaw['0x0200'] != 1 or jaw['0x0201'] != 3 or row['jaw_command'] != command
            or jaw['0x0202'] != command or planned != 339 or command <= planned):
        raise ValueError('no stationary latched loss with remaining closure')
    # Submit the validated grasp target once. Contact can stop the fingers
    # short of it. Do not chase the measured gap with more position requests.
    return planned


class Correction:
    """Freeze the unconsumed waypoint until the jaw is held across a bus scan."""
    def __init__(self,since,initial):
        self.since,self.initial=since,initial
        self.goal=self.confirm=self.still=None
        self.issued=self.ready=self.visible=False

    def advance(self,g,row):
        from pico_guard import PERIOD,Q_TOL,require
        require(g.read_start-self.since<70*PERIOD,'grip recovery did not settle')
        if max(abs(g.actual[0,:6]-g.last_goal[0,:6]))>Q_TOL or not self.visible:
            self.still=None
            return False
        if self.issued:
            return self.confirm is not None and g.read_start>=self.confirm and g.held_at is not None
        if not g.dropped:
            return False
        self.goal=target(row,self.initial,g.points[g.index]['reg'])
        if self.still is None:
            self.still=g.read_end+g.status['bus']['scan_ms']/1000
        self.ready=g.read_start>=self.still
        return self.ready


def live(job, panel, token):
    out = job/'move'
    if any((root/'stop.request').exists() for root in (job, out, panel)):
        raise InterruptedError('stop requested')
    st = read(panel/'panel.json')
    if (st['mode'] != 'moving' or st['folder'] != str(job) or (panel/'panel.closed').exists()
            or (job/'camera.failed').exists() or (job/'camera.end').exists()
            or not (job/'observing').exists() or not (out/'halt_verified').exists()
            or not (out/'begin').exists() or not (panel/('start-'+token)).exists()
            or (job/'cancel_observer').exists()):
        raise InterruptedError('not the active supervised trial')
    for p in (panel/'panel.pid', job/'camera.ready', job/'observer.pid', job/'launcher.pid'):
        os.kill(int(p.read_text()), 0)


def check_images(job, watch, age_limit, previous=None):
    """Both streams must still match the stationary views the agent inspected."""
    frames = [read(job/(k+'.live')) for k in CAMERAS]
    now = time.monotonic()
    for i, f in enumerate(frames):
        if (f.get('review') != watch['id'] or f.get('matches') is not True
                or not all(watch['since'] < f[k] <= now and now-f[k] < age_limit for k in ('t','received'))
                or (previous and f['seq'] <= previous[i])):
            raise ValueError('stale or changed '+CAMERAS[i]+' view')
    return [f['seq'] for f in frames]


def review(job, action, key):
    # No operator interaction. Only the active visual agent calls this after
    # examining the exact pair. A negative or unclear observation ends the job.
    out = job/'move'
    watch = read(out/'regrip_watch.json')
    if (action not in ('held','skip') or key != watch['id'] or (out/'jaw_attempt').exists()
            or (out/'regrip_end.json').exists() or not read(job/'request.json').get('regrip_once')):
        raise ValueError('inactive or mismatched observation')
    os.kill(int((out/'controller.pid').read_text()), 0)
    live(job, Path(watch['panel']), (job/'token').read_text().strip())
    if action == 'held':
        for name in CAMERAS:
            if not (job/f'{name}_held.png').is_file() or read(job/(name+'.live')).get('review') != key:
                raise ValueError('missing post-stop view')
    # Publish once, without exposing a partly written decision.
    answer = job/'regrip_observation.json'
    tmp = answer.with_suffix('.'+secrets.token_hex(8))
    try:
        tmp.write_text(json.dumps(dict(id=key, action=action)))
        os.link(tmp, answer)
    finally:
        tmp.unlink(missing_ok=True)


def perform(job, panel, stage, cabinet, transfer):
    """Invoked inside the original live worker, after its verified stop only."""
    from parallel_feedback import snapshot
    from pico_device import ReadOnly
    from pico_guard import PERIOD, Request, require
    from read_pose import check
    from sim_ros2.pico_input import STALE_NS
    import ctypes as ct
    out = job/'move'
    token = transfer.timer.token
    point = transfer.points[transfer.index]
    phase = point['phase']
    events = transfer.timer.events
    require(not cabinet.active and 'click' in events and 'phase_grip' in events
            and phase in ('grip', 'lift') and 'phase_carry' not in events
            and (phase == 'lift' or 'phase_lift' not in events),
            'not a stopped supervised grasp or lift')
    live(job, panel, token)
    device = ReadOnly(stage, cabinet.sdk, cabinet.handle, grasp=True, manual_recovery=True)
    g = device.guard
    require(device.status == cabinet.status and g.dropped and
            all(device.record[k] == cabinet.record[k] for k in ('ip','arm','tool','offset','dh','gripper_bus')),
            'device or latch changed')
    planned = point['reg']
    def observe():
        row = snapshot(device)
        require(row['speed'] == cabinet.status['speed'], 'speed changed')
        return row

    command = transfer.command_reg
    for _ in range(8):
        live(job,panel,token)
        goal = target(observe(),command,planned)
        time.sleep(PERIOD)
    req = Request('jaw',tuple(g.actual[0,:6]),goal)
    for model in g.models:
        model.segment(g.actual,req.point(g.curve),'stationary regrip')
    watch = dict(id=secrets.token_hex(16), since=time.monotonic(), panel=str(panel), phase=phase,
                 initial=command, goal=goal, initial_mm=g.width, goal_mm=g.curve.mm(goal))
    answer = job/'regrip_observation.json'
    require(not answer.exists(), 'old observation')
    (out/'progress.json').unlink(missing_ok=True)
    publish(out/'regrip_watch.json',watch)
    print('REGRIP VIEWS',watch['id'],job/'beam_held.png',job/'right_wrist_held.png',flush=True)
    while not answer.exists():
        live(job,panel,token)
        require(target(observe(),command,planned)==goal,'latch changed')
        time.sleep(PERIOD)
    require(read(answer)==dict(id=watch['id'],action='held'),'not visibly held')
    age = STALE_NS*1e-9
    first = check_images(job,watch,age)
    time.sleep(PERIOD)
    require(target(observe(),command,planned)==goal,'latch changed')
    # No retry, including after a lost acknowledgement. No stream or arm command.
    live(job,panel,token)
    (out/'jaw_attempt').touch(exist_ok=False)
    check_images(job,watch,age,first)
    live(job,panel,token)
    transfer.regrip_attempted = True
    check(cabinet.sdk.cr_set_int16RegValue,cabinet.handle,103,1,(ct.c_int*1)(goal))
    transfer.regrip_acknowledged = True
    g.record_goal(req,0)
    transfer.timer.event('regrip_ack')
    states = []
    with (out/'regrip_feedback.jsonl').open('x',buffering=1) as log:
        for _ in range(32):
            time.sleep(PERIOD)
            row = observe()
            log.write(json.dumps(row)+'\n')
            states.append(row['gripper']['0x0201'])
    return dict(command=goal, states=states, gap_mm=g.width, held=all(x==2 for x in states[-8:]))


def handle(job, panel, stage, cabinet, transfer):
    # Preserve why motion stopped. A confirmed grasp is not a completed transfer.
    out = job/'move'
    try:
        result = perform(job,panel,stage,cabinet,transfer)
    except Exception as exc:
        result = dict(error=str(exc), held=False)
    result.update(phase=transfer.points[transfer.index]['phase'],
                  reason=transfer.grip_loss_reason, reserved=(out/'jaw_attempt').exists(),
                  attempted=getattr(transfer,'regrip_attempted',False),
                  acknowledged=getattr(transfer,'regrip_acknowledged',False),
                  arm_resumed=False)
    publish(out/'regrip_end.json',result)
    print('REGRIP END',result,flush=True)
    return result


if __name__=='__main__':
    if len(sys.argv)!=4:
        raise SystemExit('usage: regrip.py JOB held|skip VIEW_ID')
    review(Path(sys.argv[1]).resolve(strict=True),sys.argv[2],sys.argv[3])
