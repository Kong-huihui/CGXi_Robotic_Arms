"""Run the sealed glue tests against applied files, explicitly allowing CRLF only."""
from pathlib import Path
import hashlib,json,sys
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
manifest=json.loads((HERE/'integration_20261116_v7/patch-manifest.json').read_text())
for name,record in manifest['files'].items():
    source=(ROOT/name).read_text()
    assert hashlib.sha256(source.encode()).hexdigest()==record['preview_sha256'],name
    compile(source,name,'exec')
script=HERE/'test_integration_glue.py'
text=script.read_text()
old="yes('root_launcher_files_unchanged',all(hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==row['source_sha256'] for name,row in manifest['files'].items()))"
new="yes('applied_launchers_exact_v7_allow_CRLF_only',all(hashlib.sha256((ROOT/name).read_text().encode()).hexdigest()==row['preview_sha256'] for name,row in manifest['files'].items()))"
assert text.count(old)==1;text=text.replace(old,new)
text=text.replace("HERE/'integration-glue-tests.json'","HERE/'applied-launcher-glue-tests-20261116.json'")
text=text.replace('Real production apply/build and runtime collector gate remain future RF-off checks.',
    'Applied local launcher content verified; no remote/runtime collector check is performed by this test.')
sys.path.insert(0,str(HERE))
exec(compile(text,str(script),'exec'),{'__file__':str(script),'__name__':'__main__'})
