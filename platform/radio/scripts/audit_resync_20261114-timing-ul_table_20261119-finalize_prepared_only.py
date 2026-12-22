"""Historical preparation was superseded by delivery.json; this file performs no edits."""
from pathlib import Path
import json
print(json.loads((Path(__file__).resolve().parent/'delivery.json').read_text())['status'])
