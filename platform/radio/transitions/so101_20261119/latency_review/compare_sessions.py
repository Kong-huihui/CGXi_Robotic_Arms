"""Compare application latency on the UE monotonic clock, including failed attempts."""
import hashlib
import json
from pathlib import Path
from statistics import fmean

HERE = Path(__file__).resolve().parent
APP = HERE.parent


def stats(values):
    if not values:
        return None
    v = sorted(values)
    index = .95 * (len(v) - 1)
    low = int(index)
    fraction = index - low
    return dict(n=len(v), mean=fmean(v), p95=v[low] + fraction * (v[min(low+1,len(v)-1)]-v[low]), max=v[-1])


def session(case, directory, prefix, selection):
    def read(name):
        return json.loads((directory/(prefix+name)).read_bytes())
    attempts = read('attempts.json')
    responses = read('responses.json')
    summary = read('summary.json')
    received = {x['request_id']:x for x in responses}
    accepted = [a for a in attempts if a.get('accepted')]
    assert len(accepted)==len(received)==summary['responses']
    assert len(attempts)==summary['requests']
    times = []
    for a in accepted:
        r=received[a['request_id']]
        elapsed=(a['received_ns']-a['capture_ns'])/1e6
        assert abs(elapsed-r['e2e_ms']) < 1e-6
        times.append(elapsed)
    lines=(directory/(prefix+'control.jsonl')).read_text().splitlines()
    rows=[json.loads(line)['monotonic_ns'] for line in lines if line.strip()]
    gaps=[(b-a)/1e6 for a,b in zip(rows,rows[1:])]
    result=dict(case=case,selection=selection,status=summary['status'],error=summary.get('error'),
                mode=summary['mode'],seconds=summary['elapsed_seconds'],requests=len(attempts),
                accepted=len(times),motors=summary['motor_commands_sent'],accepted_e2e_ms=stats(times),
                output_gap_ms=stats(gaps),gaps_over_250ms=sum(x>250 for x in gaps),
                inference_ms=stats([r['inference_ms'] for r in responses]),decode_ms=stats([r['decode_ms'] for r in responses]),
                jpeg_pair_bytes=stats([sum(a['image_bytes'].values()) for a in attempts]),
                failed_requests=[dict(id=a['request_id'],error=a.get('error'),
                                      elapsed_from_capture_ms=((a.get('failed_ns') or a.get('received_ns'))-a['capture_ns'])/1e6)
                                 for a in attempts if not a.get('accepted')],
                source_hashes={f:hashlib.sha256((directory/(prefix+f)).read_bytes()).hexdigest()
                               for f in ('attempts.json','responses.json','summary.json','control.jsonl')})
    if prefix:
        app=json.loads((directory/'application-result.json').read_bytes())
        result.update(radio_profile_sha256=app['radio_profile_sha256'],readiness=app['execution_readiness'],
                      cleanup=app['cleanup'],management_port_packets={r:p[1]['counts']['packets'] for r,p in app.get('capture_audit',{}).items()})
    return result


def main():
    rows=[session('X310-20261109',APP/'old_app/evidence/demo60k/full_success/controller','','060000/50')]
    case_dirs=[APP/'evidence'/c for c in ['so101_execute07','demo_1119_213915_d6c7_s']]
    case_dirs.extend(sorted((APP/'evidence').glob('lat[0-9][0-9]_*')))
    for d in case_dirs:
        if not (d/'application-result.json').exists():continue
        spec=json.loads((d/'application-result.json').read_bytes())
        if not spec.get('controller'):continue
        selection=spec.get('selection') or {}
        rows.append(session(d.name,d,'ue-controller-',f"{selection.get('checkpoint','060000')}/{selection.get('action_steps',50)}"))
    setup=[]
    pc_runs=sorted((APP.parent/'evidence').glob('lat[0-9][0-9]_*-control/outcome.json'))
    ue_runs=sorted((APP/'evidence').glob('lat[0-9][0-9]_*/radio-control-outcome.json'))
    for path in [*pc_runs,*ue_runs]:
        radio=json.loads(path.read_bytes())
        case=radio['case']
        if not any(x.get('case')==case for x in rows):
            setup.append({'case':case,'controller_error':radio.get('failure') or radio.get('error'),
                          'cleanup':radio.get('cleanup'),'end_to_end_samples':0})
        else:
            snap=radio.get('pre_rf_host_load',{}).get('gnb',{})
            for row in rows:
                if row['case']==case:
                    row['gnb_prelaunch_gpu']=snap.get('gpu',{}).get('rows')
                    row['gnb_prelaunch_gpu_compute_processes']=len(snap.get('compute',{}).get('rows',[]))
    result={'metric':'UE monotonic time from observation start to action-block receipt. The distribution covers accepted responses. Failures retain their observed age. Linear P95 matches the published X310 method. The measurement excludes physical actuation and does not timestamp camera exposure.',
            'cases':rows,'runs_without_application':setup}
    (HERE/'matched-latency.json').write_text(json.dumps(result,indent=2)+'\n',newline='\n')
    for r in rows:
        print(r['case'],r['accepted'],r['requests'],r['accepted_e2e_ms'],r['gaps_over_250ms'],r.get('readiness'))


if __name__=='__main__':main()
