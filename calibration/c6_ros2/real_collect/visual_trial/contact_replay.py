"""Synthetic feedback cases for the isolated C6 mock. No device I/O."""
from pico_device import Mock
from pico_guard import require


SLIP_FAILURES = (
    ('slip-empty','no toy between fingers'),
    ('slip-table','toy remained on table'),
    ('slip-foreign','cabinet jaw target changed'),
    ('slip-reverse','dropped again'),
    ('slip-again','dropped again'),
    ('slip-no-contact','grip recovery did not settle'),
)


def inject_slip(device,g,row,case):
    require(isinstance(device,Mock),'simulated slip requires mock')
    if g.index<285:
        inject(device,g,row,'late-close')
        return
    if g.index>285:
        require(g.recovered,'advanced without confirmed grip')
        if device.command==339:
            row['gripper']['0x0201']=2
        return
    if not hasattr(device,'interrupted'):
        device.interrupted=len(device.sent)
        device.slip_tick=0
        device.after_close=0
    writes=device.sent[device.interrupted:]
    require(not writes or (len(writes)==1 and writes[0].kind=='jaw' and writes[0].jaw==339
                           and device.slip_tick>=4 and case not in ('slip-empty','slip-table','slip-foreign')),
            'unexpected dispatch during recovery')
    if not writes:
        state,reg=(1 if not device.slip_tick else 3),346
        if case=='slip-foreign':row['jaw_command']-=1
    else:
        # Actual readback sequence from the stopped 346 -> 339 correction.
        n=device.after_close
        state,reg=[(3,346),(0,344),(0,342),(2,339)][min(n,3)]
        # Second real trace relative to its pre-close register: 3 at
        # 356,356,356,354, then confirmed held at 353 with target 339.
        if case in ('slip-latch','slip-reverse'):
            state,reg=[(3,346),(3,346),(3,346),(3,344),(2,343)][min(n,4)]
            if case=='slip-reverse' and n==4:state,reg=3,345
        if case=='slip-again' and n==4:state=3
        if case=='slip-no-contact' and n>=3:state=1
        device.after_close+=1
    device.jaw=reg
    row['gripper'].update({'0x0201':state,'0x0202':reg})
    device.slip_tick+=1


def verify_slip(device,g):
    writes=[cmd.jaw for cmd in device.sent if cmd.kind=='jaw']
    require(g.recovered and device.after_close>=6 and writes.count(339)==1 and
            g.index==1028 and g.jaw==995 and device.stops==1,'incomplete slip correction')
    print('slip-recover verified, one correction, resumed at 285, complete',g.index,flush=True)


def verify_miss(device, guard):
    import numpy as np
    from schedule import RELEASE
    require(isinstance(device,Mock) and guard.missed and not guard.holding and guard.jaw==995,
            'expected an empty return')
    closes=[c.jaw for c in device.sent if c.kind=='jaw' and c.jaw<339]
    require(closes[:3]==[326,313,300] and closes[-1]==0 and all(a>b for a,b in zip(closes,closes[1:])),
            'did not finish closing monotonically')
    indices=[*range(273), *range(RELEASE,len(guard.points))]
    expected=[[guard.points[i][k] for k in ('phase','reg','issue_ms')] for i in indices]
    require(guard.timeline==expected and guard.arm_acks==len(indices),'unexpected miss path')
    require(np.allclose(guard.dispatch[272],guard.dispatch[273],atol=.001,rtol=0)
            and np.allclose(guard.servo.pose(RELEASE)[0],guard.servo.pose(272)[0])
            and np.allclose(guard.servo.pose(759)[0],guard.servo.pose(79)[0]),
            'empty retreat must start at pick')
    print('miss-return',len(closes),'closes, no transport, open and home',flush=True)


CONTACT_FAILURES = (
    ('late-wrong-position', 'unexpected gripper contact'),
    ('late-lost', 'lost grasp without release'),
    ('late-drop', 'object dropped'),
    ('late-foreign', 'cabinet jaw target changed'),
    ('late-descent', 'unexpected gripper contact'),
)


