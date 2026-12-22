"""Pure configuration transform and sanitized UE receive gate. No SSH or radio actions."""
from __future__ import annotations
import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

CHOICES = (100, 200)
_VALID_MS = {0, 1, 2, 4, 5, 8, 10, 15, 20, 30, 40, 50, 60, 80,
             100, 120, 140, 160, 180, 200, 220, 240, 260, 280, 300, 500,
             750, 1000, 1250, 1500, 1750, 2000, 2250, 2500, 2750, 3000}


@dataclass(frozen=True)
class _Token:
    kind: str
    value: str
    start: int
    end: int
    depth: int


def _lex(text: str):
    tokens = []
    stack = []
    pairs = {}
    i = 0
    while i < len(text):
        if text[i].isspace():
            i += 1
            continue
        if text[i] == '#' or text.startswith('//', i):
            n = text.find('\n', i)
            i = len(text) if n < 0 else n + 1
            continue
        if text.startswith('/*', i):
            n = text.find('*/', i + 2)
            if n < 0:
                raise ValueError('unterminated config comment')
            i = n + 2
            continue
        start = i
        if text[i] == '"':
            i += 1
            while i < len(text):
                if text[i] == '\\':
                    i += 2
                elif text[i] == '"':
                    i += 1
                    break
                else:
                    i += 1
            else:
                raise ValueError('unterminated config string')
            if i > len(text):
                raise ValueError('unterminated config string')
            tokens.append(_Token('string', text[start:i], start, i, len(stack)))
            continue
        name = re.match(r'[A-Za-z_*][A-Za-z0-9_*-]*', text[i:])
        if name:
            i += len(name.group())
            tokens.append(_Token('name', name.group(), start, i, len(stack)))
            continue
        value = text[i]
        if value in '})]':
            if not stack or {'}': '{', ')': '(', ']': '['}[value] != tokens[stack[-1]].value:
                raise ValueError('unbalanced config delimiters')
            opening = stack.pop()
            pairs[opening] = len(tokens)
        tokens.append(_Token('symbol', value, i, i + 1, len(stack)))
        if value in '{([':
            stack.append(len(tokens) - 1)
        i += 1
    if stack:
        raise ValueError('unbalanced config delimiters')
    return tokens, pairs


def _setting(tokens, name, begin, end, depth):
    hits = [i for i in range(begin, end - 1)
            if tokens[i].kind == 'name' and tokens[i].value == name
            and tokens[i].depth == depth and tokens[i + 1].value in ('=', ':')]
    if len(hits) > 1:
        raise ValueError('duplicate config setting: ' + name)
    return hits[0] if hits else None


def _group(tokens, pairs, setting):
    opening = setting + 2
    if opening >= len(tokens) or tokens[opening].value != '{' or opening not in pairs:
        raise ValueError('expected config group')
    return opening, pairs[opening]


def _path(text):
    tokens, pairs = _lex(text)
    pdcp = _setting(tokens, 'pdcp', 0, len(tokens), 0)
    if pdcp is None:
        return tokens, pairs, None, None, None
    pstart, pend = _group(tokens, pairs, pdcp)
    drb = _setting(tokens, 'drb', pstart + 1, pend, 1)
    if drb is None:
        return tokens, pairs, pdcp, None, None
    dstart, dend = _group(tokens, pairs, drb)
    timer = _setting(tokens, 't_reordering', dstart + 1, dend, 2)
    return tokens, pairs, pdcp, drb, timer


def _timer_token(tokens, index):
    value = tokens[index + 2]
    if value.kind != 'string' or index + 3 >= len(tokens) or tokens[index + 3].value not in (';', ','):
        raise ValueError('t_reordering must be a single quoted string')
    raw = value.value[1:-1]
    if raw == 'infinity':
        return value, -1
    m = re.fullmatch(r'ms(\d+)', raw)
    if not m or int(m[1]) not in _VALID_MS:
        raise ValueError('unregistered t_reordering value')
    return value, int(m[1])


def read_pdcp_reordering(text: str) -> int | None:
    """Return explicit top-level DRB milliseconds; None means the OAI default."""
    tokens, _, _, _, timer = _path(text)
    return None if timer is None else _timer_token(tokens, timer)[1]


def _insert_before_close(text, closing, setting_text):
    pos = closing.start
    line = text.rfind('\n', 0, pos) + 1
    prefix = text[line:pos]
    if prefix.strip() == '':
        return text[:line] + prefix + '  ' + setting_text + '\n' + text[line:]
    return text[:pos] + ' ' + setting_text + ' ' + text[pos:]


