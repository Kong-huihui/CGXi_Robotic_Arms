"""Repair unsigned lateness telemetry and add optional bounded TX margin windows."""
from pathlib import Path
r=Path(__file__).resolve().parents[1]
role='gnb' if 'yuzhuo' in r.parts else 'ue'
d=r/('driver-source/OAI_IF' if role=='gnb' else 'driver-source/dpdkrf_v4/linux_drv/OAI_IF')
p=d/'oai_if.c'
s=p.read_text()
assert 'DPDKRF_TX_MARGIN' not in s
backup=r/'backup'/f'{role}-oai_if.before-deadline.c'
assert not backup.exists()
backup.write_text(s)
s=s.replace('uint64_t txtime_late = 0;', 'int64_t txtime_late = 0;',1)
old='txtime_late =  timestamp  - lastFrameIdxTx[0] * SAMPLE_PER_PACKAGE;'
assert old in s
s=s.replace(old,'''txtime_late = (int64_t)timestamp - lastFrameIdxTx[0] * SAMPLE_PER_PACKAGE;
    if (getenv("DPDKRF_IQ_DIAGNOSTICS")) {
        static _Thread_local unsigned calls, late;
        static _Thread_local int64_t minimum = INT64_MAX, maximum = INT64_MIN;
        if (txtime_late < minimum) minimum = txtime_late;
        if (txtime_late > maximum) maximum = txtime_late;
        late += txtime_late < 0;
        if (++calls == 2000) {
            printf("DPDKRF_TX_MARGIN calls=%u late=%u min_samples=%ld max_samples=%ld current_samples=%ld nsamps=%d\\n",
                   calls,late,minimum,maximum,txtime_late,nsamps);
            calls=late=0; minimum=INT64_MAX; maximum=INT64_MIN;
        }
    }''',1)
s=s.replace('printf("tx data is late %ld\\n", txtime_late);','if (txlate_cnt < 8) printf("tx data is late %ld\\n", txtime_late);',1)
p.write_text(s)
print(role,'signed TX margin diagnostics added; RF timing unchanged')