def inject(device, guard, row, case):
    require(isinstance(device, Mock), 'simulated contact requires mock')
    i = guard.index
    jaw = row['gripper']
    if case == 'late-descent':
        if i == 80:
            jaw['0x0201'] = 2
        return
    # Model one extra port scan during closure. This causes the actual
    # scheduler to issue 350 then 346, instead of its nominal 351 then 347.
    if i == 225 and device.command == 378 and device.jaw_ticks == 1:
        device.jaw_ticks += 2
    # First let the mock report arrival (1). Then report contact (2) for
    # the same command, either near the end of close or on the last dwell tick.
    target, first = (339, 272) if case == 'late-grip' else (346, 243)
    if device.command != target or i < first or device.jaw_ticks:
        return
    jaw['0x0201'] = 2
    if case == 'late-wrong-position':
        jaw['0x0202'] += 5
    if case == 'late-foreign':
        row['jaw_command'] -= 1
    if guard.confirm_after is not None:
        if case == 'late-lost':
            jaw['0x0201'] = 1
        if case == 'late-drop':
            jaw['0x0201'] = 3


def verify(device, guard, case):
    require(isinstance(device, Mock), 'simulated contact requires mock')
    require(guard.delayed_contacts == 1 and guard.confirm_after is None,
            'late contact was not verified')
    writes = [cmd.jaw for cmd in device.sent if cmd.kind == 'jaw']
    target = 339 if case == 'late-grip' else 346
    require(writes.count(target) == 1 and min(writes) == target and writes[-1] == 995,
            'repeated closure or missing release')
    print(case, 'confirmed', target, 'complete', guard.index, flush=True)


# Recorded reads after the first open ACK. The two traces end at
# interruption. For the first, arrival on the next read is synthetic.
RELEASE_TRACE = ((2,350),)*3 + ((0,351),)*3 + ((0,350),)*2 + ((0,347),)
ARRIVAL_TRACE = ((2,344),)*3 + ((2,343),) + ((0,343),)*2 + ((0,341),)*7 + ((0,342),)*3 + ((0,345),)*3 + ((1,345),)
RELEASE_FAILURES = (
    ('release-limit', 'cumulative release reversal over 2 mm'),
    ('release-drop', 'object dropped'),
    ('release-contact', 'unexpected gripper contact'),
    ('release-foreign', 'cabinet jaw target changed'),
    ('release-timeout', 'jaw did not settle'),
)


def inject_release(device, guard, row, case, tick):
    require(isinstance(device, Mock), 'simulated release requires mock')
    arrival = case=='release-arrival'
    start, target = (344,348) if arrival else (350,356)
    if device.command<=start and not device.jaw_ticks:
        device.jaw=start
        row['gripper'].update({'0x0201':2,'0x0202':start})
    if device.command!=target or not guard.opening or guard.jaw_since is None:
        return
    n = tick-guard.jaw_since
    trace = ARRIVAL_TRACE if arrival else RELEASE_TRACE
    state,reg = trace[n-1] if n<=len(trace) else (1,target)
    if n==9 and not arrival:
        reg = {'release-under-limit':338, 'release-limit':337}.get(case,reg)
    if n>9 and not arrival:
        state,reg = {'release-drop':(3,347), 'release-contact':(2,347),
                     'release-timeout':(0,347)}.get(case,(1,target))
        if case=='release-foreign':
            row['jaw_command']-=1
    first_wait = 4 if arrival else 7
    if n==first_wait:
        device.wait_start = (len(device.sent),guard.index)
    if n>first_wait:
        require(device.wait_start==(len(device.sent),guard.index),'advanced during release verification')
    row['gripper'].update({'0x0201':state,'0x0202':reg})


def verify_release(device, guard, case):
    require(isinstance(device, Mock), 'simulated release requires mock')
    peak,low,wait = (344,341,16) if case=='release-arrival' else (351,338 if case=='release-under-limit' else 347,3)
    require(abs(guard.max_rebound_mm-(guard.curve.mm(peak)-guard.curve.mm(low)))<1e-8
            and guard.release_wait_ticks==wait and guard.release_peak is None
            and guard.index==1028 and guard.jaw==995, 'release verification incomplete')
    print(case,'verified',guard.max_rebound_mm,'mm, waited',guard.release_wait_ticks,
          'ticks, complete',guard.index,flush=True)
