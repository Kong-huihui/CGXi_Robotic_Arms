"""Run only --self-test on idle supplier; never invoke production helper mode."""
from pathlib import Path
import base64,json,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from remote_ops import run
source=Path(__file__).resolve().parents[1]/'upf_socket_rcvbuf.py'
encoded=base64.b64encode(source.read_bytes()).decode()
command="sudo -n python3 -c 'import base64;exec(compile(base64.b64decode(\""+encoded+"\"),\"pidfd-selftest\",\"exec\"))' --self-test"
result=run('vendor_gnb',command,timeout=30)
out=Path(__file__).with_name('upf_pidfd_selftest_result.json')
out.write_text(json.dumps(result,indent=2),encoding='utf-8')
print(json.dumps(result,indent=2))