def configure_pdcp_reordering(text: str, milliseconds: int | None = None) -> str:
    """Default None returns identical text. Only explicit100/200 changes a setting."""
    if milliseconds is None:
        return text
    if type(milliseconds) is not int or milliseconds not in CHOICES:
        raise ValueError('supported PDCP reordering choices: 100, 200 milliseconds')
    tokens, pairs, pdcp, drb, timer = _path(text)
    setting = f't_reordering = "ms{milliseconds}";'
    if pdcp is None:
        result = text + ('\n' if text and not text.endswith('\n') else '')
        result += '\npdcp = {\n  drb = {\n    ' + setting + '\n  };\n};\n'
    elif drb is None:
        _, close = _group(tokens, pairs, pdcp)
        result = _insert_before_close(text, tokens[close], 'drb = { ' + setting + ' };')
    elif timer is None:
        _, close = _group(tokens, pairs, drb)
        result = _insert_before_close(text, tokens[close], setting)
    else:
        value, _ = _timer_token(tokens, timer)
        result = text[:value.start] + f'"ms{milliseconds}"' + text[value.end:]
    if read_pdcp_reordering(result) != milliseconds:
        raise AssertionError('transformed config did not read back the requested timer')
    return result


def ue_pdcp_verification_args(milliseconds: int | None) -> list[str]:
    if milliseconds is None:
        return []
    if type(milliseconds) is not int or milliseconds not in CHOICES:
        raise ValueError('supported PDCP reordering choices: 100, 200 milliseconds')
    return ['--log_config.ASN1_debug', '1']


def _name(element):
    return element.tag.rsplit('}', 1)[-1]


def _child(element, name):
    return next((e for e in element if _name(e) == name), None)


def verify_ue_pdcp_reordering(log_text: str, expected_ms: int) -> dict:
    """Only emit sanitized DRB/timer metadata. Caller must identify the own UE case.

    Parse full received RadioBearerConfig dumps, not arbitrary occurrences of
    ms200 elsewhere in a log or a gNB transmit/configuration dump. Until a real
    UE ASN.1 fixture is collected, exact dump formatting is source-verified only.
    """
    if type(expected_ms) is not int or expected_ms not in CHOICES:
        raise ValueError('expected timer must be 100 or 200 milliseconds')
    clean = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', log_text)
    pattern = re.compile(r'<RadioBearerConfig(?:\s[^>]*)?>.*?</RadioBearerConfig>', re.S)
    observed = None
    records = 0
    drb_records = 0
    bad = False
    reason = 'missing_received_radio_bearer_config'
    end = 0
    for match in pattern.finditer(clean):
        records += 1
        end = match.end()
        try:
            root = ET.fromstring(match.group())
        except ET.ParseError:
            bad = True
            reason = 'malformed_received_radio_bearer_config'
            continue
        releases = _child(root, 'drb-ToReleaseList')
        if releases is not None and any((e.text or '').strip() == '1' for e in releases):
            observed = None
            reason = 'drb1_released'
        additions = _child(root, 'drb-ToAddModList')
        if additions is None:
            continue
        entries = [e for e in additions if _name(e) == 'DRB-ToAddMod'
                   and (i := _child(e, 'drb-Identity')) is not None and (i.text or '').strip() == '1']
        if len(entries) > 1:
            bad = True
            reason = 'duplicate_drb1_in_received_config'
            continue
        for entry in entries:
            drb_records += 1
            pdcp = _child(entry, 'pdcp-Config')
            if pdcp is None:
                continue  # a mapping-only modification does not reset PDCP
            timer = _child(pdcp, 't-Reordering')
            observed = None
            if timer is None:
                reason = 'received_pdcp_timer_absent_infinity'
                continue
            enum = list(timer)
            if len(enum) != 1 or not re.fullmatch(r'ms\d+', _name(enum[0])):
                reason = 'unsupported_received_timer_enum'
                bad = True
                continue
            observed = int(_name(enum[0])[2:])
            if observed not in _VALID_MS:
                reason = 'unregistered_received_timer_enum'
                bad = True
            else:
                reason = 'verified' if observed == expected_ms else 'received_timer_mismatch'
    if re.search(r'<RadioBearerConfig(?:\s[^>]*)?>', clean[end:]):
        bad = True
        reason = 'incomplete_received_radio_bearer_config'
    verified = observed == expected_ms and not bad
    return {'drb': 1, 'expected_ms': expected_ms, 'observed_ms': observed,
            'state_verified': verified, 'status': 'verified' if verified else reason,
            'received_config_records': records, 'drb1_records': drb_records}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    config = sub.add_parser('configure')
    config.add_argument('--input', type=Path, required=True)
    config.add_argument('--output', type=Path, required=True)
    config.add_argument('--milliseconds', type=int, choices=CHOICES, required=True)
    verify = sub.add_parser('verify')
    verify.add_argument('--ue-log', type=Path, required=True)
    verify.add_argument('--expected-ms', type=int, choices=CHOICES, required=True)
    verify.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.action == 'configure':
        before = args.input.read_text(encoding='utf-8')
        after = configure_pdcp_reordering(before, args.milliseconds)
        args.output.write_text(after, encoding='utf-8')
        result = {'drb': 1, 'configured_ms': read_pdcp_reordering(after), 'changed': before != after}
    else:
        result = verify_ue_pdcp_reordering(args.ue_log.read_text(encoding='utf-8', errors='replace'), args.expected_ms)
        if args.output:
            args.output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result))
    return 0 if args.action == 'configure' or result['state_verified'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
