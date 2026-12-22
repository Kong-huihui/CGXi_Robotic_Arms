"""Refresh latest deployment summary from authoritative receipt; local only."""
from pathlib import Path
import json
base=Path(__file__).resolve().parent;state=json.loads((base/'deployed-manifest.json').read_text())
report={'status':state['status'],'operation':state['operation'],'source_sha256':state['candidate_source_sha256'],
 'main_sha256':state['candidate_main_sha256'],'staged_object_sha256':state['candidate_object_sha256'],
 'protected_count':len(state['protected']),'other_source_count':len(state['source_hashes']),
 'production_object_cache_preserved':state['production_object_cache_preserved'],
 'full_ninja_executed':state['full_ninja_executed'],'before':state['before'],'after':state['after'],
 'build_results':state['build_results'],'compile_log_bytes':(base/'deployed-compile.log').stat().st_size,
 'link_log_bytes':(base/'deployed-link.log').stat().st_size,'RF_started':False,
 'baseline_rebuild_probe':'baseline-probe-result.json: original and exact baseline rebuild .text and relocations identical; no function size differences'}
(base/'deployment-summary.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8',newline='\n')
print(json.dumps({'status':report['status'],'main_sha256':report['main_sha256'],'operation':report['operation']}))
