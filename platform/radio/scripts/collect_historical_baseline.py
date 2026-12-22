"""Preserve the existing November 3 supplier measurements without auth logs."""
from pathlib import Path
import hashlib, json, re
from remote_ops import connect

source = '/home/yuzhuo/fix_oran/evidence_20261103_retry'
dest = Path('evidence/supplier-20261103')
dest.mkdir(exist_ok=True)
c = connect('gnb')
records = []
try:
    with c.open_sftp() as sf:
        for case in ['tcp_dl_1', 'tcp_dl_2', 'tcp_ul_1', 'tcp_ul_2']:
            data = {}
            hashes = {}
            for suffix in ['meta', 'client', 'server']:
                name = case + '_' + suffix + '.json'
                with sf.open(source + '/' + name, 'rb') as f:
                    raw = f.read()
                hashes[name] = hashlib.sha256(raw).hexdigest()
                data[suffix] = json.loads(raw)
                (dest / name).write_text(json.dumps(data[suffix], ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            received = data['client']['end']['sum_received']
            records.append({'name': case, 'source_directory': source,
                'source_sha256': hashes, 'receiver_mbps': received['bits_per_second']/1e6,
                'receiver_seconds': received['seconds'], 'receiver_bytes': received['bytes'],
                'sender_retransmits': data['client']['end']['sum_sent'].get('retransmits'),
                'meta': data['meta']})
        radio = {}
        keys = ['CMDLINE:', 'TX_AMP =', 'pbch rx ok.', 'PSS Corr peak:', 'HW: Configuring channel',
                'dlsch_rounds', 'ulsch_rounds', 'Set UE nb_rx_antenna', 'first_carrier_offset',
                'Set TDD Period Configuration', 'Set TDD period', 'txgains (', 'exchange Falg=']
        for role in ['gnb', 'ue']:
            name = role + '_radio_during_tcp.txt'
            with sf.open(source + '/' + name, 'rb') as f:
                raw = f.read()
            lines = [re.sub(r'\x1b\[[0-9;]*m', '', x) for x in raw.decode(errors='replace').splitlines()
                     if any(k in x for k in keys)]
            radio[role] = {'source_file': source + '/' + name,
                          'source_sha256': hashlib.sha256(raw).hexdigest(), 'selected_lines': lines}
        (dest / 'baseline-summary.json').write_text(json.dumps({'measurements': records,
            'radio': radio, 'scope': 'Historical supplier hardware results; not migration acceptance'},
            ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
finally:
    c.close()
for x in records:
    print(x['name'], round(x['receiver_mbps'], 6), x['receiver_seconds'])
