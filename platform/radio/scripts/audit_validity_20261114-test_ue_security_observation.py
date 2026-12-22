import hashlib
import json
from pathlib import Path
from ue_security_observation import observe_security_bytes, observe_security_file


def fixture(cipher='nea2', integrity='nia2', txid=0):
    return f'''<DL-DCCH-Message>
 <message><c1><securityModeCommand>
 <rrc-TransactionIdentifier>{txid}</rrc-TransactionIdentifier>
 <criticalExtensions><securityModeCommand><securityConfigSMC><securityAlgorithmConfig>
 <cipheringAlgorithm><{cipher}/></cipheringAlgorithm>
 <integrityProtAlgorithm><{integrity}/></integrityProtAlgorithm>
 </securityAlgorithmConfig></securityConfigSMC></securityModeCommand></criticalExtensions>
 </securityModeCommand></c1></message>
</DL-DCCH-Message>
[NR_RRC] Received securityModeCommand (gNB 0)
[NR_RRC] Receiving from SRB1 (DL-DCCH), Processing securityModeCommand
[NR_RRC] Security algorithm is set to {cipher}
[NR_RRC] Integrity protection algorithm is set to {integrity}
[NR_RRC] Receiving from SRB1 (DL-DCCH), encoding securityModeComplete, rrc_TransactionIdentifier: {txid}
<UL-DCCH-Message>
 <message><c1><securityModeComplete>
 <rrc-TransactionIdentifier>{txid}</rrc-TransactionIdentifier>
 <criticalExtensions><securityModeComplete></securityModeComplete></criticalExtensions>
 </securityModeComplete></c1></message>
</UL-DCCH-Message>
'''.encode()


good = fixture()
tests = []


def check(name, data, want, **kwargs):
    result = observe_security_bytes(data, **kwargs)
    assert result['state_verified'] is want, (name, result)
    # Ensure the parser's serialization cannot leak arbitrary input payloads.
    assert 'DO_NOT_EMIT_PRIVATE_SENTINEL' not in json.dumps(result)
    tests.append(dict(name=name, passed=True, verified=result['state_verified'], reason=result['reason']))


check('good', good, True)
check('latest_nea0_is_not_old_nea2', good + fixture('nea0'), False)
check('latest_nea2_recovery', fixture('nea0') + good, True)
check('fresh_same_transaction_id', good + good, True, since_byte=len(good))
check('old_only_after_cursor', good, False, since_byte=len(good))
check('cursor_inside_old_xml', good, False, since_byte=40)
check('missing_complete', good[:good.index(b'<UL-DCCH-Message>')], False)
check('missing_processing', good.replace(b'Processing securityModeCommand', b'not-processing'), False)
check('missing_received', good.replace(b'Received securityModeCommand', b'not-received'), False)
check('processed_algorithm_mismatch', good.replace(b'algorithm is set to nea2', b'algorithm is set to nea0'), False)
check('encoded_transaction_mismatch', good.replace(b'rrc_TransactionIdentifier: 0', b'rrc_TransactionIdentifier: 1'), False)
check('xml_complete_transaction_mismatch', good.replace(b'<UL-DCCH-Message>\n <message><c1><securityModeComplete>\n <rrc-TransactionIdentifier>0', b'<UL-DCCH-Message>\n <message><c1><securityModeComplete>\n <rrc-TransactionIdentifier>1'), False)
check('latest_incomplete_command', good + b'<DL-DCCH-Message>\n<securityModeCommand>\n', False)
check('latest_malformed_command', good + b'<DL-DCCH-Message>\n<securityModeCommand>\n</DL-DCCH-Message>\n', False)
check('new_processing_without_xml', good + b'[NR_RRC] Processing securityModeCommand\n', False)
check('private_lines_not_returned', good + b'DO_NOT_EMIT_PRIVATE_SENTINEL\n', True)

root = Path(__file__).resolve().parents[1]
p = root / 'private_snapshots/recent/long170/ue/radio.log'
real = observe_security_file(p)
assert real['state_verified'] and real['counts']['command_xml'] == 1
eof = observe_security_file(p, since_byte=p.stat().st_size)
assert not eof['state_verified'] and eof['reason'] == 'no_new_command'
try:
    observe_security_file(p, expected_identity=(-1, -1))
except ValueError:
    tests.append(dict(name='wrong_log_identity_rejected', passed=True))
else:
    raise AssertionError('identity was not checked')
report = dict(all_passed=True, synthetic_tests=tests,
              real_fixture=dict(path=p.relative_to(root).as_posix(), sha256=hashlib.sha256(p.read_bytes()).hexdigest(), result=real, eof_cursor_result=eof),
              limits='Real fixture is long170 initial security setup. Recovery-specific private log/cursor not yet supplied. Caller must bind owned PID/start/cwd/logFD and require new PDU; this parser does not prove gNB receipt or DRB integrity.')
(Path(__file__).parent / 'ue_security_observation_tests.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(dict(all_passed=True, synthetic_tests=len(tests), long170=real['state_verified'], eof_cursor_rejected=not eof['state_verified'])))
