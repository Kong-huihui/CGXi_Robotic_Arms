"""Offline audit of logged gNB hardware control replies. No SSH or RF calls."""
import argparse
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def audit(case, expected):
    path = ROOT / 'private_snapshots/recent' / case / 'gnb/radio.log'
    lines = path.read_text(errors='replace').splitlines()
    ack = None
    replies = []
    for n, line in enumerate(lines, 1):
        m = re.search(r'CTRL_ACK req=(\d+) expected=(\d+) header=([0-9a-f]+) tail=([0-9a-f]+) cmd=([0-9a-f]+)', line)
        if m:
            req, exp, head, tail, cmd = m.groups()
            ack = dict(line=n, request_id=int(req), expected_id=int(exp),
                       envelope_valid=req == exp and int(head, 16) == 0x12345678 and int(tail, 16) == 0xa5a5a5a5 and int(cmd, 16) == 0x56781111)
        m = re.search(r'ctrl_recv:.*freq=(\d+),(\d+); tx_att=([^;]+); rxGain=([^;]+); osc=(-?\d+); rate (\d+)', line)
        if m:
            tx, rx, att, gain, osc, rate = m.groups()
            replies.append(dict(line=n, preceding_ack=ack, tx_hz=int(tx), rx_hz=int(rx),
                                tx_att_db=[int(v) for v in re.findall(r'-?\d+', att)],
                                rx_gain_db=[int(v) for v in re.findall(r'-?\d+', gain)],
                                osc=int(osc), data_rate=int(rate),
                                matches_requested_frequency=int(tx) == expected and int(rx) == expected))
            ack = None
    text = '\n'.join(lines)
    first = re.search(r'first slot 0: g_rcv_packs (\d+),\s*slot_id (\d+), timestamp (\d+)', text)
    gaps = [(int(a), int(b)) for a, b in re.findall(r'rx SN error.*?last=(\d+), cur=(\d+)', text)]
    chronology = None
    if first and gaps:
        absolute_sample0 = int(first.group(3))
        chronology = dict(
            raw_data_sn_clock='(rawSN>>3)*2048 samples;8 channels,122.88Msps',
            first_gap_after_slot0_seconds=((gaps[0][1] >> 3) * 2048 - absolute_sample0) / 122880000,
            last_gap_after_slot0_seconds=((gaps[-1][1] >> 3) * 2048 - absolute_sample0) / 122880000,
            printed_gap_records=len(gaps), printed_missing_raw_packets=sum(max(0,b-a-1) for a,b in gaps),
            limits='Only parsed printed gaps. Error logging is bounded and stdout buffering breaks wall-time row ordering. Not full loss counts or proof of the no-PSS cause.')
    ctrl = ROOT / 'audit_vendor_rf/gnb_ctrl.c'
    driver = ROOT / 'audit_timing/mbuf_reuse/current_source/drv_if.c'
    assert hashlib.sha256(ctrl.read_bytes()).hexdigest() == hashlib.sha256(driver.read_bytes()).hexdigest() == 'c4aae54da25082e48700f8c50e341f8e09fd84db968e50ba49a70a1864f00540'
    manifest = json.loads((path.parent / 'manifest.json').read_text())
    post_match = bool(replies[1:]) and all(x['matches_requested_frequency'] and x['preceding_ack'] and x['preceding_ack']['envelope_valid'] for x in replies[1:])
    retries, timeouts = text.count('CTRL_RETRY'), text.count('CTRL_TIMEOUT')
    conclusion = (
        'All logged post-initial hardware control replies report the requested frequency with matching envelopes. '
        'An uncompleted gNB set-frequency queue is not supported by these replies. '
        'This is not a physical PLL-lock or radiated-frequency measurement.'
        if post_match else
        'The logged replies do not establish a complete matching post-initial hardware frequency sequence. '
        'Inspect the individual replies and missing/timeout evidence; absence of a reply alone does not prove the hardware retained an old frequency.'
    )
    return dict(case=case, expected_hz=expected, log_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                control_source_sha256=hashlib.sha256(ctrl.read_bytes()).hexdigest(), runtime_files=manifest['files'],
                replies=replies, retries=retries, timeouts=timeouts,
                all_post_initial_replies_match=post_match,
                conclusion=conclusion,
                source_chain=[
                    'dpdkrf_lib.c FRAME_TYPE_CTRL branch passes received pData to dpdk_callback_update_ctrl_by_hw.',
                    'drv_if.c416-440 validates reqId/header/tail/cmd, then copies the received payload to gHwSetting and prints pH->txFreq/rxFreq directly; it does not print the local request queue target.',
                    'ctrl_setFreq115-120 only queues a request. ctrl_update227-232 sets writeEnable=0 for a read query. ctrl_getFreq268-272 reads the last accepted reply cache; without initialization/reply it is not an independent hardware read.'
                ],
                general_driver_limit='The old gNB queue timeout only logs CTRL_TIMEOUT and keeps the inflight queue blocked; no startup fail-closed expected-state barrier exists. Ordinary radio startup can continue even if a control request fails. This is a general source-level weakness; the per-case observations above must determine whether it occurred here.',
                independent_RF_off_read_plan={
                    'status':'Design only; not executed or deployed. This additional query may be unnecessary when accepted case replies already establish the frequency state.',
                    'preconditions':['Both owned radios/supervisors are stopped; no process owns the exact RF NIC/DPDK prefix. Recheck before opening it.', 'Seal lower library997d6be5... and sourcec4aae54d...; use a separate temporary harness and EAL prefix. Do not start nr-softmodem or its normal adapter.'],
                    'allowed_operations':['Set DPDKRF_CONTROL_ONLY=1 before initialization. Use only a reviewed lower transport initializer with attl=0; no TX-IQ packets are constructed in this mode.', 'Send one ctrl_update() GET with writeEnable=0, unique request ID and zero mutation fields; accept only matching header/tail/cmd/request reply.', 'Read ctrl_getBoardInfo/ctrl_getFreq/ctrl_getAttRx/ctrl_getAttTx only after that fresh matching ACK. Record board/version/frequencies/gains/rate/request identity and time; bounded timeout exits nonzero.', 'Exit after one query or timeout, release the temporary EAL/NIC resources; no retry of SET/reset/calibration, no firmware/flash operations.'],
                    'forbidden_operations':['Normal adapter start, trx_dpdkrf_setFreq, setGain, trigger/oscillator changes, reset/reboot, calibration, saveDefault or IQ TX.', 'Calling only ctrl_getFreq in a new process and treating zero or cached values as current hardware state.'],
                    'transport_side_effect_limit':'DPDK initialization configures host NIC queues/filters and receives FPGA data; therefore this is a controlled RF-register-read query, not a zero-host-state passive observation. It must run only in an explicit maintenance window. It does not issue RF enable or waveform TX; it cannot independently prove what the already-running FPGA analog chain is radiating.',
                    'physical_limit':'The exposed reply structure contains requested/applied frequency state but no audited synthesizer lock/actual RF frequency meter. A read-only GET cannot eliminate a firmware shadow/readback-versus-PLL discrepancy.'},
                gap_chronology=chronology)


if __name__ == '__main__':
    p=argparse.ArgumentParser()
    p.add_argument('case')
    p.add_argument('--frequency-hz',type=int,required=True)
    a=p.parse_args()
    if not re.fullmatch(r'[a-z0-9_-]+',a.case):
        p.error('invalid case')
    d=audit(a.case,a.frequency_hz)
    out=Path(__file__).parent/(a.case+'-gnb-control-audit.json')
    out.write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:d[k] for k in ['case','expected_hz','all_post_initial_replies_match','retries','timeouts','gap_chronology']}))
