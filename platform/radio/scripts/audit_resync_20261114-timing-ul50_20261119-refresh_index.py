"""Index every prepared or attempted case; never discard failed runs."""
import datetime
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[3]
A = Path(__file__).resolve().parent
old_path = A/'experiment-index.json'
old = {row['number']:row for row in json.loads(old_path.read_bytes())['cases']} if old_path.exists() else {}
cancelled = {284:'Superseded35Mbps application load; never run',
             285:'Factor14 never run; temporary adapter reverted',
             286:'Factor12 never run; temporary adapter reverted'}
rows = []
for launch in sorted(A.glob('launch*.json')):
    number = int(re.fullmatch(r'launch(\d+)\.json', launch.name)[1])
    meta = json.loads(launch.read_bytes())
    case = meta['arguments'][0]
    assert re.fullmatch(r'[A-Za-z0-9_-]+', case)
    out = ROOT/'evidence'/(case+'-control')/'outcome.json'
    protocol = 'udp' if '--udp-mbps' in meta['arguments'] else 'tcp'
    result_path = ROOT/'evidence'/(case+'-'+protocol)/'result.json'
    outcome = json.loads(out.read_bytes()) if out.exists() else {}
    result = json.loads(result_path.read_bytes()) if result_path.exists() else {}
    diagnostic_path = result_path.with_name('diagnostic-rejection.json')
    row = old.get(number, {}).copy()
    row.update(number=number, case=case, launch_file=launch.relative_to(ROOT).as_posix(),
        intervention=meta.get('single_change', meta.get('purpose', row.get('intervention'))),
        measurement_record_present=result_path.exists(),
        state=('full_window_recorded' if result.get('full_window') is True else
               'incomplete_measurement' if result else
               'attempted_without_receiver' if outcome else
               'cancelled_never_run' if number in cancelled else 'prepared_no_result'),
        direction=result.get('direction'), protocol=result.get('protocol'),
        congestion=result.get('congestion'), requested_seconds=result.get('requested_seconds'),
        receiver=result.get('receiver'), receiver_mbps=result.get('receiver_mbps'),
        tcp_retransmits=(result.get('sender') or {}).get('retransmits'),
        full_window=result.get('full_window'), error=result.get('error'),
        cleanup=outcome.get('cleanup'), failure=outcome.get('error'))
    if number in cancelled:
        assert not result, 'A cancelled case unexpectedly has measurement data'
        row['cancellation_reason'] = cancelled[number]
    if diagnostic_path.exists():
        row.update(state='measurement_rejected_counter_mismatch', accepted=False,
                   diagnostic=json.loads(diagnostic_path.read_bytes()))
    rows.append(row)
answer = {'all_cases_preserved':True, 'updated_UTC':datetime.datetime.now(datetime.timezone.utc).isoformat(),
          'scope':'Independent complete receiver windows; prepared, cancelled, preflight-failed and incomplete measurements are explicit. No windows stitched or omitted.', 'cases':rows}
old_path.write_text(json.dumps(answer, indent=2)+'\n')
print(json.dumps({'indexed_cases':len(rows), 'last_number':rows[-1]['number']}))
