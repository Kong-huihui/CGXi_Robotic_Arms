"""Read-only UE RRC security evidence parser. Never returns raw XML/log lines/keys.

Use a log byte cursor captured BEFORE the recovery action. A reused UE PID and
transaction ID are not freshness evidence. This proves local processing and
encoding of SecurityModeComplete, not peer receipt or user-plane integrity.
"""
import argparse
import io
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

_ALG_C = re.compile(rb"\[NR_RRC\]\s+Security algorithm is set to (nea[0-3])\b")
_ALG_I = re.compile(rb"\[NR_RRC\]\s+Integrity protection algorithm is set to (nia[0-3])\b")
_ENCODE = re.compile(rb"\[NR_RRC\].*encoding securityModeComplete, rrc_TransactionIdentifier:\s*([0-3])\b")
_RECEIVE = re.compile(rb"\[NR_RRC\]\s+Received securityModeCommand\b")
_PROCESS = re.compile(rb"\[NR_RRC\].*Processing securityModeCommand\b")
_MAX_XML = 1024 * 1024


def _enum(node, name):
    n = node.find('.//' + name)
    return list(n)[0].tag if n is not None and len(n) == 1 else None


def _txid(node):
    n = node.find('.//rrc-TransactionIdentifier')
    if n is None or (n.text or '').strip() not in ('0', '1', '2', '3'):
        return None
    return int(n.text.strip())


def scan_security_lines(lines, *, base_byte=0, expected_ciphering='nea2', expected_integrity='nia2'):
    """Consume binary lines beginning exactly at a pre-recorded log byte cursor.

    Returns only algorithms, counts, offsets and status. Memory is bounded to one
    XML record (1MiB); the caller separately binds PID/start_ticks/inode/case/PDU.
    """
    if base_byte < 0 or expected_ciphering not in ('nea0', 'nea1', 'nea2', 'nea3'):
        raise ValueError('invalid cursor or expected ciphering')
    if expected_integrity not in ('nia0', 'nia1', 'nia2', 'nia3'):
        raise ValueError('invalid expected integrity')
    pos = base_byte
    block = None
    block_start = None
    buf = bytearray()
    latest = None
    counters = dict(command_xml=0, complete_xml=0, received=0, processed=0,
                    encoded=0, malformed_security_xml=0, unmatched_processing=0)
    terminal_problem = None
    for line in lines:
        if not isinstance(line, bytes):
            raise TypeError('binary lines required')
        start, pos = pos, pos + len(line)
        if block is None:
            for tag in (b'DL-DCCH-Message', b'UL-DCCH-Message'):
                token = b'<' + tag + b'>'
                k = line.find(token)
                if k >= 0:
                    block, block_start = tag, start + k
                    buf = bytearray(line[k:])
                    break
        else:
            buf.extend(line)
        if block is not None:
            if len(buf) > _MAX_XML:
                if b'securityMode' in buf:
                    terminal_problem = 'oversized_security_xml'
                    counters['malformed_security_xml'] += 1
                block, block_start, buf = None, None, bytearray()
            elif b'</' + block + b'>' in buf:
                raw = bytes(buf).split(b'</' + block + b'>', 1)[0] + b'</' + block + b'>'
                is_command = b'<securityModeCommand>' in raw
                is_complete = b'<securityModeComplete>' in raw
                if is_command or is_complete:
                    try:
                        xml = ET.fromstring(raw)
                        txid = _txid(xml)
                        if txid is None:
                            raise ValueError('invalid transaction id')
                        if is_command:
                            c, i = _enum(xml, 'cipheringAlgorithm'), _enum(xml, 'integrityProtAlgorithm')
                            if c not in ('nea0', 'nea1', 'nea2', 'nea3') or i not in ('nia0', 'nia1', 'nia2', 'nia3'):
                                raise ValueError('invalid algorithm')
                            counters['command_xml'] += 1
                            latest = dict(command_start=block_start, command_end=block_start + len(raw),
                                          transaction_id=txid, ciphering=c, integrity=i,
                                          received=False, processed=False, processed_ciphering=None,
                                          processed_integrity=None, encoded_transaction_id=None,
                                          complete_transaction_id=None, complete_end=None)
                            terminal_problem = None
                        else:
                            counters['complete_xml'] += 1
                            if latest is not None:
                                latest['complete_transaction_id'] = txid
                                latest['complete_end'] = block_start + len(raw)
                    except (ET.ParseError, ValueError):
                        counters['malformed_security_xml'] += 1
                        terminal_problem = 'malformed_security_xml'
                block, block_start, buf = None, None, bytearray()
        if _RECEIVE.search(line):
            counters['received'] += 1
            if latest is not None and latest['complete_end'] is None:
                latest['received'] = True
            else:
                terminal_problem = 'received_command_without_new_complete_xml'
        if _PROCESS.search(line):
            counters['processed'] += 1
            if latest is not None and latest['complete_end'] is None:
                latest['processed'] = True
            else:
                counters['unmatched_processing'] += 1
                terminal_problem = 'processed_command_without_new_complete_xml'
        for pattern, key in ((_ALG_C, 'processed_ciphering'), (_ALG_I, 'processed_integrity')):
            m = pattern.search(line)
            if m and latest is not None and latest['complete_end'] is None:
                latest[key] = m.group(1).decode('ascii')
        m = _ENCODE.search(line)
        if m:
            counters['encoded'] += 1
            if latest is not None and latest['complete_end'] is None:
                latest['encoded_transaction_id'] = int(m.group(1))
    if block is not None and b'securityMode' in buf:
        terminal_problem = 'incomplete_latest_security_xml'
    checks = {}
    if latest is not None:
        checks = dict(received=latest['received'], processed=latest['processed'],
                      expected_ciphering=latest['ciphering'] == expected_ciphering,
                      expected_integrity=latest['integrity'] == expected_integrity,
                      actual_ciphering_matches_command=latest['processed_ciphering'] == latest['ciphering'],
                      actual_integrity_matches_command=latest['processed_integrity'] == latest['integrity'],
                      encoded_complete_matches=latest['encoded_transaction_id'] == latest['transaction_id'],
                      complete_xml_matches=latest['complete_transaction_id'] == latest['transaction_id'],
                      no_terminal_problem=terminal_problem is None)
    verified = bool(checks) and all(checks.values())
    return dict(schema=1, state_verified=verified,
                status='verified_local_security_processing' if verified else 'unverified',
                reason=None if verified else (terminal_problem or ('no_new_command' if latest is None else 'missing_or_mismatched_evidence')),
                expected=dict(ciphering=expected_ciphering, integrity=expected_integrity),
                observed=None if latest is None else {k: latest[k] for k in ('ciphering', 'integrity', 'processed_ciphering', 'processed_integrity')},
                counts=counters, checks=checks, since_byte=base_byte, scanned_to_byte=pos,
                latest_offsets=None if latest is None else {k: latest[k] for k in ('command_start', 'command_end', 'complete_end')},
                scope='UE received/processed SMC and encoded matching SecurityModeComplete; not gNB receipt, cipher known-answer test or DRB user-plane integrity')


