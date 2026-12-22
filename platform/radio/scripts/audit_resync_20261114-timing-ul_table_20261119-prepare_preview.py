"""Verify the frozen reviewed candidate; do not regenerate an older preview."""
from pathlib import Path
import hashlib,json
p=Path(__file__).resolve().parent
for name,row in json.loads((p/'file-manifest.json').read_text()).items():
 assert hashlib.sha256((p/name).read_bytes()).hexdigest()==row['candidate_sha256'],name
print('Frozen candidate file hashes verified')
