"""Validate a private capture and emit an offline adapter request; no execution."""
import argparse
import json
from metadata import load_capture, adapter_request

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('metadata')
p.add_argument('--mode', choices=['whole_tb_shared_abort', 'per_cb_independent_abort'],
               default='whole_tb_shared_abort')
a = p.parse_args()
m, _, summary = load_capture(a.metadata)
print(json.dumps({'validation': summary, 'request': adapter_request(m, a.mode)}, indent=2))