def observe_security_bytes(data, *, since_byte=0, **kwargs):
    if not isinstance(data, bytes) or since_byte < 0 or since_byte > len(data):
        raise ValueError('invalid bytes or cursor')
    return scan_security_lines(io.BytesIO(data[since_byte:]), base_byte=since_byte, **kwargs)


def observe_security_file(path, *, since_byte=0, expected_identity=None, **kwargs):
    """Read an append-only log with optional pre-action (st_dev, st_ino) identity.

    A production caller must also validate the owned process/cwd/start_ticks and
    its log FD. This standalone function intentionally does not manipulate them.
    """
    path = Path(path)
    with path.open('rb') as f:
        import os
        before = os.fstat(f.fileno())
        if since_byte < 0 or since_byte > before.st_size:
            raise ValueError('log truncated or invalid cursor')
        if expected_identity is not None and tuple(expected_identity) != (before.st_dev, before.st_ino):
            raise ValueError('log identity changed')
        f.seek(since_byte)
        # Bound this scan to the file snapshot; following an active writer is not allowed.
        remaining = before.st_size - since_byte
        def snapshot_lines():
            nonlocal remaining
            while remaining:
                line = f.readline(remaining)
                if not line:
                    raise ValueError('log truncated during read')
                remaining -= len(line)
                yield line
        result = scan_security_lines(snapshot_lines(), base_byte=since_byte, **kwargs)
        after = os.fstat(f.fileno())
        named = path.stat()
        if (after.st_dev, after.st_ino) != (before.st_dev, before.st_ino) or after.st_size < before.st_size:
            raise ValueError('log changed incompatibly during read')
        if (named.st_dev, named.st_ino) != (before.st_dev, before.st_ino):
            raise ValueError('log path replaced during read')
        result['log_identity'] = [before.st_dev, before.st_ino]
        result['snapshot_bytes'] = before.st_size
        return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('log')
    p.add_argument('--since-byte', type=int, default=0)
    a = p.parse_args()
    try:
        result = observe_security_file(a.log, since_byte=a.since_byte)
    except (OSError, ValueError):
        result = dict(schema=1, state_verified=False, status='read_or_identity_error')
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['state_verified'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
